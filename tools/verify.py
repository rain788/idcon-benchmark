"""Check the public paper in scratch space. See REPRODUCE.md for optional checks."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from check_release import verify_files, read
from rebuild_inputs import SUITES, verify_inputs

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / 'paper'
EXP = ROOT / 'experiment'
sys.path.insert(0, str(EXP / 'src'))
TABLES = ['main', 'suites', 'repr', 'labels', 'budget', 'strata_hard', 'strata_hprdx', 'scenario', 'family', 'refs',
          'newsuites', 'legacy', 'sensitivity', 'idcheck', 'errors']
MACROS = ['results_macros_data.tex', 'results_macros_r2.tex']
PVLDB_TABLES = ['firstmatch', 'citehost', 'execpath', 'single', 'phases', 'ablation', 'strata_single', 'labels_single',
                'errors', 'negatives', 'suites', 'frozen', 'hardx',
                'completion', 'queries', 'fmorders', 'ifc', 'ifcmethods', 'variance', 'hom', 'refs_fw']


def same_text(a, b):
    # Compare all LaTeX bytes except platform line endings. Frozen hashes are exact.
    return a.read_bytes().replace(b'\r\n', b'\n') == b.read_bytes().replace(b'\r\n', b'\n')


def replay():
    studies = ['idcon_hard', 'idcon_hprd', 'idcon_hprd_x', 'idcon_hard_x', 'idcon_cite']
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp).resolve() / 'witnesses.json'
        subprocess.run([sys.executable, '-B', str(EXP / 'src/replay_witnesses.py'), *studies],
                       env=dict(os.environ, IDCON_REPLAY_OUT=str(out)), check=True)
        expected = read(EXP / 'results/revision_r2/witness_replay_r2.json')
        if read(out) != expected:
            raise ValueError('Witness replay differs from the archived summary')
    print('Replayed witnesses match the archived summary')


def compare_analysis(module, function):
    # The historical generators normally write to locations in the frozen index.
    original = module.OUT
    with tempfile.TemporaryDirectory() as tmp:
        result = Path(tmp) / original.name
        module.OUT = result
        try:
            function()
        finally:
            module.OUT = original
        if read(result) != read(original):
            raise ValueError('Recomputed summary differs from ' + original.name)
    print('Recomputed', original.name, 'matches the archive')


def main():
    if not __debug__:
        sys.exit('Run Python without -O to enable all checks.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', action='store_true', help='require and hash all seven public input suites')
    parser.add_argument('--replay', action='store_true', help='replay the five stage-3 suites against installed inputs')
    parser.add_argument('--analyses', action='store_true', help='recompute stage-2 analyses with full dependencies')
    parser.add_argument('--analyses-r2', action='store_true', help='recompute stage-3 analyses with full dependencies')
    args = parser.parse_args()
    verify_files()
    if args.inputs:
        for suite in SUITES:
            verify_inputs(suite)
    else:
        print('Checking published outputs. Use --inputs to also require all task inputs.')
    if args.replay:
        replay()
    if args.analyses:
        import revision_analyses
        compare_analysis(revision_analyses, revision_analyses.main)
    if args.analyses_r2:
        import r2_analyses
        compare_analysis(r2_analyses, r2_analyses.compute)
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
    rp = json.loads((EXP / 'results/pvldb/d2_replay.json').read_text())
    assert rp['failed'] == 0, 'D2 witness replay failures'
    ab = [json.loads(l) for l in (EXP / 'results/pvldb/ablation_runs.jsonl').read_text().splitlines()]
    assert all(all(r['replay']) for r in ab), 'D3 witness replay failures'
    print(f"D2/D3 witnesses: {rp['witnesses']} and {sum(len(r['replay']) for r in ab)} archived checks")
    print('VERIFIED')


if __name__ == '__main__':
    main()
