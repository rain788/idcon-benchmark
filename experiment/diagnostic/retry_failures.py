"""Amendment D2-D: rerun, once and each in a fresh driver process, every D2 run that ended
in a solver-process failure (reason runtime_error).

    python retry_failures.py list            # writes results/pvldb/d2_retry_pairs.json
    python retry_failures.py run [--seconds 160]   # resumable; one subprocess per run
    python retry_failures.py one PHASE TASK METHOD # internal

In the single driver process of D2 a run can fail because earlier in-process runs
(CP-SAT, Trad-CP, Enum-VF2 and Python-side gadget construction) left the driver's memory
high on the 3.9 GB VM; a failed LAD2025 run on PubMed succeeds when repeated in a fresh
process.  The retry record replaces the failed one in the analysis when it did not fail
again; otherwise the failure stands.  The registered budget of the pass (2 s or 10 s) is
used unchanged.
"""
import json, subprocess, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
OUT = HERE.parent / 'results/pvldb'
PAIRS = OUT / 'd2_retry_pairs.json'
RES = OUT / 'd2_retry.jsonl'


def jl(p):
    return [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()] if Path(p).exists() else []


def listing():
    out = []
    for ph in ('A', 'B'):
        for r in jl(OUT / f'd2_runs.{ph}.w0.jsonl'):
            if r['reason'] == 'runtime_error':
                out.append([ph, r['task_id'], r['method']])
    PAIRS.write_text(json.dumps(out))
    print('retry pairs', len(out))


def one(ph, task, method):
    sys.argv = ['x']
    sys.path.insert(0, str(HERE))
    import single_machine as s
    rec = next(r for r in s.tasks() if r['task_id'] == task)
    identity = json.loads((s.EXP / rec['identity_file']).read_text())
    obs = json.loads((s.EXP / rec['tables_file']).read_text())
    tables = {int(r): v for r, v in obs['role_states'].items()}
    budget = s.BUDGET[ph]
    ans, el, q, p = s.call(method, identity, tables, obs['global_state'], budget)
    o = s.hb.outcome(ans)
    row = dict(suite=rec['suite'], task_id=task, group_id=rec['group_id'], scenario=rec['scenario'], method=method,
               phase=ph, budget=budget, seconds=el, outcome=o, certified=s.hb.certified(ans), reason=ans.get('reason'),
               detail=ans.get('detail'), mappings=ans.get('mappings'), queries=q, proc=p,
               stop=s.stop_phase(method, o, q), retry=True)
    with RES.open('a') as f:
        f.write(json.dumps(row) + '\n')


def run(seconds):
    pairs = json.loads(PAIRS.read_text())
    done = {(r['phase'], r['task_id'], r['method']) for r in jl(RES)}
    stop = time.time() + seconds
    for ph, t, m in pairs:
        if (ph, t, m) in done:
            continue
        if time.time() + (12 if ph == 'B' else 4) > stop:
            break
        r = subprocess.run([sys.executable, __file__, 'one', ph, t, m], capture_output=True, text=True)
        if r.returncode != 0:   # the fresh driver itself was killed: record the failure
            with RES.open('a') as f:
                f.write(json.dumps(dict(task_id=t, method=m, phase=ph, outcome='NO_ANSWER', reason='runtime_error',
                                        detail=f'fresh driver exit {r.returncode}', retry=True, seconds=None,
                                        queries=[], proc=[], mappings=[], stop=None, certified=False)) + '\n')
    n = len(jl(RES))
    print('retry rows', n, 'of', len(pairs))
    return n >= len(pairs)


if __name__ == '__main__':
    if sys.argv[1] == 'list':
        listing()
    elif sys.argv[1] == 'one':
        one(*sys.argv[2:5])
    else:
        sys.exit(0 if run(float(sys.argv[3]) if len(sys.argv) > 3 else 160) else 3)
