"""D6 PROFILE: what the database engines do with a LIMIT 1 pattern query (design_d6.json).

For seeded samples of phase-A runs (per suite: up to 8 runs that timed out, 8 that answered, and for
Kuzu up to 8 planner failures), the existence query of the task (the pattern with its unary domains,
no counterexample filter) is re-posed alone with a 60 s cap and profiled:
  DuckDB  JSON profile (operator tree with per-operator cardinality and timing) of the D4 SQL and of
          the pruned SQL; when the 60 s cap interrupts the query, EXPLAIN (the physical plan) only
  Kuzu    PROFILE of the D4 Cypher, the pruned and the seeded Cypher (per-operator output tuples);
          the planner's error text when it fails
  Neo4j   PROFILE (rows and db hits per operator) of the D4 and the pruned Cypher
Records: results/pvldb/d6_profile.jsonl.  One process, nothing else running.

    python db_profile.py duckdb|kuzu|neo4j
"""
import json, os, random, re, sys, tempfile, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'src'))
import d6                                          # noqa: E402
import graphdb_d6 as g6                            # noqa: E402
import duckdb_baseline as dbb                      # noqa: E402
import kuzu_baseline as kb                         # noqa: E402
from external_ifc import load_identity             # noqa: E402

OUT = d6.OUT / 'd6_profile.jsonl'
CAP = 60.0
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
        out += [(suite, kind, t) for t in ids[:8]]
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


def run_duckdb():
    import duckdb
    T = tasks_by_id()
    with OUT.open('a') as out:
        cur = None
        for suite, kind, tid in sample('duckdb_sql'):
            identity, doms = existence(T[tid])
            key = kb.host_key(identity)
            if cur is None or cur[0] != key:
                dbb._DB.clear(); con, _ = dbb.connection(identity); cur = (key, con)
            con = cur[1]
            for form in ('base', 'pruned'):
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
                out.write(json.dumps(rec) + '\n'); out.flush()
                print(suite, kind, tid, form, rec['status'], round(rec['seconds'], 2), flush=True)


def run_kuzu():
    import kuzu
    T = tasks_by_id()
    with OUT.open('a') as out:
        cur = None
        for suite, kind, tid in sample('kuzu_cypher'):
            identity, doms = existence(T[tid])
            key = kb.host_key(identity)
            if cur is None or cur[0] != key:
                kb._DB.clear(); conn, _ = kb.connection(identity); cur = (key, conn)
            conn = cur[1]
            for form in ('base', 'pruned', 'seeded'):
                q, params = g6.cypher(identity, doms, {}, form)
                rec = dict(engine='kuzu', suite=suite, kind=kind, task_id=tid, form=form, roles=identity['role_count'],
                           predicates=q.count(' <> '), edges=len(identity['role_edges']))
                conn.set_query_timeout(int(CAP * 1000)); t = time.perf_counter()
                try:
                    res = conn.execute('PROFILE ' + q, params)
                    text = []
                    while res.has_next():
                        text.append(str(res.get_next()))
                    rec.update(status='completed', profile='\n'.join(text)[:20000])
                except RuntimeError as exc:
                    msg = str(exc)
                    rec.update(status='interrupted' if 'interrupt' in msg.lower() or 'timeout' in msg.lower() else 'error',
                               error=msg[:300])
                    try:
                        res = conn.execute('EXPLAIN ' + q, params)
                        rec['explain'] = '\n'.join(str(res.get_next()) for _ in range(1) if res.has_next())[:20000]
                    except RuntimeError as exc2:
                        rec['explain_error'] = str(exc2)[:300]
                rec['seconds'] = time.perf_counter() - t
                out.write(json.dumps(rec) + '\n'); out.flush()
                print(suite, kind, tid, form, rec['status'], round(rec['seconds'], 2), flush=True)


def run_neo4j():
    from neo4j import Query
    T = tasks_by_id()
    seen = set()
    with OUT.open('a') as out:
        for suite, kind, tid in sample('duckdb_sql') + sample('kuzu_cypher'):
            if tid in seen:
                continue
            seen.add(tid)
            identity, doms = existence(T[tid])
            for form in ('base', 'pruned'):
                q, params = g6.cypher(identity, doms, {}, form, label=g6.neo4j_label(identity))
                rec = dict(engine='neo4j', suite=suite, kind=kind, task_id=tid, form=form, roles=identity['role_count'])
                t = time.perf_counter()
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
                    rec.update(status='completed', found=bool(rows), operators=ops)
                except Exception as exc:            # noqa: BLE001
                    rec.update(status='interrupted' if 'imeout' in str(exc) else 'error', error=str(exc)[:300])
                rec['seconds'] = time.perf_counter() - t
                out.write(json.dumps(rec) + '\n'); out.flush()
                print(suite, kind, tid, form, rec['status'], round(rec['seconds'], 2), flush=True)


if __name__ == '__main__':
    {'duckdb': run_duckdb, 'kuzu': run_kuzu, 'neo4j': run_neo4j}[sys.argv[1]]()
