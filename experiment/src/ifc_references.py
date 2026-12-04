"""References for IdCon-IFC by exhaustive enumeration (design record: results/pvldb/design_d5.json).

    python ifc_references.py          # writes data/protected/idcon_ifc/references.w0.jsonl

The requirement patterns are anchored and have at most five roles, so every admissible
identity can be listed.  A plain backtracking enumerator (no benchmark adapter, no solver)
lists them all, records every state that occurs with one replayed witness per state, and
counts the identities.  The
independent CNF check (independent/idcheck.py) re-derives every task separately.
"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from external_ifc import load_identity  # noqa: E402

OUT = ROOT / 'data/protected/idcon_ifc'
LABEL = {0: 'SATISFIES', 1: 'UNKNOWN', 2: 'VIOLATES'}


def enumerate_identities(identity, cap=10_000_000):
    k = identity['role_count']
    adj = {}
    for u, v in identity['candidate_edges']:
        adj.setdefault(u, set()).add(v); adj.setdefault(v, set()).add(u)
    dom = {int(r): list(d) for r, d in identity['role_domains'].items()}
    nb = {r: set() for r in range(k)}
    for r, s, _, _ in identity['role_edges']:
        nb[r].add(s); nb[s].add(r)
    order, seen = [], set()
    start = min(range(k), key=lambda r: len(dom[r]) if r in dom else 10 ** 9)
    while len(order) < k:                      # connected order from the smallest domain
        cand = [r for r in range(k) if r not in seen and (not order or nb[r] & seen)] or \
               [r for r in range(k) if r not in seen]
        r = start if not order else min(cand, key=lambda r: len(dom[r]) if r in dom else 10 ** 9)
        order.append(r); seen.add(r)
    y = [None] * k
    used = set()
    count = [0]

    def rec(i):
        if count[0] >= cap:
            return
        if i == k:
            count[0] += 1
            yield list(y)
            return
        r = order[i]
        placed = [s for s in nb[r] if y[s] is not None]
        if placed:
            cands = set(adj.get(y[placed[0]], ()))
            for s in placed[1:]:
                cands &= adj.get(y[s], set())
            if r in dom:
                cands &= set(dom[r])
        else:
            cands = set(dom[r]) if r in dom else set(range(len(identity['candidate_xyz'])))
        for u in sorted(cands):
            if u in used:
                continue
            y[r] = u; used.add(u)
            yield from rec(i + 1)
            used.discard(u); y[r] = None
    yield from rec(0)


def reference(rec):
    identity = load_identity(rec['identity_file'])
    obs = json.loads((ROOT / rec['tables_file']).read_text())
    tables = {int(r): v for r, v in obs['role_states'].items()}
    base = int(obs['global_state'])
    states, witness, n = set(), {}, 0
    for y in enumerate_identities(identity):
        n += 1
        t = max([base] + [tables[r][y[r]] for r in tables])
        if t not in witness:
            witness[t] = y
        states.add(t)
    if not states:
        label = 'EMPTY'
    elif states == {0}:
        label = 'SATISFIES'
    elif states == {2}:
        label = 'VIOLATES'
    else:
        label = 'UNKNOWN'
    st = {str(s): (dict(status='SAT', engine='enumeration', witness=witness[s]) if s in states
                   else dict(status='UNSAT', engine='enumeration')) for s in (0, 1, 2)}
    return dict(task_id=rec['task_id'], label=label, complete=True, states=st, identities=n,
                forced=states == {0, 2})


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    man = json.loads((ROOT / 'data/processed/idcon_ifc/manifest.json').read_text())
    with (OUT / 'references.w0.jsonl').open('w') as f:
        for rec in man:
            f.write(json.dumps(reference(rec)) + '\n')
    print('references', len(man))


if __name__ == '__main__':
    main()
