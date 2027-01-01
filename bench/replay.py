"""Replay real changes, chosen by nobody: each file that differs between two releases of a project.

For each one, apply it alone to the old release, ask lapse, then really run the tests.
  missed   : lapse says the result still holds, but the tests now answer differently
  needless : lapse says it expired, but the tests answer the same

    python bench/replay.py old_folder new_folder -- <test command>
"""
import filecmp
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from lapse import receipts  # noqa: E402

COUNTS = re.compile(r"\b\d+ (?:passed|failed|skipped|xfailed|errors?|ignored)\b|^# (?:tests|pass|fail) +\d+", re.M)
SKIPPED = {"node_modules", "target", ".git", ".lapse", "__pycache__", ".pytest_cache"}


def files(root):
    found = set()
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIPPED and not d.endswith(".egg-info")]
        found |= {os.path.relpath(os.path.join(base, n), root) for n in names}
    return found


def outcome(root, command):
    done = subprocess.run(command, cwd=root, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return done.returncode, sorted(COUNTS.findall(done.stdout + done.stderr))


def swap(target, source):
    """Put `source` (or nothing) in place of `target`; return how to undo it."""
    kept = open(target, "rb").read() if os.path.exists(target) else None
    made = []
    while not os.path.isdir(os.path.dirname(target if not made else made[-1])):
        made.append(os.path.dirname(target if not made else made[-1]))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.exists(source):
        shutil.copyfile(source, target)
    else:
        os.remove(target)

    def undo():
        if kept is None:
            os.remove(target)
            for folder in made:
                os.rmdir(folder)
        else:
            with open(target, "wb") as handle:
                handle.write(kept)
    return undo


def main(old, new, command):
    changed = sorted(f for f in files(old) | files(new)
                     if not (os.path.exists(f"{old}/{f}") and os.path.exists(f"{new}/{f}")
                             and filecmp.cmp(f"{old}/{f}", f"{new}/{f}", shallow=False)))
    score, spent = {"missed": [], "needless": [], "right": []}, {}
    breaks = 0
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(old))) as tmp:
        root = os.path.join(tmp, "p")
        shutil.copytree(old, root, symlinks=True)
        outcome(root, command)  # fill the caches of the project itself
        start = time.perf_counter()
        before = outcome(root, command)
        spent["bare"] = time.perf_counter() - start
        for name in ("first", "next"):
            start = time.perf_counter()
            with open(os.devnull, "w") as null:
                receipt = receipts.record(root, command, "tests", stdout=null, stderr=null)
            spent[name] = time.perf_counter() - start
        state, why = receipts.status(receipt, root)
        print(f"{os.path.basename(old)}: mode={receipt['backend']} baseline={before} lapse={state} {why[:2]}")
        truth = os.path.join(tmp, "truth")  # the tests really run there: their build output differs
        shutil.copytree(old, truth, symlinks=True)
        for name in changed:
            undo = [swap(os.path.join(place, name), os.path.join(new, name)) for place in (root, truth)]
            expired = bool(receipts.reasons(receipt, root))
            differs = outcome(truth, command) != before
            breaks += differs
            verdict = "right" if expired == differs else "needless" if expired else "missed"
            score[verdict].append(name)
            for action in undo:
                action()
        left = receipts.reasons(receipt, root)
    print(f"  {len(changed)} changes, {breaks} change the answer: missed {len(score['missed'])} {score['missed'][:5]}, "
          f"needless {len(score['needless'])}, right {len(score['right'])}"
          f"{'  (not restored: ' + left[0] + ')' if left and state == 'PASS' else ''}")
    print("  seconds: " + "  ".join(f"{k}={v:.2f}" for k, v in spent.items()))


if __name__ == "__main__":
    cut = sys.argv.index("--")
    main(*[os.path.abspath(p) for p in sys.argv[1:cut]], sys.argv[cut + 1:])
