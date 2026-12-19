"""D6-F repair for Phase B:
1. Void and rerun the 144 Neo4j Phase-B runs that failed with ServiceUnavailable (Neo4j had been
   stopped/killed by the D6-E memory exhaustion before Phase B restarted) — run sequentially in one
   client process with Neo4j online so watchdog restarts never collide across workers.
2. Void and rerun the 24 DuckDB Phase-B runs on ifcl_clinic (worker 2) where runs 9..24 anomalously
   returned EMPTY (0.016-8.88 s, not reproducible in isolation) while sharing /tmp/idcon_duckdb_tmp.
"""
import json, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'src'))
import d6                                          # noqa: E402
import hard_benchmark as hb                        # noqa: E402
from external_ifc import load_identity             # noqa: E402

OUT = d6.OUT


def void_and_filter():
    vn = OUT / 'd6_void_B_neo4j'
    vd = OUT / 'd6_void_B_duck'
    vn.mkdir(exist_ok=True); vd.mkdir(exist_ok=True)
    neo_targets, duck_targets = [], []
    for w in range(4):
        p = OUT / f'd6_runs.B.w{w}.jsonl'
        rows = d6.jl(p)
        keep, drop_neo, drop_duck = [], [], []
        for r in rows:
            if r['method'] == 'neo4j_cypher' and r.get('reason') == 'runtime_error' and 'ServiceUnavailable' in (r.get('detail') or ''):
                drop_neo.append(r)
            elif w == 2 and r['method'] == 'duckdb_sql' and 'ifcl_clinic' in r['task_id']:
                drop_duck.append(r)
            else:
                keep.append(r)
        if drop_neo:
            (vn / f'd6_runs.B.w{w}.jsonl').write_text('\n'.join(json.dumps(r) for r in drop_neo) + '\n')
            neo_targets.extend((w, r['task_id']) for r in drop_neo)
        if drop_duck:
            (vd / f'd6_runs.B.w{w}.jsonl').write_text('\n'.join(json.dumps(r) for r in drop_duck) + '\n')
            duck_targets.extend((w, r['task_id']) for r in drop_duck)
        if drop_neo or drop_duck:
            tmp = p.with_suffix('.jsonl.tmp')
            tmp.write_text('\n'.join(json.dumps(r) for r in keep) + '\n')
            tmp.replace(p)
    print(f'voided neo4j={len(neo_targets)}, duck={len(duck_targets)}', flush=True)
    return neo_targets, duck_targets


def run_one(m, rec, worker):
    identity = load_identity(rec['identity_file'])
    obs = json.loads((d6.EXP / rec['tables_file']).read_text())
    tables = {int(r): v for r, v in obs['role_states'].items()}
    ans, el, q, p, load, e = d6.call(m, identity, tables, obs['global_state'], 10.0)
    o = d6.outcome(ans)
    row = dict(
        suite=rec['suite'], task_id=rec['task_id'], group_id=rec['group_id'], scenario=rec['scenario'],
        method=m, phase='B', budget=10.0, seconds=el, outcome=o, certified=hb.certified(ans),
        reason=ans.get('reason'), detail=ans.get('detail'), mappings=ans.get('mappings'), queries=q,
        proc=p, engine=e, engine_info=ans.get('engine_info'), load=load, worker=worker,
        stop=d6.stop_phase(o, q),
    )
    out = OUT / f'd6_runs.B.w{worker}.jsonl'
    with out.open('a') as f:
        f.write(json.dumps(row) + '\n')
        f.flush()
    return o, el, ans.get('reason')


def main():
    T = {r['task_id']: r for r in d6.tasks()}
    neo_targets, duck_targets = void_and_filter()
    # Also ensure any pairs in d6_pairs_B.json for neo4j_cypher or w2 ifcl_clinic duckdb_sql not yet in B are run
    done_by_pair = set()
    for w in range(4):
        for r in d6.jl(OUT / f'd6_runs.B.w{w}.jsonl'):
            done_by_pair.add((r['task_id'], r['method']))

    # Map every B pair to its worker
    hosts = d6.schedule(d6.SEED + sum(map(ord, 'B')), None, False)
    pair_worker = {}
    for w in range(4):
        for _, recs in hosts[w::4]:
            for rec in recs:
                pair_worker[rec['task_id']] = w

    pb = json.loads((OUT / 'd6_pairs_B.json').read_text())
    duck_todo = [(pair_worker[tid], tid) for tid, m in pb
                 if m == 'duckdb_sql' and 'ifcl_clinic' in tid and (tid, m) not in done_by_pair]
    neo_todo = [(pair_worker[tid], tid) for tid, m in pb
                if m == 'neo4j_cypher' and (tid, m) not in done_by_pair]

    print(f'rerun todo: duck={len(duck_todo)}, neo4j={len(neo_todo)}', flush=True)
    if duck_todo:
        d6.shutdown()
        for idx, (w, tid) in enumerate(duck_todo, 1):
            o, el, rsn = run_one('duckdb_sql', T[tid], w)
            print(f'[duck {idx}/{len(duck_todo)}] {tid} -> {o} ({rsn}) {el:.3f}s', flush=True)
        d6.shutdown()

    if neo_todo:
        subprocess.run([sys.executable, str(HERE / 'neo4j_store.py'), 'start'], check=True)
        try:
            for idx, (w, tid) in enumerate(neo_todo, 1):
                o, el, rsn = run_one('neo4j_cypher', T[tid], w)
                if idx % 10 == 0 or o not in ('NO_ANSWER',) or rsn not in ('budget', 'deadline_overrun'):
                    print(f'[neo4j {idx}/{len(neo_todo)}] {tid} -> {o} ({rsn}) {el:.3f}s', flush=True)
        finally:
            subprocess.run([sys.executable, str(HERE / 'neo4j_store.py'), 'stop'], check=False)


if __name__ == '__main__':
    main()
