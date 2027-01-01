"""Finding the test command of a project."""
import json
import os
import subprocess
import time

import pytest

from lapse import watch
from lapse.watch import Session

find = watch.test_command  # under its own name pytest would collect it
NPM = json.dumps({"scripts": {"test": "node --test"}})


@pytest.mark.parametrize("files, edited, expected", [
    ({"pytest.ini": ""}, "src/a.py", "-m pytest -q"),
    ({"pyproject.toml": "[tool.pytest.ini_options]"}, "a.py", "-m pytest -q"),
    ({"pyproject.toml": "[tool.pytest.ini_options]", "uv.lock": ""}, "a.py", "uv run pytest -q"),
    ({"pyproject.toml": "[project]"}, "a.py", None),
    ({"test_a.py": ""}, "a.py", "-m pytest -q"),
    ({"tests/test_a.py": ""}, "tests/test_a.py", "-m pytest -q"),
    ({"package.json": NPM}, "src/a.ts", "npm test"),
    ({"package.json": NPM, "pnpm-lock.yaml": ""}, "a.js", "pnpm test"),
    ({"package.json": NPM}, "a.py", None),
    ({"package.json": '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}'}, "a.js", None),
    ({"package.json": "not json"}, "a.js", None),
    ({"go.mod": ""}, "pkg/a.go", "go test ./..."),
    ({"Cargo.toml": ""}, "src/a.rs", "cargo test"),
    ({"package.json": '{"scripts": {"typecheck": "tsc"}}'}, "a.ts", "npm run typecheck"),
    ({"pytest.ini": ""}, "data/case.json", "-m pytest -q"),
    ({"pytest.ini": ""}, "a.css", None),
    ({"Makefile": "all:\n\ntest: all\n"}, "src/a.c", "make test"),
    ({"Makefile": "all:\n"}, "src/a.c", None),
    ({"App.csproj": ""}, "src/a.cs", "dotnet test"),
    ({"pom.xml": ""}, "src/A.java", "mvn -q test"),
])
def test_command_comes_from_the_project(tmp_path, files, edited, expected):
    (tmp_path / ".git").mkdir()
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    path = str(tmp_path.joinpath(*edited.split("/")))
    found = find(path)
    if expected is None:
        assert found is None
    else:
        assert found[0] == str(tmp_path) and found[1].endswith(expected)


def test_search_stops_at_the_repository(tmp_path):
    (tmp_path / "go.mod").write_text("")
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    assert find(str(tmp_path / "repo" / "a.go")) is None
    assert find("relative.go") is None


def test_the_agent_is_given_the_command(monkeypatch):
    monkeypatch.setattr("lapse.watch.test_command", lambda *path: ("/p", "go test ./..."))
    session = Session()
    session.edit("/p/a.go")
    session.edit("/p/b.go")
    assert session.handed_back().count("`go test ./...` in /p") == 1


def test_a_python_edit_that_only_touches_comments_needs_no_check(tmp_path, monkeypatch):
    monkeypatch.setattr("lapse.watch.is_code", lambda *path: True)  # it ignores temporary folders
    (tmp_path / "pytest.ini").write_text("")
    file = tmp_path / "a.py"
    for after, speaks in (("x = 1  # one\n\n", False), ("# one\nx = 1\n", False), ("x = 2\n", True),
                          ("x = \n", True), ("'doc'\nx = 1\n", True)):
        file.write_text(after)
        session = Session()
        session.edit(str(file), "x = 1\n")
        assert bool(session.handed_back()) == speaks, after


def test_nothing_is_asked_where_there_is_no_test(tmp_path):
    session = Session()
    session.edit("a.py", project=str(tmp_path))
    assert session.handed_back() is None
    (tmp_path / "test_a.py").write_text("")
    session.edit("a.py", project=str(tmp_path))
    assert "pytest" in session.handed_back()


def test_the_command_is_given_at_the_first_edit_only(tmp_path):
    (tmp_path / "pytest.ini").write_text("")
    session = Session()
    hints = []
    for name in ("README.md", "a.py", "b.py"):
        session.edit(name, project=str(tmp_path))
        hints.append(session.hint())
    assert [bool(h) for h in hints] == [False, True, False] and "-m pytest -q" in hints[1]


def test_an_agent_that_reports_the_failure_is_left_alone():
    for message, speaks in (("All done.", True), ("I fixed the failing test and the error.", True),
                            ("The test no longer fails.", True), ("Le test n'échoue plus.", True), ("The test still fails: restore it?", False),
                            ("Le test échoue encore.", False)):
        session = Session()
        session.edit("/p/a.py")
        session.ran("pytest", failed=True)
        assert bool(session.handed_back(message)) == speaks
        if not speaks:  # the next request is watched as usual
            session.edit("/p/a.py")
            assert "Run it again" in session.handed_back("Restored.")


def test_files_rewritten_by_a_script_are_found_with_git(tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *args], cwd=tmp_path, check=True)

    for name in ("a.py", "old.py", "test_a.py"):
        (tmp_path / name).write_text("x = 1\n")
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "a")
    (tmp_path / "old.py").write_text("x = 2\n")  # before the session
    os.utime(tmp_path / "old.py", (1, 1))
    session, project = Session(), str(tmp_path)
    session.seen = time.time() - 60
    session.ran("python3 report.py", project=project)
    assert not session.edited
    session.seen = time.time() - 60
    (tmp_path / "a.py").write_text("x = 2\n")
    (tmp_path / "out.json").write_text("{}")
    session.ran("python3 - <<'E'\nrewrite\nE", project=project)
    assert list(session.edited) == [os.path.join(project, "a.py")] and "-m pytest" in session.hint()


CHECKS = """py -3 -m pytest
& .\\.venv\\Scripts\\python.exe -m pytest
"C:\\Program Files\\Python\\python.exe" -m pytest
python manage.py test
tox
nox -s tests
hatch test
poetry run pytest
uv run --extra dev pytest
npm t
just test
.\\gradlew.bat test
mvn.cmd test
cargo nextest run
./vendor/bin/phpunit
bundle exec rspec
ctest --test-dir build
cmake --build build
coverage run -m pytest
sh run_tests.sh
./run_tests.sh
python tests/test_a.py
python run_tests.py
bash -c "pytest -q"
docker compose run --rm web pytest
if pytest; then echo ok; fi
cd x && pytest | tail -5""".splitlines()
OTHERS = """git commit -m "run pytest"
echo pytest
cat pytest.ini
pip install pytest tox
cat tests/test_a.py
ls tests
python latest.py
python contest.py
python testing_notes.py
vim run_tests.sh
npm install
git add tox.ini
just deploy""".splitlines()


@pytest.mark.parametrize("command", CHECKS)
def test_recognized_as_a_check(command):
    assert watch.shell(command, "", False)[0] == "passed"


@pytest.mark.parametrize("command", OTHERS)
def test_not_a_check(command):
    assert watch.shell(command, "", False)[0] is None


def test_long_commands_are_read_quickly():
    started = time.time()
    for text in ("uv run --a b " * 3000, "a/" * 20000, "python " + "a/" * 20000, "gradlew " * 5000, "a=b " * 10000):
        watch.shell(text, "", False)
    assert time.time() - started < 2
