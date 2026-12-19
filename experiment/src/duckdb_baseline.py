"""Relational consensus: the two-query reduction as SQL joins on DuckDB (design record:
results/pvldb/design_d4.json).

SQL/PGQ evaluates a fixed-length pattern as joins over vertex and edge tables; this adapter
writes those joins directly (DuckDB 1.5.6; the DuckPGQ extension could not be installed on
the D2 machine).  Each host is loaded once (edge table L(a, b) with both directions, vertex
table E(id, x, y, z)) outside the timed run.  Per query:

  SELECT v0, ..., vk FROM (joins of L, one alias per pattern edge, E for isolated roles)
  WHERE domain semi-joins (temporary tables), anchors, injectivity, metric edges,
        and the counterexample disjunction as one OR
  LIMIT 1

One DuckDB thread, memory limit 1 GB.  The budget is enforced by interrupting the
connection; an interrupted query is stopped, not exhausted.
"""
import os, threading, time

import kuzu_baseline as kb

THREADS = int(os.environ.get('IDCON_DUCKDB_THREADS', 1))
MEMORY = os.environ.get('IDCON_DUCKDB_MEMORY', '1GB')
TEMP = os.environ.get('IDCON_DUCKDB_TEMP', '/tmp/idcon_duckdb_tmp')   # Amendment D4-A: spill files off the synced folder
_DB = {}
LOADS = {}


def connection(identity):
    import duckdb
    key = kb.host_key(identity)
    if key in _DB:
        return _DB[key], None
    _DB.clear()
    t = time.perf_counter()
    con = duckdb.connect(':memory:')
    temp_dir = f'{TEMP}_{os.getpid()}'
    os.makedirs(temp_dir, exist_ok=True)
    con.execute(f"SET threads={THREADS}; SET memory_limit='{MEMORY}'; SET preserve_insertion_order=false; "
                f"SET temp_directory='{temp_dir}'")
    import pandas as pd
    xyz = identity['candidate_xyz']
    con.register('nodes_df', pd.DataFrame(dict(id=range(len(xyz)), x=[p[0] for p in xyz],
                                               y=[p[1] for p in xyz], z=[p[2] for p in xyz])))
    pairs = sorted({(min(a, b), max(a, b)) for a, b in identity['candidate_edges'] if a != b})
    con.register('edges_df', pd.DataFrame(dict(a=[p[0] for p in pairs] + [p[1] for p in pairs],
                                               b=[p[1] for p in pairs] + [p[0] for p in pairs])))
    con.execute('CREATE TABLE E AS SELECT * FROM nodes_df')
    con.execute('CREATE TABLE L AS SELECT * FROM edges_df')
    con.execute('CREATE INDEX la ON L(a)')
    con.unregister('nodes_df'); con.unregister('edges_df')
    LOADS[key] = time.perf_counter() - t
    _DB[key] = con
    return con, LOADS[key]


def build_sql(identity, doms, hits, con):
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
            name = f'dom{r}'
            tmp.append((name, d))
            where.append(f'{col[r]} IN (SELECT v FROM {name})')
    adjacent = {(min(r, s), max(r, s)) for r, s, _, _ in identity['role_edges']}
    for r in range(k):
        for s in range(r + 1, k):
            if (r, s) not in adjacent:
                where.append(f'{col[r]} <> {col[s]}')
    if hits:
        ors = []
        for r, d in sorted(hits.items()):
            name = f'hit{r}'
            tmp.append((name, d))
            ors.append(f'{col[r]} IN (SELECT v FROM {name})')
        where.append('(' + ' OR '.join(ors) + ')')
    for name, d in tmp:
        con.execute(f'CREATE OR REPLACE TEMP TABLE {name} AS SELECT unnest(?::BIGINT[]) AS v', [list(map(int, d))])
    sql = 'SELECT ' + ', '.join(col[r] for r in range(k)) + ' FROM ' + ', '.join(froms)
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    return sql + ' LIMIT 1'


def ask(con, identity, doms, hits, end):
    import duckdb
    rest = end - time.perf_counter()
    if rest <= 0.001:
        raise kb.Budget()
    timer = threading.Timer(rest, con.interrupt)
    timer.start()
    try:
        sql = build_sql(identity, doms, hits, con)
        row = con.execute(sql).fetchone()
    except duckdb.InterruptException:
        raise kb.Budget()
    except duckdb.OutOfMemoryException as exc:
        raise RuntimeError(f'out of memory: {exc}'[:300])
    finally:
        timer.cancel()
    if time.perf_counter() > end:
        raise kb.Budget()
    return None if row is None else [int(v) for v in row]


def diagnose_tables(identity, tables, base, budget):
    return kb.diagnose_tables(identity, tables, base, budget, query=ask, connect=connection)
