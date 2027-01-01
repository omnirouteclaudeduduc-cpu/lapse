import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bench"))
from sessions import _RUNNER, classify  # noqa: E402

PATCH = ("diff --git a/pkg/core.py b/pkg/core.py\nindex 1..2 100644\n"
         "diff --git a/final_check.py b/final_check.py\nnew file mode 100644\n")


def session(*steps):
    messages = []
    for number, (name, args, output) in enumerate(steps):
        call = {"id": str(number), "function": {"name": name, "arguments": json.dumps(args)}}
        messages += [{"role": "assistant", "content": "", "tool_calls": [call]},
                     {"role": "tool", "content": output, "tool_call_id": str(number)}]
    return messages


def bash(command, output=""):
    return "execute_bash", {"command": command}, output


def edit(path):
    return "str_replace_editor", {"command": "str_replace", "path": "/w/" + path}, "edited"


TESTS_PASS = bash("cd /w && python -m pytest -q", "3 passed in 0.1s")


def after(*steps):
    return classify(session(*steps), PATCH)["after"]


def test_only_edits_after_the_last_run_count():
    assert after(edit("pkg/core.py"), TESTS_PASS) == "nothing"
    assert after(TESTS_PASS, edit("pkg/core.py")) == "source"
    assert after(TESTS_PASS, edit("pkg/core.py"), TESTS_PASS) == "nothing"


def test_scratch_and_undelivered_files_are_not_source():
    assert after(TESTS_PASS, edit("final_check.py")) == "other"
    assert after(TESTS_PASS, edit("pkg/reverted.py")) == "nothing"


def test_shell_edits_follow_their_position_in_the_command():
    assert after(bash("sed -i s/a/b/ pkg/core.py && pytest", "1 passed")) == "nothing"
    assert after(bash("pytest && sed -i s/a/b/ pkg/core.py", "1 passed")) == "source"


def test_failed_runs_and_lookalikes():
    for command, output, expected in (
            ("pytest", "1 failed, 2 passed\nexit code 1", "failed"),
            ("pytest nope.py", "no tests ran\nexit code 4", "failed"),
            ("pytest | head -5", "collected 9 items\nexit code 0", "unclear"),
            ("pytest | tail -5", "FAILED a.py::test_x\nexit code 0", "failed"),
            ("pytest", "log: 1 error ignored\n2 passed\nexit code 0", "passed")):
        assert classify(session(bash(command, output)), PATCH)["last"] == expected
    assert classify(session(bash("grep pytest setup.cfg")), PATCH) is None
    assert not _RUNNER.search("pip install pytest")
