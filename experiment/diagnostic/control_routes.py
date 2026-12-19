"""One worker, matched tasks, both clocks. No reference data are read here."""
from control_common import *
import subprocess, tempfile, re
from unittest.mock import patch
from collections import defaultdict
import d6 as d
import paired_resident as resident
import sat_incremental as inc
from sat_baseline import CADICAL
from cnf_encoding import Space, encode, decode, S, U, V
from pysat.solvers import Solver  # pre-import for all children
from revision_baselines import Aggregator
now = time.perf_counter
METHODS = ('lad_call','lad_host','sat_call','cold_or','cold_role','host_or','host_role')

def host_view(ident, pre):
    # Share only immutable host data. Build all domains, degrees and clauses on the clock.
    assert not ident.get('registered_positions') and all(e[2] is None for e in ident['role_edges'])
    obj = Space(dict(ident, candidate_xyz=[], candidate_edges=[]))
    obj.n, obj.adj, obj.xyz = pre.n, pre.adj, pre.xyz
    return obj

def sat(args, method, pre):
    ident, tables, base = args
    warm = method.startswith('host')
    unary = method.endswith('role')
    start = now()
    end = start + B
    def left():
        rest = end-now()
        if rest <= 0:
            raise inc.Budget()
        return rest
    qs = []
    ag = Aggregator(tables,base)
    cnf_id = None
    solver = None
    maps = []
    complete = False
    try:
        space = host_view(ident,pre) if warm else Space(ident)
        doms = space.base_domains(tick=left)
        cnf,x = encode(space,doms,tick=left)
        assert cnf is not None
        a,b = inc.selectors(cnf,x,doms,tables)
        by_role = {}
        if method!='sat_call':
            for r,v in sorted(tables.items()):
                g = by_role[r] = cnf.var()
                cnf.add([-g]+[x[r,u] for u in sorted(doms[r]) if v[u] >= U])
        left()
        if warm:
            solver=inc._Child(cnf)
        else:
            text=cnf.dimacs().split('\n',1)[1]
        def ask(units):
            left()
            q=dict(t0=now()-start,assume=units,status='cutoff')
            qs.append(q)
            if warm:
                yes, model=solver.solve(units,end)
                q['response']=now()-start
            else:
                with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
                    f=Path(tmp)/'q.cnf'
                    f.write_text(f'p cnf {cnf.nvars} {len(cnf.clauses)+len(units)}\n'+text+
                                 ''.join(f'{lit} 0\n' for lit in units))
                    p=subprocess.run([str(CADICAL),'-q',str(f)],text=True,capture_output=True,timeout=left())
                    q['response']=now()-start
                assert p.returncode in (10,20),p.stderr
                yes=p.returncode==10
                if yes:
                    model=[int(v) for line in p.stdout.splitlines() if line.startswith('v ') for v in line[2:].split()]
            q['status']='sat' if yes else 'unsat'
            if yes:
                y=decode(space,x,model)
                maps.append(y)
                ag.add(y)
                q['decoded']=now()-start
            q['end']=now()-start
            return yes
        if ask([]):
            state=next(iter(ag.seen))
            if state==S:
                for gate in (list(by_role.values()) if unary else [b[U]]):
                    if ask([gate]):
                        break
            elif state==V:
                ask([a[U]])
        complete=True
    except (inc.Budget,subprocess.TimeoutExpired):
        pass
    finally:
        if solver is not None:
            solver.close()
    ans=ag.result(complete)
    seconds=now()-start
    # The audit digest is deliberately computed outside the measured interval.
    if 'cnf' in locals() and cnf is not None:
        cnf_id=hashlib.sha256(cnf.dimacs().encode('ascii')).hexdigest()
    cert=bool(ans['certificate'] and seconds<=B)
    return dict(seconds=seconds,budget=B,queries=qs,mappings=maps,certified=cert,
                outcome=ans['label'] if cert else 'NO_ANSWER',cnf_sha256=cnf_id)

class TimedMatch:
    """Observe arrival of complete LAD output before mapping extraction, without editing adapters."""
    def __init__(self):
        self.raw=[]
    def search(self, pattern, string, *a, **kw):
        if isinstance(pattern,str) and pattern.startswith(('Run completed:', 'IDCON_PHASES')):
            self.raw.append(now()-d.sm.CUR['t0'])
        return re.search(pattern,string,*a,**kw)
    def __getattr__(self,name):
        return getattr(re,name)

def lad(args, method, host):
    observer=TimedMatch()
    with patch.object(d.lad_baseline if method=='lad_call' else resident, 're', observer):
        if method=='lad_call':
            result=d.call('lad_state',*args,B)
        else:
            result=host.call(*args)
    ans,sec,qs,proc,load,eng=result
    assert ans.get('reason')!='runtime_error', ans
    if qs and qs[0].get('status')=='sat':
        qs[0].update(response=observer.raw[0],decoded=qs[0]['t1'])
    cert=bool(d.hb.certified(ans) and sec<=B)
    return dict(seconds=sec,budget=B,queries=qs,mappings=ans['mappings'],certified=cert,
                outcome=d.outcome(ans) if cert else 'NO_ANSWER',engine=eng,load=load)

def run():
    start('routes',['diagnostic/d6.py','diagnostic/single_machine.py','third_party/build/cadical',
          'third_party/build/lad2025_timed/lad2025','src/lad_baseline.py','src/sat_baseline.py',
          'src/sat_incremental.py','independent/cnf_encoding.py'])
    log(server=sha(HERE/'paired_resident.py'),pysat=__import__('pysat').__version__)
    data=tasks('ifc_l')
    out=Records('routes')
    by_host=defaultdict(list)
    for t in data:
        by_host[t['family']].append(t)
    for family,block in sorted(by_host.items()):
        ident=inputs(block[0])[0]
        host=resident.Host('lad_resident',ident)
        pre=Space(ident)
        try:
            for t in block:
                args=inputs(t)
                assert args[0]['candidate_edges']==ident['candidate_edges']
                order=list(METHODS)
                random.Random(str(SEED)+t['task_id']).shuffle(order)
                for method in order:
                    if (t['task_id'],method) in out.done:
                        continue
                    res=lad(args,method,host) if method.startswith('lad') else sat(args,method,pre)
                    out.add(t,method,**res)
        finally:
            host.close()
    assert len(out.done)==len(METHODS)*len(data)
    log(batch='routes',records=len(out.done))

if __name__=='__main__':
    run()
