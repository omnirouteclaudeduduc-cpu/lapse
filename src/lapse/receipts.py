"""Receipts: record what a verification depended on, and tell whether it still holds."""
import contextlib
import hashlib
import json
import marshal
import os
import re
import stat
import subprocess
import tempfile
import time
import types
import warnings
import zipfile

from . import pytrace, trace

if os.name == "nt":
    import msvcrt
else:
    import fcntl

STORE = ".lapse"
IGNORED_NAMES = {"__pycache__", ".pytest_cache", STORE}
IGNORED_TREES = ("/proc/", "/sys/", "/dev/")
# Usage counters of Go and Cargo, and the Go build cache: named after the content it was built from.
IGNORED_PARTS = ("/.config/go/telemetry/", "/.cache/go-build/", "/.cargo/.global-cache", "/.cargo/.package-cache")
ENV_DEFAULTS = ("PATH", "PYTHONPATH", "VIRTUAL_ENV", "NODE_PATH", "LANG", "LC_ALL", "TZ")


def _digest(data):
    return hashlib.sha256(data).hexdigest()[:24]


def file_state(path, content=True):
    try:
        link = f"link:{os.readlink(path)}|" if os.path.islink(path) else ""
        mode = os.stat(path).st_mode
        if stat.S_ISDIR(mode):
            return link + "dir"
        if not stat.S_ISREG(mode):
            return link + "other"
        if mode & 0o111:
            link += "exec|"
        if not content:
            return link + "file"
        with open(path, "rb") as handle:
            return link + "file:" + hashlib.file_digest(handle, "sha256").hexdigest()[:24]
    except (FileNotFoundError, NotADirectoryError):
        return "absent"
    except OSError:
        return "unreadable"


def type_state(path):
    """Existence and type only, for paths that were stat()ed but never read."""
    state = file_state(path, content=False)
    return "type:" + state


def _bare(code):
    """Bytecode without what comments and blank lines move: line numbers."""
    consts = tuple(_bare(c) if isinstance(c, types.CodeType) else c for c in code.co_consts)
    return code.replace(co_consts=consts, co_firstlineno=1, co_linetable=b"", co_filename="")


def compiled(source):
    """What a Python source does, whatever its comments and layout; None if it does not compile."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return _digest(marshal.dumps(_bare(compile(source, "", "exec", dont_inherit=True)), 2))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def code_state(path, root):
    """For a source that was only imported: what it compiles to, then its content."""
    state = file_state(path)
    if not path.startswith(root + os.sep) or "site-packages" in path:
        return state  # not edited by hand, and there are many
    try:
        with open(path, "rb") as handle:
            code = compiled(handle.read())
    except OSError:
        return state
    return f"code:{code}:{state}" if code else state


def current_state(path, recorded, root):
    if recorded.startswith("code:"):
        if recorded.split(":", 2)[2] == file_state(path):
            return recorded
        new = code_state(path, root)
        # exec bit and links come before "file:"
        same = new.startswith("code:") and (new.rsplit("file:", 1)[0] == recorded.rsplit("file:", 1)[0])
        return recorded if same else new
    return type_state(path) if recorded.startswith("type:") else file_state(path)


def listing_state(path, excluded):
    try:
        skip = set(excluded) | IGNORED_NAMES
        with os.scandir(path) as entries:  # the type matters too (find -type f)
            names = sorted(f"{e.name}/{e.is_dir(follow_symlinks=False):d}{e.is_symlink():d}"
                           for e in entries if e.name not in skip)
    except OSError:
        return "absent"
    return _digest("\0".join(names).encode("utf-8", "surrogateescape"))


def _interpreters(scripts, root):
    """The kernel loads `#!` interpreters itself, so they never show up as a path in the trace."""
    found, todo = set(), list(scripts)
    while todo:
        try:
            with open(todo.pop(), "rb") as handle:
                line = handle.readline(256)
        except OSError:
            continue
        words = line[2:].split() if line.startswith(b"#!") else []
        if words:
            path = os.path.join(root, os.fsdecode(words[0]))
            if path not in found:
                found.add(path)
                todo.append(path)
    return found


def _env_state(names):
    return {n: _digest(os.environ[n].encode("utf-8", "surrogateescape"))
            if n in os.environ else "unset" for n in names}


def _relevant(path, root):
    if (path + os.sep).startswith(IGNORED_TREES) or IGNORED_NAMES & set(path.split(os.sep)):
        return False
    if any(part in path for part in IGNORED_PARTS):
        return False
    tmp = os.path.realpath(tempfile.gettempdir()) + os.sep
    return not path.startswith(tmp) or path.startswith(root + os.sep) or root.startswith(path)


@contextlib.contextmanager
def _locked(root):
    os.makedirs(os.path.join(root, STORE), exist_ok=True)
    # Receipts hold commands that `check --rerun` executes: keep them out of version control.
    with open(os.path.join(root, STORE, ".gitignore"), "w") as handle:
        handle.write("*\n")
    with open(os.path.join(root, STORE, "lock"), "w") as lock:
        if os.name == "nt":
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)  # released on close
        else:
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def load(root):
    try:
        with open(os.path.join(root, STORE, "receipts.json"), encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return {}


def _save(root, receipts):
    target = os.path.join(root, STORE, "receipts.json")
    with open(target + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(receipts, handle, indent=1, sort_keys=True)
    os.replace(target + ".tmp", target)


def forget(root, claim):
    with _locked(root):
        receipts = load(root)
        found = receipts.pop(claim, None) is not None
        _save(root, receipts)
    return found


def backend():
    """"observe" (strace: precise), "python" (any OS: what Python opened; falls back to
    "snapshot" when it cannot tell) or "snapshot" (the whole project is an input)."""
    forced = os.environ.get("LAPSE_BACKEND")
    if forced in ("observe", "python", "snapshot"):
        return forced
    return "observe" if trace.available() else "python"


def _observe(root, command, strict, ignore, known=(), **options):
    with _locked(root):
        stamp = os.path.join(root, STORE, "stamp")
        with open(stamp, "w"):
            pass
        started = os.stat(stamp).st_mtime_ns
    # What an earlier run read in the project: a test may rewrite such a file as it was.
    before = {path: file_state(path) for path in known if path.startswith(root + os.sep)}
    obs = trace.run(command, root, os.path.join(root, STORE, "pyc"), strict, **options)
    obs.reads |= _interpreters(obs.executed, root)

    unstable = ["used the network"] if obs.network else []
    unstable += [f"removed an input it had used: {p}"
                 for p in sorted(obs.consumed) if _relevant(p, root)]
    files, listings = {}, {}
    for path in sorted(obs.reads):
        if not _relevant(path, root):
            continue
        files[path] = code_state(path, root) if path in obs.imported else file_state(path)
        if "file:" in files[path] and os.stat(path).st_mtime_ns > started and file_state(path) != before.get(path):
            unstable.append(f"modified during the run: {path}")
    for path in sorted(obs.probes):
        if _relevant(path, root):
            files[path] = type_state(path)
    for path in sorted(obs.listings):
        if not _relevant(path, root):
            continue
        excluded = sorted(os.path.basename(o) for o in obs.outputs if os.path.dirname(o) == path)
        listings[path] = {"excluded": excluded, "state": listing_state(path, excluded)}
    return "observe", obs.exit_code, unstable, files, listings


def _site_dirs(program):
    """Where a Python command's installed packages live (their names carry the versions)."""
    if not re.fullmatch(r"(python|pypy)[\d.]*(\.exe)?|py\.exe", os.path.basename(program).lower()):
        return []
    code = "import json,site;print(json.dumps(site.getsitepackages()+[site.getusersitepackages()]))"
    try:
        out = subprocess.run([program, "-c", code], capture_output=True, text=True, timeout=30,
                             stdin=subprocess.DEVNULL)
        return json.loads(out.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def _scan(root, ignore, with_git):
    skip = IGNORED_NAMES | set(ignore) | (set() if with_git else {".git"})
    files, listings = {}, {}
    for base, dirs, names in os.walk(root):
        # Linked directories are recorded as entries but not walked into.
        links = [d for d in dirs if os.path.islink(os.path.join(base, d))]
        dirs[:] = sorted(d for d in dirs if d not in skip and d not in links)
        excluded = sorted(skip)  # by name, so one that appears later changes nothing
        listings[base] = {"excluded": excluded, "state": listing_state(base, excluded)}
        for name in sorted([*names, *links]):
            if name not in skip:
                path = os.path.join(base, name)
                files[path] = file_state(path)
    return files, listings


def _runs_python(program):
    """Is it Python, or a console script (pytest, pytest.exe) that does nothing but start it?"""
    if re.fullmatch(r"(python|pypy)[\d.]*(\.exe)?", os.path.basename(program).lower()):
        return True
    if os.name == "nt":  # pip's launchers are small programs followed by a zip archive
        return program.lower().endswith(".exe") and zipfile.is_zipfile(program)
    return any("python" in os.path.basename(p) for p in _interpreters([program], ""))


def _snapshot(root, command, strict, ignore, stdout=None, stderr=None, timeout=None, python=False):
    program = trace.resolve(command[0], root)
    if not program:
        raise trace.TraceError(f"command not found: {command[0]}")
    with_git = os.path.basename(program).lower().startswith("git")
    pycache = os.path.join(root, STORE, "pyc")
    python = python and not strict and _runs_python(program)
    before, _ = _scan(root, ignore, with_git)
    with tempfile.TemporaryDirectory() as tmp:
        code = trace.execute([program, *command[1:]], timeout, cwd=root, stdout=stdout, stderr=stderr,
                             env=pytrace.environment(tmp, pycache) if python else None)
        seen = pytrace.read(tmp, pycache) if python else "it is not a Python command"
    files, listings = _scan(root, ignore, with_git)
    # Without observing the run, a change made while it ran cannot be told apart from an output.
    moved = sorted(p for p in before.keys() | files.keys() if before.get(p) != files.get(p))
    unstable = []
    precise = not isinstance(seen, str)
    if precise:
        reads, imported, writes, folders, network = seen
        trace.drop_doubtful(pycache, reads)
        reads = {p for p in map(_canonical, reads) if _relevant(p, root)}
        writes = set(map(_canonical, writes))
        unstable = ["used the network"] if network else []
        moved = [p for p in moved if p in reads or p not in writes]
        for path in files.keys() & set(map(_canonical, imported)):
            files[path] = code_state(path, root)
        for path in files.keys() - reads:  # never opened: only its existence and type may matter
            files[path] = type_state(path)
        for path in reads - files.keys():
            if not {*ignore} & set(path.split(os.sep)):
                files[path] = file_state(path)
        for path in writes - before.keys():
            files.pop(path, None)  # an output, unless it was read, which `moved` reports
            if os.path.dirname(path) in listings:
                listings[os.path.dirname(path)]["excluded"].append(os.path.basename(path))
        for base, entry in listings.items():
            entry["state"] = listing_state(base, entry["excluded"])
        for path in map(_canonical, folders):
            if path not in listings and _relevant(path, root) and not path.startswith(root + os.sep):
                listings[path] = {"excluded": [], "state": listing_state(path, [])}
    unstable += [f"changed during the run (run again, or --ignore it): {p}" for p in moved]
    for path in [program, *_interpreters([program], root)]:
        files[path] = file_state(path)
    for path in _site_dirs(program):
        listings[path] = {"excluded": [], "state": listing_state(path, [])}
    mode = "python" if precise else f"snapshot ({seen})" if python else "snapshot"
    return mode, code, unstable, files, listings


def _canonical(path):
    """The name _scan gives a file: links resolved in its folder, not in its last part."""
    return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))


def record(root, command, claim, extra_env=(), strict=False, ignore=(), **options):
    root = os.path.realpath(root)
    os.makedirs(os.path.join(root, STORE), exist_ok=True)
    resolved = trace.resolve(command[0], root)
    wanted = backend()
    if wanted == "observe":
        earlier = load(root).get(claim, {"files": ()})
        found = _observe(root, command, strict, ignore, earlier["files"], **options)
    else:
        found = _snapshot(root, command, strict, ignore, python=wanted == "python", **options)
    used, code, unstable, files, listings = found
    used, _, imprecise = used.partition(" ")

    receipt = {
        "command": list(command),
        "backend": used,
        "imprecise": imprecise.strip("()"),
        "strict": strict,
        "ignore": list(ignore),
        "resolved": resolved,
        "exit_code": code,
        "recorded_at": int(time.time()),
        "unstable": unstable,
        "env": _env_state(dict.fromkeys((*ENV_DEFAULTS, *extra_env))),
        "files": files,
        "listings": listings,
    }
    with _locked(root):
        receipts = load(root)
        receipts[claim] = receipt
        _save(root, receipts)
    return receipt


def untold(root):
    """Results that no longer hold and that the agent has not been told about yet."""
    with _locked(root):
        receipts, bad = load(root), {}
        for claim, receipt in receipts.items():
            state, why = status(receipt, root)
            if state != "PASS" and not receipt.get("told"):
                bad[claim] = (state, why)
            receipt["told"] = state != "PASS"  # recording the claim again forgets it too
        _save(root, receipts)
    return bad


def follow_up(problems):
    """Stop hook answer. Not an error: the agent simply continues and settles the matter."""
    if not problems:
        return "{}"
    text = ("lapse: before you finish, settle this without asking, unless the user said not to run "
            "checks. If a check then fails, fix the cause and run it again. If you cannot, say what "
            "is unverified.\n- " + "\n- ".join(problems))
    return json.dumps({"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": text}})


def describe(bad, receipts):
    return [f"{state} {claim}: {'; '.join(why[:3]) or 'the command failed'}. Record it again with "
            f"lapse: {' '.join(receipts[claim]['command'])}" for claim, (state, why) in bad.items()]


def rerun_stale(root, **options):
    for claim, receipt in load(root).items():
        if reasons(receipt, root):
            record(root, receipt["command"], claim, list(receipt["env"]), receipt["strict"],
                   receipt.get("ignore", ()), **options)


def reasons(receipt, root):
    """Why this receipt no longer holds. Empty list means it still does."""
    why = list(receipt["unstable"])
    command = receipt["command"][0]
    if trace.resolve(command, root) != receipt["resolved"]:
        why.append(f"'{command}' now resolves to a different program")
    current = _env_state(receipt["env"])
    why += [f"env changed: {n}" for n, old in receipt["env"].items() if current[n] != old]
    for path, old in receipt["files"].items():
        new = current_state(path, old, root)
        if new != old:
            verb = "appeared" if old.endswith("absent") else "removed" if new.endswith("absent") else "changed"
            why.append(f"{verb}: {path}")
    for path, old in receipt["listings"].items():
        if listing_state(path, old["excluded"]) != old["state"]:
            why.append(f"entries added or removed in: {path}")
    return why


def status(receipt, root):
    why = reasons(receipt, root)
    if why:
        return "STALE", why
    return ("PASS" if receipt["exit_code"] == 0 else "FAIL"), why
