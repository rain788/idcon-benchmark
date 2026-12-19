"""Offline integrity check and two control contrasts, using Python's standard library."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / 'experiment'
PV = EXP / 'results/pvldb'
PAPER = ROOT / 'paper/pvldb'
LOCKS = (EXP / 'results/records_sha256.json', PV / 'paired/sha256.json', PV / 'controls/sha256.json')


def read(p):
    return json.loads(p.read_text(encoding='utf-8'))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify_files():
    """Lock the exact three indexes as well as their contents. Refuse partial checkouts."""
    index = read(ROOT / 'tools/release_index.json')
    expected = {}
    for path in LOCKS:
        rel = path.relative_to(ROOT).as_posix()
        require(sha256(path.read_bytes()).hexdigest() == index[rel], 'Changed index: ' + rel)
        entries = read(path)
        for name, digest in entries.items():
            f = (EXP / name).resolve()
            require(EXP in f.parents and expected.setdefault(f, digest) == digest, name)
        print(rel, len(entries))
    for path, digest in expected.items():
        require(sha256(path.read_bytes()).hexdigest() == digest, 'Hash mismatch: ' + str(path))
    for f in ('IdCon_PVLDB.tex', 'IdCon_PVLDB_extended.tex', 'IdCon_PVLDB.pdf',
              'IdCon_PVLDB_extended.pdf', 'fig1_task.tex', 'figures/fig1_task.pdf', 'figures/fig1_task.svg',
              'results_macros_r3.tex','results_macros_paired.tex','results_macros_controls.tex',
              'tables/dbcontrol.tex','tables/glasgowcontrol.tex','tables/routecontrol.tex'):
        require((PAPER / f).is_file(), 'Missing paper asset: ' + f)
    print(len(expected), 'unique paths verified')
    verify_public_labels()


def verify_public_labels():
    """Verify the HPRD-H references using the original canonical JSON-lines format."""
    folder = EXP / 'data/processed/idcon_hprd_h'
    commitment = read(folder / 'reference_commitment.json')
    refs = {}
    for worker in (0, 1):
        path = EXP / f'data/protected/idcon_hprd_h/references.w{worker}.jsonl'
        for line in path.read_text(encoding='utf-8').splitlines():
            r = json.loads(line)
            tid = r['task_id']
            require(tid not in refs, 'Duplicate HPRD-H reference: ' + tid)
            refs[tid] = {key: r[key] for key in ('complete', 'label', 'task_id')}
    require(set(refs) == {t['task_id'] for t in read(folder / 'manifest.json')}
            and len(refs) == commitment['tasks'], 'HPRD-H coverage mismatch')
    canonical = ''.join(json.dumps(refs[k], sort_keys=True) + '\n' for k in sorted(refs))
    require(sha256(canonical.encode()).hexdigest() == commitment['sha256'],
            'HPRD-H references differ from the published commitment')
    print(len(refs), 'HPRD-H references match the published commitment')


def records(stem):
    arms = defaultdict(dict)
    with (PV / 'controls' / (stem + '.jsonl')).open(encoding='utf-8') as rows:
        for line in rows:
            r = json.loads(line)
            arm, tid = arms[r['method']], r['task_id']
            require(tid not in arm, 'Duplicate trial: ' + tid)
            require(not r['certified'] or r['seconds'] <= r['budget'], 'Late trial: ' + tid)
            arm[tid] = r
    return arms


def contrasts():
    saved = read(PAPER / 'analysis_summary_controls.json')
    g = records('glasgow')
    a, b = g['eager_repeat'], g['eager_stream']
    require(a.keys() == b.keys() and a, 'Unpaired HPRD rows')
    def mapped(arm):
        return {t for t,r in arm.items() if r['queries'] and
                r['queries'][0].get('decoded') is not None and r['queries'][0]['decoded'] <= r['budget']}
    common = mapped(a) & mapped(b)
    stats = dict(shared=len(common), same_map=sum(a[t]['first_map']==b[t]['first_map'] for t in common),
                 stream_wins=sum(b[t]['certified'] and not a[t]['certified'] for t in common),
                 repeated_wins=sum(a[t]['certified'] and not b[t]['certified'] for t in common))
    require(all(saved['glasgow']['eager_pairs'][k] == v for k,v in stats.items()), 'HPRD contrast mismatch')
    print('HPRD eager, shared first-map subset:', stats)
    db = records('db')
    for key, default in [('kuzu', 'cypher'), ('duckdb', 'sql')]:
        values = []
        for mode in (default, 'pruned', 'seeded'):
            name = key + '_' + mode
            arm = db[name]
            n = sum(r['certified'] for r in arm.values())
            require(arm.keys() == db['kuzu_cypher'].keys() and len(arm) == saved['db'][name]['n']
                    and n == saved['db'][name]['n_done'], 'IFC-L mismatch: ' + name)
            values.append(n)
        print('IFC-L, one worker,', key, 'Full / Pruned / Seeded:', *values)


if __name__ == '__main__':
    verify_files()
    contrasts()
    print('Offline check passed. Run tools/verify.py after input setup for full table and witness checks.')
