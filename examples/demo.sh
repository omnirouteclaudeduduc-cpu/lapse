#!/bin/sh
# A green test result that survives unrelated edits and dies when it should.
# Needs: Linux, strace, pytest, and `pip install -e .`
set -eu
dir=$(mktemp -d); cd "$dir"
printf 'def add(a, b):\n    return a + b\n' > calc.py
printf 'from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n' > test_calc.py
echo "# demo" > README.md

step() { printf '\n== %s\n' "$1"; }
step "record";                     lapse run -c "addition works" -- python3 -m pytest -q
step "edit the README";            echo more >> README.md;  lapse check
step "add a conftest.py";          echo 'raise RuntimeError("boom")' > conftest.py; lapse check || true
step "remove it again";            rm conftest.py; lapse check
step "break the code";             printf 'def add(a, b):\n    return a - b\n' > calc.py; lapse check || true
step "re-run only what is stale";  lapse check --rerun || true
