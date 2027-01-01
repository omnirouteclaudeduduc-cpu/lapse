import argparse
import json
import os
import shlex
import sys

from . import __version__, mcp, receipts, trace


def _parser():
    parser = argparse.ArgumentParser(prog="lapse", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--root", default=".", help="project directory (default: .)")
    sub = parser.add_subparsers(dest="action", required=True)
    run = sub.add_parser("run", help="run a command and record what it depended on")
    run.add_argument("-c", "--claim", help="what a success proves (default: the command)")
    run.add_argument("-e", "--env", action="append", default=[], help="extra variable to track")
    run.add_argument("--strict", action="store_true",
                     help="any stat() makes the file content a dependency")
    run.add_argument("-i", "--ignore", action="append", default=[],
                     help="file or folder name to leave out in snapshot mode (logs, build output)")
    run.add_argument("command", nargs=argparse.REMAINDER)
    check = sub.add_parser("check", help="tell which results still hold")
    mode = check.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true")
    mode.add_argument("--hook", action="store_true", help="act as a Claude Code Stop hook")
    check.add_argument("--rerun", action="store_true", help="re-execute stale results first")
    sub.add_parser("mcp", help="serve lapse to Claude as MCP tools (stdio)")
    forget = sub.add_parser("forget", help="drop a recorded claim")
    forget.add_argument("claim")
    return parser


def _run(root, args):
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        raise trace.TraceError("nothing to run: lapse run -- <command>")
    claim = args.claim or shlex.join(command)
    receipt = receipts.record(root, command, claim, args.env, args.strict, args.ignore)
    print(f"lapse: exit={receipt['exit_code']} files={len(receipt['files'])} "
          f"dirs={len(receipt['listings'])} mode={receipt['backend']} claim={claim!r}", file=sys.stderr)
    if receipt["imprecise"]:
        print(f"lapse: any change will expire this result, {receipt['imprecise']}", file=sys.stderr)
    for note in receipt["unstable"][:5]:
        print(f"lapse: cannot certify, {note}", file=sys.stderr)
    code = receipt["exit_code"]
    return code if code >= 0 else 128 - code


def _check(root, args):
    if args.hook:
        try:
            if json.load(sys.stdin).get("stop_hook_active"):
                return 0  # already continued once: never trap the agent in a loop
        except (ValueError, AttributeError):
            pass
        if os.path.exists(os.path.join(root, receipts.STORE, "receipts.json")):
            print(receipts.follow_up(receipts.describe(receipts.untold(root), receipts.load(root))))
        return 0
    if args.rerun:
        receipts.rerun_stale(root, stdout=2)  # keep stdout clean for --json
    stored = receipts.load(root)
    results = {claim: receipts.status(r, root) for claim, r in stored.items()}
    bad = {c: v for c, v in results.items() if v[0] != "PASS"}
    if args.json:
        print(json.dumps({c: {"status": s, "reasons": w} for c, (s, w) in results.items()}, indent=1))
    else:
        for claim, (state, why) in results.items():
            print(f"{state:5}  {claim}")
            for reason in why[:5]:
                text = reason.replace(root + os.sep, "").replace(root, ".")
                print("         " + text.encode("utf-8", "backslashreplace").decode())
            if len(why) > 5:
                print(f"         ... and {len(why) - 5} more")
    if not results:
        print("lapse: nothing recorded", file=sys.stderr)
        return 2
    return 1 if bad else 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):  # a Windows console may not encode every path
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    args = _parser().parse_args(argv)
    if args.action == "mcp":
        mcp.serve()
        return 0
    root = os.path.realpath(args.root)
    try:
        if args.action == "run":
            return _run(root, args)
        if args.action == "check":
            return _check(root, args)
        if receipts.forget(root, args.claim):
            return 0
        print(f"lapse: no such claim: {args.claim}", file=sys.stderr)
        return 1
    except (trace.TraceError, OSError, ValueError) as error:
        print(f"lapse: error: {error}", file=sys.stderr)
        return 2
