"""Measure availability of usable maps on Cite. No reference input."""
from control_common import *
from control_routes import lad, d, inc, patch, now
from collections import defaultdict

def cite_rows():
    folder=Path('data/processed/idcon_cite')
    for f in ('manifest.json','input_hashes.json'):
        assert sha(LOCAL/folder/f)==sha(EXP/folder/f)
    rows=json.loads((EXP/folder/'manifest.json').read_text())
    hashes=json.loads((EXP/folder/'input_hashes.json').read_text())
    for t in rows:
        for key in ('identity_file','tables_file'):
            assert sha(EXP/t[key])==hashes[t['task_id']][key]
    random.Random(SEED).shuffle(rows)
    return rows

def measure(args,m):
    if m=='lad_call':
        return lad(args,m,None)
    ident,obs,base=args
    decoded=[]
    original=inc.decode if m=='sat_incremental' else d.ablation.replay
    def timed(*a,**kw):
        value=original(*a,**kw)
        y=value if m=='sat_incremental' else a[1]
        if y is not None and value is not False:
            state=max([base]+[obs[r][y[r]] for r in obs])
            decoded.append((now()-d.sm.CUR['t0'],list(y),state))
        return value
    with patch.object(inc if m=='sat_incremental' else d.ablation,
                      'decode' if m=='sat_incremental' else 'replay',timed):
        ans,sec,qs,proc,load,eng=d.call(m,*args,B)
    maps=ans.get('mappings') or []
    if qs and qs[0].get('status')=='sat':
        qs[0]['response']=qs[0]['t1']
        if decoded:
            qs[0]['decoded']=decoded[0][0]
            assert maps[0]==decoded[0][1]
    ok=bool(d.hb.certified(ans) and sec<=B)
    return dict(seconds=sec,budget=B,queries=qs,mappings=maps,certified=ok,reason=ans.get('reason'),
                detail=ans.get('detail'),outcome=d.outcome(ans) if ok else 'NO_ANSWER')

if __name__=='__main__':
    start('cite',['diagnostic/d6.py','diagnostic/single_machine.py','src/lad_baseline.py',
          'src/sat_incremental.py','diagnostic/ablation.py','third_party/build/lad2025_timed/lad2025',
          'third_party/build/subgraphmatching/IdConDriver.out','independent/cnf_encoding.py'])
    log(amendment=sha(OUT/'amendment_cite.json'),adapter=sha(HERE/'control_routes.py'))
    out=Records('cite')
    groups=defaultdict(list)
    for t in cite_rows():
        groups[t['family']].append(t)
    for family,block in sorted(groups.items()):
        for t in block:
            args=inputs(t)
            order=['lad_call','sat_incremental','sunluo']
            random.Random(str(SEED)+t['task_id']).shuffle(order)
            for method in order:
                if (t['task_id'],method) not in out.done:
                    out.add(t,method,**measure(args,method))
    assert len(out.done)==576
    log(batch='cite',records=len(out.done))
