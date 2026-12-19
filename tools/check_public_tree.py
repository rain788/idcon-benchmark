"""Check tracked files before publishing. Run at repository root with Git and Python."""
from pathlib import Path, PurePosixPath
import subprocess

ROOT = Path(__file__).resolve().parents[1]
COMMITMENT = 'experiment/data/processed/idcon_hard_h/commitment.json'


def blocked(name):
    path = PurePosixPath(name.lower())
    if 'idcon_hard_h' in path.parts:
        return name != COMMITMENT
    if path.suffix in {'.graph', '.ifc', '.whl'} or path.name.startswith(('ind.cora.', 'ind.pubmed.')):
        return True
    if path.is_relative_to('experiment/data/raw'):
        return True
    if path.is_relative_to('experiment/data/processed'):
        return (len(path.parts) != 5 or
                (path.name == 'inputs.tar.gz' and path.parts[3] not in {'idcon_hard', 'idcon_hard_x'}) or
                (path.name != 'inputs.tar.gz' and path.suffix != '.json'))
    return False


def main():
    data = subprocess.check_output(['git', 'ls-files', '--cached', '-z'], cwd=ROOT)
    files = {name.decode('utf8') for name in data.split(b'\0') if name}
    if COMMITMENT not in files:
        raise SystemExit('Missing Hard-H commitment')
    reject = sorted(f for f in files if blocked(f))
    if reject:
        raise SystemExit('Unexpected tracked input(s):\n' + '\n'.join(reject))
    print('Tracked input paths passed the publication check.')


if __name__ == '__main__':
    main()
