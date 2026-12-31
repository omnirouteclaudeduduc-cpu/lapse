---
name: lapse
description: Use when running tests, a build, a linter or any check in a project, and before saying that something works, passes or is fixed. Records what each check depended on and tells whether its result still holds after later changes.
---

# lapse: do not report a stale result

1. Run every verification through lapse, with a claim that says what success proves.
2. Before reporting that something works, check. Only `PASS` counts.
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
- `snapshot` (Windows, macOS, no strace): any change in the project expires it. If a check writes
  logs or build output into the project, pass their names with `ignore` (`--ignore` on the command
  line). Never ignore source, test, data or configuration files to obtain a PASS.
