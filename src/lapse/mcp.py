"""Minimal MCP server (stdio, JSON-RPC) exposing lapse to Claude. Standard library only."""
import json
import os
import sys
import tempfile

from . import __version__, receipts, trace, watch

SESSION = watch.Session()
_PROJECT = {"type": "string", "description": "Absolute path of the project folder"}
TOOLS = [
    {"name": "lapse_run",
     "description": "Run a verification command (tests, build, lint) and record what it depended "
                    "on. Use it instead of running the command directly, so the result can be "
                    "re-checked later. The command is executed on this computer without a shell.",
     "inputSchema": {"type": "object", "required": ["project", "command"], "properties": {
         "project": _PROJECT,
         "command": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                     "description": "Program and arguments, e.g. [\"python\", \"-m\", \"pytest\"]"},
         "claim": {"type": "string", "description": "What a success proves"},
         "env": {"type": "array", "items": {"type": "string"}},
         "ignore": {"type": "array", "items": {"type": "string"},
                    "description": "Names to leave out in snapshot mode (logs, build output)"},
         "strict": {"type": "boolean"},
         "timeout": {"type": "integer", "description": "Seconds, default 600"}}}},
    {"name": "lapse_check",
     "description": "Tell which recorded results still hold (PASS, FAIL or STALE). Call it before "
                    "saying that something works. To refresh a STALE one, call lapse_run again "
                    "with its command, so the user sees what is executed.",
     "inputSchema": {"type": "object", "required": ["project"], "properties": {"project": _PROJECT}}},
    {"name": "lapse_hook", "description": "Used by the plugin's hooks. Prefer lapse_check.",
     "inputSchema": {"type": "object", "required": ["project"], "properties": {
         name: {"type": "string"} for name in (
             "project", "event", "prompt", "path", "before", "command", "output", "background", "log", "stop_hook_active")}}},
    {"name": "lapse_forget", "description": "Drop a recorded claim.",
     "inputSchema": {"type": "object", "required": ["project", "claim"], "properties": {
         "project": _PROJECT, "claim": {"type": "string"}}}},
]


def _project(path):
    root = os.path.realpath(os.path.expanduser(path))
    if not os.path.isabs(os.path.expanduser(path)) or not os.path.isdir(root):
        raise ValueError(f"project must be an existing absolute folder: {path}")
    allowed = os.environ.get("LAPSE_ALLOWED_DIR", "")
    if allowed:
        base = os.path.normcase(os.path.realpath(allowed))
        if os.path.commonpath([base, os.path.normcase(root)]) != base:
            raise ValueError(f"{root} is outside the allowed folder {allowed}")
    return root


def _tail(log):
    log.seek(0)
    return log.read()[-4000:].decode("utf-8", "replace")


def _hook(args):
    """Note what the agent edits and checks; when it stops, tell it once what no longer holds."""
    event = args.get("event", "Stop")
    if event != "Stop":
        if event == "UserPromptSubmit":
            hint = SESSION.welcome(args["project"], args.get("prompt", ""))
            return json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": hint}}) if hint else "{}"
        if event == "SessionStart":  # cleared or compacted: what was said is forgotten
            SESSION.hinted.clear()
            return "{}"
        if event == "PreToolUse":
            SESSION.trying(args.get("command", ""))
            return "{}"
        if args.get("path"):
            SESSION.edit(args["path"], args.get("before", ""), args["project"])
        if args.get("command"):
            SESSION.ran(args["command"], args.get("output", ""), event == "PostToolUseFailure",
                        args.get("background") == "true", args["project"], args.get("log", ""))
        hint = SESSION.hint()
        if hint:
            return json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": hint}})
        return "{}"
    if str(args.get("stop_hook_active", "")).lower() == "true":
        return "{}"  # already continued once: never trap the agent in a loop
    root = _project(args["project"])
    told = SESSION.handed_back()
    problems = [told] if told else []
    while not os.path.exists(os.path.join(root, receipts.STORE, "receipts.json")):
        if os.path.dirname(root) == root:  # Claude may have cd'ed into a subfolder
            return receipts.follow_up(problems)
        root = os.path.dirname(root)
    return receipts.follow_up(problems + receipts.describe(receipts.untold(root), receipts.load(root)))


def call(name, args):
    if name == "lapse_hook":
        return _hook(args)
    root = _project(args["project"])
    if name == "lapse_forget":
        return "forgotten" if receipts.forget(root, args["claim"]) else "no such claim"
    with tempfile.TemporaryFile() as log:  # stdout of this process is the protocol channel
        options = {"stdout": log, "stderr": log, "timeout": args.get("timeout", 600)}
        if name == "lapse_run":
            command = args["command"]
            claim = args.get("claim") or " ".join(command)
            receipt = receipts.record(root, command, claim, args.get("env", []),
                                      args.get("strict", False), args.get("ignore", []), **options)
            state, why = receipts.status(receipt, root)
            SESSION.checked(" ".join(command), None)  # its receipt says more than the edits do
            return json.dumps({"claim": claim, "status": state, "mode": receipt["backend"], "imprecise": receipt["imprecise"],
                               "exit_code": receipt["exit_code"], "reasons": why[:10],
                               "output_tail": _tail(log)}, ensure_ascii=False, indent=1)
        if name != "lapse_check":
            raise ValueError(f"unknown tool: {name}")
    results = {}
    for claim, receipt in receipts.load(root).items():
        state, why = receipts.status(receipt, root)
        results[claim] = {"status": state, "reasons": why[:10], "command": receipt["command"]}
    if not results:
        return "nothing recorded: no result is verified"
    return json.dumps(results, ensure_ascii=False, indent=1)


def handle(message):
    method, params = message.get("method"), message.get("params") or {}
    if "id" not in message:
        return None  # notification
    reply = {"jsonrpc": "2.0", "id": message["id"]}
    if method == "initialize":
        reply["result"] = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                           "capabilities": {"tools": {}},
                           "serverInfo": {"name": "lapse", "version": __version__}}
    elif method == "tools/list":
        reply["result"] = {"tools": TOOLS}
    elif method == "tools/call":
        try:
            text, failed = call(params.get("name"), params.get("arguments") or {}), False
        except (trace.TraceError, OSError, ValueError, KeyError, TypeError) as error:
            text, failed = f"lapse error: {error}", True
        reply["result"] = {"content": [{"type": "text", "text": text}], "isError": failed}
    elif method == "ping":
        reply["result"] = {}
    else:
        reply["error"] = {"code": -32601, "message": f"unknown method: {method}"}
    return reply


def serve():
    # shortcut: one request at a time; thread tool calls if a long run makes the host time out
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for line in sys.stdin:
        try:
            reply = handle(json.loads(line))
        except (ValueError, AttributeError):
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        if reply:
            print(json.dumps(reply), flush=True)
