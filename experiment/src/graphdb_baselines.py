"""Database engines as consensus solvers (design record: results/pvldb/design_d4.json).

Two engines, each run as a resident server process per host (the host is loaded once,
outside the timed runs, and the load time is recorded):
  kuzu_cypher   Kùzu 0.11.3, embedded property-graph database; each query of the two-query
                reduction is one Cypher MATCH ... WHERE ... RETURN ... LIMIT 1 statement
                (kuzu_baseline.build_query)
  duckdb_sql    DuckDB 1.5.6, the same pattern as a SQL self-join over an edge table with
                LIMIT 1, the form into which SQL/PGQ compiles a fixed-length pattern
                (duckdb_baseline.build_sql; the DuckPGQ extension could not be installed)
The parent sends each query to the server and waits up to the remaining budget; when the
budget is exceeded the server is killed (as LAD2025, Glasgow and CaDiCaL processes are) and
the run returns no answer.  A completed query with no row is a refutation by the engine's
exhaustive evaluation.  The counterexample disjunction is posed as one OR clause.
Restarting a killed server happens before the next run's timer starts.
"""
import multiprocessing as mp
import time

import kuzu_baseline as kb

S, U, V = 0, 1, 2
_SERVERS = {}
LOADS = {}


class Budget(Exception):
    pass


def _serve(engine, host, conn_pipe):
    import json
    try:
        if engine == 'kuzu_cypher':
            kb._DB.clear()
            con, _ = kb.connection(host)
        else:
            import duckdb_baseline as db
            db._DB.clear()
            con, _ = db.connection(host)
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
            if engine == 'kuzu_cypher':
                q, params = kb.build_query(ident, doms, hits)
                res = con.execute(q, params)
                row = res.get_next() if res.has_next() else None
            else:
                import duckdb_baseline as db
                row = con.execute(db.build_sql(ident, doms, hits, con)).fetchone()
            conn_pipe.send(('ok', None if row is None else [int(v) for v in row]))
        except Exception as exc:      # noqa: BLE001
            conn_pipe.send(('error', f'{type(exc).__name__}: {exc}'[:300]))


class Server:
    def __init__(self, engine, identity):
        ctx = mp.get_context('fork')
        self.parent, child = ctx.Pipe()
        host = dict(candidate_xyz=identity['candidate_xyz'], candidate_edges=identity['candidate_edges'])
        t = time.perf_counter()
        self.p = ctx.Process(target=_serve, args=(engine, host, child), daemon=True)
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
        if self.p.is_alive():
            self.p.kill()
        self.p.join()


def prepare(engine, identity):
    """Start (outside the timer) the resident server of this host; returns load seconds or None."""
    key = (engine, kb.host_key(identity))
    srv = _SERVERS.get(key)
    if srv is not None and srv.alive():
        return None
    for k in [k for k in _SERVERS if k[0] == engine]:
        _SERVERS.pop(k).close()
    srv = Server(engine, identity)
    _SERVERS[key] = srv
    LOADS.setdefault(key[1] + '|' + engine, []).append(srv.load)
    return srv.load


def shutdown():
    for s in _SERVERS.values():
        s.close()
    _SERVERS.clear()


def diagnose_tables(engine, identity, tables, base, budget, hook=None):
    """Two-query reduction over a resident engine server (call prepare() before the timer)."""
    start = time.perf_counter(); end = start + budget
    mappings = []
    pattern = {k: identity[k] for k in ('role_count', 'role_edges', 'length_tolerance', 'coordinate_tolerance')}
    try:
        srv = _SERVERS.get((engine, kb.host_key(identity)))
        if srv is None or not srv.alive():
            raise RuntimeError('server not prepared')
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

        def ask(d, hits):
            if hook:
                hook.begin()
            try:
                row = srv.query(pattern, d, hits, end)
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
            if state == V and base == V:
                result = dict(label='VIOLATES', reason='global_state_violates', certificate=True)
            elif state == U:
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
