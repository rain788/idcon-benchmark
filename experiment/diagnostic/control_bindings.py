"""Enumerate the door and neighbour choices from the original IFC files only."""
import hashlib, json
from pathlib import Path
from collections import defaultdict

ROOT=Path(__file__).resolve().parents[1]
DIR=ROOT/'data/processed/idcon_ifc'
OUT=ROOT/'results/pvldb/controls'
def read(p):
    return json.loads(p.read_text(encoding='utf8'))

def generate():
    for rel,h in read(DIR/'input_hashes.json').items():
        assert hashlib.sha256((ROOT/rel).read_bytes()).hexdigest()==h,rel
    manifest=read(DIR/'manifest.json')
    for name,rule in [('clinic','alarm_zone'),('duplex','door_width')]:
        host=read(DIR/f'hosts/{name}.json')
        keys=[x['gid'] for x in host['info']]
        assert len(set(keys))==len(keys)
        adj=defaultdict(set)
        for a,b in host['candidate_edges']:
            adj[a].add(b)
            adj[b].add(a)
        for row in manifest:
            if row['scenario']!=rule or row['family']!='ifc_'+name:
                continue
            q=read(ROOT/row['identity_file'])
            assert Path(q['host_file']).stem==name
            assert q['role_count']==3 and not q.get('registered_positions')
            assert {(a,b,l) for a,b,l,_ in q['role_edges']}=={(0,1,None),(1,2,None)}
            a=row['params']['anchor']
            dom=q['role_domains']
            assert dom['0']==[a]
            by_door={d:(adj[d]&set(dom['2']))-{a,d} for d in adj[a]&set(dom['1']) if d!=a}
            pairs=sorted(((d,v) for d,ns in by_door.items() for v in ns),key=lambda t:(keys[t[0]],keys[t[1]]))
            ns={v for _,v in pairs}
            choices=[]
            if name=='clinic':
                obs=read(ROOT/row['tables_file'])
                assert obs['global_state']==0 and set(obs['role_states'])=={'2'}
                values=obs['role_states']['2']
                assert all(values[v] in (0,2) for v in ns)
                def support(nodes,masked=None):
                    return ''.join(sorted({'SUV'[values[v]] if v!=masked else 'U' for v in nodes}))
            for d,v in pairs:
                arm=dict(door=d,neighbour=v,targets=len(by_door[d]))
                if name=='clinic':
                    arm.update(fixed=support(by_door[d]),masked=support(ns,v),
                               restored=support(ns),chosen_state=support({v}))
                choices.append(arm)
            yield dict(model=name,task_id=row['task_id'],group_id=row['group_id'],choices=choices)

if __name__=='__main__':
    p=OUT/'bindings.jsonl'
    data=''.join(json.dumps(v,sort_keys=True)+'\n' for v in generate()).encode()
    if p.exists():
        assert data==p.read_bytes()
    else:
        with p.open('xb') as f:
            f.write(data)
    print('Reproducible choice sets:',data.count(b'\n'),hashlib.sha256(data).hexdigest())
