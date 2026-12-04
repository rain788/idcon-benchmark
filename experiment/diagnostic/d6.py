"""D6: workstation rerun and supplementary experiments (design record: results/pvldb/design_d6.json).

Machine: Intel Core i7-14700KF (8 performance + 12 efficiency cores, 28 threads), 32 GB, Windows 11,
WSL2 Ubuntu 22.04 with 28 logical CPUs and 16 GB; every engine process and library call runs
single-threaded unless a configuration says otherwise; W benchmark workers run side by side, each on
its own share of hosts (hosts in a seeded order, tasks of a host together, methods in a seeded order
per task).  Records: results/pvldb/d6_runs.PHASE.wW.jsonl.

    python d6.py run A  --worker W --workers 4   # 2 s, every main method on every suite
    python d6.py run N                           # 2 s, Neo4j (one resident server)
    python d6.py pairs B && python d6.py run B --worker W --workers 4    # 10 s reruns
    python d6.py pairs C && python d6.py run C --worker W --workers 4    # 60 s reruns
    python d6.py run R1|R2 --worker W --workers 4                        # repeats (2 s)
    python d6.py run DB1 --worker W --workers 4  # database formulations, one thread
    python d6.py run DB4                         # database configurations with four threads (alone)

Every run records, besides the D2/D4 fields, each engine query (start, end, status), the wall time
of every engine process, and the times the engines report themselves: LAD2025 (patched to print
its load, initialisation and search wall times), Glasgow (runtime and search_time), the Sun & Luo
driver (load, filtering, tables, search).  Database servers and the Neo4j store are prepared
before a run's timer starts; for the Sun & Luo matcher the conversion of the host into the
framework's file format is inside the timer of every run.
"""
import argparse, json, os, random, re, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(EXP / 'src'))
os.environ.setdefault('IDCON_STUDY', 'idcon_hard')
import single_machine as sm                     # noqa: E402  (query records for the D2 adapters)
import hard_benchmark as hb                     # noqa: E402
import graphdb_baselines as gdb                 # noqa: E402
import graphdb_d6 as g6                         # noqa: E402
import sat_incremental                          # noqa: E402
import recent_baselines                         # noqa: E402
import ablation                                 # noqa: E402
import lad_baseline, glasgow_baseline            # noqa: E402
from external_ifc import load_identity          # noqa: E402

OUT = Path(os.environ.get('IDCON_D6_OUT', EXP / 'results/pvldb'))
SEED = 20261205
SUITES = {'idcon_hard': ['manifest.json', 'manifest_focal.json'], 'idcon_hard_x': ['manifest.json'],
          'idcon_hprd': ['manifest.json'], 'idcon_hprd_x': ['manifest.json'], 'idcon_cite': ['manifest.json'],
          'idcon_ifc': ['manifest.json'], 'idcon_ifc_l': ['manifest.json']}
D2 = sm.METHODS                                   # LAD, Glasgow, Glasgow-staged, CP-SAT, Trad-CP, first match, Enum-Glasgow, Enum-VF2, ASP, SAT
SERVER = ['kuzu_cypher', 'duckdb_sql']
MAIN = D2 + ['sat_incremental', 'sunluo', 'asdmatch', 'cemr'] + SERVER
RANKED_B = ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp', 'sat_cadical',
            'sat_incremental', 'sunluo', 'asdmatch', 'cemr']
C_METHODS = ['lad_state', 'glasgow_staged', 'whole_cp', 'sat_cadical', 'sat_incremental', 'sunluo']
C_SUITES = ['idcon_hard', 'idcon_hard_x']
R_METHODS = ['lad_state', 'glasgow_staged', 'whole_cp', 'sat_cadical', 'sat_incremental']
R_SUITES = ['idcon_hard', 'idcon_hprd', 'idcon_hprd_x', 'idcon_cite']
DB_SAMPLE_B = 24                                  # per suite and database engine: seeded sample rerun at 10 s
DB1 = ['kuzu_pruned', 'kuzu_seeded', 'duckdb_pruned', 'duckdb_pgq']
DB4 = ['kuzu_4t', 'kuzu_4t_pruned', 'duckdb_4t', 'duckdb_4t_pruned']
NEO = ['neo4j_cypher', 'neo4j_pruned']
DB_SUITES = ['idcon_hprd', 'idcon_hprd_x', 'idcon_cite', 'idcon_ifc_l', 'idcon_hard']   # Hard: one task per ancestor
BUDGET = {'A': 2.0, 'N': 2.0, 'B': 10.0, 'C': 60.0, 'R1': 2.0, 'R2': 2.0, 'DB1': 2.0, 'DB4': 2.0}
LAD_TIMED = EXP / 'third_party/build/lad2025_timed/lad2025'
NO_ANSWER_EXTRA = {'unsupported', 'solver_error'}


# ------------------------------------------------------------ engine-reported times --------
class EngineTimes(sm.TimedSubprocess):
    """TimedSubprocess that also keeps the times an engine prints about itself."""
    def run(self, *a, **k):
        r = None
        try:
            r = super().run(*a, **k)
            return r
        finally:
            if r is not None and CUR.get('engine') is not None and isinstance(r.stdout, str):
                rec = {}
                m = re.search(r'^IDCON_PHASES load_us=(\d+) init_us=(\d+) search_us=(\d+)', r.stdout, re.M)
                if m:
                    rec.update(load_us=int(m[1]), init_us=int(m[2]), search_us=int(m[3]))
                m = re.search(r'^runtime = (\d+)', r.stdout, re.M)
                if m:
                    rec['runtime_ms'] = int(m[1])
                m = re.search(r'^search_time = (\d+)', r.stdout, re.M)
                if m:
                    rec['search_ms'] = int(m[1])
                CUR['engine'].append(rec)


CUR = {'engine': None}
lad_baseline.subprocess = EngineTimes()
glasgow_baseline.subprocess = EngineTimes()
if LAD_TIMED.exists():
    lad_baseline.BINARY = LAD_TIMED
    lad_baseline.diagnose_tables.__defaults__ = tuple(LAD_TIMED if isinstance(d, Path) else d
                                                      for d in lad_baseline.diagnose_tables.__defaults__)


def _wrap_recent():
    orig = recent_baselines.ask

    def wrapped(*a, **k):
        q = dict(t0=time.perf_counter() - sm.CUR['t0'])
        if sm.CUR['queries'] is not None:
            sm.CUR['queries'].append(q)
        try:
            r = orig(*a, **k)
            q['status'] = 'unsat' if r[0] is None else 'sat'
            return r
        except BaseException as e:
            q['status'] = 'stopped:' + type(e).__name__
            raise
        finally:
            q['t1'] = time.perf_counter() - sm.CUR['t0']
    recent_baselines.ask = wrapped


_wrap_recent()


def jl(p):
    p = Path(p)
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def tasks(suites=None):
    out = []
    for suite, names in SUITES.items():
        if suites and suite not in suites:
            continue
        for n in names:
            p = EXP / 'data/processed' / suite / n
            if p.exists():
                for r in json.loads(p.read_text()):
                    out.append(dict(r, suite=suite))
    return out


def host_of(rec):
    if rec['suite'] in ('idcon_hard', 'idcon_hard_x'):
        return rec['suite'] + ':' + rec['group_id']
    if rec['suite'] in ('idcon_cite', 'idcon_ifc', 'idcon_ifc_l'):
        return rec['suite'] + ':' + rec['family']
    return 'hprd'


# ------------------------------------------------------------ Sun & Luo end to end --------
def sunluo(identity, tables, base, budget):
    """GQL+RI+LFTJ matcher with unary domains (D3 driver, propagation on), one process per query,
    host converted to the framework's file format inside the timer of every run."""
    t0 = time.perf_counter(); end = t0 + budget
    if any(l is not None for _, _, l, _ in identity['role_edges']):
        return dict(label='UNKNOWN', reason='unsupported', certificate=False, mappings=[],
                    detail='metric edges are not supported by the driver')
    k = identity['role_count']
    dom = {int(r): list(v) for r, v in identity.get('role_domains', {}).items()}
    try:
        anchors = g6.kb._anchors(identity)
    except ValueError as exc:
        return dict(label='UNKNOWN', reason='identity_binding_unsupported', certificate=False, mappings=[], detail=str(exc))
    for r, u in anchors.items():
        dom[r] = [u] if r not in dom or u in set(dom[r]) else []
    if any(not d for d in dom.values()):
        return dict(label='UNKNOWN', reason='identity_inconsistent', certificate=True, mappings=[])
    qedges = [(r, s) for r, s, _, _ in identity['role_edges']]
    mappings, info = [], []
    with tempfile.TemporaryDirectory(prefix='idcon_sl_', dir='/dev/shm') as tmp:
        path = Path(tmp) / 'host.graph'
        n = len(identity['candidate_xyz'])
        edges = sorted({(min(u, v), max(u, v)) for u, v in identity['candidate_edges'] if u != v})
        deg = [0] * n
        for u, v in edges:
            deg[u] += 1; deg[v] += 1
        path.write_text('\n'.join([f't {n} {len(edges)}'] + [f'v {i} 0 {deg[i]}' for i in range(n)] +
                                  [f'e {u} {v}' for u, v in edges]) + '\n')
        info.append(dict(convert_s=time.perf_counter() - t0))

        def query(restr):
            rest = end - time.perf_counter()
            if rest <= 0:
                raise TimeoutError
            d = dict(dom)
            for r, vals in restr.items():
                d[r] = sorted(set(d[r]) & set(vals)) if r in d else vals
            if any(not v for v in d.values()):
                return None
            q = dict(t0=time.perf_counter() - sm.CUR['t0'])
            if sm.CUR['queries'] is not None:
                sm.CUR['queries'].append(q)
            ans = ablation.percall(path, ablation.query_text(k, qedges, d, rest, 1), rest)
            q['t1'] = time.perf_counter() - sm.CUR['t0']
            if ans is None:
                q['status'] = 'stopped:Killed'; raise TimeoutError
            y = ans.pop('y')
            info.append(ans)
            if ans['status'] == 'TIMEOUT':
                q['status'] = 'stopped:Timeout'; raise TimeoutError
            if ans['status'] == 'UNSAT':
                q['status'] = 'unsat'; return None
            q['status'] = 'sat'
            if not ablation.replay(identity, y):
                raise RuntimeError('invalid witness')
            return y, max([base] + [tables[r][y[r]] for r in tables])
        try:
            first = query({})
            if first is None:
                res = dict(label='UNKNOWN', reason='identity_inconsistent', certificate=True)
            else:
                mappings.append(first[0]); state = first[1]; other = None
                if state == 1:
                    res = dict(label='UNKNOWN', reason='missing_evidence_witness', certificate=True)
                else:
                    if state == 2:
                        other = query({r: [u for u, x in enumerate(v) if x < 2] for r, v in tables.items()})
                    else:
                        for r, values in sorted(tables.items()):
                            possible = [u for u, x in enumerate(values) if x > 0]
                            if possible:
                                other = query({r: possible})
                                if other is not None:
                                    break
                    if other is not None:
                        mappings.append(other[0])
                        res = dict(label='UNKNOWN', reason='conflicting_identity_witnesses', certificate=True)
                    else:
                        res = dict(label=['SATISFIES', 'UNKNOWN', 'VIOLATES'][state], reason='counterexample_excluded',
                                   certificate=True)
        except TimeoutError:
            res = dict(label='UNKNOWN', reason='budget', certificate=False)
        except RuntimeError as exc:
            res = dict(label='UNKNOWN', reason='runtime_error', certificate=False, detail=str(exc))
    res.update(mappings=mappings, engine_info=info)
    return res


# ------------------------------------------------------------ one run ----------------------
class Hook:
    def begin(self):
        q = dict(t0=time.perf_counter() - sm.CUR['t0'])
        if sm.CUR['queries'] is not None:
            sm.CUR['queries'].append(q)
        self.q = q

    def end(self, status):
        self.q['status'] = status
        self.q['t1'] = time.perf_counter() - sm.CUR['t0']


def is_db(m):
    return m in SERVER or m.split('_')[0] in ('kuzu', 'duckdb', 'neo4j')


def prepare(m, identity):
    if m in SERVER:
        return gdb.prepare(m, identity)
    if is_db(m):
        return g6.prepare(m, identity)
    return None


def shutdown():
    gdb.shutdown(); g6.shutdown()


def call(m, identity, tables, base, budget):
    load = None
    if is_db(m):
        try:
            load = prepare(m, identity)
        except Exception as exc:          # noqa: BLE001
            return (dict(label='UNKNOWN', reason='runtime_error', certificate=False, mappings=[],
                         detail=f'server: {exc}'[:300]), 0.0, [], [], None, [])
    sm.CUR['queries'], sm.CUR['proc'], CUR['engine'] = [], [], []
    sm.CUR['t0'] = time.perf_counter()
    try:
        if m in D2:
            ans = hb.dispatch(m, identity, tables, base, budget)
        elif m == 'sat_incremental':
            ans = sat_incremental.diagnose_tables(identity, tables, base, budget, query_hook=Hook())
        elif m == 'sunluo':
            ans = sunluo(identity, tables, base, budget)
        elif m in ('asdmatch', 'cemr'):
            ans = recent_baselines.diagnose_tables(m, identity, tables, base, budget)
        elif m in SERVER:
            ans = gdb.diagnose_tables(m, identity, tables, base, budget, hook=Hook())
        else:
            ans = g6.diagnose_tables(m, identity, tables, base, budget, hook=Hook())
    except Exception as exc:              # noqa: BLE001
        ans = dict(label='UNKNOWN', reason='runtime_error', certificate=False, mappings=[],
                   detail=f'{type(exc).__name__}: {exc}'[:300])
    el = time.perf_counter() - sm.CUR['t0']
    if el > budget:
        ans.update(label='UNKNOWN', reason='deadline_overrun', certificate=False)
    if ans.get('reason') in NO_ANSWER_EXTRA and not ans.get('certificate'):
        ans['label'] = 'NO_ANSWER'
    q, p, e = sm.CUR['queries'], sm.CUR['proc'], CUR['engine']
    sm.CUR['queries'] = sm.CUR['proc'] = None; CUR['engine'] = None
    return ans, el, q, p, load, e


def stop_phase(outcome, queries):
    if outcome != 'NO_ANSWER':
        return None
    if not queries:
        return 'setup'
    done = sum(q.get('status') in ('sat', 'unsat') for q in queries)
    if done == len(queries):
        return 'after'
    return 'existence' if done == 0 else 'counterexample'


def outcome(ans):
    if ans.get('label') == 'NO_ANSWER':
        return 'NO_ANSWER'
    return hb.outcome(ans)


def schedule(seed, suites=None, hard_sample=False):
    by = {}
    for rec in tasks(suites):
        by.setdefault(host_of(rec), []).append(rec)
    if hard_sample:
        for h in [h for h in by if h.startswith('idcon_hard:')]:
            recs = sorted(by[h], key=lambda r: r['task_id'])
            by[h] = [random.Random(f'{seed}{h}').choice(recs)]
    hosts = sorted(by)
    random.Random(seed).shuffle(hosts)
    out = []
    for h in hosts:
        recs = sorted(by[h], key=lambda r: r['task_id'])
        random.Random(f'{seed}{h}').shuffle(recs)
        out.append((h, recs))
    return out


def plan(phase):
    """(suites, methods per task, pair filter, hard sample)."""
    if phase == 'A':
        return None, MAIN, None, False
    if phase == 'N':
        return None, NEO, None, False
    if phase in ('B', 'C'):
        pairs = {tuple(x) for x in json.loads((OUT / f'd6_pairs_{phase}.json').read_text())}
        ms = sorted({m for _, m in pairs})
        return (C_SUITES if phase == 'C' else None), ms, pairs, False
    if phase in ('R1', 'R2'):
        return R_SUITES, R_METHODS, None, False
    if phase == 'DB1':
        return DB_SUITES, DB1, None, True
    if phase == 'DB4':
        return DB_SUITES, DB4, None, True
    raise ValueError(phase)


def run(phase, worker, workers):
    budget = BUDGET[phase]
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f'd6_runs.{phase}.w{worker}.jsonl'
    done = {(r['task_id'], r['method']) for r in jl(out)}
    suites, methods, pairs, sample = plan(phase)
    if phase == 'N':
        methods_for = lambda rec: ['neo4j_cypher'] + (['neo4j_pruned'] if rec['suite'] in DB_SUITES else [])
    else:
        methods_for = lambda rec: methods
    hosts = schedule(SEED + sum(map(ord, phase)), suites, sample or phase == 'N' and False)
    if phase == 'N':                      # Neo4j: whole suites, but neo4j_pruned only on the DB task set
        sample_ids = {r['task_id'] for _, recs in schedule(SEED + sum(map(ord, 'DB1')), DB_SUITES, True) for r in recs}
        methods_for = lambda rec: ['neo4j_cypher'] + (['neo4j_pruned'] if rec['task_id'] in sample_ids else [])
    hosts = hosts[worker::workers]
    marks = OUT / f'd6_marks.{phase}.w{worker}.jsonl'
    kills = {}
    for k in jl(marks):
        k = tuple(k)
        if k not in done:
            kills[k] = kills.get(k, 0) + 1
    n = 0
    with out.open('a') as stream:
        for h, recs in hosts:
            shutdown()
            for rec in recs:
                ms = [m for m in methods_for(rec) if (rec['task_id'], m) not in done
                      and (pairs is None or (rec['task_id'], m) in pairs)]
                if not ms:
                    continue
                identity = load_identity(rec['identity_file'])
                obs = json.loads((EXP / rec['tables_file']).read_text())
                tables = {int(r): v for r, v in obs['role_states'].items()}
                random.Random(f"{SEED}{phase}{rec['task_id']}").shuffle(ms)
                for m in ms:
                    if kills.get((rec['task_id'], m), 0) >= 2:
                        ans, el, q, p, load, e = (dict(label='UNKNOWN', reason='runtime_error', certificate=False, mappings=[],
                                                       detail='driver process killed twice (out of memory)'), budget, [], [], None, [])
                    else:
                        with marks.open('a') as mk:
                            mk.write(json.dumps([rec['task_id'], m]) + '\n')
                        ans, el, q, p, load, e = call(m, identity, tables, obs['global_state'], budget)
                    o = outcome(ans)
                    stream.write(json.dumps(dict(
                        suite=rec['suite'], task_id=rec['task_id'], group_id=rec['group_id'], scenario=rec['scenario'],
                        method=m, phase=phase, budget=budget, seconds=el, outcome=o, certified=hb.certified(ans),
                        reason=ans.get('reason'), detail=ans.get('detail'), mappings=ans.get('mappings'), queries=q,
                        proc=p, engine=e, engine_info=ans.get('engine_info'), load=load, worker=worker,
                        stop=stop_phase(o, q))) + '\n')
                    stream.flush()
                    n += 1
            print(time.strftime('%H:%M:%S'), phase, 'w', worker, 'host', h, 'runs', n, flush=True)
    shutdown()
    (OUT / f'd6_{phase}.w{worker}.done').write_text(str(n))
    print('done', phase, worker, n, flush=True)


def pairs(phase):
    rows = []
    for p in sorted(OUT.glob(f'd6_runs.{"A" if phase == "B" else "B"}.w*.jsonl')):
        rows += jl(p)
    if phase == 'B':
        for p in sorted(OUT.glob('d6_runs.N.w*.jsonl')):
            rows += jl(p)
    out, db = set(), {}
    for r in rows:
        if r['outcome'] != 'NO_ANSWER':
            continue
        if phase == 'C':
            if r['suite'] in C_SUITES and r['method'] in C_METHODS:
                out.add((r['task_id'], r['method']))
            continue
        if r['method'] in RANKED_B and r.get('reason') not in NO_ANSWER_EXTRA:
            out.add((r['task_id'], r['method']))
        elif r['method'] in SERVER + ['neo4j_cypher'] and r['reason'] in ('budget', 'deadline_overrun'):
            db.setdefault((r['suite'], r['method']), []).append(r['task_id'])
    for (suite, m), ids in sorted(db.items()):
        ids = sorted(ids)
        random.Random(f'{SEED}{suite}{m}').shuffle(ids)
        out.update((t, m) for t in ids[:DB_SAMPLE_B])
    (OUT / f'd6_pairs_{phase}.json').write_text(json.dumps(sorted(out)))
    print('pairs', phase, len(out))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['run', 'pairs'])
    ap.add_argument('phase')
    ap.add_argument('--worker', type=int, default=0)
    ap.add_argument('--workers', type=int, default=1)
    a = ap.parse_args()
    if a.cmd == 'run':
        run(a.phase, a.worker, a.workers)
    else:
        pairs(a.phase)
