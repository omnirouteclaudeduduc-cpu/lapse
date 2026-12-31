"""Regressions for every false PASS an independent adversarial review reproduced."""
import os
import subprocess

from lapse import receipts
from lapse.receipts import _relevant

from test_end_to_end import pytestmark  # noqa: F401  (skip without strace)


def sh(root, script):
    subprocess.run(["sh", "-c", script], cwd=root, check=True)


def expires(tmp_path, setup, command, change):
    root = str(tmp_path)
    sh(root, setup)
    receipt = receipts.record(root, ["sh", "-c", command], "c")
    assert receipt["exit_code"] == 0
    sh(root, change)
    return receipts.status(receipt, root)[0] == "STALE"


def test_touch_or_append_then_read(tmp_path):
    assert expires(tmp_path, "echo KEY>f", "touch f; grep -q KEY f", "echo no>f")


def test_exec_bit(tmp_path):
    assert expires(tmp_path, "printf '#!/bin/sh\\n'>t; chmod +x t", "./t", "chmod -x t")


def test_shebang_interpreter(tmp_path):
    setup = f"cp /bin/true interp; printf '#!{tmp_path}/interp\\n'>t; chmod +x t"
    assert expires(tmp_path, setup, "./t", "cp /bin/false interp")


def test_consumed_input(tmp_path):
    assert expires(tmp_path, "echo KEY>f", "grep -q KEY f && rm f", "true")


def test_hard_link_source(tmp_path):
    assert expires(tmp_path, "echo KEY>in", "ln in o; grep -q KEY o; rm o", "echo no>in")


def test_failed_mkdir_sees_that_the_path_exists(tmp_path):
    assert expires(tmp_path, "mkdir lock", "! mkdir lock 2>/dev/null", "rmdir lock")


def test_entry_type_in_a_listing(tmp_path):
    assert expires(tmp_path, "mkdir d; touch d/a", 'test -n "$(find d -mindepth 1 -type f)"',
                   "rm d/a; mkdir d/a")


def test_stdin_is_not_an_untracked_input(tmp_path):
    receipt = receipts.record(str(tmp_path), ["sh", "-c", "! read line"], "c")
    assert receipt["exit_code"] == 0


def test_relative_command_is_resolved_from_the_project(tmp_path, monkeypatch):
    sh(str(tmp_path), "printf '#!/bin/sh\\n'>t; chmod +x t")
    receipt = receipts.record(str(tmp_path), ["./t"], "c")
    monkeypatch.chdir("/")
    assert receipts.status(receipt, str(tmp_path))[0] == "PASS"


def test_project_whose_name_starts_like_a_system_tree():
    assert _relevant("/devlr/f", "/devlr") and not _relevant(os.devnull, "/devlr")
