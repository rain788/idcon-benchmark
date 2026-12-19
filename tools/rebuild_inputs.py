"""Check public inputs, or build into scratch space and install verified files only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

EXP = Path(__file__).resolve().parents[1] / 'experiment'
DATA = EXP / 'data/processed'
RAW = EXP / 'data/raw'
GRAPH = {'idcon_hprd':'external_hprd', 'idcon_hprd_x':'external_hprd_x',
         'idcon_hprd_h':'external_hprd_x', 'idcon_cite':'external_cite'}
BUILDING = {'idcon_ifc':'external_ifc'}
SUITES = ['idcon_hard', 'idcon_hard_x', *GRAPH, *BUILDING]


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def path_in(base, rel):
    p = (base / rel).resolve()
    if base.resolve() not in p.parents:
        raise ValueError('Path outside suite: ' + rel)
    return p


def check(path, expected):
    if not path.is_file():
        raise FileNotFoundError(f'Missing {path}. Follow the input setup in REPRODUCE.md.')
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f'Hash mismatch at {path}')


def files(suite):
    d = DATA / suite
    hashes = read(d / ('input_hashes_all.json' if suite in ('idcon_hard','idcon_hprd') else 'input_hashes.json'))
    if suite in BUILDING:
        check(d / 'manifest.json', hashes[f'data/processed/{suite}/manifest.json'])
        return {k:v for k,v in hashes.items() if k.split('/')[-2] in ('hosts','patterns','tables')}
    tasks = read(d / 'manifest.json')
    if suite == 'idcon_hard':
        tasks += read(d / 'manifest_focal.json')
    if {t['task_id'] for t in tasks} != set(hashes):
        raise ValueError('Task IDs differ: '+suite)
    expected = {}
    for t in tasks:
        for field in ('identity_file', 'tables_file'):
            b = hashes[t['task_id']][field]
            if expected.setdefault(t[field],b) != b:
                raise ValueError(t[field])
    return expected


def verify_inputs(suite):
    mapping = files(suite)
    for rel,h in mapping.items():
        check(path_in(EXP,rel),h)
    print(suite, len(mapping), 'input files checked')


def generate(suite, out, mapping):
    if suite in GRAPH:
        env = dict(os.environ, IDCON_STUDY=suite, IDCON_OUTPUT_ROOT=str(out))
        # In particular, verify the Planetoid files before decoding any pickles.
        for name,h in read(DATA/suite/'source_hashes.json').items():
            if suite == 'idcon_cite':
                folder,key,rel = 'planetoid','PLANETOID_DIR',name
            elif name.startswith('cemr/'):
                folder,key,rel = 'cemr_hprd','CEMR_DIR','query_graph/'+name.split('/')[1]
            else:
                folder,key,rel = 'hprd_sun_luo','HPRD_DIR',name if name=='HPRD.graph' else 'query_graph/'+name
            env[key] = str(Path(env.get(key, RAW/folder)).resolve())
            check(path_in(Path(env[key]),rel),h)
        subprocess.run([sys.executable,'-B',str(EXP/'src'/(GRAPH[suite]+'.py'))],env=env,check=True)
    elif suite in BUILDING:
        # Redirect generator output only. Original IFC files remain in data/raw/ifc.
        import importlib
        sys.path.insert(0,str(EXP/'src'))
        gen = importlib.import_module(BUILDING[suite])
        gen.ROOT, gen.OUT = out, out/'data/processed'/suite
        gen.build()
        manifest = gen.OUT/'manifest.json'
        if read(manifest) != read(DATA/suite/'manifest.json'):
            raise ValueError('Regenerated manifest differs: '+suite)
    else:
        # Never unpack arbitrary archive paths. Only read named, regular inputs.
        with tarfile.open(DATA/suite/'inputs.tar.gz',mode='r|gz') as archive:
            for entry in archive:
                if entry.name in mapping and entry.isfile():
                    p = path_in(out,entry.name)
                    p.parent.mkdir(parents=True,exist_ok=True)
                    with archive.extractfile(entry) as f, p.open('xb') as target:
                        shutil.copyfileobj(f,target)
    for rel,h in mapping.items():
        p = path_in(out,rel)
        if os.linesep != '\n' and suite in BUILDING:
            p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n'))
        check(p,h)


def rebuild(suite,out,install):
    mapping = files(suite)
    generate(suite,out,mapping)
    print(suite,len(mapping),'regenerated files match')
    if install:
        for rel,h in mapping.items():
            dest = path_in(EXP,rel)
            if dest.exists():
                check(dest,h)
            else:
                dest.parent.mkdir(parents=True,exist_ok=True)
                with path_in(out,rel).open('rb') as src, dest.open('xb') as target:
                    shutil.copyfileobj(src,target)
        verify_inputs(suite)


if __name__ == '__main__':
    if not __debug__:
        sys.exit('Run Python without -O.')
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('suite', choices=['all', *SUITES])
    ap.add_argument('--out',type=Path,help='Keep generated inputs in a new scratch directory.')
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--install',action='store_true')
    mode.add_argument('--check',action='store_true')
    a = ap.parse_args()
    if a.check and a.out:
        ap.error('--out is only applicable when rebuilding inputs')
    if a.out:
        a.out = a.out.resolve()
        a.out.mkdir(parents=True,exist_ok=False)
    for study in SUITES if a.suite=='all' else [a.suite]:
        if a.check:
            verify_inputs(study)
        elif a.out:
            rebuild(study,a.out,a.install)
        else:
            with tempfile.TemporaryDirectory() as tmp:
                rebuild(study,Path(tmp).resolve(),a.install)
