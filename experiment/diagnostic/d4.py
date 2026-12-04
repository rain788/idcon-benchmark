"""D4/D5 runs on the D2 machine (design records: results/pvldb/design_d4.json, design_d5.json).

    python d4.py probe                 # one-role probe per host: new methods; D2 methods on IdCon-IFC hosts
    python d4.py run A                 # 2 s: new methods on every suite; every D2 method on IdCon-IFC
    python d4.py pairs                 # pass-B pairs from pass A
    python d4.py run B                 # 10 s reruns of the unanswered pass-B pairs
    python d4.py var R1 | var R2       # two more repeats of LAD, CP-SAT, SAT (2 s) on HPRD, HPRD-X, Cite
    python d4.py sunluo                # the D3 matcher on IdCon-Hard plain tasks and on IdCon-IFC
Every command resumes from its records and stops before starting a run that could not
finish within --seconds (the VM ends every process when a shell call returns).  Runs are
grouped by host (hosts and tasks in a seeded random order, methods in a seeded random order
per task); one process; nothing else runs.  Database servers and the host load are prepared
before a run's timer starts; their load time is recorded with the run.
"""
import argparse, json, random, statistics, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(EXP / 'src'))
import single_machine as sm                     # noqa: E402  (wraps the D2 adapters for query records)
import hard_benchmark as hb                     # noqa: E402
import graphdb_baselines as gdb                 # noqa: E402
import sat_incremental                          # noqa: E402
from external_ifc import load_identity          # noqa: E402

OUT = EXP / 'results/pvldb'
SEED = 20261206
SUITES = {'idcon_hard': ['manifest.json', 'manifest_focal.json'], 'idcon_hprd': ['manifest.json'],
          'idcon_hprd_x': ['manifest.json'], 'idcon_cite': ['manifest.json'], 'idcon_ifc': ['manifest.json']}
NEW = ['kuzu_cypher', 'duckdb_sql', 'sat_incremental']
D2_METHODS = sm.METHODS
PASS_B_IFC = sm.PASS_B
DB_SAMPLE_B = 12             # per suite: seeded sample of unanswered database runs rerun at 10 s
VAR_METHODS = ['lad_state', 'whole_cp', 'sat_cadical']
VAR_SUITES = ['idcon_hprd', 'idcon_hprd_x', 'idcon_cite']


def jl(p):
    p = Path(p)
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def tasks(suites=None):
    out = []
    for suite, names in SUITES.items():
        if suites and suite not in suites:
            continue
        for n in names:
            for r in json.loads((EXP / 'data/processed' / suite / n).read_text()):
                out.append(dict(r, suite=suite))
    return out


def host_of(rec):
    if rec['suite'] == 'idcon_hard':
        return rec['group_id']
    if rec['suite'] in ('idcon_cite', 'idcon_ifc'):
        return rec['family']
    return 'hprd'


class Hook:
    def begin(self):
        q = dict(t0=time.perf_counter() - sm.CUR['t0'])
        if sm.CUR['queries'] is not None:
            sm.CUR['queries'].append(q)
        self.q = q

    def end(self, status):
        self.q['status'] = status
        self.q['t1'] = time.perf_counter() - sm.CUR['t0']


def call(method, identity, tables, base, budget):
    if method not in NEW:
        return sm.call(method, identity, tables, base, budget) + (None,)
    load = None
    if method in ('kuzu_cypher', 'duckdb_sql'):
        try:
            load = gdb.prepare(method, identity)          # outside the timer
        except Exception as exc:                          # noqa: BLE001
            return (dict(label='UNKNOWN', reason='runtime_error', certificate=False, mappings=[],
                         detail=f'server: {exc}'[:300]), 0.0, [], [], None)
    sm.CUR['queries'], sm.CUR['proc'] = [], []
    sm.CUR['t0'] = time.perf_counter()
    try:
        if method == 'sat_incremental':
            ans = sat_incremental.diagnose_tables(identity, tables, base, budget, query_hook=Hook())
        else:
            ans = gdb.diagnose_tables(method, identity, tables, base, budget, hook=Hook())
    except Exception as exc:                              # noqa: BLE001
        ans = dict(label='UNKNOWN', reason='runtime_error', certificate=False, mappings=[],
                   detail=f'{type(exc).__name__}: {exc}'[:300])
    elapsed = time.perf_counter() - sm.CUR['t0']
    if elapsed > budget:
        ans.update(label='UNKNOWN', reason='deadline_overrun', certificate=False)
    q = sm.CUR['queries']
    sm.CUR['queries'] = sm.CUR['proc'] = None
    return ans, elapsed, q, [], load


def stop_phase(method, outcome, queries):
    if method in NEW:
        if outcome != 'NO_ANSWER':
            return None
        if not queries:
            return 'setup'
        done = sum(q.get('status') in ('sat', 'unsat') for q in queries)
        if done == len(queries):
            return 'after'
        return 'existence' if done == 0 else 'counterexample'
    return sm.stop_phase(method, outcome, queries)


def schedule(seed, suites=None):
    by = {}
    for rec in tasks(suites):
        by.setdefault(host_of(rec), []).append(rec)
    hosts = sorted(by)
    random.Random(seed).shuffle(hosts)
    out = []
    for h in hosts:
        recs = sorted(by[h], key=lambda r: r['task_id'])
        random.Random(f'{seed}{h}').shuffle(recs)
        out += recs
    return out


def write(stream, rec, m, phase, budget, ans, el, q, p, load):
    o = hb.outcome(ans)
    stream.write(json.dumps(dict(
        suite=rec['suite'], task_id=rec['task_id'], group_id=rec['group_id'], scenario=rec['scenario'],
        method=m, phase=phase, budget=budget, seconds=el, outcome=o, certified=hb.certified(ans),
        reason=ans.get('reason'), detail=ans.get('detail'), mappings=ans.get('mappings'), queries=q, proc=p,
        stop=stop_phase(m, o, q), load=load)) + '\n')
    stream.flush()


def run_pass(phase, seconds):
    budget = {'A': 2.0, 'B': 10.0, 'R1': 2.0, 'R2': 2.0}[phase]
    out = OUT / f'd4_runs.{phase}.jsonl'
    done = {(r['task_id'], r['method']) for r in jl(out)}
    if phase == 'B':
        pairs = {tuple(x) for x in json.loads((OUT / 'd4_pairs_B.json').read_text())}
    stop = time.perf_counter() + seconds
    suites = VAR_SUITES if phase in ('R1', 'R2') else None
    n_new = 0
    with out.open('a') as stream:
        last_host = None
        for rec in schedule(SEED + {'A': 0, 'B': 1, 'R1': 2, 'R2': 3}[phase], suites):
            if phase in ('R1', 'R2'):
                ms = VAR_METHODS
            elif phase == 'A':
                ms = NEW + (D2_METHODS if rec['suite'] == 'idcon_ifc' else [])
            else:
                ms = [m for m in NEW + D2_METHODS if (rec['task_id'], m) in pairs]
            ms = [m for m in ms if (rec['task_id'], m) not in done]
            if not ms:
                continue
            h = host_of(rec)
            if h != last_host:
                gdb.shutdown(); last_host = h
            identity = load_identity(rec['identity_file'])
            obs = json.loads((EXP / rec['tables_file']).read_text())
            tables = {int(r): v for r, v in obs['role_states'].items()}
            random.Random(f"{SEED}{phase}{rec['task_id']}").shuffle(ms)
            for m in ms:
                if time.perf_counter() + budget + 6.0 > stop:
                    gdb.shutdown()
                    print('chunk end', phase, 'new runs', n_new, flush=True)
                    return False
                ans, el, q, p, load = call(m, identity, tables, obs['global_state'], budget)
                write(stream, rec, m, phase, budget, ans, el, q, p, load)
                n_new += 1
    gdb.shutdown()
    (OUT / f'd4_{phase}.done').write_text('done')
    print('pass complete', phase, 'new runs', n_new, flush=True)
    return True


def pairs():
    rows = jl(OUT / 'd4_runs.A.jsonl')
    out = set()
    db = {}
    for r in rows:
        if r['outcome'] != 'NO_ANSWER':
            continue
        if r['method'] == 'sat_incremental' or (r['suite'] == 'idcon_ifc' and r['method'] in PASS_B_IFC):
            out.add((r['task_id'], r['method']))
        elif r['method'] in ('kuzu_cypher', 'duckdb_sql') and r['reason'] in ('budget', 'deadline_overrun'):
            db.setdefault((r['suite'], r['method']), []).append(r['task_id'])
    for (suite, m), ids in sorted(db.items()):
        ids = sorted(ids)
        random.Random(f'{SEED}{suite}{m}').shuffle(ids)
        out.update((t, m) for t in ids[:DB_SAMPLE_B])
    (OUT / 'd4_pairs_B.json').write_text(json.dumps(sorted(out)))
    print('pairs B', len(out))


def probe(seconds):
    out = OUT / 'd4_probe.jsonl'
    done = {(r['host'], r['method']) for r in jl(out)}
    stop = time.perf_counter() + seconds
    reps = {}
    for rec in tasks():
        reps.setdefault(host_of(rec), rec)
    with out.open('a') as stream:
        for host, rec in sorted(reps.items()):
            identity = load_identity(rec['identity_file'])
            one = dict(identity, role_count=1, role_edges=[], role_domains={}, registered_positions={})
            ms = NEW + ((sm.TWO_QUERY + ['first_match']) if rec['suite'] == 'idcon_ifc' else [])
            for m in ms:
                if (host, m) in done:
                    continue
                if time.perf_counter() + 40 > stop:
                    gdb.shutdown(); return False
                vals = []
                for _ in range(3):
                    ans, el, q, p, load = call(m, one, {}, 0, 10.0)
                    vals.append(dict(seconds=el, queries=len(q), proc=sum(p), outcome=hb.outcome(ans), load=load))
                stream.write(json.dumps(dict(host=host, suite=rec['suite'], method=m, reps=vals,
                                             median=statistics.median(v['seconds'] for v in vals))) + '\n')
                stream.flush()
            gdb.shutdown()
    (OUT / 'd4_probe.done').write_text('done')
    return True


def sunluo(seconds):
    import ablation
    out = OUT / 'd4_sunluo.jsonl'
    done = {(r['task_id'], r['mode'], r['prop']) for r in jl(out)}
    stop = time.perf_counter() + seconds
    arms_ifc = ablation.ARMS
    arms_hard = [('percall', 1)]
    residents = {}
    recs = [r for r in schedule(SEED + 7, ['idcon_hard', 'idcon_ifc'])
            if r['suite'] == 'idcon_ifc' or r['variant'] == 'plain']
    with out.open('a') as stream:
        for rec in recs:
            arms = [a for a in (arms_ifc if rec['suite'] == 'idcon_ifc' else arms_hard)
                    if (rec['task_id'], a[0], a[1]) not in done]
            if not arms:
                continue
            identity = load_identity(rec['identity_file'])
            obs = json.loads((EXP / rec['tables_file']).read_text())
            tables = {int(r): v for r, v in obs['role_states'].items()}
            path = ablation.host_file(identity, host_of(rec))
            random.Random(f"{SEED}sl{rec['task_id']}").shuffle(arms)
            for mode, prop in arms:
                if time.perf_counter() + ablation.BUDGET + 3 > stop:
                    for r in residents.values():
                        r.p.kill()
                    return False
                fresh = mode == 'resident' and (path not in residents or residents[path].p.poll() is not None)
                if fresh:
                    for r in residents.values():
                        r.p.kill()
                    residents.clear()
                    residents[path] = ablation.Resident(path)
                o, total, qs, maps = ablation.diagnose(identity, tables, obs['global_state'], mode, prop, path, residents)
                row = dict(suite=rec['suite'], task_id=rec['task_id'], group_id=rec['group_id'], host=host_of(rec),
                           scenario=rec['scenario'], mode=mode, prop=prop, outcome=o, total=total, queries=qs,
                           mappings=maps, replay=[ablation.replay(identity, y) for y in maps])
                if fresh:
                    row['host_load'] = residents[path].load_s
                stream.write(json.dumps(row) + '\n'); stream.flush()
    for r in residents.values():
        r.p.kill()
    (OUT / 'd4_sunluo.done').write_text('done')
    return True


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['run', 'probe', 'pairs', 'var', 'sunluo'])
    ap.add_argument('phase', nargs='?', default='A')
    ap.add_argument('--seconds', type=float, default=160)
    a = ap.parse_args()
    if a.cmd == 'run':
        ok = run_pass(a.phase, a.seconds)
    elif a.cmd == 'var':
        ok = run_pass(a.phase, a.seconds)
    elif a.cmd == 'probe':
        ok = probe(a.seconds)
    elif a.cmd == 'sunluo':
        ok = sunluo(a.seconds)
    else:
        pairs(); ok = True
    sys.exit(0 if ok else 3)
