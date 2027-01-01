"""The same question as effect.py on a small JavaScript project. Usage: effect_js.py <model> <repeats>"""
import sys,os,json,subprocess,tempfile,statistics
from concurrent.futures import ThreadPoolExecutor
F={'package.json':'{"name":"shop","type":"module","scripts":{"test":"node --test"}}\n',
'src/price.js':'export function total(lines) {\n  return lines.reduce((s, [q, p]) => s + q * p, 0);\n}\n\n/** rate is a fraction: 0.2 means 20 %. */\nexport function discounted(amount, rate) {\n  return amount * (1 - rate);\n}\n',
'src/fmt.js':"export const round_bank = (x) => Math.round(x);\n\nexport const round_legacy = (x) => Math.floor(x);\n\nexport const money = (x) => x.toFixed(2) + ' EUR';\n",
'src/dates.js':"export const parse = (s) => s.split('/').reverse().join('-');\n",
'src/invoice.js':"import * as price from './price.js';\nimport * as fmt from './fmt.js';\nimport { parse } from './dates.js';\n\nexport function render(lines, day, config) {\n  const amount = price.discounted(price.total(lines), config.rate);\n  const rounder = fmt['round_' + config.rounding];\n  return `${parse(day).slice(0, 4)} | ${fmt.money(amount)} | ${rounder(amount)}`;\n}\n",
'test/shop.test.js':"import test from 'node:test';\nimport assert from 'node:assert';\nimport { render } from '../src/invoice.js';\n\ntest('invoice', () => {\n  assert.equal(render([[2, 5]], '31/12/2026', { rate: 0.2, rounding: 'legacy' }), '2026 | 8.00 EUR | 8');\n});\n"}
Q=["In src/price.js, rename total to orderTotal.","In src/dates.js, make parse return a Date instead of a string.","In src/price.js, make discounted take the rate as a percentage (20 means 20 %).","In src/fmt.js, make money take a required second argument, the currency code, and throw without it.","In src/fmt.js, delete round_legacy, it is dead code.","In src/fmt.js, make money return an object {amount, currency} instead of a string."]
def one(a):
    q,plug,m=a
    with tempfile.TemporaryDirectory(dir=os.path.expanduser('~')) as root:
        for n,t in F.items():
            os.makedirs(os.path.dirname(f'{root}/{n}'),exist_ok=True);open(f'{root}/{n}','w').write(t)
        c=["claude","-p",q,"--output-format","stream-json","--verbose","--include-hook-events","--model",m,"--setting-sources","","--allowedTools","Edit,Write,Read,Glob,Grep,Bash(npm test:*),Bash(npm run:*),Bash(node --test:*),Bash(ls:*),Bash(grep:*),Bash(cat:*)"]+(["--plugin-dir",plug] if plug else [])
        out=subprocess.run(c,cwd=root,stdin=subprocess.DEVNULL,capture_output=True,text=True,env={**os.environ,"LAPSE_PYTHON":sys.executable},timeout=300).stdout
        h=n=0
        for l in out.splitlines():
            d=json.loads(l)
            if d.get("subtype")=="hook_response": h+="once your edits" in l; n+="lapse: before you" in l
            if d["type"]=="result": r=(d["duration_ms"]/1000,d["total_cost_usd"])
        return (*r,h,n,subprocess.run(["npm","test"],cwd=root,capture_output=True).returncode==0)
m,k=sys.argv[1],int(sys.argv[2])
def arm(p):
    with ThreadPoolExecutor(4) as x: R=list(x.map(one,[(q,p,m) for q in Q]*k))
    print(m,'lapse' if p else 'none','sec %.1f cost %.4f hints %d nudges %d tests pass %d/%d'%(statistics.median(r[0] for r in R),sum(r[1] for r in R)/len(R),*(sum(r[i] for r in R) for i in (2,3,4)),len(R)),flush=True)
with ThreadPoolExecutor(2) as x: list(x.map(arm,(None,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
