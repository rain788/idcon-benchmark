"""Single-worker full IFC-L crossover. All six forms per room and rule."""
from control_common import *
from collections import defaultdict
from importlib.metadata import version
import d6 as d
import seeded

FORMS=['kuzu_cypher','kuzu_pruned','kuzu_seeded','duckdb_sql','duckdb_pruned','duckdb_seeded']

def run():
    start('db',['diagnostic/d6.py','src/graphdb_d6.py','src/duckdb_baseline.py','src/kuzu_baseline.py'])
    log(amendment=sha(OUT/'amendment_db.json'),seeded=sha(Path(seeded.__file__)),
        packages={k:version(k) for k in ('kuzu','duckdb')})
    d.SERVER=[]
    seeded.enable()
    out=Records('db')
    items=tasks('ifc_l')
    hosts=defaultdict(list)
    for t in items:
        hosts[t['family']].append(t)
    for k,block in sorted(hosts.items()):
        try:
            for t in block:
                methods=list(FORMS)
                random.Random(str(SEED)+t['task_id']).shuffle(methods)
                args=inputs(t)
                for m in methods:
                    if (t['task_id'],m) in out.done:
                        continue
                    ans,elapsed,qs,proc,load,engine=d.call(m,*args,B)
                    if str(ans.get('detail','')).startswith('server:'):
                        raise RuntimeError(ans['detail'])
                    ok=bool(d.hb.certified(ans) and elapsed<=B)
                    out.add(t,m,seconds=elapsed,budget=B,queries=qs,load=load,
                            outcome=d.outcome(ans) if ok else 'NO_ANSWER',certified=ok,
                            reason=ans.get('reason'),detail=ans.get('detail'),mappings=ans.get('mappings') or [])
        finally:
            d.shutdown()
    assert len(out.done)==len(items)*len(FORMS)
    log(batch='db',records=len(out.done))

if __name__=='__main__':
    run()
