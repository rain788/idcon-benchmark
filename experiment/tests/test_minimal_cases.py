"""Regression tests on minimal hand-checkable inputs (v1.3).

    python tests/test_minimal_cases.py            # every adapter whose dependency is present
    python tests/test_minimal_cases.py asp_cautious lad_state

Each case is small enough to check by hand against the definition in the paper
(Section 3): EMPTY when no admissible identity exists, SATISFIES / VIOLATES when every
identity has that state, UNKNOWN otherwise.  Every exact adapter must return the
expected outcome with a certificate (or no answer); first-match is checked only where
its answer is forced.  The scoring interface is checked as well: an uncertified label
is an answer, not NO_ANSWER.

Case anchor_outside_domain is the input on which ASP-cautious up to v1.2 returned a
certified UNKNOWN instead of EMPTY (an empty role domain was reported as an empty
cautious set); it is fixed in v1.3.
"""
import importlib.util, os, signal, sys, traceback
from pathlib import Path

HERE = Path(__file__).resolve()
SRC = HERE.parents[1] / 'src'
if not SRC.is_dir():
    SRC = HERE.parents[1] / 'experiment' / 'src'
sys.path.insert(0, str(SRC))
os.environ.setdefault('IDCON_STUDY', 'idcon_hard')
import hard_benchmark as hb  # noqa: E402

S, U, V = 0, 1, 2
XYZ = [[0., 0., 0.], [1., 0., 0.], [2., 0., 0.]]


def identity(roles, role_edges, host_edges, anchors=None, domains=None, n=3):
    return dict(candidate_xyz=XYZ[:n], candidate_edges=[list(e) for e in host_edges], role_count=roles,
                role_edges=[[r, s, None, False] for r, s in role_edges],
                registered_positions={str(r): XYZ[u] for r, u in (anchors or {}).items()},
                coordinate_tolerance=1e-6, length_tolerance=1e-3, domain_complete=True, injective=True,
                role_domains={str(r): d for r, d in (domains or {}).items()})


# Path host 0-1-2; pattern edge r0-r1 with r0 anchored at the middle entity 1, so r1 can
# be placed on 0 or on 2 (two admissible identities); r1 is checked.
def two_placements(p0, p2):
    return identity(2, [(0, 1)], [(0, 1), (1, 2)], anchors={0: 1}), {1: [p0, S, p2]}


CASES = [
    # name, (identity, tables), expected, first-match forced?
    ('anchor_outside_domain', (identity(1, [], [(0, 1)], anchors={0: 0}, domains={0: [1]}, n=2), {0: [S, S]}),
     'EMPTY', True),
    ('empty_domain', (identity(2, [(0, 1)], [(0, 1), (1, 2)], domains={1: []}), {1: [S, S, S]}), 'EMPTY', True),
    ('no_host_edge', (identity(2, [(0, 1)], []), {1: [S, S, S]}), 'EMPTY', True),
    ('two_placements_S_V', two_placements(S, V), 'UNKNOWN', False),
    ('two_placements_S_U', two_placements(S, U), 'UNKNOWN', False),
    ('two_placements_S_S', two_placements(S, S), 'SATISFIES', True),
    ('two_placements_V_V', two_placements(V, V), 'VIOLATES', True),
    ('unique_placement_S', (identity(2, [(0, 1)], [(0, 1)], anchors={0: 0}, n=2), {1: [V, S]}), 'SATISFIES', True),
]
EXACT = ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp', 'enum_glasgow', 'enum_nx',
         'asp_cautious', 'sat_cadical']
NEEDS = {'lad_state': lambda: os.name == 'posix' and (SRC.parent / 'third_party/build/lad2025/lad2025').exists(),
         'glasgow': lambda: (SRC.parent / 'third_party/build/glasgow_subgraph_solver').exists(),
         'glasgow_staged': lambda: (SRC.parent / 'third_party/build/glasgow_subgraph_solver').exists(),
         'enum_glasgow': lambda: (SRC.parent / 'third_party/build/glasgow_subgraph_solver').exists(),
         'whole_cp': lambda: importlib.util.find_spec('ortools') is not None,
         'traditional_cp': lambda: importlib.util.find_spec('ortools') is not None,
         'enum_nx': lambda: hasattr(signal, 'SIGALRM') and hasattr(signal, 'setitimer') and importlib.util.find_spec('networkx') is not None,
         'asp_cautious': lambda: os.name == 'posix' and importlib.util.find_spec('clingo') is not None,
         'sat_cadical': lambda: Path(os.environ.get('IDCON_CADICAL', SRC.parent / 'third_party/build/cadical')).exists(),
         'first_match': lambda: NEEDS['lad_state']()}


def test_scoring_interface():
    ok = hb.outcome(dict(label='SATISFIES', certificate=False, reason='learned_model')) == 'SATISFIES'
    ok &= not hb.certified(dict(label='SATISFIES', certificate=False, reason='learned_model'))
    ok &= hb.outcome(dict(label='UNKNOWN', certificate=False, reason='budget')) == 'NO_ANSWER'
    ok &= hb.outcome(dict(label=None, certificate=False)) == 'NO_ANSWER'
    ok &= hb.outcome(dict(label='UNKNOWN', certificate=True, reason='identity_inconsistent')) == 'EMPTY'
    ok &= hb.outcome(dict(label='EMPTY', certificate=True, reason='identity_inconsistent')) == 'EMPTY'
    ok &= hb.certified(dict(label='VIOLATES', certificate=True, reason='counterexample_excluded'))
    return ok


def main():
    wanted = sys.argv[1:] or EXACT + ['first_match']
    unknown = sorted(set(wanted) - NEEDS.keys())
    if unknown:
        sys.exit('Unknown adapter(s): ' + ', '.join(unknown))
    unavailable = [m for m in wanted if not NEEDS[m]()]
    if sys.argv[1:] and unavailable:
        sys.exit('Requested adapter(s) unavailable on this platform or missing dependencies: ' + ', '.join(unavailable))
    if len(unavailable) == len(wanted):
        sys.exit('No adapter available. Install requirements-replay.txt and try again.')
    failures, skipped = [], []
    if not test_scoring_interface():
        failures.append(('scoring_interface', '-', 'uncertified answer not kept as an answer'))
    print(f"{'case':24s} " + ' '.join(f'{m[:12]:>12s}' for m in wanted))
    for name, (ident, tables), expected, forced in CASES:
        cells = []
        for m in wanted:
            if not NEEDS[m]():
                cells.append('skip'); skipped.append(m); continue
            try:
                ans = hb.dispatch(m, ident, tables, S, 10.0)
                got = hb.outcome(ans)
            except Exception as exc:  # noqa: BLE001
                got = 'ERROR'; traceback.print_exc()
            cells.append(got)
            if m == 'first_match':
                if forced and got != expected:
                    failures.append((name, m, got))
            elif got not in (expected, 'NO_ANSWER'):
                failures.append((name, m, got))
        print(f'{name:24s} ' + ' '.join(f'{c[:12]:>12s}' for c in cells) + f'   expected {expected}')
    if skipped:
        print('skipped (platform or missing dependency):', sorted(set(skipped)))
    if failures:
        print('FAILED', failures); sys.exit(1)
    print('PASSED')


if __name__ == '__main__':
    main()
