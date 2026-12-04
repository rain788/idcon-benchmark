"""Regenerate the inputs of one suite into a fresh directory and compare them with the
released SHA-256 hashes (v1.3).

    python tools/rebuild_inputs.py idcon_hprd_x [--out DIR] [--install]

The released manifests stay untouched: the generator writes under DIR (default: a new
temporary directory).  The script prints how many task inputs match the released
hashes and exits non-zero on any mismatch.  With --install, and only if every hash
matches, the regenerated identities/ and tables/ are copied into the repository
(experiment/data/processed/<suite>/), which is what the method drivers read.

Upstream files must be fetched first (tools/fetch_sunluo_hprd.sh, fetch_cemr_queries.sh,
fetch_planetoid.sh).  IdCon-Hard and IdCon-Hard-X inputs ship as inputs.tar.gz.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

EXP = Path(__file__).resolve().parents[1]
if not (EXP / 'src').is_dir():          # repository layout: tools/ next to experiment/
    EXP = EXP / 'experiment'
GENERATORS = {'idcon_hprd': 'external_hprd.py', 'idcon_hprd_x': 'external_hprd_x.py',
              'idcon_hprd_h': 'external_hprd_x.py', 'idcon_cite': 'external_cite.py'}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('suite', choices=sorted(GENERATORS))
    ap.add_argument('--out')
    ap.add_argument('--install', action='store_true')
    a = ap.parse_args()
    out = Path(a.out or tempfile.mkdtemp(prefix=f'idcon_{a.suite}_'))
    if (out / 'data/processed' / a.suite / 'manifest.json').exists():
        sys.exit(f'{out} already holds a generated {a.suite}; choose an empty --out')
    env = {**os.environ, 'IDCON_STUDY': a.suite, 'IDCON_OUTPUT_ROOT': str(out)}
    code = ('import sys; sys.argv=["gen"]; import runpy; '
            f'runpy.run_path("{GENERATORS[a.suite]}", run_name="__main__")')
    subprocess.run([sys.executable, '-c', code], cwd=EXP / 'src', env=env, check=True)
    released_dir = EXP / 'data/processed' / a.suite
    released = {}
    for name in ('input_hashes.json', 'input_hashes_all.json'):
        if (released_dir / name).exists():
            released = json.loads((released_dir / name).read_text()); break
    got = json.loads((out / 'data/processed' / a.suite / 'input_hashes.json').read_text())
    common = sorted(set(released) & set(got))
    bad = [t for t in common if released[t] != got[t]]
    print(f'{a.suite}: generated {len(got)} tasks, released {len(released)}; '
          f'{len(common) - len(bad)}/{len(released)} match the released hashes; output in {out}')
    if bad or len(common) != len(released):
        print('MISMATCH', bad[:10], 'missing', sorted(set(released) - set(got))[:10]); sys.exit(1)
    if a.install:
        for sub in ('identities', 'tables'):
            src = out / 'data/processed' / a.suite / sub
            shutil.copytree(src, released_dir / sub, dirs_exist_ok=True)
        print('installed identities/ and tables/ into', released_dir)


if __name__ == '__main__':
    main()
