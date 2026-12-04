"""D2: single-machine rerun of every benchmarked method (design record: results/pvldb/design_d2.json).

All ten methods of the paper run on IdCon-Hard, -HPRD, -HPRD-X and -Cite on ONE machine
(the D1 machine), with nothing else running, two benchmark workers on two vCPUs as in
stages 1-3, one repeat.  Pass A: 2 s budget, every method and task.  Pass B: 10 s budget
for the (task, method) pairs unanswered in pass A, for LAD, Glasgow-staged, CP-SAT and SAT.
Probe: per host and two-query method, the end-to-end cost of one call on a one-role
pattern (median of 3), used for the time net of per-call fixed cost.

Every run records, besides the benchmark fields, each engine query of the two-query
reduction (start, end, status) and the wall time of every solver process, so that an
unanswered run can be attributed to the existence query, the counterexample query, or
the set-up before the first query.

    python single_machine.py probe --worker W --workers 2
    python single_machine.py run A --worker W --workers 2
    python single_machine.py pairs           # pass-B pairs from pass-A records
    python single_machine.py run B --worker W --workers 2
"""
import argparse, json, os, random, statistics, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parent
sys.path.insert(0, str(EXP / 'src'))
os.environ.setdefault('IDCON_STUDY', 'idcon_hard')
import hard_benchmark as hb                     # noqa: E402
import lad_baseline, glasgow_baseline, sat_baseline, comparison_baselines  # noqa: E402
import full_benchmark_methods, revision_baselines                            # noqa: E402

OUT = EXP / 'results/pvldb'
SEED = 20261204
SUITES = {'idcon_hard': ['manifest.json', 'manifest_focal.json'], 'idcon_hprd': ['manifest.json'],
          'idcon_hprd_x': ['manifest.json'], 'idcon_cite': ['manifest.json']}
METHODS = ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp', 'first_match',
           'enum_glasgow', 'enum_nx', 'asp_cautious', 'sat_cadical']
TWO_QUERY = ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp', 'sat_cadical']
PASS_B = ['lad_state', 'glasgow_staged', 'whole_cp', 'sat_cadical']
BUDGET = {'A': 2.0, 'B': 10.0}

CUR = {'queries': None, 'proc': None, 't0': 0.0}


def _wrap(mod, name):
    orig = getattr(mod, name)

    def wrapped(*a, **k):
        q = dict(t0=time.perf_counter() - CUR['t0'])
        if CUR['queries'] is not None:
            CUR['queries'].append(q)
        try:
            r = orig(*a, **k)
            q['status'] = 'unsat' if r is None else 'sat'
            return r
        except BaseException as e:
            q['status'] = 'stopped:' + type(e).__name__
            raise
        finally:
            q['t1'] = time.perf_counter() - CUR['t0']
    setattr(mod, name, wrapped)


class TimedSubprocess:
    """Stand-in for an adapter's subprocess module: times solver processes; for SAT,
    where each CaDiCaL process is one query, also records the query."""
    TimeoutExpired = subprocess.TimeoutExpired
    PIPE, DEVNULL = subprocess.PIPE, subprocess.DEVNULL

    def __init__(self, as_query=False):
        self.as_query = as_query

    def Popen(self, *a, **k):
        return subprocess.Popen(*a, **k)

    def run(self, *a, **k):
        t = time.perf_counter()
        q = dict(t0=t - CUR['t0']) if self.as_query else None
        if q is not None and CUR['queries'] is not None:
            CUR['queries'].append(q)
        try:
            r = subprocess.run(*a, **k)
            if q is not None:
                q['status'] = {10: 'sat', 20: 'unsat'}.get(r.returncode, f'rc{r.returncode}')
            return r
        except BaseException as e:
            if q is not None:
                q['status'] = 'stopped:' + type(e).__name__
            raise
        finally:
            d = time.perf_counter() - t
            if CUR['proc'] is not None:
                CUR['proc'].append(d)
            if q is not None:
                q['t1'] = time.perf_counter() - CUR['t0']


_wrap(lad_baseline, 'ask')
_wrap(glasgow_baseline, 'ask')
_wrap(comparison_baselines, 'traditional_query')
_wrap(full_benchmark_methods, 'whole_query')
lad_baseline.subprocess = TimedSubprocess()
glasgow_baseline.subprocess = TimedSubprocess()
sat_baseline.subprocess = TimedSubprocess(as_query=True)


def jl(p):
    return [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()]


def tasks():
    out = []
    for suite, names in SUITES.items():
        for n in names:
            for r in json.loads((EXP / 'data/processed' / suite / n).read_text()):
                out.append(dict(r, suite=suite))
    return out


def stop_phase(method, outcome, queries):
    if outcome != 'NO_ANSWER' or method not in TWO_QUERY + ['first_match']:
        return None
    if not queries:
        return 'setup'
    done = sum(q.get('status') in ('sat', 'unsat') for q in queries)
    if done == len(queries):
        return 'after'           # every query finished; the run overran in post-processing
    return 'existence' if done == 0 else 'counterexample'


def call(method, identity, tables, base, budget):
    CUR['queries'], CUR['proc'] = [], []
    CUR['t0'] = time.perf_counter()
    try:
        ans = hb.dispatch(method, identity, tables, base, budget)
    except Exception as exc:
        ans = dict(label='UNKNOWN', reason='runtime_error', certificate=False, mappings=[],
                   detail=f'{type(exc).__name__}: {exc}'[:300])
    elapsed = time.perf_counter() - CUR['t0']
    if elapsed > budget:
        ans.update(label='UNKNOWN', reason='deadline_overrun', certificate=False)
    q, p = CUR['queries'], CUR['proc']
    CUR['queries'] = CUR['proc'] = None
    return ans, elapsed, q, p


def run(phase, worker, workers):
    budget = BUDGET[phase]
    out = OUT / f'd2_runs.{phase}.w{worker}.jsonl'
    done = {(r['task_id'], r['method']) for r in jl(out)} if out.exists() else set()
    pairs = None
    if phase == 'B':
        pairs = {tuple(x) for x in json.loads((OUT / 'd2_pairs_B.json').read_text())}
    marks = OUT / f'd2_marks.{phase}.w{worker}.jsonl'
    pending = {}
    if marks.exists():
        for line in marks.read_text().splitlines():
            try:
                k = tuple(json.loads(line))
            except ValueError:
                continue
            if k not in done:
                pending[k] = pending.get(k, 0) + 1
    sched = tasks()
    random.Random(SEED + (0 if phase == 'A' else 1)).shuffle(sched)
    sched = sched[worker::workers]
    with out.open('a') as stream:
        for i, rec in enumerate(sched):
            ms = [m for m in (METHODS if phase == 'A' else PASS_B)
                  if (rec['task_id'], m) not in done and (pairs is None or (rec['task_id'], m) in pairs)]
            if not ms:
                continue
            identity = json.loads((EXP / rec['identity_file']).read_text())
            obs = json.loads((EXP / rec['tables_file']).read_text())
            tables = {int(r): v for r, v in obs['role_states'].items()}
            random.Random(f"{SEED}{phase}{rec['task_id']}").shuffle(ms)
            for m in ms:
                # Amendment D2-C: a run whose driver process is killed (out of memory) leaves
                # no record; a marker counts such kills and the second one is recorded as a
                # resource failure instead of being retried forever.
                kills = pending.get((rec['task_id'], m), 0)
                if kills >= 2:
                    ans, el, q, p = dict(label='UNKNOWN', reason='runtime_error', certificate=False, mappings=[],
                                         detail='driver process killed by signal -9 twice (out of memory)'), budget, [], []
                else:
                    with marks.open('a') as mk:
                        mk.write(json.dumps([rec['task_id'], m]) + '\n')
                    ans, el, q, p = call(m, identity, tables, obs['global_state'], budget)
                o = hb.outcome(ans)
                stream.write(json.dumps(dict(
                    suite=rec['suite'], task_id=rec['task_id'], group_id=rec['group_id'],
                    scenario=rec['scenario'], method=m, phase=phase, budget=budget, seconds=el,
                    outcome=o, certified=hb.certified(ans), reason=ans.get('reason'),
                    detail=ans.get('detail'), mappings=ans.get('mappings'), queries=q, proc=p,
                    stop=stop_phase(m, o, q))) + '\n')
                stream.flush()
            if i % 20 == 0:
                print(time.strftime('%H:%M:%S'), 'W', worker, phase, i, '/', len(sched), flush=True)


def hosts():
    """One representative task per host (a Hard ancestor, HPRD, or a Cite host)."""
    seen = {}
    for rec in tasks():
        key = rec['group_id'] if rec['suite'] == 'idcon_hard' else (
            rec['suite'] if rec['suite'] != 'idcon_cite' else rec['family'])
        if rec['suite'] == 'idcon_hprd_x':
            key = 'hprd'           # IdCon-HPRD and -HPRD-X share the HPRD host
        seen.setdefault(key, rec)
    return seen


def probe(worker, workers):
    out = OUT / f'd2_probe.w{worker}.jsonl'
    done = {(r['host'], r['method']) for r in jl(out)} if out.exists() else set()
    items = sorted(hosts().items())[worker::workers]
    with out.open('a') as stream:
        for host, rec in items:
            identity = json.loads((EXP / rec['identity_file']).read_text())
            one = dict(identity, role_count=1, role_edges=[], role_domains={}, registered_positions={})
            for m in TWO_QUERY + ['first_match']:
                if (host, m) in done:
                    continue
                vals = []
                for rep in range(3):
                    ans, el, q, p = call(m, one, {}, 0, 10.0)
                    vals.append(dict(seconds=el, queries=len(q), proc=sum(p), outcome=hb.outcome(ans)))
                stream.write(json.dumps(dict(host=host, suite=rec['suite'], method=m, reps=vals,
                                             median=statistics.median(v['seconds'] for v in vals))) + '\n')
                stream.flush()
            print(time.strftime('%H:%M:%S'), 'probe', host, flush=True)


def pairs():
    rows = []
    for p in sorted(OUT.glob('d2_runs.A.w*.jsonl')):
        rows += jl(p)
    out = sorted({(r['task_id'], r['method']) for r in rows
                  if r['outcome'] == 'NO_ANSWER' and r['method'] in PASS_B})
    (OUT / 'd2_pairs_B.json').write_text(json.dumps(out))
    print('pairs B', len(out), 'from', len(rows), 'pass-A runs')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['run', 'probe', 'pairs'])
    ap.add_argument('phase', nargs='?', default='A')
    ap.add_argument('--worker', type=int, default=0)
    ap.add_argument('--workers', type=int, default=1)
    a = ap.parse_args()
    if a.cmd == 'run':
        run(a.phase, a.worker, a.workers)
    elif a.cmd == 'probe':
        probe(a.worker, a.workers)
    else:
        pairs()
