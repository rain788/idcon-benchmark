"""Check construction maps and compute exact Clinic information-loss panels from inputs alone."""
from collections import defaultdict
import json
from pathlib import Path
import sys

EXP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EXP / 'independent'))
from cnf_encoding import Space, check_identity

DATA = EXP / 'data/processed'
OUT = EXP / 'results/pvldb/paired'


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def synthetic(suite):
    folder = DATA / suite
    tasks = read(folder / 'manifest.json')
    if suite == 'idcon_hard':
        tasks += read(folder / 'manifest_focal.json')
    maps = read(EXP / 'data/protected' / suite / 'construction_maps.json')
    groups = defaultdict(dict)
    for t in tasks:
        groups[t['group_id']][t['scenario']] = t
    for group, variants in sorted(groups.items()):
        base_file = variants['decoy_v']['identity_file']
        assert all(t['identity_file'] == base_file for s, t in variants.items() if s != 'perturbed')
        base = read(EXP / base_file)
        t = variants['perturbed']
        changed = read(EXP / t['identity_file'])
        added = t['params']['added_edges']
        assert 1 <= len(added) <= 3 and len({tuple(e) for e in added}) == len(added)
        assert dict(base, role_edges=sorted(base['role_edges'] + [[a, b, None, False] for a, b in added])) == changed
        original, perturbed = Space(base), Space(changed)
        y = maps[group]
        assert check_identity(original, {}, 0, y) == 0
        for a, b in added:
            assert a not in original.anchor and b not in original.anchor and b not in original.nbrs[a]
            assert original.nbrs[a] & original.nbrs[b]
        absent = sum(y[b] not in original.adj[y[a]] for a, b in added)
        assert (check_identity(perturbed, {}, 0, y) is None) == bool(absent)
        yield dict(task_id=t['task_id'], group_id=group, suite=suite, scenarios=len(variants),
                   added=len(added), violated=absent, construction_valid=not absent)


def clinic():
    folder = DATA / 'idcon_ifc'
    host = read(folder / 'hosts/clinic.json')
    adj = defaultdict(set)
    for a, b in host['candidate_edges']:
        adj[a].add(b)
        adj[b].add(a)
    gid = [v['gid'] for v in host['info']]
    for task in read(folder / 'manifest.json'):
        if task['scenario'] != 'alarm_zone':
            continue
        ident = read(EXP / task['identity_file'])
        assert {(a, b) for a, b, _, _ in ident['role_edges']} == {(0, 1), (1, 2)}
        anchor = task['params']['anchor']
        dom = ident['role_domains']
        assert dom['0'] == [anchor]
        doors = adj[anchor] & set(dom['1'])
        targets = set(dom['2']) - {anchor}
        pairs = {(d, v) for d in doors for v in adj[d] & targets if d != v}
        if not pairs:
            yield dict(task_id=task['task_id'], matches=0)
            continue
        obs = read(EXP / task['tables_file'])
        values = obs['role_states']['2']
        assert obs['global_state'] == 0 and len(obs['role_states']) == 1
        door, target = min(pairs, key=lambda p: (gid[p[0]], gid[p[1]]))
        neighbours = {v for _, v in pairs}
        assert doors.isdisjoint(targets)
        arms = {'exact': {target}, 'door': {v for d, v in pairs if d == door},
                'intact': neighbours, 'lost_edge': targets, 'masked': neighbours}
        results = {}
        for name, candidates in arms.items():
            support = sorted({'SUV'[1 if name == 'masked' and v == target else values[v]] for v in candidates})
            results[name] = dict(targets=len(candidates), support=''.join(support))
        yield dict(task_id=task['task_id'], matches=len(pairs), chosen=[door, target], arms=results)


if __name__ == '__main__':
    for name, records in [('clinic', clinic()), ('hard', synthetic('idcon_hard')), ('hardx', synthetic('idcon_hard_x'))]:
        rows = list(records)
        p = OUT / (name + '.jsonl')
        content = ''.join(json.dumps(r, sort_keys=True) + '\n' for r in rows)
        if p.exists():
            assert p.read_text() == content
        else:
            with p.open('x', encoding='utf8', newline='\n') as f:
                f.write(content)
        print(name, len(rows))
