"""Real strace runs. Skipped where tracing is impossible."""
import io
import json
import os
import shutil
import subprocess
import sys

import pytest

from lapse import receipts
from lapse.cli import main

pytestmark = pytest.mark.skipif(
    not shutil.which("strace") or subprocess.run(
        ["strace", "-qq", "-o", os.devnull, "true"], capture_output=True).returncode != 0,
    reason="needs a working strace",
)

APP = """import os
from helper import double
if os.path.exists("override.cfg"):
    raise SystemExit("override")
assert double(2) == 4
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "helper.py").write_text("def double(x): return x * 2\n")
    (tmp_path / "app.py").write_text(APP)
    (tmp_path / "README.md").write_text("hello\n")
    return str(tmp_path)


def record(root, *command, claim="c"):
    return receipts.record(root, list(command) or [sys.executable, "app.py"], claim)


def put(root, name, text):
    with open(os.path.join(root, name), "a") as handle:
        handle.write(text)


def state(root):
    return receipts.status(receipts.load(root)["c"], root)[0]


def test_unrelated_edit_and_touch_keep_the_result(project):
    record(project)
    put(project, "README.md", "more\n")
    os.utime(os.path.join(project, "helper.py"))
    assert state(project) == "PASS"


@pytest.mark.parametrize("name", ["helper.py", "override.cfg"])
def test_editing_a_source_or_creating_a_probed_file_expires_it(project, name):
    record(project)
    put(project, name, "# change\n")
    assert state(project) == "STALE"


def test_a_new_module_that_shadows_an_import_expires_it(project):
    record(project)
    os.mkdir(os.path.join(project, "helper"))
    put(project, "helper/__init__.py", "def double(x): return 0\n")
    assert state(project) == "STALE"


def test_stat_only_dependency_of_a_non_python_program_tracks_content(project):
    record(project, "find", ".", "-name", "README.md", "-size", "-1k")
    put(project, "README.md", "x" * 5000)
    assert state(project) == "STALE"


def test_failure_is_reported_and_outputs_do_not_self_invalidate(project):
    code = "open('out.txt','w').write('x'); raise SystemExit(3)"
    assert record(project, sys.executable, "-c", code)["exit_code"] == 3
    assert state(project) == "FAIL"


def test_tracked_environment_variable(project, monkeypatch):
    record(project)
    monkeypatch.setenv("TZ", "Antarctica/Troll")
    assert state(project) == "STALE"


def test_a_dependency_rewritten_during_the_run_is_never_certified(project):
    code = ("import subprocess,time; open('helper.py').read(); time.sleep(0.05); "
            "subprocess.run(['sh','-c','echo \"#\" >> helper.py'])")
    record(project, sys.executable, "-c", code)
    assert state(project) == "STALE"


def test_cli_check_hook_rerun_and_forget(project, capsys, monkeypatch):
    base = ["--root", project]
    assert main([*base, "run", "-c", "c", "--", sys.executable, "app.py"]) == 0
    assert main([*base, "check"]) == 0
    put(project, "helper.py", "# change\n")
    put(project, "new.txt", "x")
    capsys.readouterr()
    assert main([*base, "check"]) == 1
    assert project not in capsys.readouterr().out  # paths are shown relative to the project
    for payload, expected in (("{}", 2), ('{"stop_hook_active": true}', 0)):
        monkeypatch.setattr("sys.stdin", io.StringIO(payload))
        assert main([*base, "check", "--hook"]) == expected
    capsys.readouterr()
    assert main([*base, "check", "--rerun", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["c"]["status"] == "PASS"
    assert main([*base, "forget", "c"]) == 0
    assert main([*base, "forget", "c"]) == 1
    assert main([*base, "check"]) == 2


def test_unknown_command_is_a_clear_error(project, capsys):
    assert main(["--root", project, "run", "--", "no-such-tool-xyz"]) == 2
    assert "command not found" in capsys.readouterr().err
