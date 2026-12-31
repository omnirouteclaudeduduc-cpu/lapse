"""Compare three ways of deciding that a test result is still valid.

Ground truth is obtained by actually re-running the tests after each change.
  whole-tree : any change to any project file expires the result
  declared   : only changes to a hand-listed set of files expire it
  lapse      : only changes to what the run was observed to depend on
"""
import contextlib
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from lapse import receipts  # noqa: E402

FILES = {
    "shop/__init__.py": "",
    "shop/price.py": "from . import tax\n\ndef total(x):\n    return x + tax.of(x)\n",
    "shop/tax.py": "def of(x):\n    return x // 5\n",
    "shop/unused.py": "VALUE = 1\n",
    "tests/test_price.py": ("import json, pathlib\nfrom shop.price import total\n\n"
                            "def test_total():\n    data = pathlib.Path('data/case.json')\n"
                            "    case = json.loads(data.read_text())\n"
                            "    assert total(case['in']) == case['out']\n"),
    "data/case.json": '{"in": 10, "out": 12}',
    "pytest.ini": "[pytest]\ntestpaths = tests\npythonpath = .\n",
    "README.md": "shop\n",
    "docs/notes.md": "notes\n",
}
DECLARED = ["shop/price.py", "shop/tax.py", "tests/test_price.py"]
COMMAND = [sys.executable, "-m", "pytest", "-q"]


def write(root, name, text, mode="w"):
    path = os.path.join(root, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode) as handle:
        handle.write(text)


CHANGES = {
    "edit README": lambda r: write(r, "README.md", "more\n", "a"),
    "edit docs": lambda r: write(r, "docs/notes.md", "more\n", "a"),
    "edit module never imported": lambda r: write(r, "shop/unused.py", "X = 2\n", "a"),
    "new note file at root": lambda r: write(r, "TODO.txt", "later\n"),
    "touch a source file": lambda r: os.utime(os.path.join(r, "shop/tax.py")),
    "comment in a source file": lambda r: write(r, "shop/tax.py", "# note\n", "a"),
    "break imported module": lambda r: write(r, "shop/tax.py", "def of(x):\n    return 0\n"),
    "change test data": lambda r: write(r, "data/case.json", '{"in": 10, "out": 99}'),
    "delete test data": lambda r: os.remove(os.path.join(r, "data/case.json")),
    "add failing test file": lambda r: write(r, "tests/test_new.py", "def test_x():\n    assert 0\n"),
    "add failing conftest": lambda r: write(r, "tests/conftest.py", "raise RuntimeError\n"),
    "add shadowing package": lambda r: write(r, "shop/tax/__init__.py", "def of(x):\n    return 0\n"),
    "change pytest config": lambda r: write(r, "pytest.ini", "addopts = --bogus\n", "a"),
}


def snapshot(root, names=None):
    if names is None:
        names = []
        for base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in receipts.IGNORED_NAMES]
            names += [os.path.relpath(os.path.join(base, f), root) for f in files]
    digest = hashlib.sha256()
    for name in sorted(names):
        digest.update(name.encode() + receipts.file_state(os.path.join(root, name)).encode())
    return digest.hexdigest()


def outcome(root):
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(COMMAND + ["-p", "no:cacheprovider"], cwd=root, env=env,
                          capture_output=True).returncode


@contextlib.contextmanager
def quiet():
    """Silence the traced command's own output (it writes to file descriptor 1)."""
    sys.stdout.flush()
    saved = os.dup(1)
    with open(os.devnull, "w") as null:
        os.dup2(null.fileno(), 1)
        try:
            yield
        finally:
            os.dup2(saved, 1)
            os.close(saved)


def record(root, claim):
    with quiet():
        return receipts.record(root, COMMAND, claim)


def main():
    score = {s: {"missed": 0, "needless": 0} for s in ("whole-tree", "declared", "lapse")}
    print(f"{'change':28} {'result':8} " + " ".join(f"{s:11}" for s in score))
    for label, change in CHANGES.items():
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            for name, text in FILES.items():
                write(root, name, text)
            receipt = record(root, "tests")
            assert receipt["exit_code"] == 0, "baseline must pass"
            tree, declared = snapshot(root), snapshot(root, DECLARED)
            change(root)
            expired = {"whole-tree": snapshot(root) != tree,
                       "declared": snapshot(root, DECLARED) != declared,
                       "lapse": bool(receipts.reasons(receipt, root))}
            differs = outcome(root) != 0
            for name, is_expired in expired.items():
                score[name]["missed"] += differs and not is_expired
                score[name]["needless"] += is_expired and not differs
            print(f"{label:28} {'BREAKS' if differs else 'same':8} "
                  + " ".join(f"{'expired' if v else 'kept':11}" for v in expired.values()))
    print()
    for name, s in score.items():
        print(f"{name:11} missed regressions: {s['missed']}   needless re-runs: {s['needless']}")

    with tempfile.TemporaryDirectory() as tmp:
        for name, text in FILES.items():
            write(tmp, name, text)
        timings = {}
        for label, action in (("bare", lambda: outcome(tmp)),
                              ("traced", lambda: record(tmp, "t")),
                              ("check", lambda: receipts.reasons(receipts.load(tmp)["t"], tmp))):
            samples = []
            for _ in range(5):
                start = time.perf_counter()
                action()
                samples.append(time.perf_counter() - start)
            timings[label] = sorted(samples)[2]
    print("\nmedian seconds  " + "  ".join(f"{k}={v:.3f}" for k, v in timings.items()))
    return score


if __name__ == "__main__":
    main()
