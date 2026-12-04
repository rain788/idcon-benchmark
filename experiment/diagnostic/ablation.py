"""D3: residency x propagation ablation on one database matcher (design record:
results/pvldb/design_d3.json).

Matcher: the Sun & Luo SubgraphMatching framework (SIGMOD 2020, MIT licence) with a
driver (third_party/subgraphmatching/IdConDriver.cpp) that adds unary role domains,
a wall-clock deadline and the first embedding to its LFTJ enumeration.  The search
strategy is fixed in every arm: LDF candidates intersected with the role domains,
candidate-edge tables, RI order (query structure only), LFTJ stopped at the first
embedding.  Two factors:
  residency    per-call: a new process loads the host file for every query
               resident: one process per host loads it once and answers every query
  propagation  off: no refinement after the domain-restricted LDF candidates
               on:  the framework's GQL global refinement (two rounds of
                    pseudo-subgraph-isomorphism checks) before enumeration
Every arm runs the same two-query reduction with the same restrictions as the LAD
adapter (1 + |R_c| queries when the disjunction is split).  Budget 10 s per task,
one run per task and arm, arms in a seeded random order per task, one process.

    python ablation.py run [--seconds 165]     # resumable
"""
import argparse, json, os, random, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parent
OUT = EXP / 'results/pvldb'
RES = OUT / 'ablation_runs.jsonl'
BIN = Path(os.environ.get('IDCON_SM', EXP / 'third_party/build/subgraphmatching/IdConDriver.out'))
BUDGET = 10.0
SEED = 20261205
SUITES = ['idcon_cite', 'idcon_hprd', 'idcon_hprd_x']
ARMS = [('percall', 0), ('percall', 1), ('resident', 0), ('resident', 1)]
HOSTDIR = Path(os.environ.get('IDCON_SM_HOSTS', '/dev/shm/idcon_sm_hosts'))


def host_file(identity, key):
    HOSTDIR.mkdir(parents=True, exist_ok=True)
    p = HOSTDIR / f'{key}.graph'
    if not p.exists():
        n = len(identity['candidate_xyz'])
        edges = sorted({(min(u, v), max(u, v)) for u, v in identity['candidate_edges'] if u != v})
        deg = [0] * n
        for u, v in edges:
            deg[u] += 1; deg[v] += 1
        lines = [f't {n} {len(edges)}'] + [f'v {i} 0 {deg[i]}' for i in range(n)] + [f'e {u} {v}' for u, v in edges]
        tmp = p.with_suffix('.tmp'); tmp.write_text('\n'.join(lines) + '\n'); tmp.rename(p)
    return p


def query_text(k, qedges, domains, timeout_s, prop):
    lines = [f'Q {k} {len(qedges)} {max(1, int(timeout_s * 1000))} {prop}']
    for r in range(k):
        d = domains.get(r)
        lines.append('F' if d is None else 'D ' + str(len(d)) + ' ' + ' '.join(map(str, d)))
    lines += [f'{r} {s}' for r, s in qedges]
    return '\n'.join(lines) + '\n'


def parse(line):
    f = line.split()
    return dict(status=f[0], total_us=int(f[1]), load_us=int(f[2]), filter_us=int(f[3]),
                table_us=int(f[4]), search_us=int(f[5]), candidates=int(f[6]), y=[int(x) for x in f[7:]])


class Resident:
    def __init__(self, path):
        t = time.perf_counter()
        self.p = subprocess.Popen([str(BIN), str(path), 'serve'], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, bufsize=1)
        line = self.p.stdout.readline()
        assert line.startswith('READY'), line
        self.load_s = time.perf_counter() - t
        self.path = path

    def ask(self, text, rest):
        import select
        self.p.stdin.write(text); self.p.stdin.flush()
        r, _, _ = select.select([self.p.stdout], [], [], rest + 1.0)
        if not r:                     # overran the deadline outside the search loop
            self.p.kill(); self.p.wait()
            return None
        return parse(self.p.stdout.readline())


def percall(path, text, rest):
    try:
        out = subprocess.run([str(BIN), str(path), 'once'], input=text, capture_output=True, text=True,
                             timeout=rest + 1.0)
    except subprocess.TimeoutExpired:
        return None
    return parse(out.stdout.strip().splitlines()[-1])


def diagnose(identity, tables, base, mode, prop, path, residents):
    """Two-query reduction with the LAD adapter's restrictions."""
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
        text = query_text(k, qedges, d, rest, prop)
        tq = time.perf_counter()
        if mode == 'resident':
            if path not in residents or residents[path].p.poll() is not None:
                residents[path] = Resident(path)
            ans = residents[path].ask(text, rest)
            if ans is None:
                del residents[path]
        else:
            ans = percall(path, text, rest)
        rt = time.perf_counter() - tq
        if ans is None:
            queries.append(dict(status='KILLED', roundtrip=rt)); raise TimeoutError
        ans['roundtrip'] = rt
        y = ans.pop('y'); queries.append(ans)
        if ans['status'] == 'TIMEOUT':
            raise TimeoutError
        if ans['status'] == 'UNSAT':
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
                    if base < 2:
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
    total = time.perf_counter() - t0
    if total > BUDGET:
        outcome = 'NO_ANSWER'
    return outcome, total, queries, mappings


def replay(identity, y):
    """Witness check against the raw input: injective, domains, pattern edges."""
    if len(set(y)) != len(y) or len(y) != identity['role_count']:
        return False
    adj = {(min(u, v), max(u, v)) for u, v in identity['candidate_edges']}
    for r, s, _, _ in identity['role_edges']:
        if (min(y[r], y[s]), max(y[r], y[s])) not in adj:
            return False
    for r, d in identity.get('role_domains', {}).items():
        if y[int(r)] not in set(d):
            return False
    return True


def tasks():
    out = []
    for s in SUITES:
        for r in json.loads((EXP / 'data/processed' / s / 'manifest.json').read_text()):
            out.append(dict(r, suite=s))
    return out


def run(seconds):
    OUT.mkdir(parents=True, exist_ok=True)
    done = set()
    if RES.exists():
        done = {(r['task_id'], r['mode'], r['prop']) for r in map(json.loads, RES.read_text().splitlines())}
    stop = time.perf_counter() + seconds
    order = tasks(); random.Random(SEED).shuffle(order)
    residents = {}
    with RES.open('a') as out:
        for rec in order:
            arms = [a for a in ARMS if (rec['task_id'], a[0], a[1]) not in done]
            if not arms:
                continue
            if time.perf_counter() + BUDGET + 2 > stop:
                break
            random.Random(f"{SEED}{rec['task_id']}").shuffle(arms)
            identity = json.loads((EXP / rec['identity_file']).read_text())
            obs = json.loads((EXP / rec['tables_file']).read_text())
            tables = {int(r): v for r, v in obs['role_states'].items()}
            key = rec.get('family') if rec['suite'] == 'idcon_cite' else 'hprd'
            path = host_file(identity, key)
            for mode, prop in arms:
                if time.perf_counter() + BUDGET + 2 > stop:
                    break
                fresh = mode == 'resident' and (path not in residents or residents[path].p.poll() is not None)
                if fresh:
                    residents[path] = Resident(path)
                o, total, qs, maps = diagnose(identity, tables, obs['global_state'], mode, prop, path, residents)
                row = dict(suite=rec['suite'], task_id=rec['task_id'], group_id=rec['group_id'], host=key,
                           scenario=rec['scenario'], mode=mode, prop=prop, outcome=o, total=total,
                           queries=qs, mappings=maps, replay=[replay(identity, y) for y in maps])
                if fresh:
                    row['host_load'] = residents[path].load_s
                out.write(json.dumps(row) + '\n'); out.flush()
    for r in residents.values():
        try:
            r.p.stdin.close(); r.p.wait(timeout=5)
        except Exception:
            r.p.kill()
    n = len(RES.read_text().splitlines()) if RES.exists() else 0
    print('rows', n, 'of', len(tasks()) * len(ARMS))
    return n >= len(tasks()) * len(ARMS)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['run'])
    ap.add_argument('--seconds', type=float, default=165)
    a = ap.parse_args()
    sys.exit(0 if run(a.seconds) else 3)
