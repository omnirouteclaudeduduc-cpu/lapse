"""The portable mode: these run on Linux, Windows and macOS."""
import os
import sys

import pytest

from lapse import receipts, trace

APP = "import os\nfrom helper import double\nassert not os.path.exists('override.cfg')\nassert double(2) == 4\n"


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("LAPSE_BACKEND", "snapshot")
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    (tmp_path / "helper.py").write_text("def double(x): return x * 2\n")
    (tmp_path / "app.py").write_text(APP)
    return os.path.realpath(tmp_path)


def record(root, *args, **options):
    return receipts.record(root, [sys.executable, *(args or ["app.py"])], "c", **options)


def put(root, name, text="# x\n"):
    with open(os.path.join(root, name), "a") as handle:
        handle.write(text)


def state(root):
    return receipts.status(receipts.load(root)["c"], root)[0]


def test_unchanged_project_passes_even_after_touch(project):
    assert record(project)["backend"] == "snapshot"
    os.utime(os.path.join(project, "helper.py"))
    assert state(project) == "PASS"


@pytest.mark.parametrize("name", ["helper.py", "override.cfg", "anything.md"])
def test_any_edit_or_new_file_expires(project, name):
    record(project)
    put(project, name)
    assert state(project) == "STALE"


def test_deleted_file_expires(project):
    record(project)
    os.remove(os.path.join(project, "helper.py"))
    assert state(project) == "STALE"


def test_file_changed_or_created_during_the_run_is_not_certified(project):
    record(project, "-c", "open('helper.py','a').write('#')")
    assert state(project) == "STALE"
    record(project, "-c", "open('new.log','w').write('x')")
    assert state(project) == "STALE"


def test_ignored_output_does_not_block_certification(project):
    record(project, "-c", "open('run.log','a').write('x')", ignore=["run.log"])
    assert state(project) == "PASS"
    put(project, "run.log")
    receipts.rerun_stale(project)
    assert state(project) == "PASS"


def test_python_package_folders_are_watched(project):
    watched = record(project)["listings"]
    assert any("site-packages" in path or "dist-packages" in path for path in watched)


def test_relative_program_is_found_from_the_project(project, monkeypatch):
    name, body = ("t.bat", "@exit 0\n") if os.name == "nt" else ("t", "#!/bin/sh\n")
    put(project, name, body)
    os.chmod(os.path.join(project, name), 0o755)
    monkeypatch.chdir(os.path.dirname(project))
    assert receipts.record(project, ["./" + name], "c")["exit_code"] == 0
    assert state(project) == "PASS"


def test_failure_and_timeout(project):
    assert record(project, "-c", "raise SystemExit(3)")["exit_code"] == 3
    assert state(project) == "FAIL"
    with pytest.raises(trace.TraceError, match="timed out"):
        record(project, "-c", "import time; time.sleep(30)", timeout=1)
