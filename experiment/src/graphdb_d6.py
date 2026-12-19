"""Database engines in D6 (design record: results/pvldb/design_d6.json): configurations,
query formulations and a third engine, Neo4j.

A method name is ENGINE[_FORM][_CONF]:
  ENGINE  kuzu (Kùzu 0.11.3, Cypher), duckdb (DuckDB 1.5.6, SQL joins), neo4j (Neo4j 5 Community, Cypher)
  FORM    (none)  the D4 formulation: one MATCH / one self-join, every non-adjacent role pair gets an
                  injectivity predicate (O(k^2) predicates), domains as IN-lists / semi-joins
          pruned  injectivity predicates only for role pairs whose domains can overlap (pairs with
                  disjoint domains cannot collide); same plan freedom otherwise
          seeded  Cypher only: the pattern is written as a chain of MATCH ... WITH clauses in
                  breadth-first order from the role with the smallest domain, each role's domain
                  and injectivity predicates placed where the role is first bound
          pgq     DuckDB only: the DuckPGQ extension's SQL/PGQ GRAPH_TABLE ... MATCH (if installable)
  CONF    (none)  one thread, 1 GB buffer pool / memory limit (as D4)
          4t      four threads, 8 GB
The two-query reduction, the budget handling and the server protocol are those of
graphdb_baselines.py: the host is loaded outside the timer, a timed-out query is stopped, not
exhausted.  Neo4j runs as one server process holding every host under its own node label
(loaded once with neo4j-admin import); its queries carry a transaction timeout equal to the
remaining budget, and the session is closed on timeout.
"""
import multiprocessing as mp
import os, shutil, time

import kuzu_baseline as kb
import duckdb_baseline as dbb

S, U, V = 0, 1, 2
NEO4J_URI = os.environ.get('IDCON_NEO4J_URI', 'bolt://127.0.0.1:7687')
NEO4J_AUTH = (os.environ.get('IDCON_NEO4J_USER', 'neo4j'), os.environ.get('IDCON_NEO4J_PASSWORD', 'idcon-bench'))


def parse(method):
    parts = method.split('_')
    engine = parts[0]
    form = next((p for p in parts[1:] if p in ('pruned', 'seeded', 'pgq')), 'base')
    conf = '4t' if '4t' in parts else '1t'
    return engine, form, conf


def _pairs(k, adjacent, doms, form):
    out = []
    for r in range(k):
        for s in range(r + 1, k):
            if (r, s) in adjacent:
                continue
            if form in ('pruned', 'seeded') and doms.get(r) is not None and doms.get(s) is not None \
                    and not (set(doms[r]) & set(doms[s])):
                continue
            out.append((r, s))
    return out


def _metric(identity, r, s, length):
    eps = float(identity['length_tolerance'])
    return (f'abs(sqrt((r{r}.x-r{s}.x)*(r{r}.x-r{s}.x)+(r{r}.y-r{s}.y)*(r{r}.y-r{s}.y)'
            f'+(r{r}.z-r{s}.z)*(r{r}.z-r{s}.z)) - {float(length)!r}) < {eps!r}')


def cypher(identity, doms, hits, form, label='E'):
    """Cypher text and parameters for Kùzu (label E) and Neo4j (label = the host's label)."""
    k = int(identity['role_count'])
    edges = [(r, s, l) for r, s, l, _ in identity['role_edges']]
    adjacent = {(min(r, s), max(r, s)) for r, s, _ in edges}
    params = {}

    def dom_pred(r):
        d = doms.get(r)
        if d is None:
            return None
        if len(d) == 1:
            return f'r{r}.id = {int(d[0])}'
        params[f'd{r}'] = [int(u) for u in d]
        return f'r{r}.id IN $d{r}'
    hit = None
    if hits:
        ors = []
        for r, d in sorted(hits.items()):
            params[f'h{r}'] = [int(u) for u in d]
            ors.append(f'r{r}.id IN $h{r}')
        hit = '(' + ' OR '.join(ors) + ')'
    inj = _pairs(k, adjacent, doms, form)
    if form != 'seeded':
        pats, where, bound = [], [], set()

        def node(r):
            if r in bound:
                return f'(r{r})'
            bound.add(r)
            return f'(r{r}:{label})'
        for r, s, l in edges:
            pats.append(f'{node(r)}-[:L]-{node(s)}')
            if l is not None:
                where.append(_metric(identity, r, s, l))
        for r in range(k):
            if r not in bound:
                pats.append(node(r))
        where += [p for p in (dom_pred(r) for r in range(k)) if p]
        where += [f'r{r}.id <> r{s}.id' for r, s in inj]
        if hit:
            where.append(hit)
        q = 'MATCH ' + ', '.join(pats) + (' WHERE ' + ' AND '.join(where) if where else '')
    else:
        size = lambda r: len(doms[r]) if doms.get(r) is not None else 10 ** 12
        nb = {r: set() for r in range(k)}
        for r, s, l in edges:
            nb[r].add(s); nb[s].add(r)
        order, seen = [], set()
        while len(order) < k:
            front = [r for r in range(k) if r not in seen and nb[r] & seen] or [r for r in range(k) if r not in seen]
            r = min(front, key=lambda r: (size(r), r))
            order.append(r); seen.add(r)
        clauses, bound = [], []
        for r in order:
            prev = [s for s in bound if s in nb[r]]
            if prev:
                pat = f'(r{prev[0]})-[:L]-(r{r}:{label})' + ''.join(f', (r{s})-[:L]-(r{r})' for s in prev[1:])
            else:
                pat = f'(r{r}:{label})'
            cond = [p for p in [dom_pred(r)] if p]
            cond += [_metric(identity, s, r, l) for (a, b, l) in edges if l is not None
                     for s in [a if b == r else b if a == r else None] if s is not None and s in bound]
            cond += [f'r{min(r, s)}.id <> r{max(r, s)}.id' for s in bound if (min(r, s), max(r, s)) in set(inj)]
            bound.append(r)
            if len(bound) == k and hit:
                cond.append(hit)
            c = 'MATCH ' + pat + (' WHERE ' + ' AND '.join(cond) if cond else '')
            if len(bound) < k:
                c += ' WITH ' + ', '.join(f'r{s}' for s in bound)
            clauses.append(c)
        q = ' '.join(clauses)
    q += ' RETURN ' + ', '.join(f'r{r}.id' for r in range(k)) + ' LIMIT 1'
    return q, params


def duck_sql(identity, doms, hits, form, con):
    """dbb.build_sql, with injectivity predicates pruned to possibly-overlapping domains (form 'pruned')."""
    if form == 'base':
        return dbb.build_sql(identity, doms, hits, con)
    k = int(identity['role_count'])
    eps = float(identity['length_tolerance'])
    froms, where, col = [], [], {}
    need_xyz = set()
    for j, (r, s, length, _) in enumerate(identity['role_edges']):
        froms.append(f'L e{j}')
        for role, c in ((r, f'e{j}.a'), (s, f'e{j}.b')):
            if role in col:
                where.append(f'{c} = {col[role]}')
            else:
                col[role] = c
        if length is not None:
            need_xyz.update((r, s))
    for r in range(k):
        if r not in col:
            froms.append(f'E n{r}')
            col[r] = f'n{r}.id'
    for r in sorted(need_xyz):
        froms.append(f'E p{r}')
        where.append(f'p{r}.id = {col[r]}')
    for j, (r, s, length, _) in enumerate(identity['role_edges']):
        if length is not None:
            where.append(f'abs(sqrt((p{r}.x-p{s}.x)^2+(p{r}.y-p{s}.y)^2+(p{r}.z-p{s}.z)^2) - {float(length)!r}) < {eps!r}')
    tmp = []
    for r, d in sorted(doms.items()):
        if d is None:
            continue
        if len(d) == 1:
            where.append(f'{col[r]} = {int(d[0])}')
        else:
            tmp.append((f'dom{r}', d))
            where.append(f'{col[r]} IN (SELECT v FROM dom{r})')
    adjacent = {(min(r, s), max(r, s)) for r, s, _, _ in identity['role_edges']}
    where += [f'{col[r]} <> {col[s]}' for r, s in _pairs(k, adjacent, doms, 'pruned')]
    if hits:
        ors = []
        for r, d in sorted(hits.items()):
            tmp.append((f'hit{r}', d))
            ors.append(f'{col[r]} IN (SELECT v FROM hit{r})')
        where.append('(' + ' OR '.join(ors) + ')')
    for name, d in tmp:
        con.execute(f'CREATE OR REPLACE TEMP TABLE {name} AS SELECT unnest(?::BIGINT[]) AS v', [list(map(int, d))])
    sql = 'SELECT ' + ', '.join(col[r] for r in range(k)) + ' FROM ' + ', '.join(froms)
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    return sql + ' LIMIT 1'


# ---------------------------------------------------------------- servers -------------
def _serve(method, host, conn_pipe):
    engine, form, conf = parse(method)
    threads, mem = (4, 8) if conf == '4t' else (1, 1)
    try:
        if engine == 'kuzu':
            os.environ['IDCON_KUZU_BUFFER'] = str(mem << 30)
            import importlib
            importlib.reload(kb)
            kb._DB.clear()
            con, _ = _kuzu_connection(host, threads, mem)
        elif engine == 'duckdb':
            con = _duck_connection(host, threads, mem, form)
        else:
            raise RuntimeError('neo4j does not use a fork server')
        conn_pipe.send(('ready', None))
    except Exception as exc:          # noqa: BLE001
        conn_pipe.send(('error', f'{type(exc).__name__}: {exc}'[:300]))
        return
    while True:
        try:
            pattern, doms, hits = conn_pipe.recv()
        except EOFError:
            return
        try:
            ident = dict(pattern, candidate_xyz=host['candidate_xyz'])
            if engine == 'kuzu':
                q, params = cypher(ident, doms, hits, form)
                res = con.execute(q, params)
                row = res.get_next() if res.has_next() else None
            elif form == 'pgq':
                row = con.execute(_duck_pgq(ident, doms, hits, con)).fetchone()
            else:
                row = con.execute(duck_sql(ident, doms, hits, form, con)).fetchone()
            conn_pipe.send(('ok', None if row is None else [int(v) for v in row]))
        except Exception as exc:      # noqa: BLE001
            conn_pipe.send(('error', f'{type(exc).__name__}: {exc}'[:300]))


def _kuzu_connection(host, threads, mem):
    import kuzu, shutil, tempfile, csv
    from pathlib import Path
    key = kb.host_key(host)
    path = kb.DBROOT / ('d6_' + key)
    fresh = not (path / '.complete').exists()
    if fresh and path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)
    db = kuzu.Database(str(path / 'db'), buffer_pool_size=mem << 30, max_num_threads=threads, read_only=not fresh)
    conn = kuzu.Connection(db, num_threads=threads)
    if fresh:
        conn.execute('CREATE NODE TABLE E(id INT64, x DOUBLE, y DOUBLE, z DOUBLE, PRIMARY KEY(id))')
        conn.execute('CREATE REL TABLE L(FROM E TO E)')
        with tempfile.TemporaryDirectory() as tmp:
            nf, ef = Path(tmp) / 'n.csv', Path(tmp) / 'e.csv'
            with nf.open('w', newline='') as f:
                w = csv.writer(f)
                for i, p in enumerate(host['candidate_xyz']):
                    w.writerow([i, p[0], p[1], p[2]])
            with ef.open('w', newline='') as f:
                w = csv.writer(f)
                for a, b in sorted({(min(a, b), max(a, b)) for a, b in host['candidate_edges'] if a != b}):
                    w.writerow([a, b])
            conn.execute(f"COPY E FROM '{nf}' (HEADER=false)")
            conn.execute(f"COPY L FROM '{ef}' (HEADER=false)")
        (path / '.complete').write_text('ok')
        del conn, db
        db = kuzu.Database(str(path / 'db'), buffer_pool_size=mem << 30, max_num_threads=threads, read_only=True)
        conn = kuzu.Connection(db, num_threads=threads)
    conn._keep = db
    return conn, None


def _duck_connection(host, threads, mem, form):
    import duckdb, pandas as pd
    con = duckdb.connect(':memory:')
    temp_dir = f'{dbb.TEMP}_{os.getpid()}'
    os.makedirs(temp_dir, exist_ok=True)
    con.execute(f"SET threads={threads}; SET memory_limit='{mem}GB'; SET preserve_insertion_order=false; "
                f"SET temp_directory='{temp_dir}'")
    xyz = host['candidate_xyz']
    con.register('nodes_df', pd.DataFrame(dict(id=range(len(xyz)), x=[p[0] for p in xyz],
                                               y=[p[1] for p in xyz], z=[p[2] for p in xyz])))
    pairs = sorted({(min(a, b), max(a, b)) for a, b in host['candidate_edges'] if a != b})
    con.register('edges_df', pd.DataFrame(dict(a=[p[0] for p in pairs] + [p[1] for p in pairs],
                                               b=[p[1] for p in pairs] + [p[0] for p in pairs])))
    con.execute('CREATE TABLE E AS SELECT * FROM nodes_df')
    con.execute('CREATE TABLE L AS SELECT * FROM edges_df')
    con.execute('CREATE INDEX la ON L(a)')
    con.unregister('nodes_df'); con.unregister('edges_df')
    if form == 'pgq':
        con.execute('LOAD duckpgq')
        con.execute('CREATE PROPERTY GRAPH g VERTEX TABLES (E) EDGE TABLES '
                    '(L SOURCE KEY (a) REFERENCES E (id) DESTINATION KEY (b) REFERENCES E (id))')
    return con


def _duck_pgq(identity, doms, hits, con):
    """SQL/PGQ through DuckPGQ: one GRAPH_TABLE whose MATCH lists one path pattern per pattern edge
    (every vertex and edge bound to a variable and a label, as DuckPGQ requires); domains and the
    counterexample disjunction as IN-subqueries over temporary tables; injectivity pruned."""
    k = int(identity['role_count'])
    edges = [(r, s, l) for r, s, l, _ in identity['role_edges']]
    adjacent = {(min(r, s), max(r, s)) for r, s, _ in edges}
    pats, where, seen = [], [], set()
    for j, (r, s, l) in enumerate(edges):
        pats.append(f'(r{r}:E)-[e{j}:L]-(r{s}:E)')
        seen.update((r, s))
        if l is not None:
            where.append(_metric(identity, r, s, l))
    for r in range(k):
        if r not in seen:
            pats.append(f'(r{r}:E)')

    def table(name, d):
        con.execute(f'CREATE OR REPLACE TEMP TABLE {name} AS SELECT unnest(?::BIGINT[]) AS v', [list(map(int, d))])
        return f'(SELECT v FROM {name})'
    for r in range(k):
        d = doms.get(r)
        if d is None:
            continue
        where.append(f'r{r}.id = {int(d[0])}' if len(d) == 1 else f'r{r}.id IN {table(f"pd{r}", d)}')
    where += [f'r{r}.id <> r{s}.id' for r, s in _pairs(k, adjacent, doms, 'pruned')]
    if hits:
        where.append('(' + ' OR '.join(f'r{r}.id IN {table(f"ph{r}", d)}' for r, d in sorted(hits.items())) + ')')
    cols = ', '.join(f'r{r}.id AS v{r}' for r in range(k))
    return (f"FROM GRAPH_TABLE (g MATCH {', '.join(pats)}" + (' WHERE ' + ' AND '.join(where) if where else '') +
            f" COLUMNS ({cols})) LIMIT 1")


# ---------------------------------------------------------------- Neo4j ---------------
class Neo4j:
    """One driver for the resident Neo4j server; every host is a node label."""
    driver = None
    zombies = 0
    restarts = 0

    @classmethod
    def get(cls):
        if cls.driver is None:
            from neo4j import GraphDatabase
            cls.driver = GraphDatabase.driver(NEO4J_URI, auth=NEO4J_AUTH)
        return cls.driver


def neo4j_label(identity):
    return 'H' + kb.host_key(identity)


def neo4j_ask(identity, doms, hits, end, form):
    """One query with a server-side transaction timeout; a watchdog terminates the transaction
    (TERMINATE TRANSACTIONS) when the budget is exceeded, because Neo4j does not check the timeout in
    every operator (amendment D6-D).  A terminated or timed-out query is stopped, not exhausted."""
    import threading, uuid
    from neo4j import Query
    from neo4j.exceptions import ClientError, TransientError, DatabaseError, ServiceUnavailable
    rest = end - time.perf_counter()
    if rest <= 0.001:
        raise Budget()
    q, params = cypher(identity, doms, hits, 'base' if form == 'base' else form, label=neo4j_label(identity))
    tag = uuid.uuid4().hex
    stop = threading.Event()

    def watchdog():
        if stop.wait(rest + 0.2):
            return
        try:
            with Neo4j.get().session(database='system') as adm:
                ids = [r['transactionId'] for r in adm.run(
                    'SHOW TRANSACTIONS YIELD transactionId, metaData WHERE metaData.idcon = $t RETURN transactionId', t=tag)]
                if ids:
                    adm.run('TERMINATE TRANSACTIONS $ids', ids=ids).consume()
        except Exception:
            pass
    th = threading.Thread(target=watchdog, daemon=True); th.start()
    box = {}

    def work():
        try:
            with Neo4j.get().session(database='neo4j') as s:
                box['rec'] = s.run(Query(q, timeout=rest, metadata={'idcon': tag}), params).single()
        except BaseException as exc:      # noqa: BLE001
            box['exc'] = exc
    wt = threading.Thread(target=work, daemon=True); wt.start()
    wt.join(rest + 0.3)
    stop.set()
    if wt.is_alive():                       # the server keeps the terminated query running: abandon it;
        Neo4j.zombies += 1                  # the server is restarted before the next run's timer starts
        raise Budget()
    if 'exc' in box:
        exc = box['exc']
        msg = str(exc)
        if isinstance(exc, (ClientError, TransientError, DatabaseError, ServiceUnavailable)) and \
                (time.perf_counter() >= end or 'imeout' in msg or 'erminated' in msg):
            raise Budget()
        raise RuntimeError(f'{type(exc).__name__}: {msg}'[:300])
    if time.perf_counter() > end:
        raise Budget()
    rec = box.get('rec')
    return None if rec is None else [int(v) for v in rec.values()]


def neo4j_restart_if_needed():
    """Kill and restart the Neo4j server after an abandoned query (outside every timer), as other engines'
    processes are killed at the budget.  Returns the restart seconds or None."""
    if not Neo4j.zombies:
        return None
    import subprocess, sys as _sys
    from pathlib import Path as _P
    t = time.perf_counter()
    if Neo4j.driver is not None:
        try:
            Neo4j.driver.close()
        except Exception:
            pass
        Neo4j.driver = None
    store = _P(__file__).resolve().parents[1] / 'diagnostic/neo4j_store.py'
    subprocess.run(['pkill', '-9', '-f', 'org.neo4j'], check=False)
    time.sleep(2)
    subprocess.run([_sys.executable, str(store), 'start'], check=True, capture_output=True)
    Neo4j.zombies = 0
    Neo4j.restarts += 1
    return time.perf_counter() - t


# ---------------------------------------------------------------- reduction -----------
class Budget(Exception):
    pass


_SERVERS = {}


class Server:
    def __init__(self, method, identity):
        ctx = mp.get_context('fork')
        self.parent, child = ctx.Pipe()
        host = dict(candidate_xyz=identity['candidate_xyz'], candidate_edges=identity['candidate_edges'])
        t = time.perf_counter()
        self.p = ctx.Process(target=_serve, args=(method, host, child), daemon=True)
        self.p.start(); child.close()
        status, info = self.parent.recv()
        self.load = time.perf_counter() - t
        if status != 'ready':
            self.close()
            raise RuntimeError(info)

    def query(self, pattern, doms, hits, end):
        rest = end - time.perf_counter()
        if rest <= 0.0005:
            raise Budget()
        self.parent.send((pattern, doms, hits))
        if not self.parent.poll(rest):
            self.close()
            raise Budget()
        status, row = self.parent.recv()
        if status != 'ok':
            raise RuntimeError(row)
        if time.perf_counter() > end:
            raise Budget()
        return row

    def alive(self):
        return self.p.is_alive()

    def close(self):
        pid = self.p.pid
        if self.p.is_alive():
            self.p.kill()
        self.p.join()
        if pid:
            shutil.rmtree(f'{dbb.TEMP}_{pid}', ignore_errors=True)


def prepare(method, identity):
    if parse(method)[0] == 'neo4j':
        return neo4j_restart_if_needed()
    key = (method, kb.host_key(identity))
    srv = _SERVERS.get(key)
    if srv is not None and srv.alive():
        return None
    for k in [k for k in _SERVERS if k[0] == method]:
        _SERVERS.pop(k).close()
    srv = Server(method, identity)
    _SERVERS[key] = srv
    return srv.load


def shutdown():
    for s in _SERVERS.values():
        s.close()
    _SERVERS.clear()


def diagnose_tables(method, identity, tables, base, budget, hook=None):
    engine, form, conf = parse(method)
    start = time.perf_counter(); end = start + budget
    mappings = []
    pattern = {k: identity[k] for k in ('role_count', 'role_edges', 'length_tolerance', 'coordinate_tolerance')}
    try:
        k = int(identity['role_count'])
        anchors = kb._anchors(identity)
        doms = {r: None for r in range(k)}
        for r, d in identity.get('role_domains', {}).items():
            doms[int(r)] = sorted(d)
        for r, u in anchors.items():
            doms[r] = [u] if doms[r] is None or u in set(doms[r]) else []
        if any(d == [] for d in doms.values()):
            return dict(label='UNKNOWN', reason='identity_inconsistent', certificate=True, mappings=[],
                        seconds=time.perf_counter() - start)
        if engine == 'neo4j':
            ident = dict(pattern, candidate_xyz=identity['candidate_xyz'], candidate_edges=identity['candidate_edges'])
            raw = lambda d, h: neo4j_ask(ident, d, h, end, form)
        else:
            srv = _SERVERS.get((method, kb.host_key(identity)))
            if srv is None or not srv.alive():
                raise RuntimeError('server not prepared')
            raw = lambda d, h: srv.query(pattern, d, h, end)

        def ask(d, h):
            if hook:
                hook.begin()
            try:
                row = raw(d, h)
            except Budget:
                if hook:
                    hook.end('stopped:Budget')
                raise
            except RuntimeError:
                if hook:
                    hook.end('stopped:error')
                raise
            if hook:
                hook.end('unsat' if row is None else 'sat')
            return row

        first = ask(doms, {})
        if first is None:
            result = dict(label='UNKNOWN', reason='identity_inconsistent', certificate=True)
        else:
            mappings.append(first)
            state = max([base] + [tables[r][first[r]] for r in tables])
            if state == U:
                result = dict(label='UNKNOWN', reason='missing_evidence_witness', certificate=True)
            else:
                other = None
                if state == V:
                    d2 = dict(doms)
                    for r, values in tables.items():
                        bd = doms[r] if doms[r] is not None else range(len(values))
                        d2[r] = [u for u in bd if values[u] <= U]
                    if not any(d == [] for d in d2.values()):
                        other = ask(d2, {})
                else:
                    hits = {}
                    for r, values in tables.items():
                        bd = doms[r] if doms[r] is not None else range(len(values))
                        hl = [u for u in bd if values[u] >= U]
                        if hl:
                            hits[r] = hl
                    if hits:
                        other = ask(doms, hits)
                if other is None:
                    result = dict(label=['SATISFIES', 'UNKNOWN', 'VIOLATES'][state],
                                  reason='counterexample_excluded', certificate=True)
                else:
                    mappings.append(other)
                    result = dict(label='UNKNOWN', reason='conflicting_identity_witnesses', certificate=True)
    except Budget:
        result = dict(label='UNKNOWN', reason='budget', certificate=False)
    except ValueError as exc:
        result = dict(label='UNKNOWN', reason='identity_binding_unsupported', certificate=False, detail=str(exc)[:300])
    except RuntimeError as exc:
        result = dict(label='UNKNOWN', reason='runtime_error', certificate=False, detail=str(exc)[:300])
    result['mappings'] = mappings
    result['seconds'] = time.perf_counter() - start
    return result
