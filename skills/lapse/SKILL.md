---
name: lapse
description: Use when the user asks whether an earlier test, build or lint result still holds, or wants a check recorded with lapse so it can be re-checked later or in another session. Not needed to run ordinary tests, which the plugin already follows.
---

# lapse: results that expire

Run tests, builds and linters as usual: the plugin notices them, and reminds you once if code
changed since. Use the tools below for a result worth keeping after this session.

1. Record the verification through lapse, with a claim that says what success proves.
2. Later, check. Only `PASS` counts.
3. `STALE`: run it again, or say it is unverified. `FAIL`: say it fails.

## With the `lapse_run` / `lapse_check` tools

Pass the absolute project folder, and the command as a list: `["python", "-m", "pytest", "-q"]`.

Record and check the same way (both with the tools, or both on the command line): a different
environment makes a result `STALE`.

## Without the tools

The script is `scripts/lapse.py`, two folders above this file:

    python <plugin>/scripts/lapse.py --root <project> run -c "<claim>" -- <command>
    python <plugin>/scripts/lapse.py --root <project> check

## Modes

- `observe` (Linux with strace): only what the command really consulted can expire a result.
- `python` (Python commands on Windows, macOS, no strace): what Python opened, and any file added or
  removed in the project.
- `snapshot` (anything else): any change in the project expires it. If a check writes
  logs or build output into the project, pass their names with `ignore` (`--ignore` on the command
  line). Never ignore source, test, data or configuration files to obtain a PASS.
