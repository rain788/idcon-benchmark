"""Local, one-worker execution blocks. Timed code never reads the reference records."""
import os, sys, json, time, hashlib, fcntl, random, platform
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCAL = HERE.parent
OUT = LOCAL / 'results/pvldb/controls'
EXP = Path(os.environ.get('IDCON_WORK', str(Path.home() / 'idcon'))) / 'exp'
DESIGN = json.loads((OUT / 'design.json').read_text())
SEED = DESIGN['seed']
B = DESIGN['budget_s']
os.environ.update(OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', NUMEXPR_NUM_THREADS='1',
                  OPENBLAS_NUM_THREADS='1', LD_LIBRARY_PATH=str(EXP / 'third_party/runtime_libs'),
                  IDCON_DUCKDB_TEMP='/tmp/idcon_control_spill', IDCON_KUZU_DB='/tmp/idcon_control_kuzu')
sys.path[:0] = [str(EXP / 'src'), str(EXP / 'diagnostic'), str(EXP / 'independent'), str(HERE / 'local_followup')]
from external_ifc import load_identity

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def group_hash(g):
    return hashlib.sha256(f'{SEED}:{g}'.encode()).hexdigest()

def log(**kw):
    with (OUT / 'orchestrate.log').open('a') as f:
        f.write(json.dumps(dict(utc=time.strftime('%FT%TZ', time.gmtime()), **kw))+'\n')
    print(kw, flush=True)

def start(name, deps):
    global lock
    lock = open('/tmp/idcon_control.lock', 'a')
    fcntl.flock(lock, fcntl.LOCK_EX)
    os.sched_setaffinity(0, {DESIGN['cpu']})
    src = [Path(sys.argv[0]).resolve(), Path(__file__).resolve()]
    for rel in deps:
        if rel.endswith(('.py', '.cpp')) and (LOCAL / rel).exists():
            assert sha(LOCAL / rel) == sha(EXP / rel), rel
        src.append(EXP / rel)
    log(batch=name, design=sha(OUT / 'design.json'), code={p.name:sha(p) for p in src},
        cpu=sorted(os.sched_getaffinity(0)), system=platform.platform(), python=sys.version.split()[0])

def tasks(suite):
    base = Path('data/processed') / ('idcon_' + suite)
    mf = base / 'manifest.json'
    hashes = base / ('input_hashes_all.json' if suite=='hprd' else 'input_hashes.json')
    for rel in [mf,hashes]:
        assert sha(LOCAL / rel)==sha(EXP / rel), rel
    rows=json.loads((EXP / mf).read_text())
    hs=json.loads((EXP / hashes).read_text())
    if suite=='hprd':
        for t in rows:
            for k in ['identity_file','tables_file']:
                assert sha(EXP / t[k])==hs[t['task_id']][k]
    else:
        for p,h in hs.items():
            assert sha(EXP / p)==h,p
    random.Random(SEED).shuffle(rows)
    return rows

def inputs(t):
    ident = load_identity(t['identity_file'])
    data=json.loads((EXP / t['tables_file']).read_text())
    return ident, {int(r):v for r,v in data['role_states'].items()}, data['global_state']

class Records:
    def __init__(self, name):
        self.file = OUT / (name + '.jsonl')
        rows = [json.loads(x) for x in self.file.read_text().splitlines()] if self.file.exists() else []
        self.done = {(x['task_id'], x['method']) for x in rows}
        assert len(self.done)==len(rows)
        log(file=name, resume=len(rows))
    def add(self,t,m,**record):
        key = (t['task_id'],m)
        assert key not in self.done
        with self.file.open('a') as f:
            f.write(json.dumps(dict(task_id=key[0], group_id=t['group_id'], method=m, **record))+'\n')
        self.done.add(key)
        if len(self.done)%50==0:
            print(self.file.name,len(self.done),flush=True)
