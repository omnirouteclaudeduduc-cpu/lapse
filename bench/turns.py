"""When a coding agent hands back to its user, is its last passing check still current?

Same question as sessions.py, on real human sessions, at each moment a Stop hook would fire.
Runs nothing and does not use lapse itself. Data (public, 750 MB, mixed licences):
    huggingface.co/datasets/MaxDevv/real-pi-coding-agent-traces-sessions
    python bench/turns.py folder_of_jsonl_files
"""
import collections
import glob
import json
import multiprocessing
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from lapse.watch import is_code, shell  # noqa: E402

_CLAIM = re.compile(r"(?i)\b(?:tests?|checks?|build|type-?check\w*|lint\w*)\b[^.\n]{0,60}\b(?:pass(?:es|ed|ing)?|green|clean|succeed(?:s|ed)?|ok)\b"
                    r"|\bpass(?:es|ed|ing)?\b[^.\n]{0,30}\b(?:tests?|checks?)\b|✅[^\n]{0,40}\b(?:tests?|checks?|build|lint)\b")


def turns(records):
    """One (when, state, same_turn, claims) per turn in which the agent edited code.

    state: current (a check passed since the last edit), stale (one had passed before it),
    failed (the last check failed), never (no check so far in the session).
    """
    records = [r["message"] for r in records if r.get("type") == "message"]
    results = {m.get("toolCallId"): m for m in records if m.get("role") == "toolResult"}
    check, edited_since, worked, here = "never", False, False, False
    for message in records:
        if message.get("role") == "user":
            worked = here = False
        if message.get("role") != "assistant" or not isinstance(message.get("content"), list):
            continue
        calls = [c for c in message["content"] if c.get("type") == "toolCall"]
        for call in calls:
            args, result = call.get("arguments") or {}, results.get(call.get("id"), {})
            output = "".join(c.get("text") or "" for c in result.get("content") or [] if isinstance(c, dict))
            if call["name"] in ("edit", "write"):
                if is_code(args.get("path") or "") and not result.get("isError"):
                    edited_since = worked = True
            elif call["name"] == "bash":
                command = args.get("command") or ""
                verdict, edits, after = shell(command, output, result.get("isError") or not result)
                if verdict:
                    check, here, edited_since = verdict, True, False
                worked |= edits
                edited_since |= after is not None
        if not calls and worked and message.get("stopReason", "stop") == "stop":
            state = check if check != "passed" else "stale" if edited_since else "current"
            text = " ".join(c.get("text") or "" for c in message["content"])
            yield message.get("timestamp"), state, here, bool(_CLAIM.search(text))
            worked = False


def _read(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        return list(turns([json.loads(line) for line in handle if line.strip()]))


def main(folder):
    paths = [p for p in glob.glob(os.path.join(folder, "*.jsonl"))
             if "synthetic" not in p and not p.endswith("manifest.jsonl")]
    found, sessions = {}, set()
    with multiprocessing.Pool() as pool:
        for path, items in zip(paths, pool.imap(_read, paths, 8)):
            project = re.split(r"-(?:pi-)?sessions?\b|-\d{4}-\d\d", os.path.basename(path))[0]
            for item in items:
                found[project, item[0]] = (project, *item[1:])  # a forked session repeats turns
                sessions.add(path)
    rows = list(found.values())

    def line(label, part, whole):
        print(f"{label:62} {part:5} / {whole:5}  {part / max(whole, 1):6.1%}")

    print(f"sessions: {len(paths)}, with code edits: {len(sessions)}, turns with code edits: {len(rows)}\n")
    by = collections.Counter(r[1] for r in rows)
    line("a check passed after the last edit", by["current"], len(rows))
    line("STALE: a check had passed, code was edited since", by["stale"], len(rows))
    line("the last check failed", by["failed"], len(rows))
    line("no check at all so far", by["never"], len(rows))
    stale = [r for r in rows if r[1] == "stale"]
    print("\nAmong stale turns:")
    line("the check had passed during that same turn", sum(r[2] for r in stale), len(stale))
    line("the closing message says a check passes", sum(r[3] for r in stale), len(stale))
    print("\nStale share per project (20 turns or more):")
    for project, count in collections.Counter(r[0] for r in rows).most_common():
        if count >= 20:
            line("  " + project, sum(r[0] == project for r in stale), count)


if __name__ == "__main__":
    main(sys.argv[1])
