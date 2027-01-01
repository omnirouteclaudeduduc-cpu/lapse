"""Run a command under strace and turn the syscall log into dependency sets."""
import codecs
import collections
import contextlib
import functools
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field

_STR = r'"((?:[^"\\]|\\.)*)"'
_PATH_ARG = re.compile(r"(?:(?:AT_FDCWD|\d+)<([^>]*)>, )?" + _STR)
_FD_PATH = re.compile(r"^\d+<([^>]*)>")
_LINE = re.compile(r"^(\d+)\s+(.*)$")
_PY_BOOT = re.compile(r"/python\d\.\d+t?/encodings/__init__\.py$")
_CALL = re.compile(r"^(\w+)\((.*)\)\s+= (.*)$", re.S)

_WRITE_FLAGS = ("O_WRONLY", "O_RDWR", "O_CREAT")
_MUTATORS = {"creat", "rename", "renameat", "renameat2", "unlink", "unlinkat", "mkdir",
             "mkdirat", "rmdir", "link", "linkat", "symlink", "symlinkat", "truncate"}
_PROBES = {"stat", "lstat", "newfstatat", "fstatat64", "statx", "access", "faccessat",
           "faccessat2", "readlink", "readlinkat", "execve", "execveat", "statfs"}
_FORKS = {"clone", "clone3", "fork", "vfork"}


@dataclass
class _Image:
    """One executed program. Forked children share it until they exec."""
    python: bool = False
    bytecode_cache: bool = False

    @property
    def stat_is_shallow(self):
        # Python opens every source it uses, or its bytecode in our own cache, so a bare stat()
        # only asks "is it there?". Any other program (make, tsc) may trust mtimes.
        return self.python and not self.bytecode_cache


def source_of(path, pycache):
    """The source a bytecode file of our own cache (PYTHONPYCACHEPREFIX) was compiled from."""
    if not (pycache and path.startswith(pycache + os.sep)):
        return None
    match = re.match(r"(.+)\.(?:cpython-|pypy|graalpy)\d+t?\b[^/\\]*\.pyc$", path[len(pycache):])
    if not match:
        return None
    return match[1] + ".py"  # on Windows Python leaves the drive out: see pytrace.read


class TraceError(RuntimeError):
    pass


@dataclass
class Observation:
    reads: set = field(default_factory=set)     # paths whose content influenced the run
    imported: set = field(default_factory=set)  # those of them that Python only compiled
    probes: set = field(default_factory=set)    # paths where only existence/type mattered
    listings: set = field(default_factory=set)  # directories whose entry names were read
    outputs: set = field(default_factory=set)   # paths the command itself produced
    executed: set = field(default_factory=set)  # programs and scripts that were exec'd
    consumed: set = field(default_factory=set)  # existing inputs the command removed
    network: bool = False
    exit_code: int = 0


def _decode(text):
    return os.fsdecode(codecs.escape_decode(text.encode())[0])


def _join_resumed(lines):
    pending = {}
    for raw in lines:
        match = _LINE.match(raw.rstrip("\n"))
        if not match:
            continue
        pid, rest = match.groups()
        if rest.endswith("<unfinished ...>"):
            pending[pid] = rest[: -len("<unfinished ...>")].rstrip()
            continue
        if rest.startswith("<... "):
            rest = pending.pop(pid, "") + rest.split("resumed>", 1)[-1]
        yield pid, rest


def parse(lines, start_cwd, strict=False, pycache=None):
    obs = Observation()
    cwd = {}
    images = {}
    stats = []             # (image, path): classified once every image is known
    missing_first = set()  # first seen as "does not exist"
    seen_ok = set()        # first seen as existing
    opened = collections.Counter()    # times a Python source was opened
    compiled = collections.Counter()  # times its bytecode was written: each explains one opening

    def read(path, ok):
        if path in obs.outputs:
            return
        if path not in missing_first and path not in seen_ok:
            (seen_ok if ok else missing_first).add(path)
        obs.reads.add(path)

    def wrote(path):
        # A file that existed and was read before being truncated stays a dependency.
        if path not in seen_ok:
            obs.outputs.add(path)
            obs.reads.discard(path)

    for pid, rest in _join_resumed(lines):
        match = _CALL.match(rest)
        if not match:
            continue
        name, args, ret = match.groups()
        ok = not ret.startswith(("-1", "?"))
        here = cwd.get(pid, start_cwd)
        if name in _FORKS:
            if ok:
                child = ret.split()[0].split("<")[0]
                cwd.setdefault(child, here)
                images.setdefault(child, images.setdefault(pid, _Image()))
            continue
        if name == "connect":
            if "AF_INET" in args and not re.search(r'"127\.|"::1"', args):
                obs.network = True
            continue
        fd = _FD_PATH.match(args)
        if name == "getdents64":
            if ok and fd:
                obs.listings.add(_decode(fd.group(1)))
            continue
        if name == "fchdir":
            if ok and fd:
                cwd[pid] = _decode(fd.group(1))
            continue
        found = _PATH_ARG.findall(args)
        if args.startswith("AT_FDCWD<"):
            here = cwd[pid] = _decode(args[len("AT_FDCWD<"):].split(">", 1)[0])
        if not found:
            continue
        if name in ("execve", "execveat"):
            found = found[:1]  # the rest is argv
        if name in ("symlink", "symlinkat"):
            found = found[-1:]  # the first string is the link's content
        # shortcut: normpath mis-resolves "symlinkdir/.."; use realpath per component if it bites
        paths = [os.path.normpath(os.path.join(_decode(base) if base else here, _decode(p)))
                 for base, p in found if p]
        if not paths:
            continue
        if name == "chdir":
            read(paths[0], ok)
            if ok:
                cwd[pid] = paths[0]
        elif name in ("open", "openat", "openat2"):
            # O_RDWR without truncation may well read what is there: keep it as a dependency.
            # Only O_TRUNC/O_EXCL destroy what was there; other write opens (append, touch)
            # leave it, so later reads still count. O_RDWR may read it right away.
            replaces = "O_TRUNC" in args or "O_EXCL" in args
            if "EEXIST" in ret:
                read(paths[0], True)
            elif replaces or ("O_CREAT" in args and paths[0] in missing_first):
                if ok:
                    wrote(paths[0])
            elif "O_RDWR" in args or not any(flag in args for flag in _WRITE_FLAGS):
                image = images.setdefault(pid, _Image())
                source = source_of(paths[0], pycache)
                if source:  # reading our bytecode is reading its source
                    if ok:
                        read(source, True)
                        opened[source] += 0
                        image.python |= bool(_PY_BOOT.search(source))
                    continue
                read(paths[0], ok)
                opened[paths[0]] += ok
                if ok and _PY_BOOT.search(paths[0]):
                    image.python = True
                if ok and paths[0].endswith(".pyc"):
                    image.bytecode_cache = True
        elif name in _MUTATORS:
            if "EEXIST" in ret:
                read(paths[-1], True)
            if ok:
                if name.startswith("rename"):
                    compiled[source_of(paths[-1], pycache)] += 1
                if name.startswith(("rename", "link")):
                    read(paths[0], True)
                if name.startswith(("rename", "unlink", "rmdir")) and paths[0] in seen_ok:
                    obs.consumed.add(paths[0])
                for path in paths[1:] if name.startswith("link") else paths:
                    wrote(path)
        elif name in ("execve", "execveat"):
            read(paths[0], ok)
            if ok:
                images[pid] = _Image()
                obs.executed.add(paths[0])
        elif name in _PROBES:
            if paths[0] not in obs.outputs:
                if paths[0] not in missing_first and paths[0] not in seen_ok:
                    (seen_ok if ok else missing_first).add(paths[0])
                stats.append((images.setdefault(pid, _Image()), paths[0]))
    for image, path in stats:
        if path in obs.outputs or path in obs.reads:
            continue
        (obs.probes if image.stat_is_shallow and not strict else obs.reads).add(path)
    obs.probes -= obs.reads
    obs.imported = only_imported(opened, compiled)
    return obs


def resolve(program, cwd):
    """The executable `program` means when run from `cwd`."""
    return shutil.which(os.path.join(cwd, program) if os.path.dirname(program) else program)


@functools.cache
def _strace():
    """A strace command that works here ([] if none), with in-kernel filtering when it can."""
    if not sys.platform.startswith("linux") or not shutil.which("strace"):
        return []
    for command in (["strace", "-f", "--seccomp-bpf"], ["strace", "-f"]):  # the first is faster
        probe = subprocess.run([*command, "-qq", "-o", os.devnull, "-e", "trace=%file", "true"],
                               capture_output=True, stdin=subprocess.DEVNULL)
        if probe.returncode == 0 and not probe.stderr:
            return command
    return []


def available():
    """Can syscalls be observed here? (Linux with a working strace.)"""
    return bool(_strace())


def cached_environment(pycache):
    """Make Python keep its bytecode in `pycache`, where each read can be traced to a source."""
    env = {**os.environ, "PYTHONPYCACHEPREFIX": pycache}
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    return env


def only_imported(opened, compiled):
    """Python sources whose text nobody read: every opening ended in writing bytecode."""
    return {path for path, times in opened.items() if path.endswith(".py") and times <= compiled[path]}


def drop_doubtful(pycache, sources):
    """Python trusts a source's size and date in seconds: forget bytecode made within a second or
    so of an edit, or a same-size edit could run the old code."""
    sources = {os.path.splitdrive(path)[1]: path for path in sources}
    for base, _, names in os.walk(pycache):
        for name in names:
            path = os.path.join(base, name)
            source = sources.get(source_of(path, pycache))
            with contextlib.suppress(OSError):
                if source and os.stat(path).st_mtime - os.stat(source).st_mtime < 2:
                    os.remove(path)


def execute(argv, timeout=None, **options):
    """subprocess.run without stdin, killing the whole process tree on timeout."""
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL,  # piped input cannot be tracked
                          start_new_session=os.name == "posix" and timeout is not None,
                          **options) as proc:
        try:
            return proc.wait(timeout)
        except BaseException as error:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                               stdin=subprocess.DEVNULL)
            elif timeout is not None:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.kill()
            if isinstance(error, subprocess.TimeoutExpired):
                raise TraceError(f"timed out after {timeout}s, nothing recorded") from None
            raise


def run(command, cwd, pycache, strict=False, stdout=None, stderr=None, timeout=None):
    """Execute `command` (argv list) under strace and return what it touched."""
    if not shutil.which("strace"):
        raise TraceError("strace not found (Linux only; e.g. apt install strace)")
    if not resolve(command[0], cwd):
        raise TraceError(f"command not found: {command[0]}")
    with tempfile.TemporaryDirectory() as tmp:
        log = os.path.join(tmp, "trace")
        code = execute(
            [*(_strace() or ["strace", "-f"]), "-qq", "-y", "-s", "4096", "-o", log,
             "-e", "trace=%file,%process,getdents64,fchdir,connect", "--", *command],
            timeout, cwd=cwd, stdout=stdout, stderr=stderr,
            env=None if strict else cached_environment(pycache),
        )
        if not os.path.exists(log) or os.path.getsize(log) == 0:
            raise TraceError("strace could not trace (ptrace forbidden in this sandbox?)")
        with open(log, encoding="utf-8", errors="surrogateescape") as handle:
            obs = parse(handle, cwd, strict, pycache)
    drop_doubtful(pycache, obs.reads)
    obs.exit_code = code
    return obs
