"""Local single-worker panels. From the project root, use WSL and the IdCon venv.
    ~/idcon/venv/bin/python 实验/diagnostic/paired_run.py kuzu duckdb neo4j held
    ~/idcon/venv/bin/python 实验/diagnostic/paired_run.py resident
No reference files are read by this driver.
"""
import collections
import fcntl
import hashlib
import importlib.metadata
import json
import os
import platform
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCAL = HERE.parent
OUT = LOCAL / 'results/pvldb/paired'
WSL = Path(os.environ.get('IDCON_WORK', Path.home() / 'idcon'))
EXP = WSL / 'exp'
PLAN = json.loads((OUT / 'design.json').read_text())
SEED = PLAN['seed']
BUDGET = PLAN['budget_seconds']
NEO = WSL / 'neo4j/neo4j-community-5.26.17'
os.environ.update(OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1',
                  NUMEXPR_NUM_THREADS='1', NEO4J_HOME=str(NEO),
                  JAVA_HOME=str(WSL / 'neo4j/jdk-21.0.5+11-jre'),
                  LD_LIBRARY_PATH=str(EXP / 'third_party/runtime_libs'),
                  IDCON_DUCKDB_TEMP='/tmp/idcon_paired_spill', IDCON_KUZU_DB='/tmp/idcon_paired_kuzu')
sys.path[:0] = [str(EXP / 'diagnostic'), str(EXP / 'src'), str(HERE / 'local_followup')]
import d6 as d
import seeded

seeded.enable()
d.SERVER = []  # Use the identical D6 host server for all three formulations.
METHODS = {'kuzu': ['kuzu_cypher', 'kuzu_pruned', 'kuzu_seeded'],
           'duckdb': ['duckdb_sql', 'duckdb_pruned', 'duckdb_seeded'],
           'neo4j': ['neo4j_cypher', 'neo4j_pruned', 'neo4j_seeded'],
           'held': ['sunluo', 'sat_incremental', 'glasgow_staged', 'glasgow'],
           'resident': ['lad_state', 'lad_resident', 'sunluo', 'sunluo_resident']}


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def log(**event):
    with (OUT / 'orchestrate.log').open('a') as f:
        f.write(json.dumps(dict(utc=time.strftime('%FT%TZ', time.gmtime()), **event)) + '\n')
    print(event, flush=True)


def digest(group):
    return hashlib.sha256(f'{SEED}:{group}'.encode()).hexdigest()


def panel(suite):
    root = LOCAL / 'data/processed' / suite
    tasks = json.loads((root / 'manifest.json').read_text())
    by_hops = collections.defaultdict(set)
    for t in tasks:
        by_hops[t['params'].get('hops')].add(t['group_id'])
    limit = {'idcon_hprd_h': 100, 'idcon_hprd': 12, 'idcon_ifc_l': 3}[suite]
    groups = {g for v in by_hops.values() for g in sorted(v, key=digest)[:limit]}
    chosen = [dict(t, suite=suite) for t in tasks if t['group_id'] in groups]
    assert len(chosen) == 2 * len(groups)
    hashes = json.loads((root / ('input_hashes_all.json' if suite == 'idcon_hprd' else 'input_hashes.json')).read_text())
    if suite == 'idcon_ifc_l':
        for rel, h in hashes.items():
            assert sha(EXP / rel) == h, rel
    else:
        for t in chosen:
            for key in ('identity_file', 'tables_file'):
                assert sha(LOCAL / t[key]) == hashes[t['task_id']][key]
    return chosen


def inputs(t):
    root = EXP if t['suite'] == 'idcon_ifc_l' else LOCAL
    ident = d.load_identity(str(root / t['identity_file']))
    obs = json.loads((root / t['tables_file']).read_text())
    return ident, {int(k): v for k, v in obs['role_states'].items()}, obs['global_state']


def neo(action):
    subprocess.run([sys.executable, str(EXP / 'diagnostic/neo4j_store.py'), action], check=True)
    if action == 'start':
        d.g6.Neo4j.zombies = 0
        d.g6.Neo4j.get().verify_connectivity()


def run(batch):
    runs = 1 if batch == 'held' else 3
    tasks = panel('idcon_hprd_h' if batch == 'held' else 'idcon_ifc_l')
    if batch == 'resident':
        from paired_resident import Host
        tasks += panel('idcon_hprd')
    path = OUT / ('neo4j_serial.jsonl' if batch == 'neo4j' else batch + '.jsonl')
    previous = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    done = {(r['repeat'], r['method'], r['task_id']) for r in previous}
    assert len(done) == len(previous)
    hosts = collections.defaultdict(list)
    for t in tasks:
        hosts[d.host_of(t)].append(t)
    count = runs * len(tasks) * len(METHODS[batch])
    log(batch=batch, planned=count, resume=len(done))
    if len(done) == count:
        return
    if batch == 'neo4j':
        assert not (NEO / 'run/neo4j.pid').exists(), 'Dedicated server already running'
        neo('start')
    try:
        with path.open('a') as f:
            for rep in range(runs):
                rng = random.Random(SEED + rep)
                methods = list(METHODS[batch])
                if runs > 1:
                    rng.shuffle(methods)
                for method in methods:
                    for host, block in sorted(hosts.items()):
                        todo = [t for t in sorted(block, key=lambda x: x['task_id'])
                                if (rep, method, t['task_id']) not in done]
                        rng.shuffle(todo)
                        if not todo:
                            continue
                        d.shutdown()
                        server = Host(method, inputs(todo[0])[0]) if method.endswith('_resident') else None
                        try:
                            for t in todo:
                                args = inputs(t)
                                before = set(threading.enumerate()) if batch == 'neo4j' else set()
                                if server:
                                    result = server.call(*args)
                                else:
                                    result = d.call(method, *args, BUDGET)
                                ans, elapsed, qs, proc, load, engine = result
                                if str(ans.get('detail', '')).startswith('server:'):
                                    raise RuntimeError(ans['detail'])
                                outcome = d.outcome(ans)
                                if elapsed > BUDGET:
                                    outcome = 'NO_ANSWER'
                                row = dict(batch=batch, suite=t['suite'], task_id=t['task_id'], group_id=t['group_id'],
                                           repeat=rep, method=method, budget=BUDGET, seconds=elapsed,
                                           queries=qs, proc=proc, load=load, engine=engine, engine_info=ans.get('engine_info'),
                                           outcome=outcome, certified=outcome != 'NO_ANSWER' and d.hb.certified(ans),
                                           reason=ans.get('reason'), detail=ans.get('detail'), mappings=ans.get('mappings') or [])
                                f.write(json.dumps(row) + '\n')
                                f.flush()
                                done.add((rep, method, t['task_id']))
                                if d.g6.Neo4j.zombies:
                                    # The scored call already ended. Drain only threads started by
                                    # this transaction, with no query overlap or late credit.
                                    start = time.monotonic()
                                    pending = set(threading.enumerate()) - before
                                    for worker in pending:
                                        worker.join(max(0, start + 15 - time.monotonic()))
                                    restart = any(worker.is_alive() for worker in pending)
                                    log(neo4j_drain=time.monotonic()-start, restart=restart, task=t['task_id'])
                                    if restart:
                                        d.g6.Neo4j.driver = None
                                        neo('stop')
                                        neo('start')
                                    else:
                                        d.g6.Neo4j.zombies = 0
                        finally:
                            if server:
                                server.close()
                    log(batch=batch, repeat=rep, method=method, records=len(done))
        assert len(done) == count
    finally:
        d.shutdown()
        if batch == 'neo4j':
            if d.g6.Neo4j.driver:
                d.g6.Neo4j.driver.close()
            neo('stop')


if __name__ == '__main__':
    with (Path('/tmp') / 'idcon_paired.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        os.sched_setaffinity(0, {2})
        for name in ('diagnostic/d6.py', 'src/graphdb_d6.py', 'src/lad_baseline.py',
                     'src/glasgow_baseline.py', 'src/sat_incremental.py', 'diagnostic/ablation.py'):
            assert sha(EXP / name) == sha(LOCAL / name), name
        log(design=sha(OUT / 'design.json'), driver=sha(Path(__file__)), platform=platform.platform(),
            cpu=sorted(os.sched_getaffinity(0)), packages={k: importlib.metadata.version(k)
            for k in ('duckdb', 'kuzu', 'neo4j', 'python-sat')}, memory=Path('/proc/meminfo').read_text().splitlines()[:3])
        for batch in sys.argv[1:]:
            run(batch)
