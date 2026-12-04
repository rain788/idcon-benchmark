"""Incremental SAT consensus and the homomorphic identity space (design record:
results/pvldb/design_d4.json).

SAT-inc: the encoding of sat_baseline.py (independent/cnf_encoding.py: one value per role,
at-most-one role per entity, support clauses for pattern and metric edges; anchors, unary
domains and degree bound applied to the domains) loaded once into one CaDiCaL 1.9.5
solver (PySAT) in a forked child process; the two queries of the reduction are solved
under assumptions on that solver, which keeps its learnt clauses between them.  The
budget is enforced by killing the child; a killed solve is stopped, not exhausted.

Homomorphic space (hom_labels): the same encoding without the at-most-one-per-entity
constraints, without the degree bound and without excluding anchored entities from the
other roles' domains, i.e. the identity space of GQL / SQL-PGQ default (homomorphism)
semantics.  Each state s in {S, U, V} is decided by one solve under assumptions, as for the
references; the label follows from the set of reachable states.
"""
import sys, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'independent'))
from cnf_encoding import S, U, V, Space, CNF, encode, decode  # noqa: E402


class Budget(Exception):
    pass


class _Child:
    """One CaDiCaL 1.9.5 solver (PySAT) in a forked child process that keeps its state
    between queries; the parent waits for each answer up to the budget and kills the
    child when it is exceeded (PySAT's CaDiCaL cannot be interrupted in process)."""

    def __init__(self, cnf):
        import multiprocessing as mp
        ctx = mp.get_context('fork')
        self.parent, child = ctx.Pipe()
        self.p = ctx.Process(target=_serve, args=(cnf.clauses, child), daemon=True)
        self.p.start()
        child.close()

    def solve(self, assumptions, end):
        rest = end - time.perf_counter()
        if rest <= 0:
            raise Budget()
        self.parent.send(list(assumptions))
        if not self.parent.poll(rest):
            self.close(); raise Budget()
        ok, model = self.parent.recv()
        if time.perf_counter() > end:
            raise Budget()
        return ok, model

    def close(self):
        if self.p.is_alive():
            self.p.kill()
        self.p.join()


def _serve(clauses, conn):
    from pysat.solvers import Solver
    s = Solver(name='cadical195', bootstrap_with=clauses)
    while True:
        try:
            assumptions = conn.recv()
        except EOFError:
            return
        ok = s.solve(assumptions=assumptions)
        conn.send((ok, s.get_model() if ok else None))


def selectors(cnf, x, doms, tables):
    a = {h: cnf.var() for h in (S, U)}      # a_h : T(y) <= h
    b = {l: cnf.var() for l in (U, V)}      # b_l : T(y) >= l
    for h, sel in a.items():
        for r, values in tables.items():
            for u in doms[r]:
                if values[u] > h:
                    cnf.add([-sel, -x[(r, u)]])
    for l, sel in b.items():
        cnf.add([-sel] + [x[(r, u)] for r, values in tables.items() for u in sorted(doms[r]) if values[u] >= l])
    return a, b


def diagnose_tables(identity, tables, base, budget, query_hook=None):
    start = time.perf_counter(); end = start + budget
    mappings = []
    solver = None

    def left():
        if time.perf_counter() > end:
            raise Budget()
    try:
        space = Space(identity)
        doms = space.base_domains(tick=left)
        cnf, x = encode(space, doms, tick=left)
        if cnf is None:
            return dict(label='UNKNOWN', reason='identity_inconsistent', certificate=True,
                        mappings=[], seconds=time.perf_counter() - start)
        a, b = selectors(cnf, x, doms, tables)
        left()
        solver = _Child(cnf)

        def ask(assumptions):
            if query_hook:
                query_hook.begin()
            try:
                ok, model = solver.solve(assumptions, end)
            except Budget:
                if query_hook:
                    query_hook.end('stopped:Budget')
                raise
            if query_hook:
                query_hook.end('sat' if ok else 'unsat')
            if not ok:
                return None
            y = decode(space, x, model)
            return y, max([base] + [tables[r][y[r]] for r in tables])

        first = ask([])
        if first is None:
            result = dict(label='UNKNOWN', reason='identity_inconsistent', certificate=True)
        else:
            mappings.append(first[0]); state = first[1]
            if state == V and base == V:
                result = dict(label='VIOLATES', reason='global_state_violates', certificate=True)
            elif state == U:
                result = dict(label='UNKNOWN', reason='missing_evidence_witness', certificate=True)
            else:
                other = ask([a[U]]) if state == V else ask([b[U]])
                if other is None:
                    result = dict(label=['SATISFIES', 'UNKNOWN', 'VIOLATES'][state],
                                  reason='counterexample_excluded', certificate=True)
                else:
                    mappings.append(other[0])
                    result = dict(label='UNKNOWN', reason='conflicting_identity_witnesses', certificate=True)
    except Budget:
        result = dict(label='UNKNOWN', reason='budget', certificate=False)
    except ValueError as exc:
        result = dict(label='UNKNOWN', reason='identity_binding_unsupported', certificate=False, detail=str(exc)[:300])
    finally:
        if solver is not None:
            solver.close()
    result['mappings'] = mappings
    result['seconds'] = time.perf_counter() - start
    return result


# ------------------------------------------------------------------ homomorphic semantics
def hom_domains(space):
    doms = []
    for r in range(space.k):
        d = {space.anchor[r]} if r in space.anchor else set(range(space.n))
        if r in space.unary:
            d &= space.unary[r]
        doms.append(d)
    return doms


def hom_encode(space, doms):
    if any(not d for d in doms):
        return None, None
    cnf = CNF(); x = {}
    for r in range(space.k):
        for u in sorted(doms[r]):
            x[(r, u)] = cnf.var()
    for r in range(space.k):
        lits = [x[(r, u)] for u in sorted(doms[r])]
        cnf.add(lits); cnf.amo(lits)
    for (r, s) in space.pedges:
        for a, b in ((r, s), (s, r)):
            db = doms[b]
            for u in sorted(doms[a]):
                support = [x[(b, v)] for v in sorted(space.adj[u]) if v in db and space.edge_ok(a, b, u, v)]
                cnf.add([-x[(a, u)]] + support)
    return cnf, x


def check_hom(space, tables, base, y):
    """Replay a homomorphic identity against the raw task: domains, anchors, edges (no injectivity)."""
    for r, u in space.anchor.items():
        if y[r] != u:
            return None
    for r, d in space.unary.items():
        if y[r] not in d:
            return None
    for (r, s) in space.pedges:
        if not space.edge_ok(r, s, y[r], y[s]):
            return None
    return max([base] + [tables[r][y[r]] for r in tables])


def hom_labels(identity, tables, base, budget):
    """Reachable states and label of the task under homomorphic semantics, or None when undecided."""
    start = time.perf_counter(); end = start + budget
    solver = None
    try:
        space = Space(identity)
        doms = hom_domains(space)
        cnf, x = hom_encode(space, doms)
        if cnf is None:
            return dict(label='EMPTY', states={}, seconds=time.perf_counter() - start)
        a, b = selectors(cnf, x, doms, tables)
        solver = _Child(cnf)
        reach, witness = {}, {}
        for s, assume in ((S, [a[S]]), (U, [a[U], b[U]]), (V, [b[V]])):
            if s < base:
                reach[s] = False
                continue
            ok, model = solver.solve(assume, end)
            reach[s] = bool(ok)
            if ok:
                y = decode(space, x, model)
                st = check_hom(space, tables, base, y)
                assert st == s or (s == U and st == U), (s, st)
                witness[s] = y
        states = {s for s, ok in reach.items() if ok}
        label = 'EMPTY' if not states else 'SATISFIES' if states == {S} else 'VIOLATES' if states == {V} else 'UNKNOWN'
        return dict(label=label, states=sorted(states), witnesses={str(k): v for k, v in witness.items()},
                    seconds=time.perf_counter() - start)
    except Budget:
        return dict(label=None, states=None, seconds=time.perf_counter() - start)
    except ValueError as exc:
        return dict(label=None, states=None, error=str(exc)[:200], seconds=time.perf_counter() - start)
    finally:
        if solver is not None:
            solver.close()
