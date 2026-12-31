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


def test_stop_hook_blocks_only_on_stale_results(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_text("a")
    script = os.path.join(ROOT, "scripts", "lapse.py")

    def hook(active="false"):
        reply = talk(script, [tool(1, "lapse_hook", project=str(tmp_path / "sub"),
                                   stop_hook_active=active)])[1]["result"]
        assert not reply["isError"]
        return json.loads(reply["content"][0]["text"])

    assert hook() == {} and not (tmp_path / ".lapse").exists()
    talk(script, [tool(1, "lapse_run", project=str(tmp_path), claim="ok",
                       command=[sys.executable, "-c", "open('a.txt').read()"])])
    assert hook() == {}
    (tmp_path / "a.txt").write_text("b")
    assert hook()["decision"] == "block"
    assert hook("true") == {}


def test_versions_agree():
    assert read(".claude-plugin/plugin.json")["version"] == lapse.__version__
    assert read("mcpb/manifest.json")["version"] == lapse.__version__
    for name in ("hooks/hooks.json", ".claude-plugin/marketplace.json"):
        read(name)
