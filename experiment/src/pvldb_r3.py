"""Analyses of experiment D6 (design record: results/pvldb/design_d6.json) for the PVLDB revision.

    python pvldb_r3.py <paper_dir>

Reads the D6 records (results/pvldb/d6_*.jsonl), the references and the task manifests; writes
<paper_dir>/results_macros_r3.tex, <paper_dir>/tables/{main6,budget6,decomp6,db6,ifcl6,ifc6,repeat6,
vm6}.tex and <paper_dir>/analysis_summary_workstation.json.  No method is rerun.

Scoring as in the paper: a run is correct when its outcome equals the reference; PAR-2 charges 4 s for
an unanswered or wrong run and is averaged per ancestor, then across ancestors.  Uncertainty: ancestor
percentile bootstrap (10,000 resamples, seed 20261205); ranking statements use the paired ancestor
bootstrap of PAR-2 differences and are made only where the 95% interval excludes 0.
"""
import collections, json, random, re, statistics, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import score_idcon as sc        # noqa: E402
import pvldb_revision as pr      # noqa: E402

ROOT = sc.ROOT
PV = ROOT / 'results/pvldb'
PEN = 4000.0
SEED = 20261205
DRAWS = 10000
NAMES = {'lad_state': 'LAD', 'glasgow': 'Glasgow', 'glasgow_staged': 'Glasgow-staged', 'whole_cp': 'CP-SAT',
         'traditional_cp': 'Trad-CP', 'sat_cadical': 'SAT', 'sat_incremental': 'SAT-inc',
         'sunluo': 'Sun--Luo', 'asdmatch': 'ASDMatch', 'cemr': 'CEMR', 'asp_cautious': 'ASP-cautious',
         'enum_glasgow': 'Enum-Glasgow', 'enum_nx': 'Enum-VF2', 'kuzu_cypher': 'K\\`{u}zu', 'duckdb_sql': 'DuckDB',
         'neo4j_cypher': 'Neo4j', 'first_match': 'First-match'}
ORDER = list(NAMES)
SOUND = [m for m in ORDER if m != 'first_match']
DBV = {'kuzu_cypher': 'K\\`{u}zu', 'kuzu_pruned': 'K\\`{u}zu pruned', 'kuzu_seeded': 'K\\`{u}zu seeded',
       'kuzu_4t': 'K\\`{u}zu 4t/8GB', 'kuzu_4t_pruned': 'K\\`{u}zu 4t/8GB pruned',
       'duckdb_sql': 'DuckDB', 'duckdb_pruned': 'DuckDB pruned', 'duckdb_pgq': 'DuckPGQ',
       'duckdb_4t': 'DuckDB 4t/8GB', 'duckdb_4t_pruned': 'DuckDB 4t/8GB pruned',
       'neo4j_cypher': 'Neo4j', 'neo4j_pruned': 'Neo4j pruned'}
SUITES = [('hardcore', 'IdCon-Hard core'), ('hardx', 'IdCon-Hard-X'), ('hprd', 'IdCon-HPRD'),
          ('hprdx', 'IdCon-HPRD-X'), ('cite', 'IdCon-Cite'), ('ifcl', 'IdCon-IFC-L')]
STUDY = {'hardcore': 'idcon_hard', 'hard': 'idcon_hard', 'hardx': 'idcon_hard_x', 'hprd': 'idcon_hprd',
         'hprdx': 'idcon_hprd_x', 'cite': 'idcon_cite', 'ifc': 'idcon_ifc', 'ifcl': 'idcon_ifc_l'}
MP = {'hardcore': 'Hcore', 'hard': 'Hard', 'hardx': 'Hardx', 'hprd': 'Hprd', 'hprdx': 'Hprdx', 'cite': 'Cite',
      'ifc': 'Ifc', 'ifcl': 'Ifcl'}
MM = {'lad_state': 'Lad', 'glasgow': 'Gl', 'glasgow_staged': 'Gls', 'whole_cp': 'Cpsat', 'traditional_cp': 'Tcp',
      'sat_cadical': 'Sat', 'sat_incremental': 'Sinc', 'sunluo': 'Sl', 'asdmatch': 'Asd', 'cemr': 'Cemr',
      'asp_cautious': 'Asp', 'enum_glasgow': 'Eg', 'enum_nx': 'Evf', 'kuzu_cypher': 'Kuzu', 'duckdb_sql': 'Duck',
      'neo4j_cypher': 'Neo', 'first_match': 'Fm'}
jl = pr.jl


def macro(name, value):
    return f'\\newcommand{{\\{name}}}{{{value}}}\n'


def fmt(x, d=0):
    return '--' if x is None else f'{x:,.{d}f}'


# ------------------------------------------------------------------ loading
def references():
    refs, man = pr.references()
    for study in ('idcon_ifc', 'idcon_ifc_l'):
        _, r, m = sc.score(study)
        for t in r:
            r[t]['suite'] = study
            if r[t].get('label') is None:
                r[t]['complete'] = False
        refs.update(r); man.update({t: dict(v, suite=study) for t, v in m.items()})
    return refs, man


def load(phase):
    rows = []
    for p in sorted(PV.glob(f'd6_runs.{phase}.w*.jsonl')):
        rows += jl(p)
    seen, out = set(), []
    for r in rows:                     # a restarted worker may repeat a run: keep the first record
        k = (r['task_id'], r['method'])
        if k not in seen:
            seen.add(k); out.append(r)
    return out


def subset_of(decided):
    return {'hardcore': lambda t, m: m['suite'] == 'idcon_hard' and t not in decided,
            'hard': lambda t, m: m['suite'] == 'idcon_hard',
            'hardx': lambda t, m: m['suite'] == 'idcon_hard_x', 'hprd': lambda t, m: m['suite'] == 'idcon_hprd',
            'hprdx': lambda t, m: m['suite'] == 'idcon_hprd_x', 'cite': lambda t, m: m['suite'] == 'idcon_cite',
            'ifc': lambda t, m: m['suite'] == 'idcon_ifc', 'ifcl': lambda t, m: m['suite'] == 'idcon_ifc_l',
            'ifclroute': lambda t, m: m['suite'] == 'idcon_ifc_l' and m['query_set'] == 'route',
            'ifclrated': lambda t, m: m['suite'] == 'idcon_ifc_l' and m['query_set'] == 'route_rated',
            'cora': lambda t, m: m['suite'] == 'idcon_cite' and m['family'] == 'cite_cora',
            'pubmed': lambda t, m: m['suite'] == 'idcon_cite' and m['family'] == 'cite_pubmed'}


# ------------------------------------------------------------------ statistics
def anc_values(runs):
    g = collections.defaultdict(list)
    for r in runs:
        g[r['group_id']].append(r['p'])
    return {k: statistics.mean(v) for k, v in g.items()}


def boot(vals, draws=DRAWS, seed=SEED):
    import numpy as np
    ids = sorted(vals)
    v = np.array([vals[g] for g in ids])
    idx = np.random.default_rng(seed).integers(0, len(v), (draws, len(v)))
    s = np.sort(v[idx].mean(1))
    return [float(s[int(.025 * draws)]), float(s[int(.975 * draws) - 1])]


def paired(a, b, draws=DRAWS, seed=SEED):
    import numpy as np
    ids = sorted(set(a) & set(b))
    d = np.array([a[g] - b[g] for g in ids])
    idx = np.random.default_rng(seed).integers(0, len(d), (draws, len(d)))
    s = np.sort(d[idx].mean(1))
    return dict(diff=float(d.mean()), ci=[float(s[int(.025 * draws)]), float(s[int(.975 * draws) - 1])], n=len(ids))


# ------------------------------------------------------------------ scoring
def score(refs, man, A, B, C):
    """One row per (task, method) of phase A or N: correct within 2, 10, 60 s and PAR-2 (2 s)."""
    b = {(r['task_id'], r['method']): r for r in B}
    c = {(r['task_id'], r['method']): r for r in C}
    out = []
    for r in A:
        ref = refs.get(r['task_id'])
        if not ref or not ref['complete']:
            continue
        ok = lambda x: x is not None and x['outcome'] == ref['label']
        rb, rc = b.get((r['task_id'], r['method'])), c.get((r['task_id'], r['method']))
        c2 = ok(r)
        c10 = c2 or ok(rb)
        c60 = c10 or ok(rc)
        wrong_cert = any(x is not None and x['outcome'] not in ('NO_ANSWER',) and x['outcome'] != ref['label'] and x['certified']
                         for x in (r, rb, rc))
        out.append(dict(task_id=r['task_id'], group_id=r['group_id'], suite=r['suite'], method=r['method'],
                        scenario=r.get('scenario'), stop=r.get('stop'),
                        reference=ref['label'], outcome=r['outcome'], c2=c2, c10=c10, c60=c60,
                        rerun10=rb is not None, rerun60=rc is not None, wrong_cert=wrong_cert,
                        answered=r['outcome'] != 'NO_ANSWER', seconds=r['seconds'], reason=r.get('reason'),
                        detail=r.get('detail') or '', p=1000 * r['seconds'] if c2 else PEN,
                        queries=r.get('queries') or [], proc=r.get('proc') or [], engine=r.get('engine') or [],
                        engine_info=r.get('engine_info') or [], mappings=r.get('mappings') or []))
    return out


def summary(rows, sub, man, methods):
    res = {}
    for k, f in sub.items():
        for m in methods:
            v = [r for r in rows if r['method'] == m and f(r['task_id'], man[r['task_id']])]
            if not v:
                continue
            av = anc_values(v)
            res[f'{k}|{m}'] = dict(n=len(v), c2=sum(r['c2'] for r in v), c10=sum(r['c10'] for r in v),
                                   c60=sum(r['c60'] for r in v), par2=statistics.mean(av.values()), ci=boot(av),
                                   wrong=sum(r['wrong_cert'] for r in v), anc=av,
                                   unsupported=sum(r['reason'] == 'unsupported' for r in v),
                                   rerun10=any(r['rerun10'] for r in v))
    return res


def vbs(rows, sub, man, methods):
    out = {}
    for k, f in sub.items():
        by = collections.defaultdict(lambda: [False, False, False])
        for r in rows:
            if r['method'] in methods and f(r['task_id'], man[r['task_id']]):
                x = by[r['task_id']]
                x[0] |= r['c2']; x[1] |= r['c10']; x[2] |= r['c60']
        out[k] = dict(n=len(by), u2=sum(not x[0] for x in by.values()), u10=sum(not x[1] for x in by.values()),
                      u60=sum(not x[2] for x in by.values()))
    return out


def ranking(summ, methods):
    """Leader per suite by PAR-2; paired bootstrap of every other method against it."""
    out = {}
    for k, _ in SUITES + [('hard', ''), ('ifc', ''), ('cora', ''), ('pubmed', '')]:
        cand = {m: summ[f'{k}|{m}'] for m in methods if f'{k}|{m}' in summ}
        if not cand:
            continue
        full = max(len(v['anc']) for v in cand.values())
        cand = {m: v for m, v in cand.items() if len(v['anc']) == full}   # only methods run on every ancestor
        lead = min(cand, key=lambda m: cand[m]['par2'])
        cmp = {m: paired(cand[m]['anc'], cand[lead]['anc']) for m in cand if m != lead}
        tied = sorted(m for m, v in cmp.items() if v['ci'][0] <= 0 <= v['ci'][1])
        second = min((m for m in cand if m != lead), key=lambda m: cand[m]['par2'], default=None)
        out[k] = dict(leader=lead, tied=tied, second=second, vs_second=cmp.get(second))
    return out


# ------------------------------------------------------------------ time decomposition
def _decomp_stats(v, m):
    tot = [1000 * r['seconds'] for r in v]
    calls = [len(r['queries']) for r in v]
    proc = [1000 * sum(r['proc']) for r in v if r['proc']]
    if m == 'sunluo':
        proc = [1000 * sum(q['t1'] - q['t0'] for q in r['queries'] if 't1' in q) for r in v]
        rep = [sum(x.get('search_us', 0) for x in r['engine_info'][1:]) / 1000 for r in v]
        ld = [sum(x.get('load_us', 0) + x.get('filter_us', 0) + x.get('table_us', 0) for x in r['engine_info'][1:]) / 1000 for r in v]
        conv = [1000 * r['engine_info'][0].get('convert_s', 0) for r in v if r['engine_info']]
    elif m == 'lad_state':
        rep = [sum(e.get('search_us', 0) for e in r['engine']) / 1000 for r in v if r['engine']]
        ld = [sum(e.get('load_us', 0) + e.get('init_us', 0) for e in r['engine']) / 1000 for r in v if r['engine']]
        conv = None
    elif m in ('glasgow', 'glasgow_staged'):
        rep = [sum(e.get('search_ms', 0) for e in r['engine']) for r in v if r['engine']]
        ld = [sum(e.get('runtime_ms', 0) - e.get('search_ms', 0) for e in r['engine']) for r in v if r['engine']]
        conv = None
    else:
        rep = ld = conv = None
    med = lambda x: statistics.median(x) if x else None
    return dict(runs=len(v), calls=med(calls), total=med(tot), proc=med(proc),
                search=med(rep) if rep is not None else None, preprocess=med(ld) if ld is not None else None,
                convert=med(conv) if conv else None,
                adapter=med([1000 * r['seconds'] - 1000 * sum(r['proc']) for r in v if r['proc']])
                if m not in ('sunluo', 'asdmatch', 'cemr') else
                (med([t - p for t, p in zip(tot, proc)]) if m == 'sunluo' else None),
                search_share=(sum(rep) / sum(tot)) if rep else None)


def decomposition(rows, sub, man, B=None, refs=None):
    """Per answered run: calls, end-to-end ms, engine process wall ms, engine-reported ms."""
    out = {}
    for k in ('hardcore', 'hprd', 'hprdx', 'cite', 'ifcl', 'pubmed', 'cora'):
        f = sub[k]
        for m in ('lad_state', 'glasgow', 'glasgow_staged', 'sat_cadical', 'sunluo', 'asdmatch', 'cemr'):
            v = [r for r in rows if r['method'] == m and r['c2'] and f(r['task_id'], man[r['task_id']])]
            if v:
                out[f'{k}|{m}'] = _decomp_stats(v, m)
    if B is not None and refs is not None:
        # 10 s decomposition for PubMed LAD (answers 0 at 2 s, nearly all at 10 s)
        f = sub['pubmed']
        v10 = [r for r in B if r['method'] == 'lad_state' and f(r['task_id'], man[r['task_id']])
               and refs.get(r['task_id'], {}).get('complete') and r['outcome'] == refs[r['task_id']]['label']]
        if v10:
            out['pubmed10|lad_state'] = _decomp_stats(v10, 'lad_state')
    return out


# ------------------------------------------------------------------ databases
def db_kind(r):
    d = r['detail'] or ''
    if r['outcome'] != 'NO_ANSWER':
        return 'answered'
    if r['reason'] in ('budget', 'deadline_overrun'):
        return 'timeout'
    if 'unordered_map' in d:
        return 'planner'
    if 'Buffer manager' in d or 'memory' in d.lower():
        return 'memory'
    return 'other'


def databases(refs, man, A, N, DB1, DB4, sub):
    rows = [r for r in A + N + DB1 + DB4 if r['method'] in DBV]
    db1_set = {r['task_id'] for r in DB1}
    db4_set = {r['task_id'] for r in DB4}
    db4_methods = {r['method'] for r in DB4}
    out = {}
    for k in ('hard', 'hprd', 'hprdx', 'cite', 'ifcl'):
        f = sub[k]
        for m in DBV:
            ts = db4_set if m in db4_methods else db1_set
            v = [r for r in rows if r['method'] == m and r['task_id'] in ts and f(r['task_id'], man[r['task_id']])
                 and refs.get(r['task_id'], {}).get('complete')]
            if not v:
                continue
            kinds = collections.Counter(db_kind(r) for r in v)
            out[f'{k}|{m}'] = dict(n=len(v), correct=sum(r['outcome'] == refs[r['task_id']]['label'] for r in v),
                                   wrong=sum(r['outcome'] not in ('NO_ANSWER',) and r['outcome'] != refs[r['task_id']]['label'] for r in v),
                                   **{f'k_{a}': b for a, b in kinds.items()})
    return out


def profiles():
    rows = jl(PV / 'd6_profile.jsonl')
    out = collections.defaultdict(list)
    for r in rows:
        if r['engine'] == 'duckdb' and r.get('operators'):
            inter = [o['rows'] for o in r['operators'] if o.get('rows') is not None and 'JOIN' in str(o['op']).upper()]
            out['duckdb'].append(dict(task=r['task_id'], suite=r['suite'], form=r['form'], status=r['status'],
                                      seconds=r['seconds'], join_rows=sum(inter), max_join=max(inter) if inter else 0,
                                      found=r.get('found')))
        elif r['engine'] == 'duckdb':
            out['duckdb'].append(dict(task=r['task_id'], suite=r['suite'], form=r['form'], status=r['status'], seconds=r['seconds']))
        elif r['engine'] == 'neo4j' and r.get('operators'):
            out['neo4j'].append(dict(task=r['task_id'], suite=r['suite'], form=r['form'], status=r['status'], seconds=r['seconds'],
                                     rows=sum(o['rows'] or 0 for o in r['operators']), hits=sum(o['dbHits'] or 0 for o in r['operators'])))
        elif r['engine'] == 'neo4j':
            out['neo4j'].append(dict(task=r['task_id'], suite=r['suite'], form=r['form'], status=r['status'], seconds=r['seconds']))
        elif r['engine'] == 'kuzu':
            out['kuzu'].append(dict(task=r['task_id'], suite=r['suite'], form=r['form'], status=r['status'], seconds=r['seconds'],
                                    kind=r['kind'], edges=r.get('edges'), predicates=r.get('predicates'),
                                    error=(r.get('error') or '')[:120]))
    return dict(out)


# ------------------------------------------------------------------ repeats
def repeats(refs, man, A, R1, R2, sub):
    out = {}
    for k in ('hardcore', 'hprd', 'hprdx', 'cite'):
        f = sub[k]
        for m in ('lad_state', 'glasgow_staged', 'whole_cp', 'sat_cadical', 'sat_incremental'):
            vals = []
            for runs in (A, R1, R2):
                v = [dict(group_id=r['group_id'], p=1000 * r['seconds'] if r['outcome'] == refs[r['task_id']]['label'] else PEN)
                     for r in runs if r['method'] == m and refs.get(r['task_id'], {}).get('complete')
                     and f(r['task_id'], man[r['task_id']])]
                if v:
                    vals.append(statistics.mean(anc_values(v).values()))
            if len(vals) == 3:
                out[f'{k}|{m}'] = vals
    return out


# ------------------------------------------------------------------ first match on real suites
def firstmatch(rows):
    out = {}
    for k in ('hprd', 'hprdx', 'cite', 'ifc', 'ifcl', 'hard', 'hardx'):
        v = [r for r in rows if r['method'] == 'first_match' and r['suite'] == STUDY[k]]
        unk = [r for r in v if r['reference'] == 'UNKNOWN']
        out[k] = dict(tasks=len(v), unknown=len(unk), wrong=sum(r['answered'] and not r['c2'] for r in v),
                      unanswered=sum(not r['answered'] for r in v))
    return out


def worker_balance(A):
    c = collections.Counter(r.get('worker') for r in A)
    return dict(c)


# ------------------------------------------------------------------ completion curves
def curves(refs, man, A, B, C, sub):
    b = {(r['task_id'], r['method']): r for r in B}
    c = {(r['task_id'], r['method']): r for r in C}
    out = {}
    for k in ('hardcore', 'hardx', 'hprd', 'hprdx', 'cora', 'pubmed', 'ifcl'):
        f = sub[k]
        tasks = {r['task_id'] for r in A if f(r['task_id'], man[r['task_id']]) and refs.get(r['task_id'], {}).get('complete')}
        meth = {}
        for m in ORDER:
            ts, rerun10, rerun60 = [], False, False
            for r in A:
                if r['method'] != m or r['task_id'] not in tasks:
                    continue
                lab = refs[r['task_id']]['label']
                if r['outcome'] == lab:
                    ts.append(r['seconds']); continue
                for ph, d in ((10, b), (60, c)):
                    x = d.get((r['task_id'], m))
                    if x is not None:
                        rerun10 |= ph == 10; rerun60 |= ph == 60
                        if x['outcome'] == lab:
                            ts.append(x['seconds']); break
            if any(r['method'] == m and r['task_id'] in tasks for r in A):
                meth[m] = dict(times=sorted(ts), end=60.0 if rerun60 else 10.0 if rerun10 else 2.0, name=NAMES[m])
        out[k] = dict(tasks=len(tasks), methods=meth)
    return out


# ------------------------------------------------------------------ main

def resident_comparison(refs):
    """Post-hoc intersection of preloaded, one-worker runs on the same VM."""
    pools = {m:{} for m in ('sunluo','duckdb_sql','kuzu_cypher')}
    suites = ('idcon_ifc','idcon_hprd','idcon_hprd_x','idcon_cite')
    for name in ('ablation_runs','d4_sunluo','d4_runs.A'):
        for r in jl(PV/(name+'.jsonl')):
            if r['suite'] not in suites:
                continue
            if name=='d4_runs.A':
                m=r['method']
                if m not in ('duckdb_sql','kuzu_cypher'):
                    continue
                assert r['budget']==2
                elapsed=r['seconds']
                ok=r['certified']
            else:
                if r['mode']!='resident' or r['prop']!=1:
                    continue
                m='sunluo'
                elapsed=r['total']
                assert all(r['replay'])
                ok=r['outcome']!='NO_ANSWER'
            t=r['task_id']
            assert t not in pools[m] and refs[t]['complete'] and refs[t]['suite']==r['suite']
            assert not ok or r['outcome']==refs[t]['label'], (m,t)
            pools[m][t]=elapsed*1000 if ok and elapsed<=2 else None
    ids={t for t,r in refs.items() if r['suite'] in suites}
    assert all(set(v)==ids for v in pools.values())
    result={}
    for s in suites:
        tasks=sorted(t for t in ids if refs[t]['suite']==s)
        shared=[t for t in tasks if all(v[t] is not None for v in pools.values())]
        result[s]=dict(n=len(tasks),common=len(shared),methods={
            m:dict(count=sum(v[t] is not None for t in tasks),
                   median_ms=statistics.median(v[t] for t in shared) if shared else None)
            for m,v in pools.items()})
    return result


def audit(rows, refs, man, sub, C, summ):
    # Descriptive summaries of existing outcomes. No new solver or model runs.
    d = dict(entities=[], scenario=[], metadata=[], counts={}, serial={}, matched={}, by_size={})
    d['resident']=resident_comparison(refs)
    counts = d['counts']
    import hashlib
    com=json.loads((ROOT/'data/processed/idcon_hprd_h/reference_commitment.json').read_text())
    held=[r for i in range(2) for r in jl(ROOT/f'data/protected/idcon_hprd_h/references.w{i}.jsonl')]
    canon=''.join(json.dumps({k:r[k] for k in ('task_id','complete','label')},sort_keys=True)+'\n'
                  for r in sorted(held,key=lambda r:r['task_id']))
    assert hashlib.sha256(canon.encode()).hexdigest()==com['sha256']
    assert all(r['complete'] and r['states']['1']['status']=='UNSAT' for r in held)
    for scenario,tag in [('spec_true','Own'),('spec_wrong','Other')]:
        block=[r for r in held if r['task_id'].endswith('__'+scenario)]
        assert len(block)*2==len(held)
        counts['publicConflict'+tag]='%d/%d'%(sum(r['label']=='UNKNOWN' for r in block),len(block))
    counts['heldWitness']=counts['heldNegative']=0
    for r in held:
        for k in ('0','2'):
            s=r['states'][k]
            engines={x['engine'] for x in r['log'] if str(x['state'])==k and x['status']==s['status']}
            if s['status']=='SAT':
                assert s['engine']=='lad_replayed' and 'lad' in engines
                counts['heldWitness']+=1
            else:
                assert s['status']=='UNSAT' and s['corroborated'] and {'lad','glasgow'}<=engines
                counts['heldNegative']+=1
    alarm=[r for t,r in refs.items() if r.get('suite')=='idcon_ifc' and man[t]['scenario']=='alarm_zone']
    assert all(r['complete'] and r['states']['1']['status']=='UNSAT' for r in alarm)
    counts['allAlarmViolations']=sum(r['states']['2']['status']=='SAT' for r in alarm)
    counts['certainAlarmViolations']=sum(r['label']=='VIOLATES' for r in alarm)
    assert counts['allAlarmViolations']-counts['certainAlarmViolations']==sum(r['label']=='UNKNOWN' for r in alarm)
    for st, prefix in [('idcon_ifc', 'Short'), ('idcon_ifc_l', 'Long')]:
        rr = {t:r for t,r in refs.items() if r.get('suite') == st and r['complete']}
        d['entities'].append('; '.join(fmt(n) for n in sorted({man[t]['entities'] for t in rr})))
        for name, keys in [('scenario',['scenario']), ('metadata',['scenario','family','roles'])]:
            d[name].append('%d/%d' % sc.prior_accuracy(rr, man, keys))
        counts['clinic'+prefix] = sum('clinic' in man[t]['family'] for t in rr)
        counts['singleMissing'+prefix] = sum(r['identities']==1 and r['label']=='UNKNOWN' for r in rr.values())
        counts['mixedMissing'+prefix] = sum(r['states']['1']['status']=='SAT' and any(
            r['states'][k]['status']=='SAT' for k in ('0','2')) for r in rr.values())
        counts['onlyMissing'+prefix] = sum(r['states']['1']['status']=='SAT' and all(
            r['states'][k]['status']=='UNSAT' for k in ('0','2')) for r in rr.values())
    fail = collections.Counter(r['reason'] for r in C if r['method']=='lad_state'
            and r['suite']=='idcon_hard_x' and refs[r['task_id']]['complete'])
    counts.update(ladRuntime=fail['runtime_error'], ladDeadline=fail['deadline_overrun'])
    vm = pr.d2_load(refs, man)[0]
    for m in SOUND:
        pairs = []
        for k in ('hardcore','hprd','hprdx','cite'):
            v = [r for r in vm if r['method']==m and sub[k](r['task_id'],man[r['task_id']])]
            if not v:
                break
            ids = {r['task_id'] for r in rows if r['method']==m and sub[k](r['task_id'],man[r['task_id']])}
            assert ids == {r['task_id'] for r in v} and len(ids)==len(v)
            pairs.append([sum(r['c2'] for r in v),summ[k+'|'+m]['c2']])
        if len(pairs)==4:
            d['serial'][m]=pairs
    for k in ('hprd','hprdx','cora','ifcl','hardcore'):
        methods = ('lad_state','glasgow_staged','sunluo')
        pool = {}
        for m in methods:
            field = 'search_ms' if m=='glasgow_staged' else 'search_us'
            pool[m]={}
            for r in rows:
                if r['method']!=m or not r['c2'] or not sub[k](r['task_id'],man[r['task_id']]):
                    continue
                stats = r['engine_info'][1:] if m=='sunluo' else r['engine']
                if stats and all(field in e for e in stats):
                    pool[m][r['task_id']] = r
        common = sorted(set.intersection(*(set(pool[m]) for m in methods)))
        if common:
            d['matched'][k] = {m:_decomp_stats([pool[m][t] for t in common],m) for m in methods}
    for m in ('duckdb_sql','neo4j_cypher','kuzu_cypher','enum_nx'):
        u = [r for r in rows if r['method']==m and r['suite']=='idcon_ifc_l' and man[r['task_id']]['scenario']=='route_rated']
        d['by_size'][m] = [[j,sum(r['c2'] for r in u if man[r['task_id']]['roles']==j),
            sum(man[r['task_id']]['roles']==j for r in u)] for j in sorted({man[r['task_id']]['roles'] for r in u})]
    for name,m in [('Duck','duckdb_sql'),('Kuzu','kuzu_cypher'),('Neo','neo4j_cypher')]:
        counts['firstLoss'+name]=min(j for j,a,n in d['by_size'][m] if a<n)
    counts['ratedSatMax']=max(j for j,a,n in d['by_size']['duckdb_sql'] if a==n)
    counts['ratedCut']=min(j for j,a,n in d['by_size']['duckdb_sql'] if not a)
    counts['ratedAbove']=sum(n for j,a,n in d['by_size']['duckdb_sql'] if not a)
    counts['ratedBelow']=sum(n for j,a,n in d['by_size']['duckdb_sql'] if a==n)
    counts['longPrior']=d['scenario'][1]
    counts['shortPrior']=d['scenario'][0]
    counts['fireMulti']=sum(r['identities']>1 and r['label']=='UNKNOWN' for t,r in refs.items()
        if man[t]['suite']=='idcon_ifc' and man[t]['scenario']=='fire_separation')
    return d


def audit_tables(T, res, summ):
    d=res['audit']
    def emit(name, caption, header, lines, cols):
        body = [r'\begin{table}[t]',r'\caption{'+caption+'}',r'\label{tab:'+name+'}',
                r'\centering\scriptsize\setlength{\tabcolsep}{1.5pt}',
                r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}l'+'r'*cols+'}',r'\toprule',
                header+r'\\',r'\midrule']+lines+[r'\bottomrule',r'\end{tabular*}',r'\end{table}']
        pr.write_table(T / (name + '.tex'), body)
    lines=[]
    for m in SOUND:
        if m in ('sunluo','enum_glasgow','kuzu_cypher'):
            lines.append(r'\midrule')
        cells=[]
        for k,_ in SUITES:
            v=summ[k+'|'+m]
            cells.append('n/a' if v['unsupported']==v['n'] else str(v['c2'])+(r'$^\ast$' if v['unsupported'] else ''))
        lines.append(NAMES[m]+' & '+' & '.join(cells)+r'\\')
    emit('coverage',r'Four-worker sweep, correct diagnoses in 2\,s. Core excludes Hard controls. Asterisks indicate partial support and n/a indicates no support. Unavailable tasks earn no credit.',
        'Adapter & Core & Hard-X & HPRD & HPRD-X & Cite & IFC-L', ['Assessed & '+' & '.join(str(res['vbs'][k]['n']) for k,_ in SUITES)+r'\\',r'\midrule']+lines,6)
    emit('serial',r'Correct answers in 2\,s on identical tasks, separate single-worker Linux host / four-worker sweep. Rows cover adapters measured on both.',
        'Adapter & Core & HPRD & HPRD-X & Cite',[NAMES[m]+' & '+' & '.join('%d/%d'%tuple(v) for v in vs)+r'\\' for m,vs in d['serial'].items()],4)
    resident=[]
    for s,x in d['resident'].items():
        numbers=[str(v['count']) for v in x['methods'].values()]
        times=['--' if v['median_ms'] is None else fmt(v['median_ms'],2) for v in x['methods'].values()]
        resident.append(' & '.join([s[6:].upper().replace('_','-').replace('CITE','Cite'),str(x['n']),*numbers,str(x['common']),*times])+r'\\')
    emit('residentvm',r'Preloaded hosts on the separate single-worker Linux host. Correct by 2\,s out of $N$, then median task time (ms) on the $n$ tasks all three solved by that cutoff. S = Sun--Luo with GQL, D = DuckDB, K = K\`{u}zu. A dash indicates no overlap.',
         r'Suite & $N$ & S & D & K & $n$ & S (ms) & D (ms) & K (ms)',resident,8)
    labels={'hprd':'HPRD','hprdx':'HPRD-X','cora':'Cora','ifcl':'IFC-L','hardcore':'Hard core'}
    lines=[]
    for k,ms in d['matched'].items():
        lines.append(labels[k]+' & '+str(ms['lad_state']['runs'])+' & '+' & '.join(
            fmt(o['search'],2)+' / '+fmt(o['total'],1) for o in ms.values())+r'\\')
    emit('pairedsearch',r'Median reported search / total time (ms) on the same $n$ tasks solved by all three adapters with search counters. Glasgow reports integer milliseconds. Zero may reflect rounding.',
        'Suite & $n$ & LAD & Glasgow-staged & Sun--Luo', lines,4)
    ids=res['refs_cmp']['hard|provisional']
    emit('provisional',r'Provisional Hard references. Each task has at least one negative state supported by only one engine. The confirmed subset excludes all listed tasks.',
        'Task identifier',[r'\texttt{'+t.replace('_',r'\_')+r'}\\' for t in ids],0)

def main(paper, write_json=True):
    paper = Path(paper)
    refs, man = references()
    A, N, B, C = load('A'), load('N'), load('B'), load('C')
    R1, R2, DB1, DB4 = load('R1'), load('R2'), load('DB1'), load('DB4')
    if not A:
        print('no D6 records'); return
    core = json.loads((PV / 'search_required_core.json').read_text())
    sub = subset_of(set(core['idcon_hard']['table_decided']))
    rows = score(refs, man, A + N, B, C)
    summ = summary(rows, sub, man, ORDER)
    rk = ranking(summ, SOUND)
    res = dict(runs=dict(A=len(A), N=len(N), B=len(B), C=len(C), R1=len(R1), R2=len(R2), DB1=len(DB1), DB4=len(DB4)),
               wrong_certified=sum(r['wrong_cert'] for r in rows if r['method'] != 'first_match'),
               witnesses=sum(len(r.get('mappings') or []) for r in A + N + B + C + R1 + R2 + DB1 + DB4),
               vbs=vbs(rows, sub, man, SOUND), ranking=rk,
               decomposition=decomposition(rows, sub, man, B=B, refs=refs), databases=databases(refs, man, A, N, DB1, DB4, sub),
               profiles=profiles(), repeats=repeats(refs, man, A, R1, R2, sub), firstmatch=firstmatch(rows),
               workers=worker_balance(A),
               summary={k: {a: b for a, b in v.items() if a != 'anc'} for k, v in summ.items()})
    res['curves'] = curves(refs, man, A + N, B, C, sub)
    res['building'] = building_suites(refs, man)
    res['ifc_empty'] = ifc_empty(refs, man)
    res['negatives'] = negatives(refs, man)
    res['fmorders'] = fm_orders(rows, refs, man)
    res['phases'] = stop_phases(rows, man)
    res['queries_stat'] = query_counts(rows, man)
    res['refs_cmp'] = refs_comparison(rows, refs, man)
    res['audit'] = audit(rows, refs, man, sub, C, summ)
    res['wrong_certified'] = sum(x.get('certified', False) and x['method'] != 'first_match'
        and refs[x['task_id']]['complete'] and x['outcome'] not in ('NO_ANSWER', refs[x['task_id']]['label'])
        for x in A + N + B + C + R1 + R2 + DB1 + DB4)
    if write_json:
        (paper / 'analysis_summary_workstation.json').write_text(json.dumps(res, indent=1, default=str))
    tables(paper, res, summ, refs)
    macros(paper, res, summ)
    print(json.dumps(res['runs']), 'wrong certified', res['wrong_certified'])


def fm_orders(rows, refs, man):
    """Match-then-read under seven engines' first witnesses (2 s): disagreements conditional on completed nonempty diagnoses."""
    ms = ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp', 'sat_cadical', 'sunluo']
    suites = [('hard', 'idcon_hard'), ('hprd', 'idcon_hprd'), ('hprdx', 'idcon_hprd_x'),
              ('cite', 'idcon_cite'), ('ifc', 'idcon_ifc'), ('ifcl', 'idcon_ifc_l')]
    out = {}
    for k, st in suites:
        completed = []
        for m in ms:
            v = [r for r in rows if r['method'] == m and r['suite'] == st and r['mappings'] and r['answered']]
            completed.append({r['task_id'] for r in v})
            wrong = sum(1 for r in v if r['reference'] == 'UNKNOWN' and r['reason'] != 'missing_evidence_witness')
            out[f'{k}|{m}'] = dict(wrong=wrong, answered=len(v))
        out[k+'|shared'] = len(set.intersection(*completed))
    for k, st in (('hprd', 'idcon_hprd'), ('hprdx', 'idcon_hprd_x'), ('cite', 'idcon_cite')):
        for sc_name in ('spec_true', 'spec_wrong'):
            ts = [t for t, r in refs.items() if r.get('suite') == st and r['complete'] and man[t].get('scenario') == sc_name]
            out[f'{k}|{sc_name}'] = dict(div=sum(refs[t]['label'] == 'UNKNOWN' for t in ts), n=len(ts))
    return out


def stop_phases(rows, man):
    """Where unanswered 2 s D6 runs stop: setup / existence / counterexample / after."""
    ms = ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp', 'sat_cadical',
          'sat_incremental', 'sunluo', 'kuzu_cypher', 'duckdb_sql', 'neo4j_cypher']
    out = {}
    for k, f in (('hard', lambda r: r['suite'] == 'idcon_hard'),
                 ('hprd', lambda r: r['suite'] == 'idcon_hprd'),
                 ('hprdx', lambda r: r['suite'] == 'idcon_hprd_x'),
                 ('cite', lambda r: r['suite'] == 'idcon_cite'),
                 ('pubmed', lambda r: r['suite'] == 'idcon_cite' and man[r['task_id']]['family'] == 'cite_pubmed'),
                 ('ifcl', lambda r: r['suite'] == 'idcon_ifc_l')):
        for m in ms:
            v = [r for r in rows if r['method'] == m and f(r) and not r['answered']]
            c = collections.Counter(r.get('stop') for r in v)
            out[f'{k}|{m}'] = {p: c.get(p, 0) for p in ('setup', 'existence', 'counterexample', 'after')}
    return out


def query_counts(rows, man):
    """Engine calls per 2 s D6 run: mean / max / >2."""
    ms = ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp', 'sat_cadical',
          'sat_incremental', 'sunluo', 'kuzu_cypher', 'duckdb_sql', 'neo4j_cypher']
    out = {}
    for k, st in (('hard', 'idcon_hard'), ('hprd', 'idcon_hprd'), ('hprdx', 'idcon_hprd_x'),
                  ('cite', 'idcon_cite'), ('ifcl', 'idcon_ifc_l')):
        for m in ms:
            v = [len(r['queries']) for r in rows if r['method'] == m and r['suite'] == st]
            if v:
                out[f'{k}|{m}'] = dict(mean=statistics.mean(v), max=max(v), gt2=sum(x > 2 for x in v))
    return out


def refs_comparison(rows, refs, man):
    """PAR-2 (2 s) on all assessed tasks vs only tasks whose every non-trivial negative is confirmed (second engine or independent check)."""
    idc = {}
    for p in sorted((ROOT / 'results/revision_r2').glob('idcheck.w*.jsonl')) + [PV / 'd5_idcheck.jsonl', PV / 'd6_ifcl_idcheck.jsonl']:
        for r in jl(p):
            idc[r['task_id']] = r
    close = {}
    for p in sorted(PV.glob('d6_refclose.w*.jsonl')):
        for r in jl(p):
            close[r['task_id']] = r
    confirmed_tasks = set()
    for t, r in refs.items():
        if not r['complete']:
            continue
        negs = [k for k, v in r['states'].items() if v['status'] == 'UNSAT' and v.get('engine') != 'predicate_range']
        ok = True
        for k in negs:
            v = r['states'][k]
            if v.get('engine') == 'enumeration' or v.get('corroborated') or v.get('corroborated_r1'):
                continue
            if (t in idc and idc[t]['states'].get(k, {}).get('how') in INDEP_OK) or \
               (t in close and close[t]['states'].get(k, {}).get('how') in INDEP_OK):
                continue
            ok = False; break
        if ok:
            confirmed_tasks.add(t)
    out = {}
    controls=set(json.loads((PV/'search_required_core.json').read_text())['idcon_hard']['table_decided'])
    for k, st in (('hardcore','idcon_hard'),('hard', 'idcon_hard'), ('hardx', 'idcon_hard_x'), ('hprdx', 'idcon_hprd_x')):
        all_t = [t for t, r in refs.items() if r.get('suite') == st and r['complete'] and (k!='hardcore' or t not in controls)]
        conf_t = [t for t in all_t if t in confirmed_tasks]
        out[k+'|provisional'] = sorted(set(all_t)-confirmed_tasks)
        out[f'{k}|counts'] = dict(all=len(all_t), conf=len(conf_t))
        selected=set(all_t)
        for m in ORDER:
            if m == 'first_match':
                continue
            va = [r for r in rows if r['method'] == m and r['task_id'] in selected]
            vc = [r for r in va if r['task_id'] in confirmed_tasks]
            if va and vc:
                out[f'{k}|{m}'] = dict(all=statistics.mean(anc_values(va).values()),
                                       conf=statistics.mean(anc_values(vc).values()))
    return out


def building_suites(refs, man):
    """Per requirement family of IdCon-IFC and -IFC-L: tasks, >1 identity, divergent (forced), reach U, labels."""
    out = {}
    for t, r in refs.items():
        m = man.get(t)
        if m is None or m['suite'] not in ('idcon_ifc', 'idcon_ifc_l'):
            continue
        k = ('L:' if m['suite'] == 'idcon_ifc_l' else '') + m['query_set']
        o = out.setdefault(k, collections.Counter())
        o['tasks'] += 1
        if not r['complete']:
            o['undetermined'] += 1; continue
        o['multi'] += r.get('identities', 0) > 1
        o['div'] += r['label'] == 'UNKNOWN' and r['states']['1']['status'] != 'SAT'
        o['forced'] += bool(r.get('forced'))
        o['reachU'] += r['states']['1']['status'] == 'SAT'
        o[r['label']] += 1
        o['roles_min'] = min(o.get('roles_min', 99), m['roles']); o['roles_max'] = max(o.get('roles_max', 0), m['roles'])
        o['id_max'] = max(o.get('id_max', 0), r.get('identities', 0))
        o['capped'] += bool(r.get('capped'))
    return {k: dict(v) for k, v in out.items()}


INDEP_OK = ('drat_verified', 'empty_domain', 'no_entity_with_state')


def negatives(refs, man):
    """Provenance of non-trivial negative reference states per suite, with the D6 re-check (refclose) and
    the independent check of the building suites.  A negative is confirmed by a second engine, or by the
    independent check (a DRAT-verified refutation, or a domain or state set that is empty from the input)."""
    idc = {}
    for p in sorted((ROOT / 'results/revision_r2').glob('idcheck.w*.jsonl')) + [PV / 'd5_idcheck.jsonl', PV / 'd6_ifcl_idcheck.jsonl']:
        for r in jl(p):
            idc[r['task_id']] = r
    close = {}
    for p in sorted(PV.glob('d6_refclose.w*.jsonl')):
        for r in jl(p):
            close[r['task_id']] = r
    out = {}
    for tag, study in (('hard', 'idcon_hard'), ('hardx', 'idcon_hard_x'), ('hprd', 'idcon_hprd'), ('hprdx', 'idcon_hprd_x'),
                       ('cite', 'idcon_cite'), ('ifc', 'idcon_ifc'), ('ifcl', 'idcon_ifc_l')):
        c = collections.Counter()
        for t, r in refs.items():
            if r.get('suite') != study or not r['complete']:
                continue
            c['tasks'] += 1
            negs = [k for k, v in r['states'].items() if v['status'] == 'UNSAT' and v.get('engine') != 'predicate_range']
            enum = all(r['states'][k].get('engine') == 'enumeration' for k in negs)
            # A U witness already settled the verdict on the capped route. Count the
            # two extra exact-state exclusions established by the independent audit.
            if study == 'idcon_ifc_l' and r.get('capped'):
                for k, state in r['states'].items():
                    if state['status'] == 'OPEN':
                        check = idc[t]['states'][k]
                        assert check['status'] == 'UNSAT' and check['how'] in INDEP_OK
                        c['neg'] += 1
                        c['indep'] += 1
            second = [k for k in negs if r['states'][k].get('corroborated') or r['states'][k].get('corroborated_r1')]
            indep_before = [k for k in negs if t in idc and idc[t]['states'].get(k, {}).get('how') in INDEP_OK]
            indep_now = [k for k in negs if t in close and close[t]['states'].get(k, {}).get('how') in INDEP_OK]
            c['neg'] += len(negs)
            c['enum'] += len(negs) if enum else 0
            c['conf'] += len(second)
            c['indep'] += len(set(indep_before) | set(indep_now))
            single = [k for k in negs if k not in second and not enum]
            if single:
                c['tasks_single'] += 1
                if not all(k in indep_before for k in single):
                    c['open_before'] += 1
                    if not all(k in set(indep_before) | set(indep_now) for k in single):
                        c['open_after'] += 1
                    else:
                        c['closed'] += 1
            if t in close:
                c['rechecked'] += 1
                c['recheck_agree'] += close[t]['label'] in (r['label'], 'UNRESOLVED')
        out[tag] = dict(c)
    return out


def ifc_empty(refs, man):
    """Why IdCon-IFC egress and fire-separation tasks are Empty, from the hosts (template applicability)."""
    if not (ROOT / 'data/processed/idcon_ifc/hosts/clinic.json').exists():
        cached = PV / 'analyses_r3.json'
        if cached.exists():
            return json.loads(cached.read_text()).get('ifc_empty', {})
        return {}
    out = collections.Counter()
    hosts = {}
    for t, r in refs.items():
        m = man.get(t)
        if m is None or m['suite'] != 'idcon_ifc' or r['label'] != 'EMPTY' or m['query_set'] not in ('egress', 'fire_separation'):
            continue
        mk = m['family'].split('_', 1)[1]
        if mk not in hosts:
            h = json.loads((ROOT / f'data/processed/idcon_ifc/hosts/{mk}.json').read_text())
            adj = [set() for _ in h['kind']]
            for u, v in h['candidate_edges']:
                adj[u].add(v); adj[v].add(u)
            hosts[mk] = (h['kind'], adj, h['info'])
        K, adj, info = hosts[mk]
        a = m['params']['anchor']
        doors = [d for d in adj[a] if K[d] == 'door']
        cors = {c for d in doors for c in adj[d] if K[c] == 'corridor' and c != a}
        if K[a] in ('corridor', 'stair'):
            why = 'circulation'
        elif not cors:
            why = 'no_corridor'
        elif m['query_set'] == 'egress':
            st = {(c, d2) for c in cors for d2 in adj[c] if K[d2] == 'door' and any(K[x] == 'stair' for x in adj[d2])}
            why = 'no_stair' if not st else 'same_door'
        else:
            why = 'other'
        out[f"{m['query_set']}|{why}"] += 1
    walls = [inf for mk in hosts for K, adj, info in [hosts[mk]] for k, inf in zip(K, info) if k == 'wall' and mk == 'clinic']
    out['clinic_walls'] = len(walls)
    import re as _re
    out['clinic_rated'] = sum(1 for w in walls if w.get('fire_rating') and _re.match(r'\s*\d', w['fire_rating'] or ''))
    return dict(out)


def tables(paper, res, summ, refs):
    T = paper / 'tables'
    T.mkdir(parents=True, exist_ok=True)
    bs = res['building']
    L = [r'\begin{table}[t]', r'\caption{The building-model suites by requirement: tasks, roles, tasks with more than one identity, divergent tasks without $U$ (all forced, $\{S,V\}$), tasks reaching $U$ (a missing property), and labels \Sat/\Vio/\Unk/\Emp.}',
         r'\label{tab:ifc}', r'\centering\scriptsize\setlength{\tabcolsep}{1pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lrrrrrr}', r'\toprule',
         r'Requirement & Tasks & Roles & $>$1 id. & Forced & Reach $U$ & Labels\\', r'\midrule']
    names = [('door_width', 'Door width'), ('fire_separation', 'Fire separation'), ('egress', 'Egress'), ('alarm_zone', 'Alarm zone'),
             ('L:route', 'Route (IFC-L)'), ('L:route_rated', 'Route-rated (IFC-L)')]
    for k, lab in names:
        o = bs.get(k)
        if not o:
            continue
        if k == 'L:route':
            L.append(r'\midrule')
        roles = f"{o['roles_min']}" if o['roles_min'] == o['roles_max'] else f"{o['roles_min']}--{o['roles_max']}"
        L.append(f"{lab} & {o['tasks']} & {roles} & {o.get('multi', 0)} & {o.get('forced', 0)} & {o.get('reachU', 0)} & "
                 f"{o.get('SATISFIES', 0)}/{o.get('VIOLATES', 0)}/{o.get('UNKNOWN', 0)}/{o.get('EMPTY', 0)}" + r'\\')
    L += [r'\bottomrule', r'\end{tabular*}', r'\end{table}']
    pr.write_table(T / 'building6.tex', L)
    audit_tables(T, res, summ)
    rk = res['ranking']
    # main table
    L = [r'\begin{table*}[t]',
         r'\caption{Workstation measurements by adapter. Cells: correct runs within 2\,s / ancestor-equal PAR-2 (ms). Bold marks the lowest unrounded score among exact adapters including enumeration. $^\dagger$ marks paired intervals containing zero. Sun--Luo includes the host conversion in every run. n/a: every task outside the adapter scope; $^\ast$: some tasks outside it, counted as unanswered (metric edges for Sun--Luo, more than 30 or 15 roles for ASDMatch and CEMR).}',
         r'\label{tab:main}', r'\centering\footnotesize\setlength{\tabcolsep}{2pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}l' + ' rr' * len(SUITES) + '}', r'\toprule']
    n = {k: res['vbs'][k]['n'] for k, _ in SUITES}
    L.append(' & ' + ' & '.join(rf'\multicolumn{{2}}{{c}}{{{lab} ({n[k]})}}' for k, lab in SUITES) + r'\\')
    L.append(''.join(rf'\cmidrule(lr){{{2 + 2 * i}-{3 + 2 * i}}}' for i in range(len(SUITES))))
    L.append('Method' + ' & 2\\,s & PAR-2' * len(SUITES) + r'\\')
    L.append(r'\midrule')
    groups = [['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp', 'sat_cadical', 'sat_incremental', 'asp_cautious'],
              ['sunluo', 'asdmatch', 'cemr', 'enum_glasgow', 'enum_nx'], ['kuzu_cypher', 'duckdb_sql', 'neo4j_cypher'], ['first_match']]
    for gi, g in enumerate(groups):
        for m in g:
            cells = []
            for k, _ in SUITES:
                s = summ.get(f'{k}|{m}')
                if s is None:
                    cells += ['--', '--']; continue
                if s['unsupported'] == s['n']:
                    cells += [r'\multicolumn{2}{c}{n/a}']; continue
                par = fmt(s['par2'])
                if s['unsupported']:
                    par += r'$^\ast$'
                if k in rk and m == rk[k]['leader']:
                    par = r'\textbf{' + par + '}'
                elif k in rk and m in rk[k]['tied']:
                    par = par + r'$^\dagger$'
                cells += [str(s['c2']), par]
            L.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
        L.append(r'\midrule')
    L.append('VBS unanswered & ' + ' & '.join(f"{res['vbs'][k]['u2']} & --" for k, _ in SUITES) + r'\\')
    L += [r'\bottomrule', r'\end{tabular*}', r'\end{table*}']
    pr.write_table(T / 'main6.tex', L)
    neg = res['negatives']
    cols = [('hard', 'Hard'), ('hardx', 'Hard-X'), ('hprd', 'HPRD'), ('hprdx', 'HPRD-X'), ('cite', 'Cite'), ('ifc', 'IFC'), ('ifcl', 'IFC-L')]
    L = [r'\begin{table}[t]', r'\caption{State exclusions after initial range checks. Enumeration, second-engine and independent checks can overlap. Independent checks use DRAT proofs or input bounds. Open counts single-engine tasks awaiting confirmation before and after the longer check.}',
         r'\label{tab:negatives}', r'\centering\scriptsize\setlength{\tabcolsep}{1.5pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}l' + 'r' * len(cols) + '}', r'\toprule',
         ' & ' + ' & '.join(l for _, l in cols) + r'\\', r'\midrule']
    rows = [('neg', 'Excluded states'), ('enum', '\\quad enumeration'), ('conf', '\\quad second engine'),
            ('indep', '\\quad independent check'), ('tasks_single', 'Single-engine tasks'), ('open_before', '\\quad open before'),
            ('open_after', '\\quad open after'), ('tasks', 'Assessed tasks')]
    for k, lab in rows:
        L.append(lab + ' & ' + ' & '.join(f"{neg.get(c, {}).get(k, 0):,}" for c, _ in cols) + r'\\')
    L += [r'\bottomrule', r'\end{tabular*}', r'\end{table}']
    pr.write_table(T / 'negatives6.tex', L)
    # suites table: the D4/D5 table with IdCon-IFC and IdCon-IFC-L columns
    src = (paper / 'tables/suites.tex')
    if src.exists() and 'IFC-L' not in src.read_text():
        bsx = res['building']
        lab = lambda keys: '/'.join(str(sum(bsx.get(k, {}).get(x, 0) for k in keys)) for x in ('SATISFIES', 'VIOLATES', 'UNKNOWN', 'EMPTY'))
        tasks = lambda keys: sum(bsx.get(k, {}).get('tasks', 0) for k in keys)
        ifck, ifclk = ['door_width', 'fire_separation', 'egress', 'alarm_zone'], ['L:route', 'L:route_rated']
        neg = res['negatives']
        add = {'Ancestors / tasks': (f"257 / {tasks(ifck):,}", f"174 / {tasks(ifclk)}"),
               'Entities': res['audit']['entities'], 'Roles': ('3--5', f"{res['building']['L:route']['roles_min']}--{res['building']['L:route_rated']['roles_max']}"),
               'Anchors / metric': ('1 / no', '1 / no'), 'Unary domains': ('yes', 'yes'),
               'Assessed refs': (f"{neg['ifc']['tasks']:,}", f"{neg['ifcl']['tasks']}"),
               'Labels': (lab(ifck), lab(ifclk)),
               'Scenario prior': res['audit']['scenario'], 'Metadata prior': res['audit']['metadata'], 'Learned prior': ('--', '--')}
        out = []
        for line in src.read_text().splitlines():
            cells = line.rstrip('\\').split(' & ')
            key = cells[0].strip()
            if line.startswith(r'\caption'):
                line = line.replace('IdCon suites.', 'Suite inventory. Hard includes sanity controls. The last two columns are test splits.').replace('(open: no DRAT proof)', '(open: not confirmed by the independent check)').replace(' $^\\ddagger$Stage~3.', '')
            elif line.startswith(r'\begin{tabular'):
                line = line.replace('lccccccc', 'lccccccccc')
            elif key == '' and len(cells) > 5:
                cells = [c.replace('$^\\ddagger$', '') for c in cells]
                cells = cells[:6] + ['IFC', 'IFC-L'] + cells[6:]; line = ' & '.join(cells) + r'\\'
            elif key == 'Single-engine tasks (open)':
                sc_ = [f"{neg[c].get('tasks_single', 0)} ({neg[c].get('open_after', 0)})" for c in ('hard', 'hardx', 'hprd', 'hprdx', 'cite', 'ifc', 'ifcl')]
                line = key + ' & ' + ' & '.join(sc_ + cells[6:]) + r'\\'
            elif key in add and len(cells) > 5:
                cells = cells[:6] + list(add[key]) + cells[6:]; line = ' & '.join(cells) + r'\\'
            elif key == 'Source':
                line = line.replace(r'\multicolumn{2}{c}{HPRD; third-party queries} & Cora, PubMed &',
                                    r'\multicolumn{2}{c}{HPRD; third-party queries} & Cora, PubMed & \multicolumn{2}{c}{public IFC models} &')
            if key in ('Assessed refs', 'Scenario prior'):
                out.append(r'\addlinespace[2pt]')
            out.append(line)
        pr.write_table(T / 'suites6.tex', out)
    # IdCon-IFC and IdCon-IFC-L by family
    L = [r'\begin{table}[t]', r'\caption{The building-model suites on the workstation (2\,s): correct runs / PAR-2 (ms). IdCon-IFC-L: route (3--15 roles) and route-rated (3--21 roles).}',
         r'\label{tab:ifc6}', r'\centering\footnotesize\setlength{\tabcolsep}{2pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lrrrrrr}', r'\toprule']
    nn = {k: res['vbs'].get(k, {}).get('n', 0) for k in ('ifc', 'ifclroute', 'ifclrated')}
    L.append(r' & \multicolumn{2}{c}{IFC (' + str(nn['ifc']) + r')} & \multicolumn{2}{c}{Route (' + str(nn['ifclroute']) + r')} & \multicolumn{2}{c}{Rated (' + str(nn['ifclrated']) + r')}\\')
    L.append(r'\cmidrule(lr){2-3}\cmidrule(lr){4-5}\cmidrule(lr){6-7}')
    L.append(r'Method & 2\,s & PAR-2 & 2\,s & PAR-2 & 2\,s & PAR-2\\'); L.append(r'\midrule')
    for m in ORDER:
        cells = []
        for k in ('ifc', 'ifclroute', 'ifclrated'):
            v = summ.get(f'{k}|{m}')
            cells += [str(v['c2']), fmt(v['par2'])] if v else ['--', '--']
        L.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    L += [r'\bottomrule', r'\end{tabular*}', r'\end{table}']
    pr.write_table(T / 'ifc6.tex', L)
    # repeats
    rp = res['repeats']
    L = [r'\begin{table}[t]', r'\caption{PAR-2 (ms) of the 2\,s pass and two repeats on the workstation: minimum--maximum of the three runs.}',
         r'\label{tab:repeat6}', r'\centering\footnotesize\setlength{\tabcolsep}{2pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lrrrr}', r'\toprule',
         r'Method & Hard core & HPRD & HPRD-X & Cite\\', r'\midrule']
    for m in ('lad_state', 'glasgow_staged', 'whole_cp', 'sat_cadical', 'sat_incremental'):
        cells = []
        for k in ('hardcore', 'hprd', 'hprdx', 'cite'):
            v = rp.get(f'{k}|{m}')
            cells.append(f'{fmt(min(v))}--{fmt(max(v))}' if v else '--')
        L.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    L += [r'\bottomrule', r'\end{tabular*}', r'\end{table}']
    pr.write_table(T / 'repeat6.tex', L)
    # budgets table
    L = [r'\begin{table}[t]', r'\caption{Correct runs within 2, 10 and 60\,s on the workstation. Counts carry earlier successes forward and add successes from fresh retries of misses.}',
         r'\label{tab:budget6}', r'\centering\footnotesize\setlength{\tabcolsep}{2pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lrrrrrr}', r'\toprule',
         r' & \multicolumn{3}{c}{Hard core} & \multicolumn{3}{c}{Hard-X}\\', r'\cmidrule(lr){2-4}\cmidrule(lr){5-7}',
         r'Method & 2\,s & 10\,s & 60\,s & 2\,s & 10\,s & 60\,s\\', r'\midrule']
    for m in ['lad_state', 'glasgow_staged', 'whole_cp', 'sat_cadical', 'sat_incremental', 'sunluo']:
        cells = []
        for k in ('hardcore', 'hardx'):
            s = summ.get(f'{k}|{m}')
            cells += [str(s['c2']), str(s['c10']), str(s['c60'])] if s else ['--'] * 3
        L.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    L.append(r'\midrule')
    L.append('VBS unanswered & ' + ' & '.join(f"{res['vbs'][k]['u2']} & {res['vbs'][k]['u10']} & {res['vbs'][k]['u60']}" for k in ('hardcore', 'hardx')) + r'\\')
    L += [r'\bottomrule', r'\end{tabular*}', r'\end{table}']
    pr.write_table(T / 'budget6.tex', L)
    # decomposition
    dec = res['decomposition']
    L = [r'\begin{table}[t]', r'\caption{Where the time of a correct 2\,s run goes (medians, ms): end-to-end time, engine calls, wall time of the engine processes, and the time the engine reports for its own preprocessing (load, filtering) and search. Adapter: end-to-end minus process time.}',
         r'\label{tab:decomp}', r'\centering\footnotesize\setlength{\tabcolsep}{2pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}llrrrrrr}', r'\toprule',
         r'Suite & Method & Total & Calls & Adapter & Process & Prep. & Search\\', r'\midrule']
    for k, lab in (('hprd', 'HPRD'), ('cora', 'Cora'), ('pubmed', 'PubMed'), ('pubmed10', 'PubMed (10\\,s)'), ('hardcore', 'Hard core'), ('ifcl', 'IFC-L')):
        first = True
        for m in ('lad_state', 'glasgow_staged', 'sat_cadical', 'sunluo'):
            d = dec.get(f'{k}|{m}')
            if not d:
                continue
            L.append((lab if first else '') + f" & {NAMES[m]} & {fmt(d['total'])} & {fmt(d['calls'])} & {fmt(d['adapter'])} & "
                     f"{fmt(d['proc'])} & {fmt(d['preprocess'])} & {fmt(d['search'], 2 if (d['search'] or 0) < 1 else 0)}" + r'\\')
            first = False
        if not first:
            L.append(r'\midrule')
    L[-1] = r'\bottomrule'
    L += [r'\end{tabular*}', r'\end{table}']
    pr.write_table(T / 'decomp6.tex', L)
    # 95% ancestor bootstrap CIs for PAR-2 (D6)
    L = [r'\begin{table*}[t]',
         r'\caption{Ancestor-level 95\% percentile bootstrap confidence intervals for PAR-2 (ms, 10,000 resamples) on the workstation (2\,s).}',
         r'\label{tab:ci6}', r'\centering\scriptsize\setlength{\tabcolsep}{2pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}l' + 'r' * len(SUITES) + '}', r'\toprule',
         'Method & ' + ' & '.join(lab for _, lab in SUITES) + r'\\', r'\midrule']
    for m in [x for x in ORDER if x != 'first_match']:
        cells = []
        for k, _ in SUITES:
            s = summ.get(f'{k}|{m}')
            if s is None or s['unsupported'] == s['n']:
                cells.append('--')
            else:
                cells.append(f"[{fmt(s['ci'][0])}, {fmt(s['ci'][1])}]")
        L.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    L += [r'\bottomrule', r'\end{tabular*}', r'\end{table*}']
    pr.write_table(T / 'ci6.tex', L)
    # databases
    db = res['databases']
    L = [r'\begin{table*}[t]', r'\caption{Database engines on the database task set (2\,s): correct runs, and how the others ended (T timeout, P planner failure, M memory, E I/O or parser error). Hard samples one task per ancestor. The 4t rows use a separate draw with \dbShared{} tasks in common.}',
         r'\label{tab:db6}', r'\centering\footnotesize\setlength{\tabcolsep}{3pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lrrrrr}', r'\toprule',
         r'Engine & Hard (72) & HPRD & HPRD-X & Cite & IFC-L\\', r'\midrule']
    for m, lab in DBV.items():
        cells = []
        for k in ('hard', 'hprd', 'hprdx', 'cite', 'ifcl'):
            d = db.get(f'{k}|{m}')
            if not d:
                cells.append('--'); continue
            tag = '/'.join(f"{lbl}{d.get('k_' + a, 0)}" for a, lbl in (('timeout', 'T'), ('planner', 'P'), ('memory', 'M'), ('other', 'E')) if d.get('k_' + a))
            cells.append(f"{d['correct']}" + (f" ({tag})" if tag and d['correct'] < d['n'] else ''))
        L.append(lab + ' & ' + ' & '.join(cells) + r'\\')
    L += [r'\bottomrule', r'\end{tabular*}', r'\end{table*}']
    pr.write_table(T / 'db6.tex', L)
    # firstmatch6 (D6)
    fm = res['firstmatch']
    cols_fm = [('hard', 'Hard'), ('hardx', 'Hard-X'), ('hprd', 'HPRD'), ('hprdx', 'HPRD-X'), ('cite', 'Cite'), ('ifc', 'IFC'), ('ifcl', 'IFC-L')]
    bsx = res['building']
    ifc_multi = sum(bsx.get(k, {}).get('multi', 0) for k in ('door_width', 'fire_separation', 'egress', 'alarm_zone'))
    ifcl_multi = sum(bsx.get(k, {}).get('multi', 0) for k in ('L:route', 'L:route_rated'))
    forced_by = {k: sum(1 for t, r in refs.items() if r.get('suite') == STUDY[k] and r['complete']
                        and r['label'] == 'UNKNOWN' and r['states']['1']['status'] != 'SAT')
                 for k, _ in cols_fm}
    L = [r'\begin{table}[t]',
         r'\caption{Multiplicity and first-match disagreements (2\,s, LAD order). The first row counts HPRD and HPRD-X patterns with multiple embedding orbits, and IFC and IFC-L tasks with multiple bindings. All other rows count tasks. Forced denotes support $\{S,V\}$.}',
         r'\label{tab:firstmatch}', r'\centering\scriptsize\setlength{\tabcolsep}{1.5pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lrrrrrrr}', r'\toprule',
         ' & ' + ' & '.join(l for _, l in cols_fm) + r'\\', r'\midrule',
         'Multiple & -- & -- & \\hprdSpaceOrbitMulti/\\hprdCountFullQueries & \\hprdxSpaceOrbitMulti/\\hprdxCountFullQueries & -- & ' + f"{ifc_multi}/{fm['ifc']['tasks']} & {ifcl_multi}/{fm['ifcl']['tasks']}" + r'\\',
         'Assessed tasks & ' + ' & '.join(f"{fm[k]['tasks']:,}" for k, _ in cols_fm) + r'\\',
         r'All \Unk{} & ' + ' & '.join(f"{fm[k]['unknown']}" for k, _ in cols_fm) + r'\\',
         r'\quad forced, $\{S,V\}$ & ' + ' & '.join(f"{forced_by[k]}" for k, _ in cols_fm) + r'\\',
         r'\addlinespace[1.5pt]',
         'Wrong / answered & ' + ' & '.join((f"{fm[k]['wrong']}/{fm[k]['tasks']-fm[k]['unanswered']}" if fm[k]['tasks']>fm[k]['unanswered'] else '--') for k, _ in cols_fm) + r'\\',
         'First-match unanswered & ' + ' & '.join(f"{fm[k]['unanswered']}" for k, _ in cols_fm) + r'\\',
         r'\bottomrule', r'\end{tabular*}', r'\end{table}']
    pr.write_table(T / 'firstmatch6.tex', L)
    # fmorders6 (D6)
    fmo = res['fmorders']
    L = [r'\begin{table}[t]',
         r'\caption{First-witness disagreements / completed nonempty diagnoses in 2\,s. Shared completions count tasks common to all seven adapters. Bottom rows count conflicts over all tasks by label rule.}',
         r'\label{tab:fmorders}', r'\centering\scriptsize\setlength{\tabcolsep}{1.5pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lrrrrrr}', r'\toprule',
         r'First witness of & Hard & HPRD & HPRD-X & Cite & IFC & IFC-L\\', r'\midrule']
    for m in ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp', 'sat_cadical', 'sunluo']:
        cells = []
        for k in ('hard', 'hprd', 'hprdx', 'cite', 'ifc', 'ifcl'):
            d = fmo.get(f'{k}|{m}', {})
            cells.append(f"{d.get('wrong', 0)}/{d.get('answered', 0)}")
        L.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    L.append(r'\midrule')
    L.append('Shared completions & ' + ' & '.join(str(fmo[k+'|shared']) for k in ('hard','hprd','hprdx','cite','ifc','ifcl')) + r'\\')
    L.append(r'\midrule')
    for sc_name, lab in (('spec_true', 'Divergent, own label'), ('spec_wrong', 'Divergent, other label')):
        cells = ['--']
        for k in ('hprd', 'hprdx', 'cite'):
            d = fmo.get(f'{k}|{sc_name}', {})
            cells.append(f"{d.get('div', 0)}/{d.get('n', 0)}")
        cells += ['--', '--']
        L.append(lab + ' & ' + ' & '.join(cells) + r'\\')
    L += [r'\bottomrule', r'\end{tabular*}', r'\end{table}']
    pr.write_table(T / 'fmorders6.tex', L)
    # phases6 (D6)
    ph = res['phases']
    L = [r'\begin{table}[t]',
         r'\caption{Unanswered 2\,s runs by stopping point (setup / existence / counterexample / after the last call). Hard covers all \dbUniverse{} tasks, including controls.}',
         r'\label{tab:phases}', r'\centering\scriptsize\setlength{\tabcolsep}{1.2pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lrrrrrr}', r'\toprule',
         r'Method & Hard & HPRD & HPRD-X & Cite & PubMed & IFC-L\\', r'\midrule']
    for m in ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp', 'sat_cadical', 'sat_incremental', 'sunluo', 'kuzu_cypher', 'duckdb_sql', 'neo4j_cypher']:
        cells = []
        for k in ('hard', 'hprd', 'hprdx', 'cite', 'pubmed', 'ifcl'):
            d = ph.get(f'{k}|{m}', {})
            cells.append('/'.join(str(d.get(x, 0)) for x in ('setup', 'existence', 'counterexample', 'after')))
        L.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    L += [r'\bottomrule', r'\end{tabular*}', r'\end{table}']
    pr.write_table(T / 'phases6.tex', L)
    # queries6 (D6)
    qc = res['queries_stat']
    L = [r'\begin{table}[t]',
         r'\caption{Engine calls per 2\,s run on the workstation: mean / maximum / runs with more than two calls.}',
         r'\label{tab:queries}', r'\centering\scriptsize\setlength{\tabcolsep}{1.2pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lrrrrr}', r'\toprule',
         r'Method & Hard & HPRD & HPRD-X & Cite & IFC-L\\', r'\midrule']
    for m in ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp', 'sat_cadical', 'sat_incremental', 'sunluo', 'kuzu_cypher', 'duckdb_sql', 'neo4j_cypher']:
        cells = []
        for k in ('hard', 'hprd', 'hprdx', 'cite', 'ifcl'):
            d = qc.get(f'{k}|{m}')
            cells.append(f"{d['mean']:.2f} / {d['max']} / {d['gt2']}" if d else '--')
        L.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    L += [r'\bottomrule', r'\end{tabular*}', r'\end{table}']
    pr.write_table(T / 'queries6.tex', L)
    # refs6 (D6)
    rc = res['refs_cmp']
    L = [r'\begin{table}[t]',
         r'\caption{Effect of excluding provisional references on ancestor-equal PAR-2 (ms) at 2\,s. Core excludes table controls. Confirmed columns also exclude single-engine negatives.}',
         r'\label{tab:refs}', r'\centering\scriptsize\setlength{\tabcolsep}{2pt}',
         r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lrrrr}', r'\toprule',
         r' & \multicolumn{2}{c}{Hard core} & \multicolumn{2}{c}{Full Hard}\\',
         r'\cmidrule(lr){2-3}\cmidrule(lr){4-5}',
         r'Method & All & Confirmed & All & Confirmed\\', r'\midrule',
         'Assessed tasks & ' + ' & '.join(f"{rc[f'{k}|counts']['all']} & {rc[f'{k}|counts']['conf']}" for k in ('hardcore', 'hard')) + r'\\',
         r'\midrule']
    for m in [x for x in ORDER if x != 'first_match']:
        cells = []
        for k in ('hardcore', 'hard'):
            d = rc.get(f'{k}|{m}')
            cells += [fmt(d['all']), fmt(d['conf'])] if d else ['--', '--']
        L.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    L += [r'\bottomrule', r'\end{tabular*}', r'\end{table}']
    pr.write_table(T / 'refs6.tex', L)


def macros(paper, res, summ):
    M = [macro('citeSatMin',fmt(min(res['repeats']['cite|sat_cadical']))),
         macro('citeSatMax',fmt(max(res['repeats']['cite|sat_cadical'])))]
    for k, v in summ.items():
        s, m = k.split('|')
        if s not in MP or m not in MM:
            continue
        p = 'rt' + MP[s] + MM[m]
        M += [macro(p + 'Two', v['c2']), macro(p + 'Ten', v['c10']), macro(p + 'Sixty', v['c60']),
              macro(p + 'Par', fmt(v['par2'])), macro(p + 'Lo', fmt(v['ci'][0])), macro(p + 'Hi', fmt(v['ci'][1]))]
    for k, v in res['vbs'].items():
        if k in MP:
            M += [macro('rt' + MP[k] + 'VbsTwo', v['u2']), macro('rt' + MP[k] + 'VbsTen', v['u10']),
                  macro('rt' + MP[k] + 'VbsSixty', v['u60']), macro('rt' + MP[k] + 'N', v['n'])]
    for k, v in res['ranking'].items():
        if k in MP:
            M.append(macro('rt' + MP[k] + 'Lead', NAMES[v['leader']]))
            if v['vs_second']:
                M += [macro('rt' + MP[k] + 'Second', NAMES[v['second']]),
                      macro('rt' + MP[k] + 'DiffLo', fmt(v['vs_second']['ci'][0], 2)),
                      macro('rt' + MP[k] + 'DiffHi', fmt(v['vs_second']['ci'][1], 2)),
                      macro('rt' + MP[k] + 'Diff', fmt(v['vs_second']['diff'],2))]
    for k, v in res['runs'].items():
        M.append(macro('rtRuns' + {'R1': 'Rone', 'R2': 'Rtwo', 'DB1': 'DBone', 'DB4': 'DBfour'}.get(k, k), f'{v:,}'))
    M.append(macro('rtRunsTotal', f"{sum(res['runs'].values()):,}"))
    M.append(macro('rtWrongCert', res['wrong_certified']))
    M.append(macro('rtWitnesses', f"{res['witnesses']:,}"))
    for k, v in res['decomposition'].items():
        s, m = k.split('|')
        sp = 'PubmedTen' if s == 'pubmed10' else MP.get(s)
        if not sp or m not in MM:
            continue
        p = 'rd' + sp + MM[m]
        for a in ('total', 'calls', 'proc', 'search', 'preprocess', 'adapter', 'convert'):
            if v.get(a) is not None:
                M.append(macro(p + a.capitalize(), fmt(v[a], (2 if v[a] < 1 else 1) if a == 'search' else 0)))
        if v.get('search_share') is not None:
            M.append(macro(p + 'SearchShare', f"{100 * v['search_share']:.1f}"))
    for k, v in res['databases'].items():
        s, m = k.split('|')
        p = 'rdb' + MP[s] + re.sub(r'[^A-Za-z]', '', m.replace('4t', 'Four').title())
        M += [macro(p + 'C', v['correct']), macro(p + 'N', v['n'])] + \
             [macro(p + a[2:].capitalize(), v[a]) for a in v if a.startswith('k_')]
    for k, v in res['repeats'].items():
        s, m = k.split('|')
        p = 'rrep' + MP[s] + MM[m]
        M += [macro(p + 'Min', fmt(min(v))), macro(p + 'Max', fmt(max(v)))]
    for k, v in res['firstmatch'].items():
        p = 'rfm' + MP[k]
        M += [macro(p + 'Wrong', v['wrong']), macro(p + 'Unans', v['unanswered']), macro(p + 'N', v['tasks']),
              macro(p + 'Unk', v['unknown'])]
    neg = res['negatives']
    M += [macro('refOpenBefore', sum(v.get('open_before', 0) for v in neg.values())),
          macro('refOpenAfter', sum(v.get('open_after', 0) for v in neg.values())),
          macro('refClosed', sum(v.get('closed', 0) for v in neg.values())),
          macro('refRechecked', sum(v.get('rechecked', 0) for v in neg.values()))]
    b = res['building']; e = res['ifc_empty']
    rl = [b.get('L:route', {}), b.get('L:route_rated', {})]
    M += [macro('rlTasks', sum(x.get('tasks', 0) for x in rl)), macro('rlRolesMin', min(x.get('roles_min', 99) for x in rl)),
          macro('rlRolesMax', max(x.get('roles_max', 0) for x in rl)), macro('rlIdMax', f"{max(x.get('id_max', 0) for x in rl):,}"),
          macro('rlCapped', sum(x.get('capped', 0) for x in rl)), macro('rlRatedU', rl[1].get('UNKNOWN', 0)),
          macro('rlRatedN', rl[1].get('tasks', 0)), macro('rlRouteMulti', rl[0].get('multi', 0)), macro('rlRouteN', rl[0].get('tasks', 0)),
          macro('rlRouteV', rl[0].get('VIOLATES', 0))]
    M += [macro('reIfcEgressEmpty', b.get('egress', {}).get('EMPTY', 0)),
          macro('reIfcEmptyAnchorCirc', e.get('egress|circulation', 0)), macro('reIfcEmptyNoCorr', e.get('egress|no_corridor', 0)),
          macro('reIfcEmptyNoStair', e.get('egress|no_stair', 0)), macro('reIfcEmptySameDoor', e.get('egress|same_door', 0)),
          macro('reIfcFireEmpty', b.get('fire_separation', {}).get('EMPTY', 0)),
          macro('reIfcFireEmptyCirc', e.get('fire_separation|circulation', 0)), macro('reIfcFireEmptyNoCorr', e.get('fire_separation|no_corridor', 0)),
          macro('reIfcFireEmptyOther', e.get('fire_separation|other', 0)),
          macro('reIfcWalls', f"{e.get('clinic_walls', 0):,}"), macro('reIfcRatedWalls', e.get('clinic_rated', 0))]
    ids = {}
    for f in ('d6_ids_bsi.json', 'd6_ids_vienna.json'):
        if (PV / f).exists():
            ids.update(json.loads((PV / f).read_text()))
    if ids:
        bsi = [ids[k] for k in ('Examples', 'TestCases') if k in ids]
        vi = ids.get('vienna', {})
        M += [macro('idsBsiSpecs', sum(x['specifications'] for x in bsi)),
              macro('idsBsiTwo', sum(x['roles'].get('2', 0) for x in bsi)),
              macro('idsBsiMax', max(int(k) for x in bsi for k in x['roles'])),
              macro('idsViennaSpecs', vi.get('specifications', 0)), macro('idsViennaFiles', vi.get('files', 0)),
              macro('idsViennaMulti', sum(v for k, v in vi.get('roles', {}).items() if int(k) > 1)),
              macro('idsViennaMax', max((int(k) for k in vi.get('roles', {})), default=0))]
    if (PV / 'd6_ifc_survey.json').exists():
        sv = json.loads((PV / 'd6_ifc_survey.json').read_text())['models']
        sch = next(v for k, v in sv.items() if 'Schependomlaan' in k)
        M += [macro('svSchepDoors', sch['doors']), macro('svSchepTwo', sch['doors_two_spaces']),
              macro('svClinicTwo', sv['Clinic_Architectural.ifc']['doors_two_spaces']),
              macro('svClinicDoors', sv['Clinic_Architectural.ifc']['doors'])]
    prof = res.get('profiles', {})
    if prof.get('kuzu'):
        kz_base = [r for r in prof['kuzu'] if r.get('form') == 'base' and 'unordered_map' in (r.get('error') or '')]
        kz_p_base = [r for r in kz_base if r.get('edges') is not None]
        M += [macro('profKuzuPlanErr', len(kz_base)),
              macro('profKuzuPlanMinEdges', min((r['edges'] for r in kz_p_base), default=0)),
              macro('profKuzuPlanMaxEdges', max((r['edges'] for r in kz_p_base), default=0))]
    if prof.get('duckdb'):
        dk_ok = [r for r in prof['duckdb'] if r.get('status') == 'completed' and 'max_join' in r]
        dk_to = [r for r in prof['duckdb'] if r.get('status') == 'interrupted']
        M += [macro('profDuckOk', len(dk_ok)), macro('profDuckTo', len(dk_to)),
              macro('profDuckMaxJoin', fmt(max((r['max_join'] for r in dk_ok), default=0))),
              macro('profDuckMedJoin', fmt(statistics.median([r['join_rows'] for r in dk_ok]) if dk_ok else 0))]
    if prof.get('neo4j'):
        nj_ok = [r for r in prof['neo4j'] if r.get('status') == 'completed' and 'hits' in r]
        nj_to = [r for r in prof['neo4j'] if r.get('status') == 'interrupted']
        M += [macro('profNeoOk', len(nj_ok)), macro('profNeoTo', len(nj_to)),
              macro('profNeoMaxHits', fmt(max((r['hits'] for r in nj_ok), default=0))),
              macro('profNeoMedHits', fmt(statistics.median([r['hits'] for r in nj_ok]) if nj_ok else 0))]
    M.extend(macro(k, v) for k, v in res['audit']['counts'].items())
    M.append(macro('rtMethods', len([m for m in SOUND if any(k.endswith('|' + m) for k in summ)])))
    (paper / 'results_macros_r3.tex').write_text(''.join(sorted(set(M))))


if __name__ == '__main__':
    main(sys.argv[1])
