"""D6 PROFILE: what the database engines do with a LIMIT 1 pattern query (design_d6.json).

For seeded samples of phase-A runs (per suite: up to 4 runs that timed out, 4 that answered, and for
Kuzu up to 4 planner failures), the existence query of the task (the pattern with its unary domains,
no counterexample filter) is re-posed alone with a 30 s cap and profiled (amendment D6-F: sample and
cap reduced from 8 and 60 s before the phase started, to bound its duration):
  DuckDB  JSON profile (operator tree with per-operator cardinality and timing) of the D4 SQL and of
          the pruned SQL; when the 60 s cap interrupts the query, EXPLAIN (the physical plan) only
  Kuzu    PROFILE of the D4 Cypher and the seeded Cypher (per-operator output tuples);
          the planner's error text when it fails
  Neo4j   PROFILE (rows and db hits per operator) of the D4 Cypher, on the DuckDB sample
Records: results/pvldb/d6_profile.jsonl.  One process, nothing else running.

    python db_profile.py duckdb|kuzu|neo4j
"""
import json, multiprocessing as mp, os, random, re, shutil, sys, tempfile, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'src'))
import d6                                          # noqa: E402
import graphdb_d6 as g6                            # noqa: E402
import duckdb_baseline as dbb                      # noqa: E402
import kuzu_baseline as kb                         # noqa: E402
from external_ifc import load_identity             # noqa: E402

OUT = d6.OUT / 'd6_profile.jsonl'
CAP = 30.0
SUITES = ['idcon_hprd', 'idcon_hprd_x', 'idcon_cite', 'idcon_ifc_l', 'idcon_hard']


def sample(engine):
    rows = []
    for p in sorted(d6.OUT.glob('d6_runs.A.w*.jsonl')):
        rows += [r for r in d6.jl(p) if r['method'] == engine]
    by = {}
    for r in rows:
        if r['suite'] not in SUITES:
            continue
        kind = ('timeout' if r['reason'] in ('budget', 'deadline_overrun') else
                'planner' if 'unordered_map' in (r.get('detail') or '') else
                'memory' if 'memory' in (r.get('detail') or '').lower() or 'buffer' in (r.get('detail') or '').lower() else
                'answered' if r['outcome'] != 'NO_ANSWER' else 'other')
        by.setdefault((r['suite'], kind), []).append(r['task_id'])
    out = []
    for (suite, kind), ids in sorted(by.items()):
        if kind == 'other':
            continue
        ids = sorted(set(ids)); random.Random(f'{d6.SEED}{engine}{suite}{kind}').shuffle(ids)
        out += [(suite, kind, t) for t in ids[:4]]
    return out


def existence(rec):
    identity = load_identity(rec['identity_file'])
    k = int(identity['role_count'])
    doms = {r: None for r in range(k)}
    for r, d in identity.get('role_domains', {}).items():
        doms[int(r)] = sorted(d)
    for r, u in kb._anchors(identity).items():
        doms[r] = [u]
    return identity, doms


def tasks_by_id():
    return {r['task_id']: r for r in d6.tasks()}


def done_keys(engine):
    keys = set()
    if OUT.exists():
        for line in OUT.read_text().splitlines():
            try:
                r = json.loads(line)
                if r.get('engine') == engine:
                    keys.add((r['task_id'], r['form']))
            except Exception:
                pass
    return keys


def run_duckdb():
    import duckdb
    T = tasks_by_id()
    done = done_keys('duckdb')
    with OUT.open('a') as out:
        cur = None
        for suite, kind, tid in sample('duckdb_sql'):
            if all((tid, f) in done for f in ('base', 'pruned')):
                continue
            identity, doms = existence(T[tid])
            key = kb.host_key(identity)
            if cur is None or cur[0] != key:
                dbb._DB.clear(); con, _ = dbb.connection(identity); cur = (key, con)
            con = cur[1]
            for form in ('base', 'pruned'):
                if (tid, form) in done:
                    continue
                sql = g6.duck_sql(identity, doms, {}, form, con)
                rec = dict(engine='duckdb', suite=suite, kind=kind, task_id=tid, form=form, roles=identity['role_count'],
                           predicates=sql.count(' <> '))
                rec['explain'] = con.execute('EXPLAIN ' + sql).fetchall()[0][1][:20000]
                prof = Path(tempfile.mkdtemp()) / 'p.json'
                con.execute(f"SET enable_profiling='json'; SET profiling_output='{prof}'")
                timer = threading.Timer(CAP, con.interrupt); timer.start(); t = time.perf_counter()
                try:
                    row = con.execute(sql).fetchone()
                    rec.update(status='completed', found=row is not None)
                except duckdb.InterruptException:
                    rec['status'] = 'interrupted'
                except Exception as exc:            # noqa: BLE001
                    rec.update(status='error', error=str(exc)[:300])
                finally:
                    timer.cancel()
                rec['seconds'] = time.perf_counter() - t
                con.execute("SET enable_profiling='no_output'")
                if rec['status'] == 'completed' and prof.exists():
                    tree = json.loads(prof.read_text())
                    ops = []

                    def walk(n, depth=0):
                        name = n.get('operator_name') or n.get('operator_type') or n.get('name')
                        if name:
                            ops.append(dict(op=str(name).strip(), rows=n.get('operator_cardinality', n.get('cardinality')),
                                            seconds=n.get('operator_timing', n.get('timing')), depth=depth))
                        for c in n.get('children', []):
                            walk(c, depth + 1)
                    walk(tree)
                    rec['operators'] = ops
                shutil.rmtree(prof.parent, ignore_errors=True)
                out.write(json.dumps(rec) + '\n'); out.flush()
                print(suite, kind, tid, form, rec['status'], round(rec['seconds'], 2), flush=True)


def _kuzu_child(identity, q, params, cap, qout):
    try:
        conn, _ = kb.connection(identity)
        conn.set_query_timeout(int(cap * 1000))
        t = time.perf_counter()
        try:
            res = conn.execute('PROFILE ' + q, params)
            text = []
            while res.has_next():
                text.append(str(res.get_next()))
            qout.put(dict(status='completed', profile='\n'.join(text)[:20000], seconds=time.perf_counter() - t))
        except RuntimeError as exc:
            msg = str(exc)
            upd = dict(status='interrupted' if 'interrupt' in msg.lower() or 'timeout' in msg.lower() else 'error',
                       error=msg[:300], seconds=time.perf_counter() - t)
            try:
                res = conn.execute('EXPLAIN ' + q, params)
                upd['explain'] = '\n'.join(str(res.get_next()) for _ in range(1) if res.has_next())[:20000]
            except RuntimeError as exc2:
                upd['explain_error'] = str(exc2)[:300]
            qout.put(upd)
    except BaseException as exc:  # noqa: BLE001
        qout.put(dict(status='error', error=str(exc)[:300]))


def run_kuzu():
    T = tasks_by_id()
    done = done_keys('kuzu')
    ctx = mp.get_context('fork')
    with OUT.open('a') as out:
        for suite, kind, tid in sample('kuzu_cypher'):
            if all((tid, f) in done for f in ('base', 'seeded')):
                continue
            identity, doms = existence(T[tid])
            for form in ('base', 'seeded'):
                if (tid, form) in done:
                    continue
                q, params = g6.cypher(identity, doms, {}, form)
                rec = dict(engine='kuzu', suite=suite, kind=kind, task_id=tid, form=form, roles=identity['role_count'],
                           predicates=q.count(' <> '), edges=len(identity['role_edges']))
                qout = ctx.Queue()
                t0 = time.perf_counter()
                p = ctx.Process(target=_kuzu_child, args=(identity, q, params, CAP, qout), daemon=True)
                p.start()
                p.join(CAP + 5.0)
                if p.is_alive():
                    p.kill()
                    p.join()
                    rec.update(status='interrupted', error='watchdog timeout (planner/query)', seconds=time.perf_counter() - t0)
                else:
                    try:
                        upd = qout.get_nowait()
                        rec.update(upd)
                        rec.setdefault('seconds', time.perf_counter() - t0)
                    except Exception:
                        rec.update(status='error', error=f'child exited {p.exitcode}', seconds=time.perf_counter() - t0)
                out.write(json.dumps(rec) + '\n'); out.flush()
                print(suite, kind, tid, form, rec['status'], round(rec['seconds'], 2), flush=True)


def run_neo4j():
    from neo4j import Query
    T = tasks_by_id()
    done = done_keys('neo4j')
    seen = set()
    with OUT.open('a') as out:
        for suite, kind, tid in sample('duckdb_sql'):
            if tid in seen or (tid, 'base') in done:
                continue
            seen.add(tid)
            identity, doms = existence(T[tid])
            for form in ('base',):
                q, params = g6.cypher(identity, doms, {}, form, label=g6.neo4j_label(identity))
                rec = dict(engine='neo4j', suite=suite, kind=kind, task_id=tid, form=form, roles=identity['role_count'])
                box = {}

                def work():
                    try:
                        with g6.Neo4j.get().session(database='neo4j') as s:
                            res = s.run(Query('PROFILE ' + q, timeout=CAP), params)
                            rows = list(res)
                            summ = res.consume()
                        ops = []

                        def walk(p, depth=0):
                            ops.append(dict(op=p.get('operatorType'), rows=p.get('rows'), dbHits=p.get('dbHits'), depth=depth))
                            for c in p.get('children', []):
                                walk(c, depth + 1)
                        walk(summ.profile)
                        box['ok'] = (bool(rows), ops)
                    except BaseException as exc:  # noqa: BLE001
                        box['exc'] = exc

                t = time.perf_counter()
                wt = threading.Thread(target=work, daemon=True)
                wt.start()
                wt.join(CAP + 2.0)
                if wt.is_alive():
                    rec.update(status='interrupted', error='watchdog timeout; server restarted')
                    rec['seconds'] = time.perf_counter() - t
                    g6.Neo4j.zombies += 1
                    g6.neo4j_restart_if_needed()
                elif 'ok' in box:
                    found, ops = box['ok']
                    rec.update(status='completed', found=found, operators=ops)
                    rec['seconds'] = time.perf_counter() - t
                else:
                    exc = box.get('exc')
                    rec.update(status='interrupted' if 'imeout' in str(exc) else 'error', error=str(exc)[:300])
                    rec['seconds'] = time.perf_counter() - t
                out.write(json.dumps(rec) + '\n'); out.flush()
                print(suite, kind, tid, form, rec['status'], round(rec['seconds'], 2), flush=True)


if __name__ == '__main__':
    {'duckdb': run_duckdb, 'kuzu': run_kuzu, 'neo4j': run_neo4j}[sys.argv[1]]()
