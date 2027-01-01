"""The "python" mode: what Python opened, without strace. Runs on Linux, Windows and macOS."""
import os
import shutil
import sys

import pytest

from lapse import receipts

FILES = {
    "helper.py": "def double(x): return x * 2\n",
    "app.py": "import os\nfrom helper import double\nassert not os.path.exists('override.cfg')\n"
              "assert double(int(open('data.txt').read())) == 4\n",
    "data.txt": "2", "README.md": "doc\n", "unused.py": "x = 1\n",
    "test_app.py": "def test():\n    import app\n",
}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("LAPSE_BACKEND", "python")
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    for name, text in FILES.items():
        (tmp_path / name).write_text(text)
    return os.path.realpath(tmp_path)


def record(root, *args, **options):
    return receipts.record(root, [sys.executable, *(args or ["app.py"])], "c", **options)


def put(root, name, text="x = 1\n", mode="a"):
    with open(os.path.join(root, name), mode) as handle:
        handle.write(text)


def state(root):
    return receipts.status(receipts.load(root)["c"], root)[0]


@pytest.mark.parametrize("command", [["app.py"], ["-m", "pytest", "-q"]])
def test_only_what_was_read_expires(project, command):
    for _ in range(2):  # the second run reads the kept bytecode
        assert record(project, *command)["backend"] == "python"
        assert state(project) == "PASS"
    for name in ("README.md", "unused.py"):
        put(project, name)
        assert state(project) == "PASS", name
    for name in ("helper.py", "data.txt", "override.cfg", "conftest.py"):
        put(project, name, "y = 0\n")
        assert state(project) == "STALE", name
        shutil.copyfile(os.path.join(project, name), os.path.join(project, name) + ".off")
        os.remove(os.path.join(project, name))
        if name in FILES:
            put(project, name, FILES[name], "w")
        os.remove(os.path.join(project, name) + ".off")
        assert state(project) == "PASS", name


def test_results_stay_exact_once_bytecode_is_cached(project):
    for text, expected in (("* 2", "PASS"), ("* 2", "PASS"), ("* 3", "FAIL"), ("+ x", "PASS")):
        put(project, "helper.py", f"def double(x): return x {text}\n", "w")
        record(project)
        assert state(project) == expected


def test_python_children_are_followed(project):
    put(project, "parent.py", "import subprocess, sys\n"
                              "raise SystemExit(subprocess.call([sys.executable, 'app.py']))\n")
    put(project, "pool.py", "import multiprocessing as m\n"
                            "def f(x): return open('data.txt').read()\n"
                            "if __name__ == '__main__':\n"
                            "    with m.get_context('spawn').Pool(1) as p: p.map(f, [1])\n")
    for script in ("parent.py", "pool.py"):
        receipt = record(project, script)
        assert receipt["backend"] == "python", receipt["imprecise"]
        assert state(project) == "PASS"
        put(project, "README.md")
        assert state(project) == "PASS"
        put(project, "data.txt", " ")
        assert state(project) == "STALE"


@pytest.mark.parametrize("code", [
    "import os; os.system('exit 0')",
    "import subprocess, sys; subprocess.run([sys.executable, '-I', '-c', 'pass'])",
    "import subprocess, sys; subprocess.run([sys.executable, '-S', '-c', 'pass'])",
    "import subprocess; subprocess.run('exit 0', shell=True)",
])
def test_what_cannot_be_followed_falls_back(project, code):
    assert record(project, "-c", code)["backend"] == "snapshot"
    put(project, "README.md")
    assert state(project) == "STALE"


def test_isolated_python_and_strict_fall_back(project):
    assert record(project, "-I", "-c", "pass")["backend"] == "snapshot"
    assert record(project, strict=True)["backend"] == "snapshot"


def test_outputs_do_not_expire_but_rewritten_inputs_do(project):
    record(project, "-c", "open('out.log','w').write('x')")
    assert state(project) == "PASS"
    record(project, "-c", "open('data.txt','a').write(' ')")
    assert state(project) == "STALE"
    record(project, "-c", "import os; os.remove('unused.py')")
    assert state(project) == "STALE"


def test_an_existing_sitecustomize_still_runs(project, monkeypatch):
    os.mkdir(os.path.join(project, "site"))
    put(project, "site/sitecustomize.py", "import builtins\nbuiltins.MINE = 1\n")
    monkeypatch.setenv("PYTHONPATH", os.path.join(project, "site"))
    receipt = record(project, "-c", "import os, sys; assert MINE\n"
                     "assert not any(os.path.exists(os.path.join(p, 'log')) for p in sys.path)")
    assert receipt["exit_code"] == 0 and receipt["backend"] == "python"
    put(project, "site/sitecustomize.py")
    assert state(project) == "STALE"


def test_a_comment_expires_only_what_read_it(project):
    put(project, "text.py", "from helper import double\nimport inspect\ninspect.getsource(double)\n")
    for _ in range(2):  # compiled, then read from the kept bytecode
        receipt = receipts.record(project, [sys.executable, "app.py"], "c")
        put(project, "helper.py", "\n# note\n")
        assert receipts.status(receipt, project)[0] == "PASS"
    put(project, "helper.py", '"""A string is code."""\ndef other(): return 1\n')
    assert receipts.status(receipt, project)[0] == "STALE"
    receipt = receipts.record(project, [sys.executable, "app.py"], "c")
    put(project, "app.py", "# the script itself is read as text\n")
    assert receipts.status(receipt, project)[0] == "STALE"
    receipt = receipts.record(project, [sys.executable, "text.py"], "c")
    put(project, "helper.py", "# note\n")
    assert receipts.status(receipt, project)[0] == "STALE"


def test_unknown_compiled_packages_fall_back(project, monkeypatch):
    """A package that may open files on its own is not trusted; a known one is."""
    import _socket
    source = getattr(_socket, "__file__", None)
    if not source:
        pytest.skip("this Python has _socket built in")
    for package, expected in (("unknown", "snapshot"), ("yaml", "python")):
        folder = os.path.join(project, "site-packages", package)
        os.makedirs(folder)
        target = shutil.copy(source, folder)
        code = (f"import importlib.util as u, sys; sys.modules.pop('_socket', None)\n"
                f"s = u.spec_from_file_location('_socket', {target!r}); u.module_from_spec(s)")
        receipt = record(project, "-c", code)
        assert (receipt["exit_code"], receipt["backend"]) == (0, expected), receipt["imprecise"]


def test_a_module_the_command_writes_and_deletes_is_not_an_input(project):
    receipt = record(project, "-c", "import os, sys, tempfile\n"
                     "with tempfile.TemporaryDirectory() as t:\n"
                     "    open(os.path.join(t, 'made.py'), 'w').close(); sys.path.insert(0, t); import made\n")
    assert receipt["backend"] == "python", receipt["imprecise"]
