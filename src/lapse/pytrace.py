"""Record what Python processes open, on any system and without privileges.

`environment()` copies this file as `sitecustomize.py` into a folder put on PYTHONPATH, so every Python
process of the command installs an audit hook at start. Each line of the log is a kind and a path:
  S process started   R read   W written   L folder listed   N network
  P Python child expected   X something this cannot follow
Python does not announce stat(): the caller must keep the existence of every project file.
"""
import os
import sys

if __name__ != "sitecustomize":
    import collections
    import shutil
    import tempfile

    from . import trace

# Compiled packages that open files through Python, or open none: what they read is announced.
# numpy, pandas and Pillow were checked by reading files with them. Not here because they open files
# by themselves: lxml, scipy, pyarrow, h5py, polars, opencv, cffi and database drivers.
_ANNOUNCED = frozenset("""_yaml aiohttp bcrypt charset_normalizer coverage cryptography frozenlist greenlet
    httptools lazy_object_proxy markupsafe msgpack multidict numpy orjson pandas PIL propcache psutil
    pydantic_core regex rpds simplejson sqlalchemy tornado ujson websockets wrapt yaml yarl zope""".split())


def _install(log_path):
    here = os.path.dirname(os.path.abspath(__file__))
    log = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    seen = set()
    announced = []  # subprocess.Popen, just before the CreateProcess it makes on Windows
    prefixes = tuple(os.path.normcase(os.path.realpath(p)) for p in (sys.base_prefix, sys.base_exec_prefix))

    def note(kind, path=""):
        if isinstance(path, int):
            return
        path = os.fsdecode(path)
        if kind in "RWL":
            path = os.path.abspath(path)
        # Every opening of a source, and every bytecode written, counts: see trace.only_imported.
        if (kind, path) not in seen or (kind == "R" and path.endswith(".py")) or path.endswith(".pyc"):
            seen.add((kind, path))
            line = f"{kind} {path}".replace("\n", "\0") + "\n"
            os.write(log, line.encode("utf-8", "surrogateescape"))

    def native(filename):
        """Compiled code from outside Python itself may open files without telling."""
        parts = filename.replace("\\", "/").split("/")
        for site in ("site-packages", "dist-packages"):
            if site in parts[:-1]:
                package = parts[parts.index(site) + 1].split(".")[0]
                if package in _ANNOUNCED and not parts[-1].startswith("_imagingft"):  # FreeType
                    return False
        path = os.path.normcase(os.path.realpath(filename))
        return not path.startswith(prefixes) or "site-packages" in path or "dist-packages" in path

    def spawned(program, argv, count):
        name = os.path.basename(os.fsdecode(program or "")).lower()
        if name in ("uname", "ldconfig"):  # how the standard library learns about the system
            return
        flags = []
        for arg in argv[1:]:
            arg = os.fsdecode(arg)
            if not arg.startswith("-") or arg in ("-c", "-m", "-"):
                break
            flags.append(arg)
        python = name.startswith(("python", "pypy")) and not name.endswith((".bat", ".cmd"))
        # -I, -E and -S would keep this very hook out of the child.
        if not python or any(f[1:2] != "-" and set("IES") & set(f) for f in flags):
            note("X", name or "program")
        elif count:
            os.write(log, b"P \n")

    def hook(event, args):
        try:
            if event == "open":
                path, mode, flags = args
                if path is None or isinstance(path, int):
                    return
                if mode is None:
                    flags = flags or 0
                    writes, keeps = bool(flags & (os.O_WRONLY | os.O_RDWR)), not flags & os.O_TRUNC
                else:
                    writes, keeps = bool(set(mode) & set("wax+")), not set(mode) & set("wx")
                if keeps:
                    note("R", path)
                if writes:
                    note("W", path)
            elif event in ("os.listdir", "os.scandir"):
                note("L", "." if args[0] is None else args[0])
            elif event == "os.rename":
                note("R", args[0])
                note("W", args[1])
            elif event in ("os.link", "shutil.copyfile"):
                note("R", args[0])
            elif event == "sqlite3.connect":
                note("R", args[0])
            elif event == "import" and args[1]:
                if native(args[1]):
                    note("X", args[1])
                note("R", args[1])
            elif event == "import" and args[0] in ("_interpreters", "_xxsubinterpreters"):
                note("X", args[0])
            elif event == "ctypes.dlopen" and args[0] and os.path.dirname(os.fsdecode(args[0])):
                if native(os.fsdecode(args[0])):
                    note("X", args[0])
            elif event == "subprocess.Popen":
                announced.append(event)
                argv = args[1]
                if isinstance(argv, (str, bytes)):  # Windows passes one command line
                    line = os.fsdecode(argv).lstrip()
                    quoted = line.startswith('"')
                    first, _, rest = line[quoted:].partition('"' if quoted else " ")
                    argv = [first, *rest.split()]
                spawned(args[0] or argv[0], argv, True)
            elif event == "_winapi.CreateProcess":  # its arguments are not readable from here
                if announced:
                    announced.clear()
                else:  # multiprocessing; anything but Python will be missed by the count
                    os.write(log, b"P \n")
            elif event in ("os.exec", "os.posix_spawn"):
                spawned(args[0], args[1], False)  # subprocess may announce both
            elif event in ("os.system", "os.startfile", "os.spawn"):
                note("X", event)
            elif event == "socket.connect":
                host = args[1][0] if isinstance(args[1], tuple) else ""
                if host and not str(host).startswith("127.") and host not in ("::1", "localhost"):
                    note("N")
        except Exception:  # never disturb the command; give up on precision instead
            note("X", "internal")

    os.write(log, b"S \n")
    for module in list(sys.modules.values()):  # opened before this hook existed
        if getattr(module, "__file__", None):
            note("R", module.__file__)
            note("R", module.__file__)  # twice: whether its text was read is not known
    if here in sys.path:
        sys.path.remove(here)
    for folder in sys.path:
        if os.path.isdir(folder):
            note("L", folder)
            for name in os.listdir(folder):
                if name.endswith(".pth"):
                    note("R", os.path.join(folder, name))
    sys.addaudithook(hook)
    mine = sys.modules.pop("sitecustomize", None)
    try:
        import sitecustomize  # noqa: F401  the one this file stands in front of
    except ImportError:
        sys.modules["sitecustomize"] = mine


def environment(folder, pycache):
    """Set up `folder` and return the environment that makes a command record itself there."""
    shutil.copyfile(__file__, os.path.join(folder, "sitecustomize.py"))
    env = trace.cached_environment(pycache)
    env["LAPSE_LOG"] = os.path.join(folder, "log")
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [folder, env.get("PYTHONPATH")]))
    return env


def read(folder, pycache):
    """(files read, those only imported, files written, folders listed, network used), or why it was not fully followed."""
    try:
        with open(os.path.join(folder, "log"), encoding="utf-8", errors="surrogateescape") as log:
            lines = [line.rstrip("\n").replace("\0", "\n") for line in log]
    except OSError:
        return "Python did not start with the recorder"
    found = {kind: {line[2:] for line in lines if line[0] == kind} for kind in "RWLXN"}
    if found["X"]:
        return "it used " + sorted(found["X"])[0]
    if lines.count("S ") < 1 + lines.count("P "):
        return "a Python child started without the recorder"
    temporary = tuple(os.path.splitdrive(f(tempfile.gettempdir()))[1] + os.sep for f in (os.path.abspath, os.path.realpath))
    opened = collections.Counter(line[2:] for line in lines if line.startswith("R "))
    reads, drives = set(), {os.path.splitdrive(path)[0] for path in found["R"] | found["L"]}
    for path in found["R"]:
        if not path.startswith(pycache + os.sep):
            reads.add(path)
        elif os.path.isfile(path):  # bytecode: what matters is its source
            tail = trace.source_of(path, pycache)
            sources = {drive + tail for drive in drives if os.path.isfile(drive + tail)} if tail else ()
            if not sources and tail and tail.startswith(temporary):
                continue  # written, run and deleted by the command itself
            if not sources:
                return f"the source of {path} is unknown"
            reads |= sources
            opened.update(dict.fromkeys(sources, 0))
    compiled = collections.Counter()
    for line in lines:
        if line.startswith("W ") and line.endswith(".pyc"):
            tail = trace.source_of(line[2:], pycache)
            compiled.update(drive + tail for drive in drives if tail)
    return reads, trace.only_imported(opened, compiled), found["W"], found["L"], bool(found["N"])


if __name__ == "sitecustomize" and os.environ.get("LAPSE_LOG"):
    _install(os.environ["LAPSE_LOG"])
