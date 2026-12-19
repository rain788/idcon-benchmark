"""Read-only comparison of generated paper tables, macros and control summaries.
Run from the repository root after completing the setup in REPRODUCE.md.
For the input-free integrity check use tools/check_release.py.
"""
from check_release import verify_files, contrasts, read
from rebuild_inputs import SUITES, verify_inputs
import json, sys, tempfile
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
EXP = HERE / 'experiment'
PAPER = HERE / 'paper'
sys.path.insert(0, str(EXP / 'src'))
TABLES = ['main', 'suites', 'repr', 'labels', 'budget', 'strata_hard', 'strata_hprdx', 'scenario', 'family', 'refs',
          'newsuites', 'legacy', 'sensitivity', 'idcheck', 'errors']
MACROS = ['results_macros_data.tex', 'results_macros_r2.tex']
PVLDB_TABLES = ['firstmatch', 'citehost', 'execpath', 'single', 'phases', 'ablation', 'strata_single', 'labels_single',
                'errors', 'negatives', 'suites', 'frozen', 'hardx',
                'completion', 'queries', 'fmorders', 'ifc', 'ifcmethods', 'variance', 'hom', 'refs_fw']
R3_TABLES = ['suites6', 'building6', 'main6', 'budget6', 'decomp6', 'db6', 'firstmatch6', 'fmorders6',
             'ifc6', 'repeat6', 'ci6', 'queries6', 'phases6', 'refs6', 'negatives6', 'coverage', 'serial', 'pairedsearch', 'residentvm', 'provisional']


def replay_workstation():
    """Check every recorded D6 mapping against the generated task, once per trial."""
    import pvldb_r3 as pv
    sys.path.insert(0, str(EXP / 'independent'))
    from cnf_encoding import Space, check_identity, load_task
    summary = read(PAPER / 'pvldb/analysis_summary_workstation.json')
    refs, manifest = pv.references()
    by_task = defaultdict(list)
    phases = ('A', 'N', 'B', 'C', 'R1', 'R2', 'DB1', 'DB4')
    assert set(summary['runs']) == set(phases)
    for phase in phases:
        rows = pv.load(phase)
        assert len(rows) == summary['runs'][phase], ('D6 coverage', phase)
        for r in rows:
            tid = r['task_id']
            ref = refs[tid]
            if r['method'] != 'first_match' and ref['complete'] and r.get('certified'):
                assert r['outcome'] in ('NO_ANSWER', ref['label']), (phase, tid, r['method'])
            for mapping in r.get('mappings') or ():
                by_task[tid].append((phase, r['method'], mapping))
    count = 0
    for tid, mappings in by_task.items():
        task = manifest[tid]
        identity, tables, initial = load_task(EXP / task['identity_file'], EXP / task['tables_file'])
        space = Space(identity)
        for phase, method, mapping in mappings:
            assert check_identity(space, tables, initial, mapping) is not None, (phase, tid, method)
            count += 1
    assert count == summary['witnesses'], 'D6 mapping count mismatch'
    print('D6 replay:', sum(summary['runs'].values()), 'runs,', count, 'valid mappings')


def same_text(a, b):
    return a.read_bytes().replace(b'\r\n', b'\n') == b.read_bytes().replace(b'\r\n', b'\n')


def main():
    if not __debug__:
        sys.exit('Do not disable Python assertions.')
    if sys.argv[1:]:
        sys.exit('Run tools/verify.py without flags. See REPRODUCE.md.')
    verify_files()
    contrasts()
    for suite in SUITES:
        verify_inputs(suite)
    for name in ('results/witness_replay.json', 'results/revision_r2/witness_replay_r2.json'):
        wr = json.loads((EXP / name).read_text())
        assert all(v['failures'] == 0 for v in wr.values()), f'witness replay failures in {name}'
        print(f'witnesses ({name}):', {k: v['witnesses'] for k, v in wr.items()}, 'archived replay checks passed')
    import analysis_tables
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / 'tables').mkdir()
        analysis_tables.main(tmp)
        bad = [n for n in MACROS + [f'tables/{t}.tex' for t in TABLES]
               if not same_text(Path(tmp) / n, PAPER / n)]
        assert not bad, f'recomputed outputs differ from the paper: {bad}'
    print('paper tables and macros: recomputed and identical')
    # Use scratch output directories for all generators.
    pv = PAPER / 'pvldb'
    import pvldb_analyses
    with tempfile.TemporaryDirectory() as tmp:
        pvldb_analyses.main(tmp, write_json=False)
        names = ['results_macros_pvldb.tex', 'results_macros_rev.tex', 'results_macros_re.tex'] + [f'tables/{t}.tex' for t in PVLDB_TABLES]
        bad = [n for n in names if not same_text(Path(tmp) / n, pv / n)]
        assert not bad, f'recomputed PVLDB outputs differ from the paper: {bad}'
        print('PVLDB tables and macros: recomputed and identical')
        import pvldb_r3
        pvldb_r3.main(tmp, write_json=True)
        assert (read(Path(tmp) / 'analysis_summary_workstation.json') ==
                read(pv / 'analysis_summary_workstation.json')), 'D6 summary differs'
        names_r3 = ['results_macros_r3.tex'] + [f'tables/{t}.tex' for t in R3_TABLES]
        bad_r3 = [n for n in names_r3 if not same_text(Path(tmp) / n, pv / n)]
        assert not bad_r3, f'recomputed D6 PVLDB outputs differ from the paper: {bad_r3}'
        print('D6 workstation tables and macros: recomputed and identical')
        replay_workstation()
        import pvldb_paired
        paired = Path(tmp) / 'paired'
        pvldb_paired.main(paired)
        changed = [p.relative_to(paired) for p in paired.rglob('*')
                   if p.is_file() and not same_text(p, pv / p.relative_to(paired))]
        assert not changed, f'paired study outputs differ: {changed}'
        print('Paired study hashes, replay, tables and macros verified')
        import pvldb_controls
        controls = Path(tmp) / 'control_tables'
        pvldb_controls.main(controls)
        diff = [p.relative_to(controls) for p in controls.rglob('*')
                if p.is_file() and not same_text(p, pv / p.relative_to(controls))]
        assert not diff, f'Control outputs differ: {diff}'
        print('Serial hashes, input checks, all certificates, tables and macros verified')
    rp = json.loads((EXP / 'results/pvldb/d2_replay.json').read_text())
    assert rp['failed'] == 0, 'D2 witness replay failures'
    ab = [json.loads(l) for l in (EXP / 'results/pvldb/ablation_runs.jsonl').read_text().splitlines()]
    assert all(all(r['replay']) for r in ab), 'D3 witness replay failures'
    print(f"D2/D3 witnesses: {rp['witnesses']} and {sum(len(r['replay']) for r in ab)} replay")
    print('VERIFIED')


if __name__ == '__main__':
    main()
