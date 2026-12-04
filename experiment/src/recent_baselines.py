"""Two recent subgraph matchers as consensus engines (design record: results/pvldb/design_d6.json).

  asdmatch  ASDMatch (Li, Yu, He, PVLDB 18(11), 2025), decomposition-based matching
  cemr      CEMR (Yang et al., PVLDB 19(7), 2026), redundant-extension elimination

Both adapters were written and validated in stage 1 of the study (90 exhaustive permutation
cases and 3 boundary cases each; third_party/recent_baselines_provenance.json) and are used
here unchanged except that (a) the task's unary role domains are intersected into the domains
passed to the engines (the stage-1 tasks had none) and (b) the witness check is done inline.
Native patches (third_party/build_recent.py): unary domains are installed before the native
candidate filtering; metric edges are checked before a full mapping is accepted; the native
first-match limit stops the search.  CEMR's white-cell compression merges structurally equal
query vertices, so roles with different domains are made distinct by labelled pendant
vertices: the encoded pattern has 2q+1 vertices and CEMR's 32-vertex query limit restricts it
to q <= 15 roles; ASDMatch is limited to q <= 30.  Outside these limits a run returns
'unsupported' (no answer).  Each query starts one engine process: graph and domain conversion,
file I/O, start-up, native filtering, planning, search and output parsing are timed.  The
counterexample disjunction is split into one query per checked role, as for LAD.
"""
import os, re, time, tempfile, subprocess
from pathlib import Path

import networkx as nx

from projection_engine import graph_data, guard, Deadline, Unsupported
from full_benchmark_methods import rank_of

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'third_party/build/asdmatch/ASDMatch.out'
CEMR = ROOT / 'third_party/build/cemr_native/MatchOneQuery'
LIBS = os.environ.get('IDCON_RECENT_LIBS', str(ROOT / 'third_party/runtime_libs'))


class SolverError(RuntimeError):
    pass


def supported(identity, method='asdmatch'):
    return (method in ('asdmatch', 'cemr') and 1 <= identity['role_count'] <= (15 if method == 'cemr' else 30)
            and len(identity['candidate_xyz']) <= 99999)


def mapping_legal(identity, mapping, g, q):
    if len(set(mapping)) != len(mapping):
        return False
    return all(g.has_edge(mapping[r], mapping[s]) for r, s in q.edges)


def write_graph(path, g, data=False, method='asdmatch'):
    root = g.graph.get('adapter_root')
    labels = g.graph.get('adapter_labels', {u: int(u == root) for u in g})
    path.write_text('\n'.join([f't {len(g)} {g.number_of_edges()}' + (' ' + str(max(labels.values()) + 1) if data and method == 'cemr' else '')] +
                              [f'v {u} {labels[u]} {g.degree[u]}' for u in g] +
                              [f'e {u} {v}' + (' 0' if method == 'cemr' and not data else '') for u, v in g.edges]) + '\n')


def ask(identity, tables, base, restrictions, end, method='asdmatch'):
    guard(end); g, q, a = graph_data(identity); n = len(g); m = len(q)
    g0, q0 = g, q
    if m > n:
        return None, dict(input_cardinality_inconsistent=True)
    domains = [{a[r]} if r in a else set(g) - set(a.values()) for r in q]
    for r, d in identity.get('role_domains', {}).items():          # (a) the task's unary domains
        domains[int(r)] &= set(d)
    for r, permitted in restrictions.items():
        domains[r] &= set(permitted)
    if any(not d for d in domains):
        return None, {}
    g = g.copy(); q = q.copy()
    if method == 'cemr':
        gl = {u: 0 for u in g}; ql = {r: 0 for r in q}
        for r, d in enumerate(domains.copy()):
            qr = len(q); q.add_edge(r, qr); ql[qr] = r + 1; marker_domain = set()
            for u in sorted(d):
                v = len(g); g.add_edge(u, v); gl[v] = r + 1; marker_domain.add(v)
            domains.append(marker_domain)
        qr = len(q); gr = len(g); q.add_edges_from((qr, r) for r in range(len(q))); g.add_edges_from((gr, u) for u in range(len(g)))
        ql[qr] = m + 1; gl[gr] = m + 1; domains.append({gr})
        q.graph['adapter_labels'] = ql; g.graph['adapter_labels'] = gl
    elif m == 1 or not nx.is_connected(q):
        g.add_edges_from((n, u) for u in range(n)); q.add_edges_from((m, r) for r in range(m))
        g.graph['adapter_root'] = n; q.graph['adapter_root'] = m; domains.append({n})
    constraints = [f'{len(q)} {n}', *[' '.join(map(str, [len(d), *sorted(d)])) for d in domains]]
    constraints.extend(' '.join(map(str, xyz)) for xyz in identity['candidate_xyz'])
    metrics = [e for e in identity['role_edges'] if e[2] is not None]
    constraints.append(str(len(metrics)))
    constraints.extend(f'{r} {s} {l:.17g} {identity["length_tolerance"]:.17g}' for r, s, l, _ in metrics)
    with tempfile.TemporaryDirectory(prefix='eg_asd_', dir='/dev/shm' if os.path.isdir('/dev/shm') else None) as tmp:
        p = Path(tmp); write_graph(p / 'q.graph', q, method=method); write_graph(p / 'g.graph', g, data=True, method=method)
        (p / 'constraints').write_text('\n'.join(constraints) + '\n')
        env = os.environ.copy(); env['EG_CONSTRAINTS'] = str(p / 'constraints')
        env['LD_LIBRARY_PATH'] = LIBS + ':' + env.get('LD_LIBRARY_PATH', '')
        guard(end)
        command = ([str(BINARY), '-q', str(p / 'q.graph'), '-d', str(p / 'g.graph'), '-n', '1', '-r', str(p / 'result')] if method == 'asdmatch' else
                   [str(CEMR), '-q', str(p / 'q.graph'), '-d', str(p / 'g.graph'), '-t', '1'])
        try:
            r = subprocess.run(command, capture_output=True, text=True, env=env, timeout=max(.0001, end - time.perf_counter()))
        except subprocess.TimeoutExpired:
            raise Deadline()
        guard(end)
        if r.returncode:
            raise SolverError(method + f' exited {r.returncode}: ' + r.stderr[-500:] + r.stdout[-500:])
        if method == 'asdmatch':
            result = (p / 'result').read_text().splitlines()
            count = re.search(r'^Number of matches: (\d+)\s*$', r.stdout, re.M)
            if not count or not result or int(result[0]) != int(count[1]):
                raise SolverError('ASDMatch count/output disagree')
        else:
            found = re.search(r'^EG_MAPPING (.*)$', r.stdout, re.M)
            if not found and not re.search(r'^Embeddings: 0\s*$', r.stdout, re.M):
                raise SolverError('CEMR missing complete result: ' + r.stdout[-500:])
            result = ['1', found[1]] if found else ['0']
        if not result or not result[0].isdigit():
            raise SolverError('malformed output')
        stats = dict(encoded_query_vertices=len(q), encoded_data_vertices=len(g), encoded_data_edges=g.number_of_edges())
        if int(result[0]) == 0:
            return None, stats
        mapping = list(map(int, result[1].split()))[:m]
        if not mapping_legal(identity, mapping, g0, q0) or any(mapping[r] not in domains[r] for r in range(m)):
            raise SolverError(method + ' returned invalid identity')
        return dict(mapping=mapping, state=rank_of(mapping, tables, base)), stats


def diagnose_tables(method, identity, tables, base=0, timeout=1.):
    start = time.perf_counter(); end = start + timeout; calls = 0; mappings = []; stats = {}
    try:
        if not supported(identity, method):
            raise Unsupported(f'{method} adapter supports 1..{15 if method == "cemr" else 30} roles')

        def query(restrictions):
            nonlocal calls, stats
            calls += 1; a, s = ask(identity, tables, base, restrictions, end, method); stats.update(s); return a
        first = query({})
        if first is None:
            result = dict(label='UNKNOWN', reason='identity_inconsistent', certificate=True)
        else:
            mappings.append(first['mapping']); state = first['state']
            if state == 1:
                result = dict(label='UNKNOWN', reason='missing_evidence_witness', certificate=True)
            else:
                other = None
                if state == 2:
                    if base < 2:
                        other = query({r: [u for u, x in enumerate(v) if x < 2] for r, v in tables.items()})
                else:
                    for role, values in sorted(tables.items()):
                        permitted = [u for u, x in enumerate(values) if x > 0]
                        if permitted:
                            other = query({role: permitted})
                        if other is not None:
                            break
                if other is None:
                    result = dict(label='SATISFIES' if state == 0 else 'VIOLATES', reason='counterexample_excluded', certificate=True)
                else:
                    mappings.append(other['mapping']); result = dict(label='UNKNOWN', reason='conflicting_identity_witnesses', certificate=True)
    except Deadline:
        result = dict(label='UNKNOWN', reason='budget', certificate=False)
    except Unsupported as exc:
        result = dict(label='UNKNOWN', reason='unsupported', certificate=False, detail=str(exc))
    except (SolverError, OSError, ValueError, IndexError) as exc:
        result = dict(label='UNKNOWN', reason='solver_error', certificate=False, detail=str(exc)[:300])
    seconds = time.perf_counter() - start
    result.update(seconds=seconds, route=method + '_adapted', mappings=mappings, solver_calls=calls, **stats)
    if seconds > timeout:
        result.update(label='UNKNOWN', reason='deadline_overrun', certificate=False)
    return result
