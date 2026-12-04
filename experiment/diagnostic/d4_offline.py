"""D4/D5 analyses that do not time anything (design records: results/pvldb/design_d4.json, design_d5.json).

    python d4_offline.py hom [--seconds S]       # labels under homomorphic semantics (60 s per task)
    python d4_offline.py memory [--seconds S]    # D2 memory failures rerun on a machine with more memory
    python d4_offline.py ifccheck                # sample file for independent/idcheck.py on every IdCon-IFC task

hom: IdCon-HPRD, -HPRD-X, -Cite and -IFC; sat_incremental.hom_labels (no injectivity, no degree
bound), every witness replayed without the injectivity condition; written to d4_hom.jsonl.
memory: every D2 run (pass A or B) that ended as a memory failure after the D2-D retry is run
again, at its own budget, on the second machine named in the record (more memory, another
CPU); a sensitivity analysis, never merged into the single-machine tables.
"""
import argparse, json, os, platform, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(EXP / 'src'))
OUT = EXP / 'results/pvldb'


def jl(p):
    p = Path(p)
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def hom(seconds):
    import sat_incremental
    from external_ifc import load_identity
    out = OUT / 'd4_hom.jsonl'
    done = {r['task_id'] for r in jl(out)}
    stop = time.time() + seconds
    with out.open('a') as f:
        for suite in ('idcon_hprd', 'idcon_hprd_x', 'idcon_cite', 'idcon_ifc'):
            for rec in json.loads((EXP / 'data/processed' / suite / 'manifest.json').read_text()):
                if rec['task_id'] in done:
                    continue
                if time.time() + 65 > stop:
                    return False
                identity = load_identity(rec['identity_file'])
                obs = json.loads((EXP / rec['tables_file']).read_text())
                tables = {int(r): v for r, v in obs['role_states'].items()}
                res = sat_incremental.hom_labels(identity, tables, int(obs['global_state']), 60.0)
                f.write(json.dumps(dict(suite=suite, task_id=rec['task_id'], group_id=rec['group_id'],
                                        scenario=rec['scenario'], **res)) + '\n'); f.flush()
    return True


def machine():
    mem = None
    try:
        mem = int([l for l in open('/proc/meminfo') if l.startswith('MemTotal')][0].split()[1]) // 1024
    except Exception:
        pass
    cpu = next((l.split(':', 1)[1].strip() for l in open('/proc/cpuinfo') if l.startswith('model name')), None)
    return dict(cpu=cpu, vcpus=os.cpu_count(), mem_mb=mem, python=platform.python_version())


def memory(seconds):
    import single_machine as sm
    import hard_benchmark as hb
    rows = jl(OUT / 'd2_runs.A.w0.jsonl') + jl(OUT / 'd2_runs.B.w0.jsonl')
    retry = {(r['phase'], r['task_id'], r['method']): r for r in jl(OUT / 'd2_retry.jsonl')}
    failed = []
    for r in rows:
        k = (r['phase'], r['task_id'], r['method'])
        if r['reason'] == 'runtime_error' and not (k in retry and retry[k]['reason'] != 'runtime_error'):
            failed.append(r)
    man = {}
    for suite in ('idcon_hard', 'idcon_hprd', 'idcon_hprd_x', 'idcon_cite'):
        for n in ('manifest.json', 'manifest_focal.json'):
            p = EXP / 'data/processed' / suite / n
            if p.exists():
                man.update({x['task_id']: x for x in json.loads(p.read_text())})
    out = OUT / 'd4_memory.jsonl'
    done = {(r['phase'], r['task_id'], r['method']) for r in jl(out)}
    stop = time.time() + seconds
    info = machine()
    with out.open('a') as f:
        for r in sorted(failed, key=lambda r: (r['phase'], r['task_id'], r['method'])):
            k = (r['phase'], r['task_id'], r['method'])
            if k in done:
                continue
            if time.time() + r['budget'] + 5 > stop:
                return False
            rec = man[r['task_id']]
            identity = json.loads((EXP / rec['identity_file']).read_text())
            obs = json.loads((EXP / rec['tables_file']).read_text())
            tables = {int(x): v for x, v in obs['role_states'].items()}
            ans, el, q, p = sm.call(r['method'], identity, tables, obs['global_state'], r['budget'])
            f.write(json.dumps(dict(phase=r['phase'], suite=r['suite'], task_id=r['task_id'], group_id=r['group_id'],
                                    method=r['method'], budget=r['budget'], seconds=el, outcome=hb.outcome(ans),
                                    certified=hb.certified(ans), reason=ans.get('reason'),
                                    detail=(ans.get('detail') or '')[:200], mappings=ans.get('mappings'),
                                    machine=info)) + '\n'); f.flush()
    return True


def ifccheck():
    man = json.loads((EXP / 'data/processed/idcon_ifc/manifest.json').read_text())
    sample = [dict(task_id=r['task_id'], identity_file=r['identity_file'], tables_file=r['tables_file']) for r in man]
    (OUT / 'd5_idcheck_sample.json').write_text(json.dumps(sample))
    print(len(sample))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['hom', 'memory', 'ifccheck'])
    ap.add_argument('--seconds', type=float, default=10 ** 9)
    a = ap.parse_args()
    ok = {'hom': lambda: hom(a.seconds), 'memory': lambda: memory(a.seconds), 'ifccheck': lambda: (ifccheck(), True)[1]}[a.cmd]()
    sys.exit(0 if ok else 3)
