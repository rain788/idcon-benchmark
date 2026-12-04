"""Graph-database consensus: the two-query reduction as Cypher on Kùzu (design record:
results/pvldb/design_d4.json).

Kùzu 0.11.3 (embedded property-graph database, Cypher).  Each host is loaded once into an
on-disk database (node table E(id, x, y, z), relationship table L) outside the timed run;
the load time is recorded separately.  A task issues the queries of the reduction as
Cypher MATCH ... RETURN ... LIMIT 1 statements over one connection:

  MATCH (r0:E)-[:L]-(r1:E), ...                      one pattern per pattern edge
  WHERE r0.id IN $d0 AND ...                         unary domains and anchors
    AND r0.id <> r2.id AND ...                       injectivity (non-adjacent role pairs)
    AND abs(sqrt(...) - l) < eps                     metric edges
    AND (r3.id IN $h3 OR r5.id IN $h5)               counterexample disjunction, one clause
  RETURN r0.id, r1.id, ... LIMIT 1

The query timeout is the remaining budget.  A query that times out is *stopped*, not
exhausted: the run returns no answer.  An empty result of a query that completed is a
refutation by the engine's exhaustive evaluation.
"""
import os, shutil, tempfile, time
from pathlib import Path

S, U, V = 0, 1, 2
DBROOT = Path(os.environ.get('IDCON_KUZU_DB', Path(tempfile.gettempdir()) / 'idcon_kuzu'))
BUFFER = int(os.environ.get('IDCON_KUZU_BUFFER', 1 << 30))
_DB = {}
LOADS = {}


class Budget(Exception):
    pass


def host_key(identity):
    import hashlib
    h = hashlib.sha256()
    h.update(str(len(identity['candidate_xyz'])).encode())
    for e in identity['candidate_edges'][:2000]:
        h.update(f'{e[0]},{e[1]};'.encode())
    h.update(str(len(identity['candidate_edges'])).encode())
    return h.hexdigest()[:16]


def connection(identity):
    """Open (and on first use build) the database of this host; return (conn, load seconds or None)."""
    import kuzu
    key = host_key(identity)
    if key in _DB:
        return _DB[key][1], None
    for k in list(_DB):                    # one host open at a time
        del _DB[k]
    path = DBROOT / key
    t = time.perf_counter()
    fresh = not (path / '.complete').exists()
    if fresh and path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)
    db = kuzu.Database(str(path / 'db'), buffer_pool_size=BUFFER, max_num_threads=1, read_only=not fresh)
    conn = kuzu.Connection(db, num_threads=1)
    if fresh:
        import csv
        conn.execute('CREATE NODE TABLE E(id INT64, x DOUBLE, y DOUBLE, z DOUBLE, PRIMARY KEY(id))')
        conn.execute('CREATE REL TABLE L(FROM E TO E)')
        with tempfile.TemporaryDirectory() as tmp:
            nf, ef = Path(tmp) / 'n.csv', Path(tmp) / 'e.csv'
            with nf.open('w', newline='') as f:
                w = csv.writer(f)
                for i, p in enumerate(identity['candidate_xyz']):
                    w.writerow([i, p[0], p[1], p[2]])
            with ef.open('w', newline='') as f:
                w = csv.writer(f)
                for a, b in sorted({(min(a, b), max(a, b)) for a, b in identity['candidate_edges'] if a != b}):
                    w.writerow([a, b])
            conn.execute(f"COPY E FROM '{nf}' (HEADER=false)")
            conn.execute(f"COPY L FROM '{ef}' (HEADER=false)")
        (path / '.complete').write_text('ok')
    load = time.perf_counter() - t
    _DB[key] = (db, conn)
    LOADS[key] = load
    return conn, load


def _anchors(identity):
    import math
    out = {}
    tol = float(identity['coordinate_tolerance'])
    xyz = identity['candidate_xyz']
    for r, p in identity.get('registered_positions', {}).items():
        hits = [u for u, q in enumerate(xyz) if max(abs(q[i] - float(p[i])) for i in range(3)) < tol]
        if len(hits) != 1:
            raise ValueError('anchor not unique')
        out[int(r)] = hits[0]
    return out


def build_query(identity, doms, hits):
    """Cypher text and parameters.  doms: role -> list of allowed ids (or None); hits: role -> list (disjunction)."""
    k = int(identity['role_count'])
    eps = float(identity['length_tolerance'])
    pats, where, params = [], [], {}
    adjacent = set()
    covered = set()
    bound = set()

    def node(r):
        if r in bound:
            return f'(r{r})'
        bound.add(r)
        return f'(r{r}:E)'
    for r, s, length, _ in identity['role_edges']:
        pats.append(f'{node(r)}-[:L]-{node(s)}')
        adjacent.add((min(r, s), max(r, s)))
        covered.update((r, s))
        if length is not None:
            where.append(f'abs(sqrt((r{r}.x-r{s}.x)*(r{r}.x-r{s}.x)+(r{r}.y-r{s}.y)*(r{r}.y-r{s}.y)'
                         f'+(r{r}.z-r{s}.z)*(r{r}.z-r{s}.z)) - {float(length)!r}) < {eps!r}')
    for r in range(k):
        if r not in covered:
            pats.append(node(r))
    for r, d in sorted(doms.items()):
        if d is None:
            continue
        if len(d) == 1:
            where.append(f'r{r}.id = {int(d[0])}')
        else:
            params[f'd{r}'] = [int(u) for u in d]
            where.append(f'r{r}.id IN $d{r}')
    for r in range(k):
        for s in range(r + 1, k):
            if (r, s) not in adjacent:
                where.append(f'r{r}.id <> r{s}.id')
    if hits:
        ors = []
        for r, d in sorted(hits.items()):
            params[f'h{r}'] = [int(u) for u in d]
            ors.append(f'r{r}.id IN $h{r}')
        where.append('(' + ' OR '.join(ors) + ')')
    q = 'MATCH ' + ', '.join(pats)
    if where:
        q += ' WHERE ' + ' AND '.join(where)
    q += ' RETURN ' + ', '.join(f'r{r}.id' for r in range(k)) + ' LIMIT 1'
    return q, params


def ask(conn, identity, doms, hits, end):
    """One existential query; returns an identity or None (exhausted); raises Budget when stopped."""
    rest = end - time.perf_counter()
    if rest <= 0.001:
        raise Budget()
    q, params = build_query(identity, doms, hits)
    conn.set_query_timeout(max(1, int(rest * 1000)))
    try:
        res = conn.execute(q, params)
        row = res.get_next() if res.has_next() else None
    except RuntimeError as exc:
        if 'interrupt' in str(exc).lower() or 'timeout' in str(exc).lower():
            raise Budget()
        raise
    if time.perf_counter() > end:
        raise Budget()
    return None if row is None else [int(v) for v in row]


def diagnose_tables(identity, tables, base, budget, query=None, connect=None):
    """Two-query reduction (same restrictions as the SAT model: the disjunction is one clause)."""
    query = query or ask
    connect = connect or connection
    start = time.perf_counter(); end = start + budget
    mappings = []
    try:
        conn, _ = connect(identity)
        k = int(identity['role_count'])
        anchors = _anchors(identity)
        doms = {r: None for r in range(k)}
        for r, d in identity.get('role_domains', {}).items():
            doms[int(r)] = sorted(d)
        for r, u in anchors.items():
            doms[r] = [u] if doms[r] is None or u in set(doms[r]) else []
        if any(d == [] for d in doms.values()):
            return dict(label='UNKNOWN', reason='identity_inconsistent', certificate=True, mappings=[],
                        seconds=time.perf_counter() - start)

        def restrict(h):           # T(y) <= h: checked roles avoid states > h
            out = dict(doms)
            for r, values in tables.items():
                base_d = doms[r] if doms[r] is not None else range(len(values))
                out[r] = [u for u in base_d if values[u] <= h]
            return out

        def at_least(l):           # T(y) >= l: some checked role has state >= l
            hits = {}
            for r, values in tables.items():
                base_d = doms[r] if doms[r] is not None else range(len(values))
                hits[r] = [u for u in base_d if values[u] >= l]
            hits = {r: d for r, d in hits.items() if d}
            return hits

        first = query(conn, identity, doms, {}, end)
        if first is None:
            result = dict(label='UNKNOWN', reason='identity_inconsistent', certificate=True)
        else:
            mappings.append(first)
            state = max([base] + [tables[r][first[r]] for r in tables])
            if state == V and base == V:
                result = dict(label='VIOLATES', reason='global_state_violates', certificate=True)
            elif state == U:
                result = dict(label='UNKNOWN', reason='missing_evidence_witness', certificate=True)
            else:
                if state == V:
                    d2 = restrict(U)
                    other = None if any(d == [] for d in d2.values()) else query(conn, identity, d2, {}, end)
                else:
                    hits = at_least(U)
                    other = None if not hits else query(conn, identity, doms, hits, end)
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
