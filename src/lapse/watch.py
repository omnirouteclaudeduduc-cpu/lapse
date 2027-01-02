"""Follow what an agent edits and checks in a session, without it having to ask.

Kept in memory: the MCP server lives as long as the session, and nothing is written to the project.
"""
import glob
import json
import os
import re
import subprocess
import time

from . import receipts

_START = (r"(?:^|[;&|(\n]|\b(?:if|then|do)\s)\s*(?:\w+=\S*\s+|timeout\s+\S+\s+|(?:ba|z)?sh\s+-l?c\s+[\"']"
          r"|(?:uv|poetry|pipenv|pdm|hatch|rye|conda)\s+run\s+(?:--?\w[\w-]*[ =]\S+\s+){0,5}"
          r"|docker[\s-]compose\s+(?:run|exec)\s+(?:-\S+\s+){0,5}\S+\s+){0,5}")
# Tests, builds, linters and type checkers: any of them counts, in the agent's favour.
CHECK = re.compile(
    _START + r"(?:(?:npm|pnpm|yarn|bun)\s+(?:(?:-C|--filter|--prefix|-w|--workspace)[ =]\S+\s+|-\w+\s+){0,9}(?:run\s+|exec\s+)?"
    r"(?:-\w+\s+){0,9}(?:[\w:-]*(?:test|check|lint|build|types?|vitest|tsc|verify)[\w:-]*)"
    r"|(?:npx|bunx)\s+(?:-\S+\s+)*(?:tsx\s+(?:\S+\s+)*?--test|\S*vitest\S*|tsx\s+\S*vitest\S*|tsc|tsgo|jest|eslint|biome|svelte-check|playwright\s+test)\b"
    r"|node\s+(?:-\S+\s+)*--(?:test|check)\b|(?:\S*/)?(?:tsc|tsgo|vitest|jest|eslint|biome|pytest|mypy|ruff|luac)\b"
    r"|(?:uv\s+run\s+)?(?:\S*[/\\])?(?:python[\d.]*|py)(?:\.exe)?\s+(?:-[\d.]+\s+)?-m\s+(?:pytest|unittest|py_compile|mypy)\b|uv\s+run\s+(?:pytest|ruff|mypy)\b"
    r"|cargo\s+(?:\+\S+\s+)?(?:test|check|build|clippy)\b|go\s+(?:test|build|vet)\b|deno\s+(?:test|check|lint)\b"
    r"|dotnet\s+(?:test|build)\b"
    r"|(?:\./)?(?:mvnw?|gradlew?)\s+[^;&|\n]*(?:test|compile|build|verify|check|package)|make\s+[^;&|\n]*(?:test|check|lint|build)\w*"
    r"|(?:[.\w-]*[/\\])*(?:mvnw?|gradlew?)(?:\.(?:bat|cmd))?\s+[^;&|\n]*(?:test|compile|build|verify|check|package)"
    r"|(?:\"[^\"\n]*python[\d.]*(?:\.exe)?\"|coverage\s+run)\s+-m\s+(?:pytest|unittest|mypy)\b|npm\s+t\b"
    r"|(?:\S*[/\\])?(?:python[\d.]*|py|(?:ba)?sh|php|ruby|node)(?:\.exe)?\s+(?:\S*[/\\])?(?:manage\.py\s+test\b|(?:run_?)?(?:tests?|checks?)(?:_\w+)?\.\w+|phpunit)"
    r"|(?:\S*/)?(?:run[_-]?)?tests?\.(?:sh|ps1|bat|cmd)\b|(?:\S*[/\\])?(?:tox|nox|phpunit|rspec|ctest)\b"
    r"|bundle\s+exec\s+(?:rspec|rake)\b|(?:hatch|composer|rake|mix|swift|flutter|dart|just|task)\s+(?:run\s+)?\S*test\S*"
    r"|cargo\s+nextest\b|cmake\s+--build\b)")
# Read in the output, because `pytest | tail` succeeds whatever the tests did.
BROKEN = re.compile(
    r"\b[1-9]\d* (?:tests? )?(?:failed|failing|(?:previous )?errors?)\b|\b(?:tests?|examples?)\b.{0,80}, (?:with )?[1-9]\d* failures?\b"
    r"|^(?:#|ℹ) fail [1-9]|^ *[1-9]\d* fail$|^ *--- FAIL: |^FAIL(?:\t|$)|^FAILED\b|^(?:FAILURES|ERRORS)!$|^not ok \d"
    r"|test result: FAILED|BUILD FAIL(?:ED|URE)|\bFailed!|\b(?:Failures|Errors|Failed): +[1-9]|: FAIL code \d|Some tests failed"
    r"|^make(?:\[\d+\])?: \*\*\* |error TS\d+|npm error|ELIFECYCLE|(?:Command exited with|Exit) code [1-9]", re.M)
# pytest and unittest exit with 5 when there is no test: nothing failed. Naming a file leaves others untested.
_NO_TEST = re.compile(r"^(?:=+ )?no tests ran\b", re.M | re.I)
_EXIT_5 = re.compile(r"\bexit code 5\b", re.I)
_ONE_FILE = re.compile(r"\b(?:pytest|unittest)\b[^;&|\n]*(?:\.py\b|::)")
# A command that may rewrite sources without naming them.
_WRITER = re.compile(r"\b(?:python[\d.]*|py|node|perl|ruby|php|patch|git\s+(?:apply|am|stash)|tee|mv|cp|sed|awk"
                     r"|Set-Content|Add-Content|Out-File|WriteAllText|Move-Item|Copy-Item)\b", re.I)
_LAPSE = re.compile(r"\blapse(?:\.py)?\b[^;&|\n]* run\b")
_CODE = r"[\w./@~+-]+\.(?:[cm]?[jt]sx?|svelte|vue|py|java|kt|go|rs|cs|c|h|cpp|lua|sh|ps1|css|html|json|toml|ya?ml)\b"
_SHELL_EDIT = re.compile(r"\bsed\s+-i[^;&|\n]*?\s(" + _CODE + r")|(?<![\d&>])>{1,2}\s*(" + _CODE + ")")
_ELSEWHERE = re.compile(r"/tmp/|/var/|/private/|.*/\.(?:pi|claude)/|.*/AppData/Local/Temp/")


def is_code(path, project=""):
    """Is it a source, and of this project or at least not a scratch file?"""
    path, project = path.replace("\\", "/"), project.replace("\\", "/")
    ours = bool(project) and path.startswith(project.rstrip("/") + "/")
    return bool(re.fullmatch(_CODE, path.split("/")[-1])) and (ours or not _ELSEWHERE.match(path))


def shell(command, output, failed):
    """(verdict of the checks it ran or None, did it edit code, file edited after the checks or None)"""
    edits = [(m.start(), m[1] or m[2]) for m in _SHELL_EDIT.finditer(command)
             if is_code(m[1] or m[2]) and "cd /tmp" not in command]
    ran = [m.end() for m in CHECK.finditer(command)]
    after = [path for at, path in edits if not ran or at > ran[-1]]
    if failed and _NO_TEST.search(output) and _EXIT_5.search(output) and not _ONE_FILE.search(command):
        failed, output = False, _EXIT_5.sub("", output)
    verdict = ("failed" if failed or BROKEN.search(output) else "passed") if ran else None
    return verdict, bool(edits), after[-1] if after else None


def _python_tests(folder):
    def mentions(name, text):
        return text in _text(os.path.join(folder, name))

    if os.path.basename(folder) in ("tests", "test"):
        return None  # imports usually work from its parent
    if not (os.path.exists(os.path.join(folder, "pytest.ini")) or mentions("pyproject.toml", "[tool.pytest")
            or mentions("setup.cfg", "[tool:pytest]") or mentions("tox.ini", "[pytest]")
            or glob.glob(os.path.join(glob.escape(folder), "test_*.py"))
            or glob.glob(os.path.join(glob.escape(folder), "test", "test_*.py"))
            or glob.glob(os.path.join(glob.escape(folder), "tests", "**", "test_*.py"), recursive=True)):
        return None
    if os.path.exists(os.path.join(folder, "uv.lock")):
        return "uv run pytest -q"
    inside = ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
    python = inside if os.path.exists(os.path.join(folder, inside)) else "python" if os.name == "nt" else "python3"
    return f"{python} -m pytest -q"


def _node_tests(folder):
    try:
        scripts = json.loads(_text(os.path.join(folder, "package.json")))["scripts"]
        # `npm init` writes a "test" that only says there is none.
        name = next(n for n in ("test", "typecheck", "type-check", "check")
                    if n in scripts and "no test specified" not in scripts[n])
    except (ValueError, KeyError, TypeError, StopIteration):
        return None
    locks = {"pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun"}
    tool = next((tool for lock, tool in locks.items() if os.path.exists(os.path.join(folder, lock))), "npm")
    return f"{tool} test" if name == "test" and tool != "bun" else f"{tool} run {name}"


def _make_tests(folder):
    return "make test" if re.search(r"^test\s*:", _text(os.path.join(folder, "Makefile")), re.M) else None


def _when(marker, command):
    return lambda folder: command if glob.glob(os.path.join(glob.escape(folder), marker)) else None


_NODE, _JAVA = [_node_tests], [_when("gradlew", "./gradlew test"), _when("pom.xml", "mvn -q test")]
_TESTS = {"py": [_python_tests], "go": [_when("go.mod", "go test ./...")], "rs": [_when("Cargo.toml", "cargo test")],
          "java": _JAVA, "kt": _JAVA, "cs": [_when("*.sln", "dotnet test"), _when("*.csproj", "dotnet test")],
          "c": [], "h": [], "cpp": [], "lua": [],
          **dict.fromkeys(("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts", "vue", "svelte"), _NODE)}
# Data, configuration and templates can break any of them. Styles and shell scripts: no test covers them.
_TESTS |= dict.fromkeys(("json", "toml", "yaml", "yml", "html"), [f for finders in _TESTS.values() for f in finders])


_LANGUAGE = {**dict.fromkeys(("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts", "vue", "svelte"), "js"),
             "py": "py", "go": "go", "rs": "rs", "java": "java", "kt": "java", "cs": "cs"}
_RUNS = {"py": r"python|pytest|\bpy\b|tox|nox|ruff|mypy|coverage|hatch|poetry|uv run",
         "js": r"npm|npx|yarn|\bbunx?\b|\bnode\b|deno|\btsc\b|tsgo|jest|vitest|eslint|biome|playwright",
         "go": r"\bgo\s", "rs": r"\bcargo\b", "java": r"gradle|mvn", "cs": r"\bdotnet\b"}


def _language(path):
    return _LANGUAGE.get(path.rsplit(".", 1)[-1])


_FOLDER = re.compile(r"(?:\bcd|\bpushd|\s-C|\s--prefix|\s--cwd)[ =]+(?:\"([^\"\n]+)\"|'([^'\n]+)'|([^\s;&|)]+))")


def _folders(command, start):
    """Where a command works: the folders it goes to, or the one it starts in."""
    found, here = set(), start
    for match in _FOLDER.finditer(command):
        for base in (here, start):
            folder = os.path.normpath(os.path.join(base, match[1] or match[2] or match[3]))
            if os.path.isdir(folder):
                found.add(folder)
                here = folder
                break
    return found or {start}


def _related(one, other):
    one, other = (os.path.normcase(os.path.realpath(folder)) for folder in (one, other))
    return one == other or one.startswith(os.path.join(other, "")) or other.startswith(os.path.join(one, ""))


def _covers(command, folders, path, project):
    """Can this check say anything about this file? Yes unless it clearly ran for another language or package."""
    ran = {name for name, pattern in _RUNS.items() if re.search(pattern, command)}
    language = _language(path)
    if ran and language and language not in ran:
        return False
    found = test_command(path, project)
    return not found or any(_related(found[0], folder) for folder in folders if folder)


_PACKAGE = ("package.json", "pyproject.toml", "setup.py", "setup.cfg", "pytest.ini", "go.mod", "Cargo.toml", "pom.xml")


def _package(path, project):
    """The nearest folder that declares a package: each has its own tests."""
    folder, top = os.path.dirname(path), _repository(os.path.dirname(path)) or project
    while folder != top and os.path.dirname(folder) != folder:
        if any(os.path.exists(os.path.join(folder, name)) for name in _PACKAGE):
            return folder
        folder = os.path.dirname(folder)
    return top


def _text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def _repository(folder):
    while not os.path.exists(os.path.join(folder, ".git")):
        if os.path.dirname(folder) == folder:
            return None
        folder = os.path.dirname(folder)
    return folder


def test_command(path, project=""):
    """(folder, command) that runs the tests covering a file, from its project's own files, or None."""
    finders, folder = _TESTS.get(path.rsplit(".", 1)[-1]), os.path.dirname(path)
    inside = project and path.startswith(os.path.join(project, ""))
    top = _repository(folder) or (project if inside else folder)
    while finders is not None and os.path.isabs(folder):
        command = next(filter(None, (find(folder) for find in [*finders, _make_tests])), None)
        if command:
            return folder, command
        if folder == top or os.path.dirname(folder) == folder:
            break
        folder = os.path.dirname(folder)
    return None


def _only_comments(path, before):
    """Did this edit of a Python file leave what it does unchanged? Then there is nothing to check."""
    if not (before and path.endswith(".py")):
        return False
    code = receipts.compiled(before)
    return code is not None and code == receipts.compiled(_text(path))


# "Don't run the tests", "no need to test", "sans lancer les tests", "ne lance pas les tests"...
_DECLINED = re.compile(
    r"(?<!why )\b(?:don['’]?t|do not|without|no need to|skip|avoid)\s+(?:(?:to|even|bother|try|need|any|the)\s+){0,3}"
    r"(?:(?:re-?)?run(?:ning)?\s+(?:any|the|unit|my|all)?\s*(?:tests?|checks?|anything|pytest|suite)\b|tests?\b|testing\b)"
    r"|\b(?:sans|(?:pas\s+besoin|inutile)\s+(?:de\s+|d['’]))\s*(?:les?\s+|aucun\s+)?(?:(?:re)?lancer|exécuter|(?:re)?tester|tests?\b)"
    r"|\b(?:ne\s+|n['’])(?:me\s+)?(?:(?:re)?lance[rz]?|exécute[rz]?|(?:re)?teste[rz]?|fai[st]|faites)\s+(?:pas|aucun)\b.{0,12}\btests?\b"
    r"|\bne\s+(?:re)?teste[rz]?\s+(?:pas|rien)|\bne\s+(?:pas|rien)\s+(?:(?:re)?lancer|exécuter|(?:re)?tester)", re.I)


def rewritten(project, since):
    """Files that differ from the last commit and were written after `since`, according to git."""
    try:
        listed = subprocess.run(["git", "-C", project, "ls-files", "-z", "-m", "-o", "--exclude-standard"],
                                capture_output=True, stdin=subprocess.DEVNULL, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for name in listed.decode("utf-8", "replace").split("\0"):
        try:
            # data and pages are more often what a script produces than what the agent edits
            if is_code(name) and not name.endswith((".json", ".html", ".css")) and os.stat(os.path.join(project, name)).st_mtime > since:
                found.append(name)
        except OSError:
            pass  # deleted since
    return found


class Session:
    def __init__(self):
        self.seen = time.time()  # the last event: what was written later is the next command's work
        self.command, self.verdict = None, "never"
        self.edited = {}        # files edited since the last check, in order, and their project
        self.active = False     # code was edited since the agent last handed back
        self.log = ""           # what a check in the background prints
        self.folders = {""}     # where the last check ran
        self.hinted = set()     # (language, package) and test commands already given
        self.declined = False   # the user does not want checks for this request
        self.tried = False      # a check was asked for, and has not run: refused, most likely
        self.told = False       # this situation was already reported

    def edit(self, path, before="", project=""):
        self.seen = time.time()
        path = os.path.join(project, path)
        if is_code(path, project) and not _only_comments(path, before):
            self.edited[path] = project
            self.active = True

    def trying(self, command):
        self.tried = self.tried or bool(CHECK.search(command))

    def welcome(self, project, prompt=""):
        """With a request, the project's test command: known that early, it can go with the last edit
        and costs no turn of its own."""
        self.declined, self.tried = bool(_DECLINED.search(prompt)), False
        if self.hinted or self.declined:
            return None
        paths = (os.path.join(project, "any." + suffix) for suffix in ("py", "js", "go", "rs", "java", "cs"))
        found = next(filter(None, (test_command(path, project) for path in paths)), None)
        if not found:
            return None
        self.hinted.add(found)
        return (f"lapse: if you edit code, call `{found[1]}` in {found[0]} in the same response as your last edit, "
                "right after it: no separate turn.")

    def hint(self):
        """At the first edit in a language and package, its test command: run before the end, it saves a turn."""
        path, project = list(self.edited.items())[-1] if self.edited else ("", "")
        if self.declined:
            return None
        package = (_language(path), _package(path, project)) if path else None
        if not path or package in self.hinted:
            return None
        found = test_command(path, project)
        if not found or found in self.hinted:
            return None
        self.hinted |= {found, package}
        apart = os.path.normpath(found[0]) != os.path.normpath(_repository(found[0]) or project or found[0])
        others = ", and the tests of any other package that uses it," if apart else ""
        return f"lapse: once your edits are done, run `{found[1]}` in {found[0]}{others} before you answer."

    def checked(self, command, verdict, project=""):
        self.tried = False
        self.command, self.verdict, self.folders = command, verdict, _folders(command, project)
        self.edited = {path: project for path, project in self.edited.items()
                       if not _covers(command, self.folders, path, project) and test_command(path, project)}
        self.told = False

    def ran(self, command, output="", failed=False, background=False, project="", log=""):
        verdict, edits, after = shell(command, output, failed)
        background = background or os.path.isfile(log)  # also when it was moved there for being slow
        if _LAPSE.search(command):
            self.checked(command, None)
        elif verdict:
            self.checked(command, "started" if background else verdict, project)
            self.log = log
            self.active |= edits
        if after:
            self.edit(after, project=project)
        elif not verdict and project and not _LAPSE.search(command) and _WRITER.search(command):
            for path in rewritten(project, self.seen):
                self.edit(path, project=project)
        self.seen = time.time()

    def handed_back(self):
        """What to tell the agent when it stops, or None. Each situation is reported once."""
        active, self.active = self.active, False
        if self.verdict == "started" and BROKEN.search(_text(self.log)):
            self.verdict = "failed"
        if self.declined or self.tried:
            return None
        if self.verdict is None:
            return None  # recorded by lapse: the receipts answer
        if not active or self.told or not (self.edited or self.verdict == "failed"):
            return None
        self.told = True
        if not self.edited:
            return (f"the last check failed: `{self.command[:300]}`. Fix the cause and run it again, "
                    "or say plainly that it fails and why.")
        files = ", ".join(list(self.edited)[-5:])
        apart = {path: project for path, project in self.edited.items()
                 if self.verdict == "never" or not _covers(self.command, self.folders, path, project)}
        found = dict(filter(None, (test_command(path, project) for path, project in apart.items())))
        if found:
            run = "; ".join(f"`{command}` in {folder}" for folder, command in found.items())
            failed = f" The last check also failed: `{self.command[:300]}`." if self.verdict == "failed" else ""
            return f"code was edited ({files}) and its tests have not run since. Run {run}.{failed}"
        if self.verdict == "never":  # measured: asking then costs a turn and improves nothing
            self.told = False
            return None
        return (f"code was edited ({files}) after the last check, which {self.verdict}: "
                f"`{self.command[:300]}`. Run it again.")
