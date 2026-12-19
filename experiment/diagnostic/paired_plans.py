"""Record fresh-process existence plans and fetches on the preregistered IFC-L cases."""
import fcntl
import gzip
import json
import multiprocessing as mp
import os
from pathlib import Path
import resource
import tempfile
import time

import paired_run as run

OUT = run.OUT
g6 = run.d.g6


def measure(conn, ident, engine, form, phase, scratch):
    domains = {int(k): sorted(v) for k, v in ident['role_domains'].items()}
    assert not ident['registered_positions'] and len(domains) == ident['role_count']
    if engine == 'kuzu':
        db, _ = g6._kuzu_connection(ident, 1, 1)
        statement, params = g6.cypher(ident, domains, {}, form)
    else:
        g6.dbb.TEMP = str(Path(scratch) / 'spill')
        db = g6._duck_connection(ident, 1, 1, form)
        statement = g6.duck_sql(ident, domains, {}, form, db)
        if phase == 'profile':
            profile_file = Path(scratch) / 'profile.json'
            db.execute(f"SET enable_profiling='json'; SET profiling_output='{profile_file}'")
    conn.send(dict(query=statement, inequalities=statement.count(' <> '),
                   base_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
    conn.recv()
    start = time.monotonic()
    try:
        if engine == 'kuzu':
            prefix = dict(fetch='', explain='EXPLAIN ', profile='PROFILE ')[phase]
            result = db.execute(prefix + statement, params)
            data = result.get_next() if result.has_next() else None
            if phase != 'fetch':
                data = data[0]
        elif phase == 'explain':
            data = json.loads(db.execute('EXPLAIN (FORMAT JSON) ' + statement).fetchone()[1])
        elif phase == 'profile':
            db.execute(statement).fetchall()
            data = json.loads(profile_file.read_text())
        else:
            data = db.execute(statement).fetchone()
        record = dict(status='ok', data=data)
    except Exception as e:
        record = dict(status='error', detail=str(e)[:500])
    record.update(seconds=time.monotonic() - start, peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    conn.send(record)


def peak(pid):
    try:
        for line in Path(f'/proc/{pid}/status').read_text().splitlines():
            if line.startswith('VmHWM:'):
                return int(line.split()[1])
    except FileNotFoundError:
        pass
    return 0


def trial(ident, engine, form, phase):
    ctx = mp.get_context('fork')
    parent, child = ctx.Pipe()
    cap = 2 if phase == 'fetch' else 10
    with tempfile.TemporaryDirectory() as scratch:
        proc = ctx.Process(target=measure, args=(child, ident, engine, form, phase, scratch))
        proc.start()
        child.close()
        try:
            assert parent.poll(30)
            record = parent.recv()
            end = time.monotonic() + cap
            parent.send(True)
            while not parent.poll(max(0, min(.05, end - time.monotonic()))):
                if time.monotonic() >= end:
                    record.update(status='timeout', seconds=cap, peak_kib=peak(proc.pid))
                    break
            else:
                record.update(parent.recv())
        finally:
            if proc.is_alive():
                proc.kill()
            proc.join()
            parent.close()
    return record


def main():
    os.sched_setaffinity(0, {2})
    tasks = run.panel('idcon_ifc_l')
    for hops in (3, 4, 6):
        t = min((t for t in tasks if t['query_set'] == 'route_rated' and t['params']['hops'] == hops
                 and t['family'] == 'ifcl_clinic'), key=lambda t: run.digest(t['group_id']))
        ident, _, _ = run.inputs(t)
        for engine in ('kuzu', 'duckdb'):
            for form in ('base', 'pruned', 'seeded'):
                path = OUT / 'plans' / f'{hops}_{engine}_{form}.json.gz'
                path.parent.mkdir(exist_ok=True)
                if path.exists():
                    continue
                data = dict(task_id=t['task_id'], roles=t['roles'], engine=engine, form=form)
                for phase in ('fetch', 'explain', 'profile'):
                    data[phase] = trial(ident, engine, form, phase)
                tmp = path.with_suffix('.tmp')
                with gzip.open(tmp, 'wt', encoding='utf8') as f:
                    json.dump(data, f, ensure_ascii=False)
                tmp.rename(path)
                run.log(plan=path.name, fetch=data['fetch']['status'], profile=data['profile']['status'])


if __name__ == '__main__':
    with Path('/tmp/idcon_paired.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run.log(profiler=run.sha(Path(__file__)))
        main()
