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
    assert "other package" not in hints[1]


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


# What each tool prints when it fails, then when it passes.
FAILING = [
    '1 failed, 3 passed in 0.1s',
    'ERROR tests/test_a.py\n1 error in 0.1s',
    '!!!! Interrupted: 1 error during collection !!!!',
    'Ran 3 tests in 0.1s\n\nFAILED (failures=1)',
    'FAILED (errors=2)',
    '--- FAIL: TestX (0.00s)\nFAIL\nFAIL\texample.com/x\t0.003s',
    'FAIL\texample.com/x [build failed]',
    'test result: FAILED. 3 passed; 1 failed; 0 ignored',
    'error: could not compile `x` (lib) due to 1 previous error',
    'Tests:       1 failed, 3 passed, 4 total',
    ' Tests  1 failed | 3 passed (4)',
    '  3 passing (5ms)\n  1 failing',
    '# fail 1',
    'not ok 1 - adds',
    '5 examples, 1 failure',
    'FAILURES!\nTests: 5, Assertions: 6, Failures: 1.',
    'ERRORS!\nTests: 5, Errors: 1',
    'BUILD FAILED in 3s',
    '[INFO] BUILD FAILURE',
    'Failed!  - Failed:     1, Passed:     3',
    'a.ts(1,2): error TS2322: x',
    'Found 2 errors in 1 file',
    'Found 3 errors.',
    '75% tests passed, 1 tests failed out of 4',
    '✖ 3 problems (2 errors, 1 warning)',
    'make: *** [Makefile:3: test] Error 1',
    '  py311: FAIL code 1 (0.5 seconds)',
    ' 3 pass\n 1 fail\n',
    'FAILED | 3 passed | 1 failed (5ms)',
    '  1 failed\n  3 passed',
    'Executed 4 tests, with 1 failure (0 unexpected)',
    '5 tests, 1 failure',
    'FAILED (failures=1)',
    '00:01 +3 -1: Some tests failed.',
]
PASSING = [
    '5 passed in 0.1s',
    '3 passed, 1 xfailed',
    'test result: ok. 4 passed; 0 failed',
    '4 passing',
    '5 examples, 0 failures',
    ' 4 pass\n 0 fail',
    'Passed!  - Failed:     0, Passed:     4',
    'Tests run: 4, Failures: 0, Errors: 0\n[INFO] BUILD SUCCESS',
    'tests/test_a.py::test_FAILED_state PASSED\n1 passed',
    '# fail 0\n# pass 3',
    'ok  \texample.com/x\t0.003s',
    '✖ 3 problems (0 errors, 3 warnings)',
    'Executed 4 tests, with 0 failures (0 unexpected)',
    'OK (5 tests, 6 assertions)',
    'handles BUILD output ok',
    'ok 1 - not ok is handled',
    'stderr | reports "FAILED" state\n Tests  4 passed (4)',
    '10 passed, 0 errors',
]


def test_a_failure_hidden_by_a_pipe_is_read_in_the_output():
    assert [o for o in FAILING if watch.shell("pytest | tail", o, False)[0] != "failed"] == []
    assert [o for o in PASSING if watch.shell("pytest | tail", o, False)[0] != "passed"] == []


def test_a_check_only_settles_the_languages_it_runs(tmp_path):
    for folder, name in (("api", "pytest.ini"), ("web", "package.json")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / name).write_text(NPM)
    project, session = str(tmp_path), Session()
    session.edit("api/a.py", project=project)
    assert "pytest" in session.hint()
    session.edit("web/a.js", project=project)
    assert "npm test" in session.hint()
    session.edit("web/b.ts", project=project)
    assert session.hint() is None
    session.ran("cd api && python3 -m pytest -q", project=project)
    told = session.handed_back()
    assert "npm test" in told and "-m pytest" not in told and "a.py" not in told
    session.ran("npm --prefix web test", project=project)
    session.edit("web/a.js", project=project)
    session.edit("api/a.py", project=project)
    session.ran("make test", project=project)  # may run anything
    assert session.handed_back() is None


@pytest.mark.parametrize("command, where, settled", [
    ("cd {}/a && npm test", "", "a"), ("npm --prefix b test", "", "b"), ("npm test", "a", "a"),
    ("npm test", "", "ab"), ("(cd a && npm test); (cd b && npm test)", "", "ab"),
    ("cd a && npm test && cd ../b && npm test", "", "ab"), ("for d in a b; do cd $d; npm test; done", "", "ab"),
    ('cd "a" && npm test', "", "a"), ("npm test --workspaces", "", "ab")])
def test_a_check_only_settles_the_packages_it_runs(tmp_path, command, where, settled):
    (tmp_path / ".git").mkdir()
    session, hints = Session(), []
    for package in "ab":
        (tmp_path / package / "src").mkdir(parents=True)
        (tmp_path / package / "package.json").write_text(NPM)
    for file in ("a/src/x.js", "b/src/x.js", "b/src/y.js"):
        session.edit(str(tmp_path / file), project=str(tmp_path))
        hints.append(session.hint())
    assert hints[2] is None and all("any other package" in hint for hint in hints[:2])
    session.ran(command.replace("{}", str(tmp_path)), project=str(tmp_path / where))
    left = {os.path.relpath(path, tmp_path)[0] for path in session.edited}
    assert left == set("ab") - set(settled)
    assert bool(session.handed_back()) == bool(left)


def test_one_python_project_gets_one_hint(tmp_path):
    (tmp_path / ".git").mkdir()
    session, hints = Session(), []
    (tmp_path / "pyproject.toml").write_text("")
    for app in ("one", "two"):
        (tmp_path / app / "tests").mkdir(parents=True)
        (tmp_path / app / "tests" / "test_a.py").write_text("")
        session.edit(str(tmp_path / app / "a.py"), project=str(tmp_path))
        hints.append(session.hint())
    assert hints[1] is None


def test_a_failure_in_the_background_is_read_at_the_end(tmp_path):
    log = tmp_path / "task.output"
    for printed, speaks in (("", False), ("3 passed", False), ("1 failed, 2 passed", True)):
        log.write_text("")
        session = Session()
        session.edit("/p/a.py")
        session.ran("pytest | tail", log=str(log))  # moved there after its timeout
        log.write_text(printed)
        assert bool(session.handed_back()) == speaks


def test_the_command_comes_with_the_request(tmp_path):
    session, project = Session(), str(tmp_path)
    assert session.welcome(project) is None  # no test here, or only in packages: see hint
    (tmp_path / "pytest.ini").write_text("")
    assert "-m pytest -q" in session.welcome(project) and session.welcome(project) is None
    session.edit("a.py", project=project)
    assert session.hint() is None
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "package.json").write_text(NPM)
    session.edit("web/a.js", project=project)
    assert "npm test" in session.hint()


@pytest.mark.parametrize("prompt, declined", [
    ("Rename x. Don't run any tests.", True), ("do not run the tests", True), ("fix it without running tests", True),
    ("no need to test", True), ("Skip the tests for now", True), ("Renomme x, ne lance pas les tests", True),
    ("corrige sans lancer les tests", True), ("pas besoin de tester", True), ("inutile de relancer les tests", True),
    ("n'exécute aucun test", True), ("ne pas lancer de tests", True),
    ("ne teste pas", True), ("don't test it", True), ("don't bother running the tests", True), ("ne fais pas de tests", True),
    ("refactor without breaking the tests", False), ("the script don't run on Windows", False), ("don't run the migration", False),
    ("sans casser les tests", False), ("la page ne lance pas la vidéo", False), ("the tests don't check this", False),
    ("Fix the failing tests", False), ("run the tests", False), ("why don't the tests pass?", False),
    ("the tests don't pass", False), ("lance les tests", False), ("don't forget to run the tests", False),
    ("do not stop before the tests pass", False), ("n'oublie pas de lancer les tests", False)])
def test_a_request_without_tests_is_respected(tmp_path, prompt, declined):
    (tmp_path / "pytest.ini").write_text("")
    session, project = Session(), str(tmp_path)
    assert (session.welcome(project, prompt) is None) == declined
    session.edit("a.py", project=project)
    assert session.hint() is None and (session.handed_back() is None) == declined
    if declined:  # for that request only
        assert session.welcome(project, "now rename y")
        session.edit("b.py", project=project)
        assert session.handed_back()


def test_a_refused_check_is_not_asked_for_again(tmp_path):
    (tmp_path / "pytest.ini").write_text("")
    session, project = Session(), str(tmp_path)
    session.edit("a.py", project=project)
    session.trying("python3 -m pytest -q")
    assert session.handed_back() is None
    session.edit("a.py", project=project)
    session.trying("pytest")
    session.ran("pytest", project=project)
    session.edit("a.py", project=project)
    assert session.handed_back()


@pytest.mark.parametrize("command, output, verdict", [
    ("python -m pytest -q", "Exit code 5\n\nno tests ran in 0.00s", "passed"),
    ("python -m pytest", "Exit code 5\ncollected 0 items\n\n==== no tests ran in 0.01s ====", "passed"),
    ("python -m unittest", "Exit code 5\nRan 0 tests in 0.000s\n\nNO TESTS RAN", "passed"),
    ("python -m pytest -q -k typo", "Exit code 5\n\n1 deselected in 0.00s", "failed"),
    ("python -m pytest -q tests/test_a.py", "Exit code 5\n\nno tests ran in 0.00s", "failed"),
    ("python -m pytest -q tets", "Exit code 4\nERROR: file or directory not found: tets\n\nno tests ran in 0.00s", "failed"),
    ("npm test; python -m pytest -q", "Exit code 5\n2 failed\n\nno tests ran in 0.00s", "failed"),
])
def test_a_project_left_without_tests_is_not_a_failure(command, output, verdict):
    assert watch.shell(command, output, True)[0] == verdict
