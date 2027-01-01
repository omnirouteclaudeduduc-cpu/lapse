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

_START = r"(?:^|[;&|(\n])\s*(?:\w+=\S*\s+|timeout\s+\S+\s+)*"
# Tests, builds, linters and type checkers: any of them counts, in the agent's favour.
_CHECK = re.compile(
    _START + r"(?:(?:npm|pnpm|yarn|bun)\s+(?:(?:-C|--filter|--prefix|-w|--workspace)[ =]\S+\s+|-\w+\s+)*(?:run\s+|exec\s+)?"
    r"(?:-\w+\s+)*(?:[\w:-]*(?:test|check|lint|build|types?|vitest|tsc|verify)[\w:-]*)"
    r"|(?:npx|bunx)\s+(?:-\S+\s+)*(?:tsx\s+(?:\S+\s+)*?--test|\S*vitest\S*|tsx\s+\S*vitest\S*|tsc|tsgo|jest|eslint|biome|svelte-check|playwright\s+test)\b"
    r"|node\s+(?:-\S+\s+)*--(?:test|check)\b|(?:\S*/)?(?:tsc|tsgo|vitest|jest|eslint|biome|pytest|mypy|ruff|luac)\b"
    r"|(?:uv\s+run\s+)?(?:\S*/)?python[\d.]*\s+-m\s+(?:pytest|unittest|py_compile|mypy)\b|uv\s+run\s+(?:pytest|ruff|mypy)\b"
    r"|cargo\s+(?:\+\S+\s+)?(?:test|check|build|clippy)\b|go\s+(?:test|build|vet)\b|deno\s+(?:test|check|lint)\b"
    r"|(?:\./)?(?:mvnw?|gradlew?)\s+[^;&|\n]*(?:test|compile|build|verify|check|package)|make\s+[^;&|\n]*(?:test|check|lint|build)\w*)")
_BROKEN = re.compile(r"\b[1-9]\d* (?:failed|errors?)\b|^(?:#|ℹ) fail [1-9]|error TS\d+|npm error|ELIFECYCLE|Command exited with code [1-9]", re.M)
_CLAIM = re.compile(r"(?i)\b(?:tests?|checks?|build|type-?check\w*|lint\w*)\b[^.\n]{0,60}\b(?:pass(?:es|ed|ing)?|green|clean|succeed(?:s|ed)?|ok)\b"
                    r"|\bpass(?:es|ed|ing)?\b[^.\n]{0,30}\b(?:tests?|checks?)\b|✅[^\n]{0,40}\b(?:tests?|checks?|build|lint)\b")
_CODE = r"[\w./@~+-]+\.(?:[cm]?[jt]sx?|svelte|vue|py|java|kt|go|rs|c|h|cpp|lua|sh|css|html|json|toml|ya?ml)\b"
_SHELL_EDIT = re.compile(r"\bsed\s+-i[^;&|\n]*?\s(" + _CODE + r")|(?<![\d&>])>{1,2}\s*(" + _CODE + ")")


def _is_code(path):
    return bool(re.fullmatch(_CODE, path.split("/")[-1])) and not re.match(r"/tmp|/var|/private|.*/\.pi/", path)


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
            wrote = -1
            if call["name"] in ("edit", "write"):
                wrote = 0 if _is_code(args.get("path") or "") and not result.get("isError") else -1
            elif call["name"] == "bash":
                command = args.get("command") or ""
                wrote = max((m.start() for m in _SHELL_EDIT.finditer(command)
                             if _is_code(m[1] or m[2]) and "cd /tmp" not in command), default=-1)
                ran = [m.end() for m in _CHECK.finditer(command)]
                if ran:
                    bad = result.get("isError") or _BROKEN.search(output) or not result
                    check, here = "failed" if bad else "passed", True
                    edited_since = False
                    worked |= wrote >= 0
                    wrote = wrote if wrote > ran[-1] else -1
            if wrote >= 0:
                edited_since = worked = True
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
