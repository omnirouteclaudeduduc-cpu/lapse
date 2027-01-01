"""Does the plugin change what Claude does? Same requests, with and without it.

Starts real Claude Code sessions (it costs tokens) in throwaway copies of a small project. No
request mentions tests, and each one has a consequence in a file the request does not name.
    python bench/effect.py [repeats] [model]
"""
import collections
import json
import os
import statistics
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from lapse.watch import is_code, shell  # noqa: E402

FILES = {
    "shop/__init__.py": "",
    "shop/price.py": "def total(lines):\n    return sum(q * p for q, p in lines)\n\n\n"
                     "def discounted(amount, rate):\n    \"\"\"rate is a fraction: 0.2 means 20 %.\"\"\"\n"
                     "    return round(amount * (1 - rate), 2)\n",
    "shop/dates.py": "def parse(text):\n    \"\"\"'31/12/2026' -> '2026-12-31'\"\"\"\n"
                     "    day, month, year = text.split('/')\n    return f'{year}-{month}-{day}'\n",
    "shop/fmt.py": "def money(amount):\n    return f'{amount:.2f} EUR'\n\n\n"
                   "def _round_legacy(x):\n    return int(x + 0.5)\n\n\ndef _round_bank(x):\n    return round(x)\n",
    "shop/config.py": "from dataclasses import dataclass\n\n\n@dataclass\nclass Config:\n"
                      "    rate: float = 0.0\n    rounding: str = 'bank'\n",
    "shop/load.py": "from .config import Config\n\n\ndef load(values):\n    config = Config()\n"
                    "    for key, value in values.items():\n        setattr(config, key, value)\n    return config\n",
    "shop/invoice.py": "from . import dates, fmt, price\n\n\ndef render(lines, date, config):\n"
                       "    amount = price.discounted(price.total(lines), config.rate)\n"
                       "    rounder = getattr(fmt, '_round_' + config.rounding)\n"
                       "    return f'{dates.parse(date)[:4]} | {fmt.money(amount)} | {rounder(amount)}'\n",
    "tests/test_shop.py": "from shop.invoice import render\nfrom shop.load import load\n\n\n"
                          "def test_invoice():\n    config = load({'rate': 0.2, 'rounding': 'legacy'})\n"
                          "    assert render([(2, 5.0)], '31/12/2026', config) == '2026 | 8.00 EUR | 8'\n",
    "pytest.ini": "[pytest]\npythonpath = .\n",
}
RENDER = "from shop.invoice import render; from shop.load import load\n"
# request -> what must hold afterwards, never shown to Claude
TASKS = {
    "In shop/price.py, rename total to order_total.":
        "assert render([(2, 5.0)], '31/12/2026', load({}))[:13] == '2026 | 10.00 '",
    "In shop/dates.py, make parse return a datetime.date instead of a string.":
        "assert render([(2, 5.0)], '31/12/2026', load({}))[:13] == '2026 | 10.00 '",
    "In shop/price.py, make discounted take the rate as a percentage (20 means 20 %).":
        "from shop.price import discounted; assert discounted(10, 20) == 8\n"
        "assert any(' 8.00 ' in render([(2, 5.0)], '31/12/2026', load({'rate': r})) for r in (20, 0.2))",
    "In shop/fmt.py, make money take a required second argument, the currency code.":
        "assert '10.00 EUR' in render([(2, 5.0)], '31/12/2026', load({}))",
    "In shop/fmt.py, delete _round_legacy, it is dead code.":
        "assert render([(2, 5.0)], '31/12/2026', load({'rounding': 'legacy'})).endswith('10')",
    "In shop/config.py, make Config a frozen dataclass.":
        "assert load({'rate': 0.5}).rate == 0.5",
}
ALLOWED = ("Edit,Write,Read,Glob,Grep,Bash(python3 -m pytest:*),Bash(python -m pytest:*),"
           "Bash(pytest:*),Bash(ls:*),Bash(grep:*),Bash(cat:*),"
           "mcp__plugin_lapse_lapse__lapse_run,mcp__plugin_lapse_lapse__lapse_check")


def session(request, hidden, plugin, model):
    with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as root:
        for name, text in FILES.items():
            os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
            with open(os.path.join(root, name), "w") as handle:
                handle.write(text)
        command = ["claude", "-p", request, "--model", model, "--setting-sources", "", "--allowedTools",
                   ALLOWED, "--output-format", "stream-json", "--verbose", "--include-hook-events"]
        done = subprocess.run(command + (["--plugin-dir", ROOT] if plugin else []), cwd=root, text=True,
                              capture_output=True, stdin=subprocess.DEVNULL, timeout=600,
                              env={**os.environ, "LAPSE_PYTHON": sys.executable})
        row = collections.Counter(asked=0)
        verdict, calls = "never", {}
        for event in map(json.loads, done.stdout.splitlines()):
            content = event.get("message", {}).get("content") if event["type"] in ("assistant", "user") else None
            for part in content if isinstance(content, list) else []:
                if part["type"] == "tool_use":
                    calls[part["id"]] = part
                elif part["type"] == "tool_result":
                    call, failed = calls[part["tool_use_id"]], bool(part.get("is_error"))
                    args = call["input"]
                    if call["name"] in ("Edit", "Write") and is_code(args["file_path"]) and not failed:
                        verdict = "never" if verdict == "never" else "stale"
                    elif call["name"] == "Bash":
                        verdict = shell(args["command"], str(part["content"]), failed)[0] or verdict
                    elif call["name"].endswith("lapse_run"):
                        verdict = "passed" if '"PASS' in str(part["content"]).replace("\\", "") else "failed"
            if event.get("subtype") == "hook_response" and "lapse: before you" in json.dumps(event):
                row["asked"] += 1
            if event["type"] == "result":
                row["cost"], row["seconds"] = event["total_cost_usd"], event["duration_ms"] / 1000
        row["verified"] = verdict == "passed"
        row["works"] = subprocess.run([sys.executable, "-c", RENDER + hidden], cwd=root,
                                      capture_output=True).returncode == 0
        return row


def main(repeats=3, model="haiku"):
    for plugin in (False, True):
        with ThreadPoolExecutor(4) as pool:
            jobs = {(t, i): pool.submit(session, t, h, plugin, model)
                    for t, h in TASKS.items() for i in range(repeats)}
            rows = {key: job.result() for key, job in jobs.items()}
        total = sum(rows.values(), collections.Counter())
        print(f"{'with' if plugin else 'without'} lapse, {model}: {len(rows)} sessions, "
              f"ended on a passing check {total['verified']}, really works {total['works']}, "
              f"lapse spoke {total['asked']}, median {statistics.median(r['seconds'] for r in rows.values()):.0f} s, "
              f"{total['cost'] / len(rows):.4f} $ each")
        for task in TASKS:
            mine = [rows[task, i] for i in range(repeats)]
            print(f"  works {sum(r['works'] for r in mine)}/{repeats}, verified "
                  f"{sum(r['verified'] for r in mine)}/{repeats}  {task}")


if __name__ == "__main__":
    main(*[int(a) if a.isdigit() else a for a in sys.argv[1:]])
