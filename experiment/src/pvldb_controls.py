"""Reconstruct serial controls and decision strata from locally frozen trials.
Invoke through pvldb_analyses.py <paper> --controls. Never runs a solver.
"""
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median
import hashlib, json, sys
import numpy as np
import pvldb_r3 as pv
from pvldb_paired import ROOT, Space, check_identity, load_identity, read, digest, table, row, SUITES
RAW=pv.PV/'controls'
DESIGN=read(RAW/'design.json')
SEED=DESIGN['seed']
GL=['eager_repeat','eager_stream','staged_repeat','staged_stream']
ROUTES=['lad_call','sat_call','lad_host','host_or','host_role','cold_or','cold_role']
DB=['kuzu_cypher','kuzu_pruned','kuzu_seeded','duckdb_sql','duckdb_pruned','duckdb_seeded']
CITE=['lad_call','sat_incremental','sunluo']
ADAPTERS=['lad_state','glasgow_staged','sat_cadical','sat_incremental','sunluo','kuzu_cypher','duckdb_sql']
def jl(name):
    return pv.jl(RAW/(name+'.jsonl'))

def fmt(x,d=1):
    return f'{x:.{d}f}'

def support(rec):
    s=[rec['states'][str(i)]['status'] for i in range(3)]
    assert set(s)<={'SAT','UNSAT'},(rec.get('task_id'),s)
    return ''.join(k for k,v in zip('SUV',s) if v=='SAT')

def par(r):
    return r['seconds']*1000 if r['certified'] else pv.PEN

def grouped(rows,fn=par):
    return pv.anc_values([dict(group_id=r['group_id'],p=fn(r)) for r in rows])

def contrast(a,b,fn=par):
    assert {r['task_id'] for r in a}=={r['task_id'] for r in b}
    return pv.paired(grouped(a,fn),grouped(b,fn),seed=SEED)

def bounds(m,key,stat,d=1):
    for suffix,v in zip(('','Lo','Hi'),[stat['diff'],*stat['ci']]):
        m[key+suffix]=fmt(v,d)

def binding_results(refs,man,m):
    # Regenerate the raw choice sets without any solver outputs or reference files.
    sys.path.insert(0,str(ROOT/'diagnostic'))
    import control_bindings
    rows=jl('bindings')
    assert rows==list(control_bindings.generate())
    original={r['task_id']:r for r in pv.jl(pv.PV/'paired/clinic.jsonl')}
    out={}
    for model in ['clinic','duplex']:
        tasks=[r for r in rows if r['model']==model]
        assert len({r['group_id'] for r in tasks})==len(tasks)
        for r in tasks:
            k=r['task_id']
            assert len(r['choices'])==refs[k]['identities']
            if model=='clinic' and r['choices']:
                baseline=original[k]
                first=r['choices'][0]
                assert baseline['chosen']==[first['door'],first['neighbour']]
                for a,b in [('door','fixed'),('masked','masked'),('intact','restored')]:
                    assert first[b]==baseline['arms'][a]['support']
                assert all(u['restored']==support(refs[k]) for u in r['choices'])
        groups=[r['choices'] for r in tasks if r['choices']]
        def span(test):
            return [sum(map(aggregator,([int(test(u)) for u in g] for g in groups))) for aggregator in (min,max)]
        d=out[model]=dict(n=len(groups),anchors=len(tasks),pairs=sum(map(len,groups)),
                          doors=sum(len({u['door'] for u in g}) for g in groups),
                          ambiguous=span(lambda u:u['targets']>1),
                          two_targets=sum(len({u['door'] for u in g if u['targets']>1}) for g in groups))
        if model=='clinic':
            for a in ['fixed','masked','restored']:
                d[a]=span(lambda u:'S' in u[a] and 'V' in u[a])
            d['su']=span(lambda u:u['masked']=='SU')
            d['transitions']=dict(Counter(g[0]['masked']+'_'+g[0]['restored'] for g in groups))
            d['choice_sets']=dict(Counter('/'.join(sorted({u['masked'] for u in g})) for g in groups))
            assert all(u['fixed']==u['chosen_state'] for g in groups for u in g)
            assert set(d['transitions'])=={'U_S','U_V','SU_S','SU_SV','SUV_SV'}
            m.update(bindingN=d['pairs'],doorN=d['doors'],doorLo=d['fixed'][0],doorHi=d['fixed'][1],
                     multiLo=d['ambiguous'][0],multiHi=d['ambiguous'][1],maskLo=d['masked'][0],maskHi=d['masked'][1],
                     maskLoPct=fmt(100*d['masked'][0]/d['n']),maskHiPct=fmt(100*d['masked'][1]/d['n']),
                     pathConflictPct=fmt(100*d['restored'][0]/d['n']),suToS=d['transitions']['SU_S'],
                     suToConflict=d['transitions']['SU_SV'],uToS=d['transitions']['U_S'],uToV=d['transitions']['U_V'])
        else:
            m.update(duplexN=d['n'],duplexPairs=d['pairs'],duplexDoors=d['doors'],duplexMulti=d['two_targets'])
    return out

def workload(rows,man,left,right):
    # Weight each anchor once. Both scenarios must be present at every anchor.
    diffs=[]
    out={}
    for scenario in ('route','route_rated'):
        a,b=([r for r in rows if r['method']==k and man[r['task_id']]['scenario']==scenario] for k in (left,right))
        assert all(r['certified'] for r in a+b)
        x,y=grouped(a),grouped(b)
        assert len(x)==len(a)==len(y)==len(b) and x.keys()==y.keys()
        diffs.append({g:x[g]-y[g] for g in x})
        out[scenario]=dict(first=mean(x.values()),second=mean(y.values()),contrast=contrast(a,b))
    w,h=diffs
    assert w.keys()==h.keys()
    out['cross']=None
    if mean(w.values())*mean(h.values())<0:
        out['cross']=100*mean(h.values())/(mean(h.values())-mean(w.values()))
        rng=np.random.default_rng(SEED)
        a=np.array([[w[k],h[k]] for k in sorted(w)])
        dw,dh=a[rng.integers(len(a),size=(10000,len(a)))].mean(axis=1).T
        idx=(dw*dh<0)
        out['cross_draws']=int(idx.sum())
        out['cross_ci']=np.percentile(100*dh[idx]/(dh[idx]-dw[idx]),[2.5,97.5]).tolist()
    return out

def archive(paper,refs,man,m):
    rows=pv.load('A')
    labels={r['task_id']:r for r in pv.jl(pv.PV/'d6_ifcl_idcheck.jsonl')}
    controls=set(read(pv.PV/'search_required_core.json')['idcon_hard']['table_decided'])
    by=defaultdict(lambda:defaultdict(list))
    groups={}
    for r in rows:
        t=r['task_id']
        if r['method'] not in ADAPTERS or not refs[t]['complete'] or refs[t]['label']=='EMPTY' or t in controls:
            continue
        assert r['certified']==(r['outcome']==refs[t]['label'] and r['seconds']<=2)
        s=support(labels.get(t,refs[t]))
        kind='Missing' if 'U' in s else 'Conflict' if s=='SV' else 'Agrees'
        suite=next(k for k in SUITES if pv.STUDY[k]==man[t]['suite'])
        by[suite,kind][r['method']].append(r)
        groups[t]=kind
    results={}
    lines=[]
    for suite,title in SUITES.items():
        if lines: lines.append(r'\midrule')
        for kind in ('Agrees','Conflict','Missing'):
            if (suite,kind) not in by: continue
            ways=by[suite,kind]
            assert len({frozenset(r['task_id'] for r in xs) for xs in ways.values()})==1
            n=len(ways['lad_state'])
            ng=len(grouped(ways['lad_state']))
            d=results[suite+'_'+kind]=dict(n=n,ancestors=ng)
            cells=[title if kind=='Agrees' else '',kind,f'{n}/{ng}']
            for k in ADAPTERS:
                xs=ways[k]
                cost=mean(grouped(xs).values())
                count=sum(r['certified'] for r in xs)
                d[k]=dict(n=count,par=cost,unsupported=sum(r['reason']=='unsupported' for r in xs))
                cells.append(f'{count}/{cost:.0f}')
            for k in ('sat_incremental','sunluo'):
                d[k]['vs_lad']=contrast(ways[k],ways['lad_state'])
            lines.append(row(*cells))
    table(paper,'decision',r'Nonempty tasks in the four-worker sweep. $n/g$ gives tasks and distinct ancestors within each row. '
          r'Entries give correct diagnoses by 2\,s / ancestor-equal PAR-2 (ms). Agrees means $\{S\}$ or $\{V\}$, '
          r'Conflict means $\{S,V\}$, and Missing includes every support containing $U$. Metric tasks outside Sun--Luo count as misses.',
          'llrrrrrrrr',r'Suite & Support & $n/g$ & LAD & Staged & SAT & SAT-inc & Sun--Luo & K\`{u}zu & DuckDB',lines,True)
    for k,tag in [('hardcore','Core'),('cite','Cite'),('hprd','Protein'),('ifc','Ifc')]:
        v=results[k+'_Conflict']
        m['forced'+tag+'N']=v['n']
        for a,name in [('lad_state','Lad'),('sat_incremental','Inc'),('sunluo','Join'),('duckdb_sql','Duck')]:
            m['forced'+tag+name]=v[a]['n']
            m['forced'+tag+name+'Cost']=fmt(v[a]['par'])
    bounds(m,'forcedCiteGap',results['cite_Conflict']['sat_incremental']['vs_lad'],0)
    h=[r for r in rows if r['suite']=='idcon_hprd']
    hit=[r['queries'][0]['t1'] for r in h if r['method']=='glasgow' and r['queries'] and
         r['queries'][0].get('status')=='sat' and r['queries'][0]['t1']<=2]
    m.update(sweepAvg=fmt(mean(hit),2),sweepLeft=fmt(2-mean(hit),2),
             sweepEnum=sum(r['certified'] for r in h if r['method']=='enum_glasgow'),
             sweepStage=sum(r['certified'] for r in h if r['method']=='glasgow_staged'))
    samples=[{r['task_id'] for r in pv.load(k) if r['suite']=='idcon_hard'} for k in ('DB1','DB4')]
    allhard={t for t,r in man.items() if r['suite']=='idcon_hard'}
    assert all(len(s)==len({man[t]['group_id'] for t in s}) and s<=allhard for s in samples)
    assert len(samples[0])==len(samples[1])
    m.update(dbShared=len(set.intersection(*samples)),dbSample=len(samples[0]),dbUniverse=len(allhard))
    mix=workload(rows,man,'lad_state','sat_cadical')
    m.update(shareSweep=fmt(mix['cross']),shareSweepLo=fmt(mix['cross_ci'][0]),shareSweepHi=fmt(mix['cross_ci'][1]))
    for key,tag in [('route','Width'),('route_rated','Rated')]:
        m['sweep'+tag+'Lad']=fmt(mix[key]['first'])
        m['sweep'+tag+'Sat']=fmt(mix[key]['second'])
    eligible=[r for r in rows if r['suite']=='idcon_cite' and r['method']=='lad_state' and
              r['queries'] and r['queries'][0].get('status')=='sat' and r['queries'][0]['t1']<=2]
    assert all(r['mappings'] for r in eligible)
    hx={r['task_id'] for r in rows if r['suite']=='idcon_hard_x' and refs[r['task_id']]['complete']}
    curves={}
    for phase in ('A','B','C'):
        run=rows if phase=='A' else pv.load(phase)
        for method,tag in [('sat_cadical','Sat'),('glasgow_staged','Stage'),('sat_incremental','Inc')]:
            curr=curves.setdefault(tag,[])
            successes={x['task_id'] for x in run if x['method']==method and x['task_id'] in hx and
                       x['certified'] and x['outcome']==refs[x['task_id']]['label'] and x['seconds']<=x['budget']}
            assert not any(set(other)&successes for other in curr)
            curr.append(sorted(successes))
            m['sensitivity'+tag+{'A':'Two','B':'Ten','C':'Sixty'}[phase]]=sum(map(len,curr))
    m['assessedLarge']=len(hx)
    # Retry runs restart the process. Use only the initial pass for elapsed-time curves.
    timed={}
    criteria=pv.subset_of(controls)
    for key in ('hardcore','hprdx','pubmed'):
        ids={t for t,v in man.items() if criteria[key](t,v) and refs[t]['complete']}
        timed[key]={'n':len(ids)}
        for method in ('lad_state','glasgow_staged','sat_cadical','sat_incremental','sunluo'):
            xs=[r for r in rows if r['method']==method and r['task_id'] in ids]
            assert len(xs)==len(ids)==len({r['task_id'] for r in xs})
            timed[key][method]=sorted(1000*r['seconds'] for r in xs if r['certified']
                            and r['outcome']==refs[r['task_id']]['label'] and r['seconds']<=2)
    return dict(initial=timed,strata=results,workload=mix,hardx={k:np.cumsum(list(map(len,v))).tolist() for k,v in curves.items()})


def recheck(refs,man,name,suite,methods):
    """All keys must be present once. Replay any map retained at a later timeout."""
    rows=jl(name)
    wanted={(t,a) for t,v in man.items() if v['suite']==suite for a in methods}
    g=defaultdict(list)
    for r in rows:
        t=r['task_id']
        assert r['budget']==2 and r['group_id']==man[t]['group_id']
        wanted.remove((t,r['method']))
        assert r['certified']==(r['outcome']!='NO_ANSWER')
        if r['certified']:
            assert r['seconds']<=r['budget'] and r['outcome']==refs[t]['label'],(r,refs[t]['label'])
        g[t].append(r)
    assert not wanted,(name,len(wanted))
    count=0
    for t,block in g.items():
        task=man[t]
        space=Space(load_identity(task['identity_file']))
        obs=read(ROOT/task['tables_file'])
        tbl={int(k):v for k,v in obs['role_states'].items()}
        for r in block:
            states=[check_identity(space,tbl,obs['global_state'],y) for y in r['mappings']]
            assert None not in states,(name,t,r['method'])
            count+=len(states)
            if r['certified']:
                if r['outcome']=='UNKNOWN':
                    assert 1 in states or {0,2}<=set(states)
                else:
                    assert set(states)=={0 if r['outcome']=='SATISFIES' else 2}
            if name=='db':
                continue
            q=r['queries'][0] if r['queries'] else {}
            resp,avail=q.get('response'),q.get('decoded')
            if avail is not None:
                assert 0<=resp<=avail<=r['seconds'] and states
                first=r.get('first_map',r['mappings'][0])
                st=check_identity(space,tbl,obs['global_state'],first)
                assert st in states
                r['state']='SUV'[st]
            r['F']=resp*1000 if resp is not None and resp<=2 else pv.PEN
            r['M']=avail*1000 if avail is not None and avail<=2 else pv.PEN
            r['D']=par(r)
            assert r['F']<=r['M']<=r['D'],r
    return rows,count

def by_method(rows,methods):
    return {k:[r for r in rows if r['method']==k] for k in methods}

def triple(rows):
    out={}
    for k in 'FMD':
        vals=[r[k] for r in rows if r[k]<pv.PEN]
        out[k]=dict(done=len(vals),med=median(vals) if vals else None,
                    mean=mean(vals) if vals else None,par=mean(grouped(rows,lambda x:x[k]).values()),times=sorted(vals))
    return out

def paired_sets(left,right):
    a,b=({x['task_id'] for x in block if x['certified']} for block in (left,right))
    return dict(both=len(a&b),gained=len(b-a),lost=len(a-b),neither=len(left)-len(a|b),delta=contrast(right,left))

def glasgow(paper,refs,man,m):
    raw,count=recheck(refs,man,'glasgow','idcon_hprd',GL)
    arms=by_method(raw,GL)
    res={}
    lines=[]
    for k,rows in arms.items():
        x=res[k]=triple(rows)
        x['forced']=sum(r['certified'] and support(refs[r['task_id']])=='SV' for r in rows)
        x['agrees']=x['D']['done']-x['forced']
        x['after']=median(r['D']-r['M'] for r in rows if r['certified'])
        calls=[r['queries'][0] for r in rows if r['M']<pv.PEN and 'search_time' in r['queries'][0]]
        x['counters']=len(calls)
        if calls:
            x['native']=median(q['runtime'] for q in calls)
            x['search']=median(q['search_time'] for q in calls)
            x['outside_search']=median(q['runtime']-q['search_time'] for q in calls)
        x['mapped']=sum(r['M']<pv.PEN for r in rows)
        x['restarted']=sum(len(r['queries'])>1 for r in rows)
        x['remaining']=median(2000-r['M'] for r in rows if r['M']<pv.PEN)
        x['remaining_mean']=mean(2000-r['M'] for r in rows if r['M']<pv.PEN)
        x['seen']=median(r['seen'] for r in rows if r['certified'])
        if k == 'staged_repeat':
            lines.append(r'\midrule')
        lines.append(row('Eager' if k.startswith('eager') else 'Staged',
                         'Calls' if k.endswith('repeat') else 'Stream',x['M']['done'],x['D']['done'],
                         x['agrees'],x['forced'],fmt(x['M']['med'],0),fmt(x['after'],0)))
    res['contrasts']={k:paired_sets(arms['eager_repeat'],arms[k]) for k in GL[1:]}
    for tag in ('eager','staged'):
        a,b=[{r['task_id']:r for r in arms[tag+'_'+k] if r['M']<pv.PEN} for k in ['repeat','stream']]
        shared=a.keys()&b.keys()
        res[tag+'_pairs']=dict(shared=len(shared),same_map=sum(a[t]['first_map']==b[t]['first_map'] for t in shared),
            same_state=sum(a[t]['state']==b[t]['state'] for t in shared),
            first_difference=median(b[t]['M']-a[t]['M'] for t in shared),
            stream_wins=sum(b[t]['certified'] and not a[t]['certified'] for t in shared),
            repeated_wins=sum(a[t]['certified'] and not b[t]['certified'] for t in shared))
    def order(g):
        return hashlib.sha256(f'{SEED}:{g}'.encode()).hexdigest()
    chosen=set(sorted({r['group_id'] for r in raw},key=order)[:16])
    pairs={r['task_id']:r for r in arms['eager_repeat'] if len(r['queries'])>1 and r['group_id'] in chosen}
    replay=jl('restricted')
    assert len(replay)==len(pairs) and {r['task_id'] for r in replay}==set(pairs)
    records=[]
    for r in replay:
        tid=r['task_id']
        source=pairs[tid]
        q=source['queries'][1]
        qr=r['queries'][0]
        assert r['budget']==4 and qr['restricted']==q['restricted']
        if r['first_map'] is not None:
            task=man[tid]
            obs=read(ROOT/task['tables_file'])
            state=check_identity(Space(load_identity(task['identity_file'])),
                    {int(k):v for k,v in obs['role_states'].items()},obs['global_state'],r['first_map'])
            assert state is not None and 'SUV'[state]!=source['state']
            if source['state']=='S':
                assert obs['role_states'][str(qr['restricted'][0])][r['first_map'][qr['restricted'][0]]]>0
        records.append(dict(task_id=tid,status=r['outcome'],seconds=r['seconds'],left=2-q['t0'],
                            native=qr.get('runtime'),search=qr.get('search_time'),nodes=qr.get('nodes')))
    timed=[v for v in records if v['status']!='cutoff']
    counters=[v for v in timed if v['search'] is not None]
    # Glasgow can refute during domain initialization, before starting its search timer.
    assert all(v['nodes']==0 and v['status']=='unsat' for v in timed if v['search'] is None)
    res['replay']=dict(n=len(replay),pairs=records,groups=len(chosen),returned=len(timed),counted=len(counters),
                       median_left=median(v['left'] for v in records),median_seconds=median(v['seconds'] for v in timed),
                       over=sum(v['seconds']>v['left'] for v in timed),init_only=len(timed)-len(counters),
                       runtime=median(v['native'] for v in timed),search=median(v['search'] for v in counters) if counters else None,
                       outcome=dict(Counter(v['status'] for v in records)))
    x=res['eager_repeat']; z=res['replay']
    pairs=res['eager_pairs']
    m.update(glMapped=x['mapped'],glCalled=x['D']['done'],glStream=res['eager_stream']['D']['done'],
             glStage=res['staged_repeat']['D']['done'],glStageStream=res['staged_stream']['D']['done'],
             glEagerMs=fmt(x['M']['med'],0),glStagedMs=fmt(res['staged_repeat']['M']['med'],0),
             glAfter=fmt(res['eager_stream']['after'],1),glLeft=fmt(x['remaining'],0),
             glCount=x['counters'],glNative=fmt(x['native'],1),glSearch=fmt(x['search'],0),glSetup=fmt(x['outside_search'],1),
             glGain=res['contrasts']['eager_stream']['gained'],glLoss=res['contrasts']['eager_stream']['lost'],
             glShared=pairs['shared'],glCommon=pairs['same_map'],glState=pairs['same_state'],
             glMatchedGain=pairs['stream_wins'],glMatchedLoss=pairs['repeated_wins'],
             glProbe=z['n'],glProbeGroups=z['groups'],glProbeDone=z['returned'],glProbeOver=z['over'],
             glProbeLeft=fmt(z['median_left'],2),glProbeTime=fmt(z['median_seconds'],2),glProbeInit=z['init_only'],
             glProbeTimed=z['counted'],glProbeSearch=fmt(z['search'],0),glProbeRuntime=fmt(z['runtime'],0),
             glProbeSat=z['outcome'].get('sat',0),glProbeUnsat=z['outcome'].get('unsat',0),
             glAgreeN=sum(support(refs[r['task_id']])!='SV' for r in arms['eager_repeat']))
    assert pairs['shared']==pairs['same_map'] and pairs['repeated_wins']==0
    sp=res['staged_pairs']
    m.update(glStageShared=sp['shared'],glStageGain=sp['stream_wins'],glStageLost=sp['repeated_wins'],
             glProbeZero=sum(v['search']==0 for v in counters),glProbeMiss=len(records)-len(timed),
             glProbeFoundOver=sum(v['status']=='sat' and v['seconds']>v['left'] for v in timed),
             glProbeEmptyOver=sum(v['status']=='unsat' and v['seconds']>v['left'] for v in timed))
    m['glSaving']=fmt(-res['contrasts']['eager_stream']['delta']['diff'],0)
    bounds(m,'glStreamDelta',res['contrasts']['eager_stream']['delta'],0)
    table(paper,'glasgowcontrol',r'Glasgow on HPRD, one worker. $M$ counts decoded maps and $D$ diagnoses. '
          r'Last columns give medians in ms to a map on successes at $M$, then from map to verdict on successes at $D$. '
          r'Agree and Conflict split $D$ by reference.',
          'llrrrrrr',r'Setup & Mode & $M$ & $D$ & Agree & Conflict & Map & After',lines)
    return res,count

def cite(refs,man,m):
    raw,count=recheck(refs,man,'cite','idcon_cite',CITE)
    results={}
    for k in ('all','conflict','agrees'):
        rows=by_method([r for r in raw if k=='all' or (support(refs[r['task_id']])=='SV')==(k=='conflict')],CITE)
        v=results[k]={a:triple(x) for a,x in rows.items()}
        for a,tag in zip(CITE,['Lad','Inc','Join']):
            for end in 'FMD':
                m['serial'+k.title()+tag+end]=v[a][end]['done']
            m['serial'+k.title()+tag+'Cost']=fmt(v[a]['D']['par'],0)
        v['inc_minus_lad']=contrast(rows['sat_incremental'],rows['lad_call'])
        v['join_minus_inc']=contrast(rows['sunluo'],rows['sat_incremental'])
    # Condition on map availability only for this secondary, explicitly matched comparison.
    common=[{r['task_id']:r for r in raw if r['method']==method and
             support(refs[r['task_id']])=='SV' and r['M']<=2000} for method in CITE[:2]]
    ids=common[0].keys() & common[1].keys()
    a,b=([d[t] for t in sorted(ids)] for d in common)
    z=results['conflict']['mapped_pair']=paired_sets(a,b)
    m.update(commonConflict=len(ids),commonLad=z['both']+z['lost'],commonInc=z['both']+z['gained'],
             commonExtra=z['gained'],commonLost=z['lost'])
    bounds(m,'citeConflictGap',results['conflict']['inc_minus_lad'],0)
    return results,count


def routes(paper,refs,man,m):
    raw,count=recheck(refs,man,'routes','idcon_ifc_l',ROUTES)
    arms=by_method(raw,ROUTES)
    result={k:triple(rows) for k,rows in arms.items()}
    bytask=defaultdict(dict)
    for r in raw:
        t=r['task_id']
        bytask[t][r['method']]=r
    for t,runs in bytask.items():
        assert len({runs[k]['cnf_sha256'] for k in ['cold_or','cold_role','host_or','host_role']})==1
        for prefix in ['cold','host']:
            x,y=runs[prefix+'_or'],runs[prefix+'_role']
            assert x['mappings'][:1]==y['mappings'][:1],t
    width={t for t in bytask if man[t]['scenario']=='route' and refs[t]['label']=='SATISFIES'}
    assert all(r['certified'] for r in raw)
    for k,rows in arms.items():
        v=result[k]
        v['split']={}
        for r in rows:
            info=man[r['task_id']]
            strata=info['scenario']+'_'+r['state']+'_'+str(len(info['params']['checked']))
            calls=len(r['queries'])-1
            v['split'].setdefault(strata,[]).append((calls,r['D']-r['M'],r['D']))
            if r['task_id'] in width:
                assert r['state']=='S'
                assert calls==(info['params']['hops'] if k in ['lad_call','lad_host','host_role','cold_role'] else 1)
                assert all(q['status']=='unsat' for q in r['queries'][1:])
        v['split']={g:dict(n=len(rows),calls=sum(z[0] for z in rows),added=mean(z[1] for z in rows),
                           total=mean(z[2] for z in rows)) for g,rows in v['split'].items()}
        v['branches']=dict(Counter(r['state'] for r in rows))
        v['rules']={name:mean(r['D'] for r in rows if man[r['task_id']]['scenario']==name)
                    for name in ['route','route_rated']}
        v['width_calls']=sum(len(r['queries'])-1 for r in rows if r['task_id'] in width)
        v['width_extra']=mean(r['D']-r['M'] for r in rows if r['task_id'] in width)
    contrasts={}
    for left,right,name in [('lad_call','sat_call','perCall'),('lad_host','host_or','warmPair'),
                            ('lad_host','host_role','warmUnary')]:
        comp=contrasts[name]={e:contrast(arms[left],arms[right],lambda x:x[e]) for e in 'FMD'}
        for end in 'FMD':
            bounds(m,name+end,comp[end])
        comp['mixture']=workload(raw,man,left,right)
        if comp['mixture']['cross'] is not None:
            m[name+'Share']=fmt(comp['mixture']['cross'])
            m[name+'ShareLo'],m[name+'ShareHi']=map(fmt,comp['mixture']['cross_ci'])
    for mode in ['cold','host']:
        roles,disj=([r for r in arms[mode+'_'+s] if r['task_id'] in width] for s in ('role','or'))
        comp=contrasts[mode]={e:contrast(roles,disj,fn) for e,fn in
                  [('added',lambda x:x['D']-x['M']),('total',par),('map',lambda x:x['M'])]}
        bounds(m,mode+'Effect',comp['added'],2)
        bounds(m,mode+'Total',comp['total'],2)
    result['comparisons']=contrasts
    rows=[]
    for k,name in zip(ROUTES,['LAD call','SAT call','LAD host','SAT host, OR','SAT host, role','SAT fresh, OR','SAT fresh, role']):
        if k in ('lad_host','cold_or'): rows.append(r'\midrule')
        x=result[k]
        rows.append(row(name,*[fmt(x[e]['par']) for e in 'FMD'],fmt(x['rules']['route']),fmt(x['rules']['route_rated']),
                        fmt(x['width_extra'],2)))
    table(paper,'routecontrol',r'All \rlTasks{} IFC-L tasks, one worker. Mean ms to response ($F$), decoded and scored map ($M$) '
          r'and diagnosis ($D$), then $D$ by rule. Last column gives mean $D-M$ on \widthUnanimous{} unanimous-$S$ width checks. '
          r'OR and role use the same guarded CNF.', 'lrrrrrr',r'Configuration & $F$ & $M$ & $D$ & Width & Rated & $D{-}M$',rows)
    m.update(routeAnchors=len(grouped(raw)),widthRoleTotal=result['host_role']['width_calls'],
             widthOrTotal=result['host_or']['width_calls'],serialChecked=len(width),warmLad=fmt(result['lad_host']['D']['par']),
             warmSat=fmt(result['host_or']['D']['par']),coldLad=fmt(result['lad_call']['D']['par']),
             coldSat=fmt(result['sat_call']['D']['par']))
    for key,lab in [('lad_call','Lad'),('sat_call','Sat'),('lad_host','LadHost'),('host_or','SatHost')]:
        rated=[r for r in arms[key] if man[r['task_id']]['scenario']=='route_rated']
        m['ratedFirstU'+lab]=sum(r['state']=='U' for r in rated)
        m['ratedFirstS'+lab]=sum(r['state']=='S' for r in rated)
        m['ratedFirstV'+lab]=sum(r['state']=='V' for r in rated)
        m['ratedCounter'+lab]=sum(r['state']!='U' and r['outcome']=='UNKNOWN' for r in rated)
    for k,tag in [('lad_call','Call'),('lad_host','Host')]:
        selected=[r for r in arms[k] if r['task_id'] in width]
        assert all(len(r['engine'])==len(r['queries']) for r in selected)
        secs=[e for r in selected for e in r['engine'][1:]]
        result[k]['native_width']=dict(n=len(secs),zero=sum(e['search_us']==0 for e in secs),
                  init=sum(e['init_us'] for e in secs)/1000/len(selected),
                  load=sum(e['load_us'] for e in secs)/1000/len(selected),
                  search=sum(e['search_us'] for e in secs)/1000/len(selected))
        m['lad'+tag+'Zero']=result[k]['native_width']['zero']
    cuts=[]
    for h in sorted({man[t]['params']['hops'] for t in width}):
        ids={t for t in width if man[t]['params']['hops']==h}
        v={'h':h,'n':len(ids)}
        for k in ROUTES:
            v[k]=mean(r['D']-r['M'] for r in arms[k] if r['task_id'] in ids)
        cuts.append(v)
    result['width_by_h']=cuts
    assert all(len(r['queries'])==1 for r in raw if r['state']=='U')
    assert all(not q['status']=='sat' for r in raw if r['task_id'] in width for q in r['queries'][1:])
    for key,tag in [('lad_call','Lad'),('sat_call','Sat')]:
        got=[r for r in arms[key] if man[r['task_id']]['scenario']=='route_rated']
        other=[r for r in got if r['state']!='U' and r['outcome']=='UNKNOWN']
        assert all(any(q['status']=='sat' for q in r['queries'][1:]) for r in other)
        m['ratedSettled'+tag]=len(got)-len(other)-m['ratedFirstU'+tag]
    stats=[]
    for key in ['lad_call','sat_call','lad_host','host_or']:
        rated=[r for r in arms[key] if man[r['task_id']]['scenario']=='route_rated']
        for name,select in [('Direct',lambda r:r['state']=='U'),
                            ('Witness',lambda r:r['state']!='U' and r['outcome']=='UNKNOWN'),
                            ('Exclude',lambda r:r['outcome']!='UNKNOWN')]:
            xs=[r for r in rated if select(r)]
            stats.append(dict(method=key,branch=name,n=len(xs),calls=sum(len(r['queries'])-1 for r in xs),
                   mean=mean(r['D']-r['M'] for r in xs) if xs else None))
    result['rated_branches']=stats
    for h,word in [(3,'Three'),(6,'Six')]:
        entry=next(x for x in cuts if x['h']==h)
        m['widthLad'+word]=fmt(entry['lad_call'])
        m['widthHost'+word]=fmt(entry['lad_host'])
        m['widthRole'+word]=fmt(entry['cold_role'])
        m['widthOr'+word]=fmt(entry['cold_or'])
    m['ratedTasks']=sum(man[t]['scenario']=='route_rated' for t in bytask)
    return result,count

def prefix_costs(man,m):
    """Count legal partial bindings before and after introducing the fixed room, not physical operators."""
    counts={}
    for t,v in man.items():
        if v['suite']!='idcon_ifc_l' or v['scenario']!='route_rated':
            continue
        sp=Space(load_identity(v['identity_file']))
        d=sp.unary
        anchor,=d[0]
        assert (0,1) in sp.pedges and (1,2) in sp.pedges
        assert d[1].isdisjoint(d[0]|d[2])
        pairs={(u,v) for u in d[1] for v in sp.adj[u]&d[2]}
        legal={(u,v) for u,v in pairs if u in sp.adj[anchor] and v!=anchor}
        assert 0<len(legal)<len(pairs)
        counts[t]=dict(late=len(pairs),early=len(legal))
    assert len(counts)==len({man[t]['group_id'] for t in counts})
    m.update(prefixN=len(counts),prefixLate=fmt(median(x['late'] for x in counts.values()),0),
             prefixEarly=fmt(median(x['early'] for x in counts.values()),0),
             prefixMax=max(x['early'] for x in counts.values()))
    return counts

def database(paper,refs,man,m):
    raw,count=recheck(refs,man,'db','idcon_ifc_l',DB)
    arms=by_method(raw,DB)
    result={}
    lines=[]
    for i,k in enumerate(DB):
        xs=arms[k]
        success=[r for r in xs if r['certified']]
        first=[r for r in xs if r['queries'] and r['queries'][0].get('status')=='sat' and r['queries'][0]['t1']<=2]
        assert {r['task_id'] for r in success}<={r['task_id'] for r in first}
        z=result[k]=dict(n=len(xs),n_first=len(first),n_done=len(success),par=mean(grouped(xs).values()),
                        times=sorted(1000*r['seconds'] for r in success),
                        response_times=sorted(1000*r['queries'][0]['t1'] for r in first),
                        kinds=dict(Counter(pv.db_kind(r) for r in xs)))
        z['size']={str(j):[sum(r['certified'] for r in xs if r['task_id'] in ids),len(ids)]
                   for j,ids in [(j,{r['task_id'] for r in xs if man[r['task_id']]['roles']==j and
                                     man[r['task_id']]['scenario']=='route_rated'}) for j in range(3,22,3)]}
        z['rules']={s:sum(r['certified'] for r in xs if man[r['task_id']]['scenario']==s) for s in ('route','route_rated')}
        z['vs_full']=paired_sets(arms[DB[i//3*3]],xs)
        if i%3==2:
            z['vs_pruned']=paired_sets(arms[DB[i-1]],xs)
        if i==3:lines.append(r'\midrule')
        name=pv.NAMES['kuzu_cypher'] if i==0 else 'DuckDB' if i==3 else ''
        form=['Full','Pruned','Seeded'][i%3]
        gained=z['vs_full']['gained']
        lost=z['vs_full']['lost']
        prefix='db'+('K' if i<3 else 'D')+form
        z['by_ms']={str(ms):sum(t<=ms for t in z['times']) for ms in (100,250,500,1000,2000)}
        assert z['by_ms']['2000']==z['n_done']
        m[prefix]=z['n_done']
        m[prefix+'Gain']=gained
        m[prefix+'Lost']=lost
        m[prefix+'Memory']=z['kinds'].get('memory',0)
        m[prefix+'Max']=fmt(max(z['times'])) if z['times'] else '--'
        m[prefix+'Half']=z['by_ms']['500']
        m[prefix+'Tenth']=z['by_ms']['100']
        m[prefix+'Width']=z['rules']['route']
        m[prefix+'Rated']=z['rules']['route_rated']
        if i%3:
            bounds(m,prefix+'Cost',z['vs_full']['delta'],0)
        lines.append(row(name,form,z['n_first'],z['n_done'],z['rules']['route'],z['rules']['route_rated'],
                         f'{gained}/{lost}' if i%3 else '--',fmt(z['par'],0)))
    table(paper,'dbcontrol',r'One worker, all \rlTasks{} IFC-L tasks. First row returned ($F$), diagnoses ($D$), '
          r'$D$ by rule, tasks gained/lost against Full on identical inputs, and PAR-2 in ms.','llrrrrrr',
          r'Engine & Form & $F$ & $D$ & Width & Rated & $+/-$ & PAR-2',lines)
    m.update(serialDbEarly=sum(result[k]['n']-result[k]['n_first'] for k in DB[::3]),
             serialDbFailed=sum(result[k]['n']-result[k]['n_done'] for k in DB[::3]))
    return result,count

def verify_inputs():
    """Check the exact data used by all serial controls before recomputing any statistic."""
    files={}
    for suite in ('hprd','cite','ifc','ifc_l'):
        directory=ROOT/'data'/'processed'/('idcon_'+suite)
        manifest=read(directory/'manifest.json')
        hashes=read(directory/('input_hashes_all.json' if suite=='hprd' else 'input_hashes.json'))
        if suite in ('hprd','cite'):
            for item in manifest:
                for field in ('identity_file','tables_file'):
                    rel=item[field]
                    h=hashes[item['task_id']][field]
                    assert files.setdefault(rel,h)==h
        else:
            for rel,h in hashes.items():
                assert files.setdefault(rel,h)==h
    for rel,h in files.items():
        assert digest(ROOT/rel)==h,rel
    return len(files)

def main(paper):
    paper=Path(paper)
    (paper/'tables').mkdir(parents=True,exist_ok=True)
    hashes=read(RAW/'sha256.json')
    required={'design.json','amendment_cite.json','amendment_db.json','orchestrate.log',
              'db.jsonl','glasgow.jsonl','cite.jsonl','routes.jsonl','restricted.jsonl','bindings.jsonl'}
    assert required <= {k.rsplit('/',1)[-1] for k in hashes if k.startswith('results/pvldb/controls/')}
    for rel,h in hashes.items():
        assert digest(ROOT/rel)==h,rel
    verified=verify_inputs()
    refs,man=pv.references()
    m={}
    bindings=binding_results(refs,man,m)
    base=archive(paper,refs,man,m)
    base["prefixes"]=prefix_costs(man,m)
    gl,ng=glasgow(paper,refs,man,m)
    ci,nc=cite(refs,man,m)
    ro,nr=routes(paper,refs,man,m)
    db,nd=database(paper,refs,man,m)
    m.update(controlMaps=f'{ng+nc+nr+nd:,}',controlTrials=f"{sum(len(jl(k)) for k in ('routes','db','glasgow','cite')):,}")
    result=dict(input_files=verified,bindings=bindings,archive=base,glasgow=gl,cite=ci,routes=ro,db=db,
                replayed=dict(glasgow=ng,cite=nc,routes=nr,db=nd))
    assert all(k.isalpha() and v is not None for k,v in m.items())
    (paper/'results_macros_controls.tex').write_text(''.join(pv.macro(k,v) for k,v in sorted(m.items())),encoding='utf8')
    (paper/'analysis_summary_controls.json').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n',encoding='utf8')
    print('Verified serial results:',verified,'inputs,',m['controlTrials'],'trials,',m['controlMaps'],'maps')

