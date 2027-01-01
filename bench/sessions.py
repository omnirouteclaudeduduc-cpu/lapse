"""How often is "the tests pass" already out of date when a coding agent finishes?

Reads recorded agent sessions; runs nothing and does not use lapse itself.
Data (CC-BY-4.0, 2 GB): huggingface.co/datasets/nebius/SWE-rebench-openhands-trajectories
    pip install pyarrow && python bench/sessions.py trajectories.parquet
"""
import collections
import json
import multiprocessing
import re
import sys

# A test runner in command position, not `grep pytest` or `pip install pytest`.
_RUNNER = re.compile(
    r"(?:^|[;&|(\n])\s*(?:\w+=\S*\s+|timeout\s+\S+\s+|xvfb-run\s+(?:-\S+\s+)*|(?:poetry|uv|pipenv|hatch)\s+run\s+)*"
    r"(?:(?:\S*/)?(?:pytest|py\.test|tox|nox)\b|(?:\S*/)?python[\d.]*\s+(?:-[WX]\s*\S+\s+|-[a-zA-Z]\s+)*"
    r"(?:-m\s+(?:pytest|unittest|nose2?|tox|nox|trial|[\w.]*runtests)\b|(?:\S*/)?(?:manage\.py\s+test|runtests\.py|setup\.py\s+test)\b)"
    r"|make\s+\S*test)(?!\s+--(?:version|help))")
_EXECUTES = re.compile(r"(?:^|[;&|(\n])\s*(?:\S*/)?python[\d.]*\s")
_PASSED = re.compile(r"\b\d+ passed\b|^OK\b", re.M)
_FAILED = re.compile(r"\b[1-9]\d* (?:failed|errors?)\b|^FAILED\b", re.M)
_EXIT = re.compile(r"exit code (\d+)")
_SHELL_EDIT = re.compile(r"\bsed\s+(?:-\w+\s+)*-\w*i|\bgit\s+(?:checkout|restore|apply)\b|\bpatch\s|(?<![\d&>])>{1,2}\s*[\w/.]|\btee\s")
_CLAIM = re.compile(r"(?i)\btests?\b[^.\n]{0,60}\bpass(?:es|ed|ing)?\b|\bpass(?:es|ed|ing)?\b[^.\n]{0,30}\btests?\b")
_TEST_FILE = re.compile(r"(?:^|/)(?:tests?|testing)/|(?:^|/)(?:test_[^/]*|[^/]*_test|conftest)\.py$")


def _result(command, output):
    code = _EXIT.search(output)
    if _FAILED.search(output):
        # A log line may say "1 error"; an unpiped exit code 0 settles it.
        clean = code and code[1] == "0" and not re.search(r"[|;]", command)
        return "passed" if clean and _PASSED.search(output) else "failed"
    if _PASSED.search(output):
        return "passed"
    return "failed" if code and code[1] != "0" else "unclear"  # e.g. summary cut by `| head`


def classify(messages, patch):
    """What happened after the session's last test run. None if it never ran a test runner."""
    files = re.findall(r"^diff --git a/.+? b/(.+)\n(new file)?", patch or "", re.M)
    delivered = {path for path, _ in files}
    # Agents leave throwaway scripts (final_verification.py) at the root: not project source.
    scratch = {path for path, new in files if new and "/" not in path}
    results = {m["tool_call_id"]: m["content"] or "" for m in messages if m["role"] == "tool"}
    last, edited, executed, final = None, set(), False, ""
    for message in messages:
        if message["role"] != "assistant":
            continue
        final = message["content"] or ""
        for call in message["tool_calls"] or []:
            name, args = call["function"]["name"], json.loads(call["function"]["arguments"])
            command, output = args.get("command") or "", results.get(call["id"], "")
            if name == "finish":
                final += "\n" + (args.get("message") or "")
            elif name == "str_replace_editor" and command != "view":
                hit = {p for p in delivered if (args.get("path") or "").endswith("/" + p)}
                if hit and not output.startswith(("ERROR", "No replacement", "Invalid")):
                    edited, executed = edited | hit, False
            elif name == "execute_bash":
                runs = list(_RUNNER.finditer(command))
                if runs:
                    last, edited, executed = _result(command, output), set(), False
                # Only what follows the test run in the same command comes after it.
                rest = command[runs[-1].end():] if runs else command
                hit = {p for p in delivered if p in rest} if _SHELL_EDIT.search(rest) else set()
                if hit:
                    edited, executed = edited | hit, False
                elif not runs and _EXECUTES.search(command):
                    executed = True
    if last is None:
        return None
    source = any(p.endswith(".py") and not _TEST_FILE.search(p) for p in edited - scratch)
    return {"last": last, "after": "source" if source else "other" if edited else "nothing",
            "executed": executed, "claims": bool(_CLAIM.search(final))}


def _count(job):
    import pyarrow.parquet  # only needed to read the dataset, so not a dependency of lapse

    path, group = job
    tally = collections.Counter()
    columns = ["trajectory", "model_patch", "exit_status", "resolved"]
    for batch in pyarrow.parquet.ParquetFile(path).iter_batches(64, [group], columns):
        for row in batch.to_pylist():
            tally["sessions"] += 1
            if row["exit_status"] != "submit" or not row["model_patch"]:
                continue
            tally["finished"] += 1
            found = classify(row["trajectory"], row["model_patch"])
            if found is None:
                continue
            tally["tested"] += 1
            tally[tuple(found.values()) + (row["resolved"],)] += 1
    return tally


def main(path):
    import pyarrow.parquet

    groups = pyarrow.parquet.ParquetFile(path).num_row_groups
    with multiprocessing.Pool() as pool:
        tally = sum(pool.imap_unordered(_count, [(path, g) for g in range(groups)]),
                    collections.Counter())
    rows = [(*k, n) for k, n in tally.items() if isinstance(k, tuple)]

    def total(test):
        return sum(r[-1] for r in rows if test(*r[:-1]))

    def line(label, part, whole):
        print(f"{label:62} {part:6} / {whole:6}  {part / max(whole, 1):6.1%}")

    passed = total(lambda last, *_: last == "passed")
    print(f"sessions: {tally['sessions']}, finished with a patch: {tally['finished']}\n")
    line("ran a test runner at least once", tally["tested"], tally["finished"])
    line("last test run passed", passed, tally["tested"])
    line("last test run failed", total(lambda last, *_: last == "failed"), tally["tested"])
    print("\nAmong sessions whose last test run passed:")
    stale = total(lambda last, after, *_: last == "passed" and after != "nothing")
    source = total(lambda last, after, *_: last == "passed" and after == "source")
    line("a delivered file was edited afterwards", stale, passed)
    line("... including the project's own source (not tests or scratch)", source, passed)
    line("... and nothing at all was executed after that edit",
         total(lambda last, after, ran, *_: last == "passed" and after == "source" and not ran), passed)
    line("... and the closing message still says tests pass",
         total(lambda last, after, ran, claims, _: last == "passed" and after == "source" and claims), passed)
    failed = total(lambda last, *_: last == "failed")
    print("\nAmong sessions whose last test run failed:")
    line("the closing message mentions passing tests",
         total(lambda last, after, ran, claims, _: last == "failed" and claims), failed)
    print("\nIssue really solved (hidden tests), a correlation and not an effect:")
    for label, after in (("nothing edited after the last passing run", "nothing"),
                         ("source edited after the last passing run", "source")):
        line(label, total(lambda l, a, r, c, ok: l == "passed" and a == after and ok),
             total(lambda l, a, *_: l == "passed" and a == after))


if __name__ == "__main__":
    main(sys.argv[1])
