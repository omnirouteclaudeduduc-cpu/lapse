"""Receipts: record what a verification depended on, and tell whether it still holds."""
import contextlib
import fcntl
import hashlib
import json
import os
import stat
import tempfile
import time

from . import trace

STORE = ".lapse"
IGNORED_NAMES = {"__pycache__", ".pytest_cache", STORE}
IGNORED_TREES = ("/proc/", "/sys/", "/dev/")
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


def current_state(path, recorded):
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
    tmp = os.path.realpath(tempfile.gettempdir()) + os.sep
    return not path.startswith(tmp) or path.startswith(root + os.sep) or root.startswith(path)


@contextlib.contextmanager
def _locked(root):
    os.makedirs(os.path.join(root, STORE), exist_ok=True)
    # Receipts hold commands that `check --rerun` executes: keep them out of version control.
    with open(os.path.join(root, STORE, ".gitignore"), "w") as handle:
        handle.write("*\n")
    with open(os.path.join(root, STORE, "lock"), "w") as lock:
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


def record(root, command, claim, extra_env=(), strict=False, stdout=None):
    root = os.path.realpath(root)
    with _locked(root):
        stamp = os.path.join(root, STORE, "stamp")
        with open(stamp, "w"):
            pass
        started = os.stat(stamp).st_mtime_ns
    resolved = trace.resolve(command[0], root)
    obs = trace.run(command, root, strict, stdout)
    obs.reads |= _interpreters(obs.executed, root)

    unstable = ["used the network"] if obs.network else []
    unstable += [f"removed an input it had used: {p}"
                 for p in sorted(obs.consumed) if _relevant(p, root)]
    files, listings = {}, {}
    for path in sorted(obs.reads):
        if not _relevant(path, root):
            continue
        files[path] = file_state(path)
        if "file:" in files[path] and os.stat(path).st_mtime_ns > started:
            unstable.append(f"modified during the run: {path}")
    for path in sorted(obs.probes):
        if _relevant(path, root):
            files[path] = type_state(path)
    for path in sorted(obs.listings):
        if not _relevant(path, root):
            continue
        excluded = sorted(os.path.basename(o) for o in obs.outputs if os.path.dirname(o) == path)
        listings[path] = {"excluded": excluded, "state": listing_state(path, excluded)}

    receipt = {
        "command": list(command),
        "strict": strict,
        "resolved": resolved,
        "exit_code": obs.exit_code,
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


def reasons(receipt, root):
    """Why this receipt no longer holds. Empty list means it still does."""
    why = list(receipt["unstable"])
    command = receipt["command"][0]
    if trace.resolve(command, root) != receipt["resolved"]:
        why.append(f"'{command}' now resolves to a different program")
    current = _env_state(receipt["env"])
    why += [f"env changed: {n}" for n, old in receipt["env"].items() if current[n] != old]
    for path, old in receipt["files"].items():
        new = current_state(path, old)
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
