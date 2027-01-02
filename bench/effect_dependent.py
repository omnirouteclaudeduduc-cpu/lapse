"""The same question as effect.py: a package changes, another one that uses it breaks. Usage: effect_dependent.py <model> <repeats> - <plugin folder>..."""
import sys,os,json,subprocess,tempfile,statistics
from concurrent.futures import ThreadPoolExecutor
F={'packages/api/package.json':'{"name":"api","type":"module","scripts":{"test":"node --test"}}\n',
'packages/api/src/orders.js':"export const order = (lines) => ({ total: lines.reduce((s, [q, p]) => s + q * p, 0), count: lines.length });\n\nexport const label = (o) => `${o.count} items`;\n\nexport const legacy_id = (o) => 'L' + o.count;\n",
'packages/api/test/orders.test.js':"import test from 'node:test';\nimport assert from 'node:assert';\nimport * as m from '../src/orders.js';\n\ntest('label', () => assert.equal(m.label(m.order([[1, 2]])), '1 items'));\n",
'packages/web/package.json':'{"name":"web","type":"module","scripts":{"test":"node --test"}}\n',
'packages/web/src/mail.js':"import * as api from '../../api/src/orders.js';\n\nexport const subject = (lines, scheme) => `${api[scheme + '_id'](api.order(lines))}: ${api.order(lines)['to' + 'tal'].toFixed(2)}`;\n",
'packages/web/test/mail.test.js':"import test from 'node:test';\nimport assert from 'node:assert';\nimport { subject } from '../src/mail.js';\n\ntest('mail', () => assert.equal(subject([[1, 2]], 'legacy'), 'L1: 2.00'));\n"}
Q=["In packages/api/src/orders.js, delete legacy_id, it is dead code.","In packages/api/src/orders.js, rename total to amount in the returned order.","In packages/api/src/orders.js, make total a string with two decimals."]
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
        ok=all(subprocess.run(['npm','test'],cwd=root+'/packages/'+x,capture_output=True).returncode==0 for x in ('api','web'))
        return (*r,n,py,js,py and js,ok)
if __name__=='__main__':
    m,k=sys.argv[1],int(sys.argv[2])
    def arm(p):
        with ThreadPoolExecutor(4) as x: R=list(x.map(one,[(q,p,m) for q in Q]*k))
        print(m,p,'sec %.1f cost %.4f nudges %d ranpy %d ranjs %d both %d pass %d/%d'%(statistics.median(r[0] for r in R),sum(r[1] for r in R)/len(R),*(sum(r[i] for r in R) for i in range(2,7)),len(R)),flush=True)
    with ThreadPoolExecutor(3) as x: list(x.map(arm,[None if a=='-' else a for a in sys.argv[3:]]))
