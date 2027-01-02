"""MCP server, plugin and extension: these run on Linux, Windows and macOS."""
import json
import os
import runpy
import subprocess
import sys
import zipfile

import lapse

ROOT = os.path.join(os.path.dirname(__file__), "..")


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
        return json.load(handle)


def talk(script, messages, **env):
    lines = "".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages)
    out = subprocess.run([sys.executable, script, "mcp"], input=lines, capture_output=True,
                         encoding="utf-8", timeout=120, env={**os.environ, **env})
    return {r["id"]: r for r in map(json.loads, out.stdout.splitlines())}


def tool(number, name, **arguments):
    return {"id": number, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


def test_built_packages_work_once_unzipped(tmp_path):
    builder = runpy.run_path(os.path.join(ROOT, "tools", "build.py"))
    project = tmp_path / "proj é"
    project.mkdir()
    for package in builder["build"](str(tmp_path / "dist")):
        folder = tmp_path / os.path.basename(package).replace(".", "_")
        with zipfile.ZipFile(package) as archive:
            archive.extractall(folder)
        command = [sys.executable, "-c", "print('héllo')"]
        replies = talk(str(folder / "scripts" / "lapse.py"), [
            {"id": 1, "method": "initialize", "params": {}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
            tool(3, "lapse_run", project=str(project), command=command, claim="says hello"),
            tool(4, "lapse_check", project=str(project)),
            tool(5, "lapse_forget", project=str(project), claim="says hello"),
        ], LAPSE_ALLOWED_DIR=str(tmp_path), PYTHONIOENCODING="utf-8")
        assert sorted(replies) == [1, 2, 3, 4, 5]
        assert len(replies[2]["result"]["tools"]) == 4
        ran = json.loads(replies[3]["result"]["content"][0]["text"])
        assert ran["status"] == "PASS" and "héllo" in ran["output_tail"]
        assert json.loads(replies[4]["result"]["content"][0]["text"])["says hello"]["status"] == "PASS"


def test_server_refuses_folders_outside_the_allowed_one(tmp_path):
    (tmp_path / "ok").mkdir()
    replies = talk(os.path.join(ROOT, "scripts", "lapse.py"),
                   [tool(1, "lapse_check", project=str(tmp_path))],
                   LAPSE_ALLOWED_DIR=str(tmp_path / "ok"))
    assert replies[1]["result"]["isError"]


SCRIPT = os.path.join(ROOT, "scripts", "lapse.py")


def session(project, *events):
    """What the Stop hook tells the agent at each "Stop" of one session ("" when silent)."""
    calls = [tool(i, "lapse_run" if e.get("claim") else "lapse_hook", project=str(project), **e)
             for i, e in enumerate(events)]
    replies = talk(SCRIPT, calls)
    assert not any(r["result"]["isError"] for r in replies.values())
    answers = [json.loads(replies[i]["result"]["content"][0]["text"])
               for i, e in enumerate(events) if e.get("event") == "Stop"]
    assert not any("decision" in a for a in answers), "the hook must never block"
    return [a.get("hookSpecificOutput", {}).get("additionalContext", "") for a in answers]


def edit(path):
    return {"event": "PostToolUse", "path": path}


def sh(command, output="", event="PostToolUse", **more):
    return {"event": event, "command": command, "output": output, **more}


STOP = {"event": "Stop"}


def test_hook_follows_edits_and_checks_by_itself(tmp_path):
    (tmp_path / "pytest.ini").write_text("")
    told = session(tmp_path, STOP, edit("src/a.py"), STOP, STOP, edit("src/b.py"), STOP,
                   sh("pytest -q", "3 passed"), STOP, edit("README.md"), STOP,
                   edit("C:\\p\\a.ts"), STOP, edit("src/a.py"), STOP)
    assert [bool(t) for t in told] == [False, True, False, False, False, False, True, False]
    assert "-m pytest -q" in told[1] and "pytest -q" in told[6]
    assert not (tmp_path / ".lapse").exists()


def test_hook_wants_a_failed_check_settled_once(tmp_path):
    fail = sh("npm test", event="PostToolUseFailure")
    told = session(tmp_path, edit("a.js"), fail, STOP, {**STOP, "stop_hook_active": "true"}, STOP,
                   sh("npm test | tail", "2 failed"), STOP, edit("a.js"), sh("npm test | tail", "2 failed"), STOP)
    assert [bool(t) for t in told] == [True, False, False, False, True]


def test_hook_waits_for_a_background_check(tmp_path):
    told = session(tmp_path, edit("a.js"), sh("npm test", background="true"), STOP, edit("a.js"), STOP)
    assert [bool(t) for t in told] == [False, True]


def test_hook_trusts_what_lapse_recorded(tmp_path):
    (tmp_path / "a.txt").write_text("a")
    run = {"claim": "ok", "command": [sys.executable, "-c", "open('a.txt').read()"]}
    assert session(tmp_path, edit("other.py"), run, STOP) == [""]
    (tmp_path / "a.txt").write_text("b")
    (tmp_path / "sub").mkdir()
    told = session(tmp_path / "sub", STOP, STOP)
    assert "STALE ok" in told[0] and told[1] == ""
    assert session(tmp_path, STOP) == [""], "told once, whatever the session"
    assert session(tmp_path, run, STOP) == [""]


def test_versions_agree():
    assert read(".claude-plugin/plugin.json")["version"] == lapse.__version__
    assert read("mcpb/manifest.json")["version"] == lapse.__version__
    for name in ("hooks/hooks.json", ".claude-plugin/marketplace.json"):
        read(name)


def test_this_version_has_release_notes():
    with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as handle:
        assert any(line.split()[:2] == ["##", lapse.__version__] for line in handle)  # release.yml needs them
