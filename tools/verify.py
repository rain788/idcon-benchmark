"""Read-only verification of the IdCon release (v1.3).

1. Checks the SHA-256 of every frozen record (predictions, references, manifests,
   design records, counts, analyses) against experiment/results/records_sha256.json.
2. Checks that every method witness replays (experiment/results/witness_replay.json
   for v1.1 records and experiment/results/revision_r2/witness_replay_r2.json for all
   records including revision R2 have no failure); with --replay it recomputes the
   R2 replay (needs the task inputs).
3. Recomputes every paper table and macro from the records and compares them byte
   for byte with paper/tables and paper/results_macros_data.tex.
   With --analyses it first recomputes results/revision_r1/analyses.json from the
   task inputs (learned prior, symmetry, structure statistics); this needs the
   inputs (README, "Quick start") and takes about ten minutes; with --analyses-r2 it
   recomputes results/revision_r2/analyses_r2.json (also needs the inputs).
4. Checks that the released references of the public test split IdCon-HPRD-H hash to
   the commitment published before their release, and that every D2/D3 witness replays.
The hidden IdCon-Hard-H references are not public and are not checked here; their
commitment is.
No timing is rerun.
"""
import filecmp, hashlib, json, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / 'experiment'
sys.path.insert(0, str(EXP / 'src'))
TABLES = ['main', 'suites', 'repr', 'labels', 'budget', 'strata_hard', 'strata_hprdx', 'scenario', 'family', 'refs',
          'newsuites', 'legacy', 'sensitivity', 'idcheck', 'errors']
MACROS = ['results_macros_data.tex', 'results_macros_r2.tex']
PVLDB_TABLES = ['firstmatch', 'citehost', 'execpath', 'single', 'phases', 'ablation', 'strata_single', 'labels_single',
                'errors', 'negatives', 'suites', 'frozen', 'hardx',
                'completion', 'queries', 'fmorders', 'ifc', 'ifcmethods', 'variance', 'hom', 'refs_fw']


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    args = set(sys.argv[1:])
    frozen = json.loads((EXP / 'results/records_sha256.json').read_text())
    for rel, digest in frozen.items():
        assert sha(EXP / rel) == digest, f'hash mismatch: {rel}'
    print(f'records: {len(frozen)} files match their frozen hashes')
    if '--replay' in args:
        subprocess.run([sys.executable, str(EXP / 'src/replay_witnesses.py'), 'idcon_hard', 'idcon_hprd', 'idcon_hprd_x',
                        'idcon_hard_x', 'idcon_cite'], check=True,
                       env={**__import__('os').environ, 'IDCON_REPLAY_OUT': 'results/revision_r2/witness_replay_r2.json'})
    for name in ('results/witness_replay.json', 'results/revision_r2/witness_replay_r2.json'):
        wr = json.loads((EXP / name).read_text())
        assert all(v['failures'] == 0 for v in wr.values()), f'witness replay failures in {name}'
        print(f'witnesses ({name}):', {k: v['witnesses'] for k, v in wr.items()}, 'all replay')
    if '--analyses' in args:
        subprocess.run([sys.executable, str(EXP / 'src/revision_analyses.py')], check=True, cwd=EXP / 'src')
    if '--analyses-r2' in args:
        subprocess.run([sys.executable, str(EXP / 'src/r2_analyses.py'), 'compute'], check=True, cwd=EXP / 'src')
    import analysis_tables
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / 'tables').mkdir()
        analysis_tables.main(tmp)
        bad = [n for n in MACROS + [f'tables/{t}.tex' for t in TABLES]
               if not filecmp.cmp(Path(tmp) / n, ROOT / 'paper' / n, shallow=False)]
        assert not bad, f'recomputed outputs differ from the paper: {bad}'
    print('paper tables and macros: recomputed and identical')
    # PVLDB version (v1.3): post hoc analyses of the frozen records and the D1 diagnostic
    pv = ROOT / 'paper' / 'pvldb'
    if pv.is_dir():
        import pvldb_analyses
        with tempfile.TemporaryDirectory() as tmp:
            pvldb_analyses.main(tmp, write_json=False)
            names = ['results_macros_pvldb.tex', 'results_macros_rev.tex', 'results_macros_re.tex'] + [f'tables/{t}.tex' for t in PVLDB_TABLES]
            bad = [n for n in names if not filecmp.cmp(Path(tmp) / n, pv / n, shallow=False)]
            assert not bad, f'recomputed PVLDB outputs differ from the paper: {bad}'
        print('PVLDB tables and macros: recomputed and identical')
        rp = json.loads((EXP / 'results/pvldb/d2_replay.json').read_text())
        assert rp['failed'] == 0, 'D2 witness replay failures'
        ab = [json.loads(l) for l in (EXP / 'results/pvldb/ablation_runs.jsonl').read_text().splitlines()]
        assert all(all(r['replay']) for r in ab), 'D3 witness replay failures'
        print(f"D2/D3 witnesses: {rp['witnesses']} and {sum(len(r['replay']) for r in ab)} replay")
    hh = EXP / 'data/protected/idcon_hprd_h'
    if (hh / 'references.w0.jsonl').exists():
        refs = {}
        for name in ('references.w0.jsonl', 'references.w1.jsonl'):
            for line in (hh / name).read_text().splitlines():
                r = json.loads(line); refs[r['task_id']] = r
        canon = ''.join(json.dumps({'complete': refs[t]['complete'], 'label': refs[t]['label'], 'task_id': t}, sort_keys=True) + '\n'
                        for t in sorted(refs))
        com = json.loads((EXP / 'data/processed/idcon_hprd_h/reference_commitment.json').read_text())
        assert hashlib.sha256(canon.encode()).hexdigest() == com['sha256'], 'IdCon-HPRD-H references do not match the commitment'
        print('IdCon-HPRD-H references match the published commitment')
    print('VERIFIED')


if __name__ == '__main__':
    main()
