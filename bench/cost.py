"""What lapse costs per session, request by request. Usage: cost.py <model> <repeats> none|lapse..."""
import sys,os,json,subprocess,tempfile,statistics as st
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from concurrent.futures import ThreadPoolExecutor
import effect as e
T=list(e.TASKS.items())
def one(a):
    k,plug,m=a
    with tempfile.TemporaryDirectory(dir=os.path.expanduser('~')) as root:
        for n,t in e.FILES.items():
            os.makedirs(os.path.dirname(f'{root}/{n}') or root,exist_ok=True);open(f'{root}/{n}','w').write(t)
        q=T[k][0] if k>=0 else "Say hi."
        c=["claude","-p",q,"--output-format","stream-json","--verbose","--include-hook-events","--model",m,"--setting-sources","","--allowedTools",e.ALLOWED]+(["--plugin-dir",plug] if plug else [])
        out=subprocess.run(c,cwd=root,stdin=subprocess.DEVNULL,capture_output=True,text=True,env={**os.environ,"LAPSE_PYTHON":sys.executable},timeout=300).stdout
        first=None;ids=set();tests=0
        for l in out.splitlines():
            d=json.loads(l)
            if d["type"]=="assistant":
                u=d["message"]["usage"];ids.add(d["message"]["id"])
                if not first: first=u
                tests+=sum(p["type"]=="tool_use" and "pytest" in str(p["input"].get("command")) for p in d["message"]["content"])
            if d["type"]=="result": r=d
        u=r["usage"]
        ok=k<0 or subprocess.run([sys.executable,"-c",e.RENDER+T[k][1]],cwd=root,capture_output=True).returncode==0
        f=first["input_tokens"]+first["cache_creation_input_tokens"]+first["cache_read_input_tokens"]
        return dict(cost=r["total_cost_usd"],sec=r["duration_ms"]/1000,calls=len(ids),tests=tests,first=f,write=u["cache_creation_input_tokens"],read=u["cache_read_input_tokens"],inp=u["input_tokens"],out=u["output_tokens"],ok=ok,models=len(r.get("modelUsage",{})))
m,n=sys.argv[1],int(sys.argv[2])
def arm(a):
    plug=None if a=='none' else ROOT
    jobs=[(k,plug,m) for k in range(6)]*n
    with ThreadPoolExecutor(5) as x: R=list(x.map(one,jobs))
    return a,[(j[0],r) for j,r in zip(jobs,R)]
with ThreadPoolExecutor(3) as x: res=list(x.map(arm,sys.argv[3:]))
for a,R in res:
    print(m,a.ljust(6),'cost %.5f sec %.1f calls %.1f out %d ok %d/%d'%(st.mean(r['cost'] for _,r in R),st.mean(r['sec'] for _,r in R),st.mean(r['calls'] for _,r in R),st.mean(r['out'] for _,r in R),sum(r['ok'] for _,r in R),len(R)),'| per task',' '.join('%.4f(%d)'%(st.mean(r['cost'] for k,r in R if k==t),sum(r['ok'] for k,r in R if k==t)) for t in range(6)))
