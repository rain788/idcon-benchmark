"""Check the public archive with the Python standard library."""
from hashlib import sha256
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / 'experiment'
INDEX_SHA256 = '5e78153178e0a699047f46dcf57bd196aee07adf86f610e5210ff8e030c85a23'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify_files():
    index = EXP / 'results/records_sha256.json'
    require(sha256(index.read_bytes()).hexdigest() == INDEX_SHA256, 'Unexpected records index')
    frozen = read(index)
    for name, expected in frozen.items():
        path = (EXP / name).resolve()
        require(EXP in path.parents, 'Invalid record path: ' + name)
        require(sha256(path.read_bytes()).hexdigest() == expected, 'Hash mismatch: ' + name)
    print(len(frozen), 'files match their frozen hashes')
    verify_public_labels()


def verify_public_labels():
    """Verify the HPRD-H references using the original canonical JSON-lines format."""
    folder = EXP / 'data/processed/idcon_hprd_h'
    commitment = read(folder / 'reference_commitment.json')
    refs = {}
    for worker in (0, 1):
        path = EXP / f'data/protected/idcon_hprd_h/references.w{worker}.jsonl'
        for line in path.read_text(encoding='utf-8').splitlines():
            r = json.loads(line)
            tid = r['task_id']
            require(tid not in refs, 'Duplicate HPRD-H reference: ' + tid)
            refs[tid] = {key: r[key] for key in ('complete', 'label', 'task_id')}
    require(set(refs) == {t['task_id'] for t in read(folder / 'manifest.json')}
            and len(refs) == commitment['tasks'], 'HPRD-H coverage mismatch')
    canonical = ''.join(json.dumps(refs[k], sort_keys=True) + '\n' for k in sorted(refs))
    require(sha256(canonical.encode()).hexdigest() == commitment['sha256'],
            'HPRD-H references differ from the published commitment')
    print(len(refs), 'HPRD-H references match the published commitment')


if __name__ == '__main__':
    verify_files()
    print('Offline check passed.')
