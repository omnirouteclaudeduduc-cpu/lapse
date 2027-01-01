import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bench"))
from turns import turns  # noqa: E402

from lapse.watch import CHECK as _CHECK  # noqa: E402

USER = [{"role": "user", "content": "go"}]
DONE = [{"role": "assistant", "content": [{"type": "text", "text": "All tests pass."}]}]


def tool(name, output="", error=False, **args):
    call = {"type": "toolCall", "id": str(id(args)), "name": name, "arguments": args}
    return [{"role": "assistant", "content": [call]},
            {"role": "toolResult", "toolCallId": call["id"], "isError": error,
             "content": [{"type": "text", "text": output}]}]


def states(*parts):
    return [t[1] for t in turns([{"type": "message", "message": m} for part in parts for m in part])]


EDIT, CHECK = tool("edit", path="src/a.ts"), tool("bash", command="cd x && npm run check")


def test_state_when_the_agent_hands_back():
    assert states(USER, EDIT, CHECK, DONE) == ["current"]
    assert states(USER, EDIT, DONE) == ["never"]
    assert states(USER, EDIT, CHECK, DONE, USER, EDIT, DONE) == ["current", "stale"]
    assert states(USER, EDIT, tool("bash", "2 failed", command="npm test | tail -3"), DONE) == ["failed"]


def test_turns_without_code_edits_are_left_out():
    assert states(USER, CHECK, DONE, USER, tool("edit", path="README.md"), DONE,
                  USER, tool("write", path="/tmp/try.ts"), DONE) == []


def test_position_inside_one_command():
    assert states(USER, tool("bash", command="sed -i s/a/b/ src/a.ts && npm test"), DONE) == ["current"]
    assert states(USER, tool("bash", command="npm test && sed -i s/a/b/ src/a.ts"), DONE) == ["stale"]


def test_what_counts_as_a_check():
    for command in ("npx tsx --test a.ts", "pnpm -C web test", "cargo clippy", "node --test x", "./gradlew test"):
        assert _CHECK.search(command), command
    for command in ("npm install", "grep test a.ts", "git commit -m 'add tests'", "npm view pkg"):
        assert not _CHECK.search(command), command
