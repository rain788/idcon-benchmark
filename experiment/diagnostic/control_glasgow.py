"""Same graph builder, restart policy, binary and output handling in four Glasgow arms."""
from control_common import *
import re, select, subprocess, tempfile
from projection_engine import graph_data, Deadline
from full_benchmark_methods import rank_of
from revision_baselines import Aggregator, MAPPING
now = time.perf_counter
binary = 'third_party/build/glasgow_subgraph_solver'

def diagnose(args, method, replay=None):
    ident,tables,base=args
    stream = method.endswith('stream')
    staged = method.startswith('staged')
    t0=now()
    budget = B if replay is None else 4.
    deadline=t0+budget
    agg=Aggregator(tables,base)
    qs=[]
    first=None
    def left():
        rem=deadline-now()
        if rem<=0:
            raise Deadline()
        return rem
    def call(limits):
        nonlocal first
        stat=dict(t0=now()-t0, restricted=sorted(limits), status='cutoff')
        qs.append(stat)
        g,q,anchors=graph_data(ident)
        assert not anchors and all(e[2] is None for e in ident['role_edges'])
        n=len(g)
        dom={r:set(range(n)) for r in q}
        for k,v in ident['role_domains'].items():
            dom[int(k)].intersection_update(v)
        for r,v in limits.items():
            dom[r].intersection_update(v)
        if any(not vals for vals in dom.values()):
            stat.update(status='unsat',end=now()-t0,empty_domain=True)
            return None
        pn=[f'p{r},,B' for r in q]
        tn=[f't{u},,B' for u in g]
        pe=[f'p{r},p{s}' for r,s in q.edges]
        te=[f't{u},t{v}' for u,v in g.edges]
        for r,values in dom.items():
            if len(values)<n:
                pn.append(f'pr{r},,R{r}')
                pe.append(f'p{r},pr{r}')
                for u in sorted(values):
                    tn.append(f'tr{r}_{u},,R{r}')
                    te.append(f't{u},tr{r}_{u}')
        with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
            p=Path(tmp)/'pattern.csv'
            h=Path(tmp)/'target.csv'
            p.write_text('\n'.join(pn+pe)+'\n', encoding='ascii')
            h.write_text('\n'.join(tn+te)+'\n', encoding='ascii')
            cmd=['stdbuf','-oL',str(EXP/binary),'--restarts','none','--format','csv']
            if stream: cmd.append('--print-all-solutions')
            if staged: cmd.append('--staged')
            left()
            stat.update(launch=now()-t0)
            proc=subprocess.Popen(cmd+[str(p),str(h)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            remain=b''
            answer=None
            try:
                fd=proc.stdout.fileno()
                while True:
                    if not select.select([fd],[],[],left())[0]:
                        raise Deadline()
                    data=os.read(fd,65536)
                    if not data: break
                    *lines,remain=(remain+data).split(b'\n')
                    for bline in lines:
                        line=bline.decode('ascii','replace')
                        if line.startswith('mapping = '):
                            response=now()-t0
                            found={int(r):int(u) for r,u in MAPPING.findall(line)}
                            y=[found[r] for r in range(len(q))]
                            stop=agg.add(y)
                            if answer is None:
                                answer=y
                                stat.update(response=response, decoded=now()-t0)
                                if first is None:
                                    first=y
                            if stream and stop:
                                stat.update(status='opposing',end=now()-t0)
                                return answer
                            left()
                        elif ' = ' in line:
                            k,v=line.split(' = ',1)
                            if k=='status': stat['solver_status']=v
                            elif k in ('runtime','search_time','nodes','shape_graphs','propagations','solution_count','restarts'):
                                stat[k]=int(v)
                proc.wait(timeout=left())
                if proc.returncode!=0:
                    raise RuntimeError(proc.stderr.read()[-800:])
                assert not remain and stat.get('solver_status') in ('true','false'), stat
                assert (answer is not None)==(stat['solver_status']=='true'),stat
                stat.update(status='sat' if answer is not None else 'unsat',end=now()-t0)
                return answer
            finally:
                if proc.poll() is None: proc.kill()
                proc.wait()
                proc.stdout.close()
                proc.stderr.close()
    complete=False
    try:
        if replay is not None:
            call(replay)
        else:
            y=call({})
            if y is not None and not stream:
                for limits in contrary(rank_of(y,tables,base),tables):
                    left()
                    if call(limits) is not None: break
        complete=True
    except (Deadline,subprocess.TimeoutExpired):
        pass
    ans=agg.result(complete)
    elapsed=now()-t0
    ok=ans['certificate'] and elapsed<=budget
    if replay is not None:
        label=qs[0]['status'] if complete and elapsed<=budget else 'cutoff'
    else:
        label=ans['label'] if ok else 'NO_ANSWER'
    return dict(seconds=elapsed,budget=budget,queries=qs,first_map=first,mappings=ans['mappings'],
                seen=agg.count,outcome=label,certified=ok and replay is None,reason=ans['reason'])

def contrary(s,tables):
    if s==2:
        yield {r:[u for u,v in enumerate(vals) if v<2] for r,vals in tables.items()}
    elif s==0:
        for r,vals in sorted(tables.items()):
            yield {r:[u for u,v in enumerate(vals) if v>0]}

if __name__=='__main__':
    start('glasgow',[binary,'src/projection_engine.py','src/revision_baselines.py','src/full_benchmark_methods.py'])
    suite=tasks('hprd')
    probe=set(sorted({t['group_id'] for t in suite},key=group_hash)[:16])
    out=Records('glasgow')
    for t in suite:
        args=inputs(t)
        methods=['eager_repeat','eager_stream','staged_repeat','staged_stream']
        random.Random(str(SEED)+t['task_id']).shuffle(methods)
        for m in methods:
            if (t['task_id'],m) not in out.done:
                out.add(t,m,**diagnose(args,m))
    assert len(out.done)==800
    log(batch='glasgow',records=len(out.done))
    repeat={r['task_id']:r for r in map(json.loads,out.file.read_text().splitlines()) if r['method']=='eager_repeat'}
    check=Records('restricted')
    for t in suite:
        if t['group_id'] not in probe or (t['task_id'],'eager_check') in check.done: continue
        r=repeat[t['task_id']]
        if len(r['queries'])<2: continue
        args=inputs(t)
        state=rank_of(r['first_map'],args[1],args[2])
        limits=next(contrary(state,args[1]))
        assert sorted(limits)==r['queries'][1]['restricted']
        check.add(t,'eager_check',**diagnose(args,'eager_check',limits))
    log(batch='restricted',records=len(check.done))
