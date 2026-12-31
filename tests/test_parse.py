import os

import pytest

from lapse.trace import parse

pytestmark = pytest.mark.skipif(os.name == "nt", reason="strace logs only exist on POSIX paths")

CWD = "/p"


def at(pid, call, ret="0"):
    return f"{pid} {call} = {ret}\n"


def opened(path, pid=1, ret="3", flags="O_RDONLY"):
    return at(pid, f'openat(AT_FDCWD</p>, "{path}", {flags})', ret)


def test_missing_file_is_a_dependency():
    obs = parse([opened("conf.ini", ret="-1 ENOENT (No such file)")], CWD)
    assert obs.reads == {"/p/conf.ini"}


def test_files_the_command_creates_are_outputs_not_dependencies():
    lines = [opened("out", ret="-1 ENOENT"), opened("out", flags="O_WRONLY|O_CREAT"), opened("out")]
    obs = parse(lines, CWD)
    assert "/p/out" in obs.outputs and "/p/out" not in obs.reads


def test_file_read_then_rewritten_stays_a_dependency():
    obs = parse([opened("a"), opened("a", flags="O_WRONLY|O_TRUNC")], CWD)
    assert obs.reads == {"/p/a"}


def test_read_write_open_without_truncation_is_a_dependency():
    assert parse([opened("db", flags="O_RDWR|O_CREAT")], CWD).reads == {"/p/db"}


def test_unfinished_calls_are_rejoined():
    lines = ['1 openat(AT_FDCWD</p>, "a", O_RDONLY <unfinished ...>\n',
             '2 +++ exited with 0 +++\n',
             '1 <... openat resumed>) = 3\n']
    assert parse(lines, CWD).reads == {"/p/a"}


def test_octal_escapes_decode_to_the_real_name():
    assert parse([opened(r"\303\251t\303\251")], CWD).reads == {"/p/été"}


def test_child_inherits_working_directory():
    lines = [at(1, 'chdir("sub")'), at(1, "vfork()", "2"), at(2, 'access("x", F_OK)')]
    assert "/p/sub/x" in parse(lines, CWD).reads


def test_stat_is_content_for_unknown_programs_and_shallow_for_python():
    stat = at(1, 'newfstatat(AT_FDCWD</p>, "f", {st_mode=S_IFREG}, 0)')
    assert "/p/f" in parse([stat], CWD).reads
    boot = opened("/usr/lib/python3.13/encodings/__init__.py")
    assert parse([boot, stat], CWD).probes == {"/p/f"}
    assert "/p/f" in parse([boot, stat], CWD, strict=True).reads
    cached = opened("/p/__pycache__/m.cpython-313.pyc")
    assert "/p/f" in parse([boot, cached, stat], CWD).reads


def test_only_remote_connections_count_as_network():
    local = at(1, 'connect(3, {sa_family=AF_INET, sin_addr=inet_addr("127.0.0.1")}, 16)')
    remote = at(1, 'connect(3, {sa_family=AF_INET, sin_addr=inet_addr("10.1.2.3")}, 16)')
    assert not parse([local], CWD).network
    assert parse([remote], CWD).network
