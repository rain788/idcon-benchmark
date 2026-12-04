"""Execution-path diagnostic on IdCon-Cite (v1.3; design record: design_d1.json).

Why does LAD answer every Cora task and no PubMed task within 2 s, while SAT degrades
less?  On one machine, with the same 192 tasks, this records for each task and arm
  parse      reading and parsing the task JSON (outside the timed call of the benchmark)
  adapter    time inside the timed call spent outside solver processes
             (graph building, domains, encoding, file writing)
  solver     wall time of the solver processes (LAD2025 / CaDiCaL), per query
and runs a third arm, RESIDENT: the host graph is loaded once per host into an
in-memory CSR index (diagnostic/resident_match.cpp) and only the pattern and its role
domains are shipped per query, as a graph database executes a pattern query over a
resident graph.  All three arms run the same two-query reduction with the same
restrictions; the budget per task is 10 s; one run per task and arm, arms in a seeded
random order per task.

    python exec_path.py run   [--seconds 160]      # resumable; appends to results
    python exec_path.py probe                       # fixed per-call cost per host
"""
import argparse, json, os, random, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parent
sys.path.insert(0, str(EXP / 'src'))
os.environ.setdefault('IDCON_STUDY', 'idcon_cite')
import lad_baseline  # noqa: E402
import sat_baseline  # noqa: E402

OUT = EXP / 'results/pvldb'
RES = OUT / 'exec_path.jsonl'
BUDGET = 10.0
MATCHER = Path(os.environ.get('IDCON_RESIDENT', EXP / 'third_party/build/resident_match'))
ARMS = ['lad', 'sat', 'resident']
SEED = 20261203


class TimedSubprocess:
    """Stand-in for the subprocess module inside an adapter: times every solver process."""
    def __init__(self):
        self.calls = []
        self.TimeoutExpired = subprocess.TimeoutExpired

    def run(self, *a, **k):
        t = time.perf_counter()
        try:
            return subprocess.run(*a, **k)
        finally:
            self.calls.append(time.perf_counter() - t)


def timed_adapter(module, identity, tables, base):
    shim = TimedSubprocess()
    saved = module.subprocess
    module.subprocess = shim
    try:
        t = time.perf_counter()
        ans = module.diagnose_tables(identity, tables, base, BUDGET)
        total = time.perf_counter() - t
    finally:
        module.subprocess = saved
    return ans, total, shim.calls


class Resident:
    def __init__(self, identity):
        t = time.perf_counter()
        hostfile = OUT / f'host_{len(identity["candidate_xyz"])}.txt'
        edges = identity['candidate_edges']
        hostfile.write_text(f'{len(identity["candidate_xyz"])} {len(edges)}\n' +
                            '\n'.join(f'{u} {v}' for u, v in edges) + '\n')
        self.p = subprocess.Popen([str(MATCHER), str(hostfile)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, bufsize=1)
        assert self.p.stdout.readline().startswith('READY')
        self.load_s = time.perf_counter() - t

    def ask(self, k, qedges, domains, timeout_s):
        lines = [f'Q {k} {len(qedges)} {max(1, int(timeout_s * 1000))}']
        for r in range(k):
            d = domains.get(r)
            lines.append('F 0' if d is None else 'D ' + str(len(d)) + ' ' + ' '.join(map(str, d)))
        lines += [f'{r} {s}' for r, s in qedges]
        self.p.stdin.write('\n'.join(lines) + '\n'); self.p.stdin.flush()
        out = self.p.stdout.readline().split()
        return out[0], int(out[1]) / 1e6, [int(x) for x in out[2:]]


def resident_diagnose(rm, identity, tables, base):
    """Two-query reduction, restrictions as in lad_baseline.diagnose_tables."""
    t0 = time.perf_counter(); end = t0 + BUDGET
    k = identity['role_count']
    qedges = [(r, s) for r, s, _, _ in identity['role_edges']]
    dom = {int(r): v for r, v in identity.get('role_domains', {}).items()}
    queries, mappings = [], []

    def query(restr):
        rest = end - time.perf_counter()
        if rest <= 0:
            raise TimeoutError
        d = dict(dom)
        for r, vals in restr.items():
            d[r] = sorted(set(d[r]) & set(vals)) if r in d else vals
        tq = time.perf_counter()
        status, us, y = rm.ask(k, qedges, d, rest)
        queries.append(dict(status=status, solver=us, roundtrip=time.perf_counter() - tq))
        if status == 'TIMEOUT':
            raise TimeoutError
        if status == 'UNSAT':
            return None
        return y, max([base] + [tables[r][y[r]] for r in tables])

    try:
        first = query({})
        if first is None:
            label = 'EMPTY'
        else:
            mappings.append(first[0]); state = first[1]; other = None
            if state == 1:
                label = 'UNKNOWN'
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
                    mappings.append(other[0]); label = 'UNKNOWN'
                else:
                    label = ['SATISFIES', 'UNKNOWN', 'VIOLATES'][state]
        outcome = label
    except TimeoutError:
        outcome = 'NO_ANSWER'
    return outcome, time.perf_counter() - t0, queries, mappings


def run(seconds):
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((EXP / 'data/processed/idcon_cite/manifest.json').read_text())
    done = set()
    if RES.exists():
        done = {(r['task_id'], r['arm']) for r in map(json.loads, RES.read_text().splitlines())}
    stop = time.perf_counter() + seconds
    residents = {}
    order = list(manifest)
    random.Random(SEED).shuffle(order)
    with RES.open('a') as out:
        for rec in order:
            arms = [a for a in ARMS if (rec['task_id'], a) not in done]
            if not arms:
                continue
            if time.perf_counter() > stop:
                break
            random.Random(f"{SEED}{rec['task_id']}").shuffle(arms)
            for arm in arms:
                if time.perf_counter() > stop:
                    break
                t = time.perf_counter()
                identity = json.loads((EXP / rec['identity_file']).read_text())
                obs = json.loads((EXP / rec['tables_file']).read_text())
                tables = {int(r): v for r, v in obs['role_states'].items()}
                parse = time.perf_counter() - t
                row = dict(task_id=rec['task_id'], group_id=rec['group_id'], host=rec['family'][5:],
                           query_set=rec['query_set'], scenario=rec['scenario'], arm=arm, parse=parse)
                if arm in ('lad', 'sat'):
                    mod = lad_baseline if arm == 'lad' else sat_baseline
                    ans, total, calls = timed_adapter(mod, identity, tables, obs['global_state'])
                    from hard_benchmark import outcome
                    o = outcome(ans) if total <= BUDGET else 'NO_ANSWER'
                    row.update(outcome=o, total=total, solver=sum(calls), adapter=total - sum(calls),
                               calls=len(calls), per_call=calls, reason=ans.get('reason'),
                               mappings=ans.get('mappings'))
                else:
                    host = rec['family']
                    if host not in residents:
                        residents[host] = Resident(identity)
                        row['host_load'] = residents[host].load_s
                    o, total, queries, maps = resident_diagnose(residents[host], identity, tables,
                                                                obs['global_state'])
                    solver = sum(q['solver'] for q in queries)
                    row.update(outcome=o, total=total, solver=solver, adapter=total - solver,
                               calls=len(queries), per_call=[q['solver'] for q in queries],
                               mappings=maps)
                out.write(json.dumps(row) + '\n'); out.flush()
    for r in residents.values():
        r.p.stdin.close(); r.p.wait()
    n = len(RES.read_text().splitlines()) if RES.exists() else 0
    print('rows', n, 'of', len(manifest) * len(ARMS))


def probe():
    """Fixed cost of one call per host: a one-role pattern without restriction."""
    manifest = json.loads((EXP / 'data/processed/idcon_cite/manifest.json').read_text())
    rows = []
    for host in ('cite_cora', 'cite_pubmed'):
        rec = next(r for r in manifest if r['family'] == host)
        identity = json.loads((EXP / rec['identity_file']).read_text())
        one = dict(identity, role_count=1, role_edges=[], role_domains={})
        rm = Resident(identity)
        for rep in range(5):
            for arm, mod in (('lad', lad_baseline), ('sat', sat_baseline)):
                ans, total, calls = timed_adapter(mod, one, {}, 0)
                rows.append(dict(host=host[5:], arm=arm, rep=rep, total=total, solver=sum(calls), calls=len(calls)))
            t = time.perf_counter(); st, us, _ = rm.ask(1, [], {}, 10)
            rows.append(dict(host=host[5:], arm='resident', rep=rep, total=time.perf_counter() - t, solver=us, calls=1))
        rows.append(dict(host=host[5:], arm='resident_load', rep=0, total=rm.load_s, solver=None, calls=0))
        rm.p.stdin.close(); rm.p.wait()
    (OUT / 'exec_path_probe.json').write_text(json.dumps(rows, indent=1))
    print(json.dumps(rows))


def probe_raw():
    """Amendment D1-A: the raw LAD2025 process on a trivial pattern, without the adapter's
    domain file, on the bare host and on the host with the adapter's universal root vertex;
    and the bare host with an adjacency list only (input size).  Locates the per-call cost."""
    import networkx as nx, tempfile, statistics
    manifest = json.loads((EXP / 'data/processed/idcon_cite/manifest.json').read_text())
    rows = []
    for host in ('cite_cora', 'cite_pubmed'):
        rec = next(r for r in manifest if r['family'] == host)
        ident = json.loads((EXP / rec['identity_file']).read_text())
        n = len(ident['candidate_xyz'])
        g = nx.Graph(); g.add_nodes_from(range(n)); g.add_edges_from(ident['candidate_edges'])
        for hub in (False, True):
            G = g.copy(); q = nx.Graph(); q.add_edge(0, 1)
            if hub:
                G.add_node(n); G.add_edges_from((n, u) for u in range(n))
            with tempfile.TemporaryDirectory(dir='/dev/shm' if os.path.isdir('/dev/shm') else None) as t:
                p = Path(t); lad_baseline.write_graph(p / 'g', G); lad_baseline.write_graph(p / 'q', q)
                for rep in range(5):
                    s0 = time.perf_counter()
                    r = subprocess.run([str(lad_baseline.BINARY), '-p', str(p / 'q'), '-t', str(p / 'g'), '-v', '-s', '60'],
                                       capture_output=True, text=True)
                    wall = time.perf_counter() - s0
                    import re
                    m = re.search(r'Run completed: .*; ([0-9.]+) seconds', r.stdout)
                    rows.append(dict(host=host[5:], root=hub, rep=rep, process=wall,
                                     lad_reported=float(m[1]) if m else None, n=len(G)))
    (OUT / 'exec_path_probe_raw.json').write_text(json.dumps(rows, indent=1))
    for host in ('cora', 'pubmed'):
        for hub in (False, True):
            v = [r for r in rows if r['host'] == host and r['root'] == hub]
            print(host, 'root' if hub else 'bare', 'process %.3f s' % statistics.median(r['process'] for r in v),
                  'search (LAD-reported) %.4f s' % statistics.median(r['lad_reported'] for r in v))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('phase', choices=['run', 'probe', 'probe_raw'])
    ap.add_argument('--seconds', type=float, default=160)
    a = ap.parse_args()
    {'run': lambda: run(a.seconds), 'probe': probe, 'probe_raw': probe_raw}[a.phase]()
