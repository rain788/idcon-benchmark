"""References for IdCon-IFC-L by exhaustive enumeration (design record: results/pvldb/design_d6.json).

    python ifc_l_references.py       # writes data/protected/idcon_ifc_l/references.w0.jsonl

Every admissible identity is listed by the plain backtracking enumerator of ifc_references.py
(no benchmark adapter, no solver); every state that occurs is recorded with one witness and
the identities are counted.  A task whose enumeration reaches the cap is complete only if
the states already seen determine its label (U seen, or S and V seen).  The independent CNF check re-derives every task separately.
"""
import json, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import ifc_references as R      # noqa: E402

OUT = ROOT / 'data/protected/idcon_ifc_l'


CAP = 10_000_000


def reference(rec):
    """As ifc_references.reference, with an enumeration cap: a capped enumeration determines the
    label only if the states seen already force UNKNOWN (U seen, or S and V seen)."""
    from external_ifc import load_identity
    identity = load_identity(rec['identity_file'])
    obs = json.loads((ROOT / rec['tables_file']).read_text())
    tables = {int(r): v for r, v in obs['role_states'].items()}
    base = int(obs['global_state'])
    states, witness, n = set(), {}, 0
    for y in R.enumerate_identities(identity, cap=CAP):
        n += 1
        t = max([base] + [tables[r][y[r]] for r in tables])
        if t not in witness:
            witness[t] = y
        states.add(t)
    capped = n >= CAP
    if not states:
        label = 'EMPTY'
    elif states == {0}:
        label = 'SATISFIES'
    elif states == {2}:
        label = 'VIOLATES'
    else:
        label = 'UNKNOWN'
    determined = (not capped) or label == 'UNKNOWN'
    st = {str(s): (dict(status='SAT', engine='enumeration', witness=witness[s]) if s in states
                   else dict(status='UNSAT' if not capped else 'OPEN', engine='enumeration')) for s in (0, 1, 2)}
    return dict(task_id=rec['task_id'], label=label if determined else None, complete=determined,
                capped=capped, states=st, identities=n, forced=states == {0, 2})


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    man = json.loads((ROOT / 'data/processed/idcon_ifc_l/manifest.json').read_text())
    with (OUT / 'references.w0.jsonl').open('w') as f:
        for rec in man:
            t = time.perf_counter()
            ref = reference(rec)
            ref['enumeration_seconds'] = round(time.perf_counter() - t, 3)
            f.write(json.dumps(ref) + '\n'); f.flush()
    print('references', len(man))


if __name__ == '__main__':
    main()
