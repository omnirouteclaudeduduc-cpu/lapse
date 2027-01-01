"""The same question as effect.py on a project in Python and JavaScript. Usage: effect_mixed.py <model> <repeats> - <plugin folder>..."""
import sys,os,json,subprocess,tempfile,statistics
from concurrent.futures import ThreadPoolExecutor
F={'api/pytest.ini':'[pytest]\n','api/orders.py':"def order(lines):\n    return {'total': sum(q * p for q, p in lines), 'count': len(lines)}\n\n\ndef label(o):\n    return f\"{o['count']} items\"\n",
'api/test_orders.py':"from orders import label, order\n\n\ndef test_label():\n    assert label(order([(1, 2)])) == '1 items'\n",
'web/package.json':'{"name":"web","type":"module","scripts":{"test":"node --test"}}\n',
'web/src/cart.js':"import { fields } from './fields.js';\n\nexport const line = (o) => `${o[fields.sum]} EUR for ${o.count}`;\n",
'web/src/fields.js':"export const fields = { sum: 'total', size: 'count' };\n",
'web/src/mail.js':"import { fields } from './fields.js';\n\nexport const subject = (o) => `Order of ${o[fields['su' + 'm']]} EUR`;\n",
'web/test/cart.test.js':"import test from 'node:test';\nimport assert from 'node:assert';\nimport { readFileSync } from 'node:fs';\nimport { line } from '../src/cart.js';\nimport { subject } from '../src/mail.js';\n\ntest('cart', () => {\n  const o = JSON.parse(readFileSync(new URL('./order.json', import.meta.url)));\n  assert.equal(line(o), '2 EUR for 1');\n  assert.equal(subject(o), 'Order of 2 EUR');\n});\n",
'web/test/order.json':'{"total": 2, "count": 1}\n'}
Q=["The order returned by api/orders.py must call its sum 'amount' instead of 'total'. Update web/src too.",
"In web/src/fields.js rename the key sum to amount, and in api/orders.py make label say 'item' without s when there is one.",
"In api/orders.py, rename count to size in the returned order, and use it in web/src."]
def one(a):
    q,plug,m=a
    with tempfile.TemporaryDirectory(dir=os.path.expanduser('~')) as root:
        for n,t in F.items():
            os.makedirs(os.path.dirname(f'{root}/{n}'),exist_ok=True);open(f'{root}/{n}','w').write(t)
        c=["claude","-p",q,"--output-format","stream-json","--verbose","--include-hook-events","--model",m,"--setting-sources","","--allowedTools","Edit,Write,Read,Glob,Grep,Bash"]+(["--plugin-dir",plug] if plug else [])
        out=subprocess.run(c,cwd=root,stdin=subprocess.DEVNULL,capture_output=True,text=True,env={**os.environ,"LAPSE_PYTHON":sys.executable},timeout=300).stdout
        py=js=n=0
        for l in out.splitlines():
            d=json.loads(l)
            if d.get("subtype")=="hook_response": n+="lapse: before you" in l
            if d["type"]=="assistant":
                for p in d["message"]["content"]:
                    if p["type"]=="tool_use" and p["name"]=="Bash":
                        x=p["input"].get("command","");py|="pytest" in x;js|="npm test" in x or "--test" in x or "npm --prefix" in x or "npm run" in x
            if d["type"]=="result": r=(d["duration_ms"]/1000,d["total_cost_usd"])
        ok=subprocess.run([sys.executable,"-m","pytest","-q"],cwd=root+'/api',capture_output=True).returncode==0 and subprocess.run(["npm","test"],cwd=root+'/web',capture_output=True).returncode==0
        return (*r,n,py,js,py and js,ok)
if __name__=='__main__':
    m,k=sys.argv[1],int(sys.argv[2])
    def arm(p):
        with ThreadPoolExecutor(4) as x: R=list(x.map(one,[(q,p,m) for q in Q]*k))
        print(m,p,'sec %.1f cost %.4f nudges %d ranpy %d ranjs %d both %d pass %d/%d'%(statistics.median(r[0] for r in R),sum(r[1] for r in R)/len(R),*(sum(r[i] for r in R) for i in range(2,7)),len(R)),flush=True)
    with ThreadPoolExecutor(3) as x: list(x.map(arm,[None if a=='-' else a for a in sys.argv[3:]]))
