"""Re-analyses of the frozen D2/D3 records and the D4/D5 records for the revised PVLDB paper.

    python pvldb_reanalysis.py <paper_dir>        (called by pvldb_analyses.py, after pvldb_revision)

No run is made and no frozen record is changed.  Inputs: the D2 single-machine records, the
D3 ablation records, the D4 records (results/pvldb/d4_*.jsonl; design_d4.json: database
engines, incremental SAT, variance repeats, homomorphic labels, the D3 matcher on IdCon-Hard
plain and IdCon-IFC, memory sensitivity), the IdCon-IFC suite and its references (design_d5.json),
and the released task inputs.  It computes

  * net time on the common 2 s data only (every method alike);
  * completion at 0.5, 1, 2, 5 and 10 s (beyond 2 s only for methods rerun at 10 s on every
    unanswered run of a suite);
  * engine calls per run, stop phases (after-return timeouts apart; PubMed apart);
  * the first witness of every two-query engine (match-then-read under that search order);
  * divergence by observation rule; IdCon-IFC multiplicity, divergence and missing evidence;
  * the database engines and incremental SAT next to the D2 methods; failures by kind;
  * run-to-run variance (D2 and the repeats R1, R2); labels under homomorphic semantics;
  * the D3 matcher on IdCon-Hard plain and IdCon-IFC; the memory sensitivity rerun;
  * the attribution of LAD's per-call cost on PubMed;
  * the data of the paper's figures (results/pvldb/figure_data.json).

Writes <paper_dir>/results_macros_re.tex and tables single, phases, completion, queries,
fmorders, ifc, variance and hom (tables/*.tex), then makes every table of <paper_dir>/tables
span the full column or page width (tabular* with \\extracolsep{\\fill}; the shared table of
confirmed-reference results is copied as tables/refs_fw.tex).
"""
import collections, json, re, statistics, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pvldb_revision as pr  # noqa: E402
import score_idcon as sc      # noqa: E402

ROOT, PV, PEN = pr.ROOT, pr.PV, pr.PEN
macro, fmt, pct, jl, anc_mean = pr.macro, pr.fmt, pr.pct, pr.jl, pr.anc_mean
NEW = ['sat_incremental', 'kuzu_cypher', 'duckdb_sql']
NAMES = dict(pr.NAMES, sat_incremental='SAT-inc', kuzu_cypher='K\\`{u}zu (Cypher)', duckdb_sql='DuckDB (SQL)')
ORDER = [m for m in pr.ORDER if m != 'first_match'] + NEW + ['first_match']
SOUND = [m for m in ORDER if m != 'first_match']
TWO_QUERY = pr.TWO_QUERY + NEW
PASS_B = pr.PASS_B
DB = ['kuzu_cypher', 'duckdb_sql']
BUDGETS = (0.5, 1.0, 2.0, 5.0, 10.0)
STATE = {0: 'S', 1: 'U', 2: 'V'}
LABEL_OF = {'S': 'SATISFIES', 'U': 'UNKNOWN', 'V': 'VIOLATES'}
SUITES = [('hardcore', 'IdCon-Hard core'), ('hprd', 'IdCon-HPRD'), ('hprdx', 'IdCon-HPRD-X'), ('cite', 'IdCon-Cite')]
SUITE_OF = {'hprd': 'idcon_hprd', 'hprdx': 'idcon_hprd_x', 'cite': 'idcon_cite', 'ifc': 'idcon_ifc'}
SL = 'Sun--Luo$^{\\ast}$'
MK = {'lad_state': 'Lad', 'glasgow': 'Gl', 'glasgow_staged': 'Gs', 'whole_cp': 'Cpsat', 'traditional_cp': 'Trad',
      'enum_glasgow': 'Eg', 'enum_nx': 'Evf', 'asp_cautious': 'Asp', 'sat_cadical': 'Sat', 'first_match': 'Fm',
      'sat_incremental': 'Sinc', 'kuzu_cypher': 'Kuzu', 'duckdb_sql': 'Duck'}
SK = {'hardcore': 'HardCore', 'hard': 'Hard', 'hprd': 'Hprd', 'hprdx': 'Hprdx', 'cite': 'Cite', 'cora': 'Cora',
      'pubmed': 'Pubmed', 'ifc': 'Ifc'}


def subsets(decided):
    return {'hardcore': lambda r: r['suite'] == 'idcon_hard' and r['task_id'] not in decided,
            'hard': lambda r: r['suite'] == 'idcon_hard',
            'hprd': lambda r: r['suite'] == 'idcon_hprd', 'hprdx': lambda r: r['suite'] == 'idcon_hprd_x',
            'cite': lambda r: r['suite'] == 'idcon_cite',
            'cora': lambda r: r.get('host') == 'cite_cora', 'pubmed': lambda r: r.get('host') == 'cite_pubmed',
            'ifc': lambda r: r['suite'] == 'idcon_ifc'}


def host_of(rec):
    if rec['suite'] == 'idcon_hard':
        return rec['group_id']
    if rec['suite'] in ('idcon_cite', 'idcon_ifc'):
        return rec['family']
    return 'hprd'


def rerun_at_10(method, suite):
    return method == 'sat_incremental' or method in PASS_B


# ------------------------------------------------------------------ loading
def references():
    refs, man = pr.references()
    _, r, m = sc.score('idcon_ifc')
    for t in r:
        r[t]['suite'] = 'idcon_ifc'
    refs.update(r); man.update({t: dict(v, suite='idcon_ifc') for t, v in m.items()})
    return refs, man


def probes(name):
    out = {}
    for r in jl(PV / name):
        q = statistics.median(v['queries'] for v in r['reps']) or 1
        out[(r['host'], r['method'])] = r['median'] / q
    return out


def to_run(r, rb, ref, rec):
    c2 = r['outcome'] == ref['label']
    c10 = c2 or bool(rb and rb['outcome'] == ref['label'])
    return dict(task_id=r['task_id'], group_id=r['group_id'], suite=r['suite'], method=r['method'],
                scenario=r['scenario'], entities=rec['entities'], variant=rec['variant'], family=rec['family'],
                host=host_of(rec), reference=ref['label'], outcome=r['outcome'], certified=r['certified'],
                seconds=r['seconds'], c2=c2, c10=c10, rerun=rb is not None,
                wrong=r['outcome'] not in ('NO_ANSWER', ref['label']),
                cert_wrong=r['certified'] and r['outcome'] not in ('NO_ANSWER', ref['label']),
                par2=1000 * r['seconds'] if c2 else PEN, reason=r['reason'], detail=r.get('detail') or '',
                stop=r.get('stop') if r['reason'] != 'runtime_error' else None)


def d4_load(refs, man):
    A = jl(PV / 'd4_runs.A.jsonl'); B = jl(PV / 'd4_runs.B.jsonl')
    b = {(r['task_id'], r['method']): r for r in B}
    runs = []
    for r in A:
        ref = refs.get(r['task_id'])
        if not ref or not ref['complete']:
            continue
        runs.append(to_run(r, b.get((r['task_id'], r['method'])), ref, man[r['task_id']]))
    return runs, A, B


def enrich(runs, A, B, per_query):
    a = {(r['task_id'], r['method']): r for r in A}
    b = {(r['task_id'], r['method']): r for r in B}
    for r in runs:
        ra, rb = a[(r['task_id'], r['method'])], b.get((r['task_id'], r['method']))
        nq = len(ra.get('queries') or [])
        r['nq'] = nq
        pq = per_query.get((r['host'], r['method']))
        r['clipped'] = False
        if r['c2']:
            if pq is not None and r['method'] in TWO_QUERY + ['first_match']:
                raw = r['seconds'] - nq * pq
                r['clipped'] = raw <= 0
                r['net_sym'] = max(0.0, raw)
            else:
                r['net_sym'] = r['seconds']
            r['par2netsym'] = 1000 * r['net_sym']
        else:
            r['net_sym'] = None
            r['par2netsym'] = PEN
        t = r['seconds'] if r['c2'] else None
        if t is None and rb is not None and rb['outcome'] == r['reference']:
            t = rb['seconds']
        r['t_correct'] = t
        r['stopA'] = ra.get('stop') if ra.get('reason') != 'runtime_error' else None
    return runs


def ok_within(r, bud):
    if bud <= 2.0:
        return r['c2'] and r['seconds'] <= bud
    return r['t_correct'] is not None and r['t_correct'] <= bud


def summary(runs, subset):
    out = {}
    for m in ORDER:
        v = [r for r in runs if r['method'] == m and subset(r)]
        if not v:
            continue
        rer = all(rerun_at_10(m, r['suite']) for r in v)
        comp = {bud: (None if bud > 2.0 and not rer else sum(ok_within(r, bud) for r in v)) for bud in BUDGETS}
        out[m] = dict(runs=len(v), c2=sum(r['c2'] for r in v), c10=sum(r['c10'] for r in v),
                      par2=anc_mean(v, 'par2'),
                      par2netsym=anc_mean(v, 'par2netsym') if m in TWO_QUERY + ['first_match'] else None,
                      clipped=sum(r['clipped'] for r in v), comp=comp, rerun=rer,
                      wrong=sum(r['wrong'] for r in v), cert_wrong=sum(r['cert_wrong'] for r in v))
    return out


# ------------------------------------------------------------------ D3 matcher (D3 and D4 records)
def matcher(refs):
    rows = jl(PV / 'ablation_runs.jsonl') + jl(PV / 'd4_sunluo.jsonl')
    out = {}
    groups = {'hprd': lambda r: r['suite'] == 'idcon_hprd', 'hprdx': lambda r: r['suite'] == 'idcon_hprd_x',
              'cite': lambda r: r['suite'] == 'idcon_cite', 'cora': lambda r: r['host'] == 'cite_cora',
              'pubmed': lambda r: r['host'] == 'cite_pubmed', 'ifc': lambda r: r['suite'] == 'idcon_ifc',
              'hardplain': lambda r: r['suite'] == 'idcon_hard'}
    for k, f in groups.items():
        for mode in ('resident', 'percall'):
            for prop in (0, 1):
                v = [r for r in rows if f(r) and r['mode'] == mode and r['prop'] == prop and refs[r['task_id']]['complete']]
                if not v:
                    continue
                ok = lambda r, bud: r['outcome'] == refs[r['task_id']]['label'] and r['total'] <= bud
                comp = {bud: sum(ok(r, bud) for r in v) for bud in BUDGETS}
                out[f'{k}|{mode}|{prop}'] = dict(
                    runs=len(v), c2=comp[2.0], c10=comp[10.0], comp=comp,
                    times=sorted(r['total'] for r in v if ok(r, 10.0)),
                    par2=anc_mean([dict(group_id=r['group_id'], p=1000 * r['total'] if ok(r, 2.0) else PEN) for r in v], 'p'),
                    wrong=sum(r['outcome'] not in ('NO_ANSWER', refs[r['task_id']]['label']) for r in v),
                    replay_fail=sum(not all(r['replay']) for r in v))
    return out


# ------------------------------------------------------------------ first witness of each engine
def first_witness(A, refs, man):
    from external_ifc import load_identity  # noqa: F401  (tables only; identities not needed)
    cache = {}
    res = collections.defaultdict(collections.Counter)
    for r in A:
        if r['method'] not in TWO_QUERY + ['first_match']:
            continue
        ref = refs.get(r['task_id'])
        if not ref or not ref['complete']:
            continue
        rec = man[r['task_id']]
        key = (r['suite'], r['method'])
        res[key]['runs'] += 1
        qs = r.get('queries') or []
        y = (r.get('mappings') or [None])[0]
        if not qs or str(qs[0].get('status')).lower() != 'sat' or y is None:
            continue
        tf = ROOT / rec['tables_file']
        if not tf.exists():
            return None
        if tf not in cache:
            if len(cache) > 2000:
                cache.clear()
            cache[tf] = json.loads(tf.read_text())
        obs = cache[tf]
        st = int(obs['global_state'])
        for role, col in obs['role_states'].items():
            st = max(st, int(col[y[int(role)]]))
        res[key]['answered'] += 1
        if LABEL_OF[STATE[st]] != ref['label']:
            res[key]['wrong'] += 1
    return {'|'.join(k): dict(v) for k, v in res.items()}


def divergent_by_rule(refs, man):
    out = {}
    for s in ('idcon_hprd', 'idcon_hprd_x', 'idcon_cite', 'idcon_ifc'):
        c = collections.Counter()
        for t, r in refs.items():
            if r['suite'] != s or not r['complete']:
                continue
            sc_ = man[t]['scenario']
            c[f'{sc_}|tasks'] += 1
            c[f'{sc_}|unknown'] += r['label'] == 'UNKNOWN'
            states = {k for k, v in r['states'].items() if v['status'] == 'SAT'}
            c[f'{sc_}|forced'] += states == {'0', '2'}
            c[f'{sc_}|reachU'] += '1' in states
            if 'identities' in r:
                c[f'{sc_}|multi'] += r['identities'] > 1
            for lab in ('SATISFIES', 'VIOLATES', 'UNKNOWN', 'EMPTY'):
                c[f'{sc_}|{lab}'] += r['label'] == lab
        out[s] = dict(c)
    return out


# ------------------------------------------------------------------ D4 side analyses
def variance(refs, man, runs):
    out = {}
    d2 = [r for r in runs if r['method'] in ('lad_state', 'whole_cp', 'sat_cadical')
          and r['suite'] in ('idcon_hprd', 'idcon_hprd_x', 'idcon_cite') and r['task_id'] in refs]
    reps = {'D2': d2}
    for ph in ('R1', 'R2'):
        rows = []
        for r in jl(PV / f'd4_runs.{ph}.jsonl'):
            ref = refs.get(r['task_id'])
            if ref and ref['complete']:
                rows.append(to_run(r, None, ref, man[r['task_id']]))
        reps[ph] = rows
    for ph, rows in reps.items():
        for s in ('idcon_hprd', 'idcon_hprd_x', 'idcon_cite'):
            for m in ('lad_state', 'whole_cp', 'sat_cadical'):
                v = [r for r in rows if r['suite'] == s and r['method'] == m]
                if v:
                    out[f'{ph}|{s}|{m}'] = dict(runs=len(v), c2=sum(r['c2'] for r in v), par2=anc_mean(v, 'par2'))
    return out


def hom(refs):
    c = collections.defaultdict(collections.Counter)
    for h in jl(PV / 'd4_hom.jsonl'):
        ref = refs.get(h['task_id'])
        if not ref or not ref['complete']:
            continue
        s = h['suite']
        c[s]['tasks'] += 1
        if h['label'] is None:
            c[s]['undecided'] += 1
        elif h['label'] != ref['label']:
            c[s]['changed'] += 1
            c[s]['to_unknown' if h['label'] == 'UNKNOWN' else 'from_empty' if ref['label'] == 'EMPTY' else 'other'] += 1
            c[s][f"{ref['label']}>{h['label']}"] += 1
    return {s: dict(v) for s, v in c.items()}


def memory(refs, summ_runs, sub):
    rows = jl(PV / 'd4_memory.jsonl')
    if not rows:
        return None
    mach = rows[0].get('machine', {})
    ok = [r for r in rows if refs.get(r['task_id'], {}).get('label') == r['outcome']]
    okA = {(r['task_id'], r['method']): r['seconds'] for r in ok if r['phase'] == 'A' and r['seconds'] <= 2.0}
    lead = {}
    for k in ('hardcore', 'hprd', 'hprdx', 'cite'):
        f = sub[k]
        par = {}
        for m in SOUND:
            v = [dict(r, par2=1000 * okA[(r['task_id'], m)] if (r['task_id'], m) in okA else r['par2']) for r in summ_runs
                 if r['method'] == m and f(r)]
            if v:
                par[m] = anc_mean(v, 'par2')
        lead[k] = min(par, key=par.get)
    return dict(runs=len(rows), correct=len(ok), correctA=len(okA), by_method=dict(collections.Counter(r['method'] for r in ok)),
                machine=mach, leaders_if_counted=lead)


def failure_kinds(runs):
    c = collections.defaultdict(collections.Counter)
    for r in runs:
        if r['method'] not in NEW or r['outcome'] != 'NO_ANSWER':
            continue
        d = r['detail']
        kind = ('timeout' if r['reason'] in ('budget', 'deadline_overrun') else
                'planner' if 'unordered_map' in d else 'memory' if ('Buffer manager' in d or 'out of memory' in d.lower()) else 'other')
        c[f"{r['suite']}|{r['method']}"][kind] += 1
    return {k: dict(v) for k, v in c.items()}


def db_sample_b(refs):
    B = [r for r in jl(PV / 'd4_runs.B.jsonl') if r['method'] in DB]
    out = collections.Counter()
    for r in B:
        out[f"{r['method']}|n"] += 1
        out[f"{r['method']}|correct"] += refs.get(r['task_id'], {}).get('label') == r['outcome']
    return dict(out)


def loads():
    """Median load time (ms) of a database server per host, by method."""
    out = collections.defaultdict(list)
    for r in jl(PV / 'd4_runs.A.jsonl'):
        if r.get('load') is None:
            continue
        t = r['task_id']
        h = ('hard' if r['suite'] == 'idcon_hard' else 'hprd' if t.startswith('hprd') else t.split('_')[1])
        out[f"{h}|{r['method']}"].append(1000 * r['load'])
    return {k: statistics.median(v) for k, v in out.items()}


# ------------------------------------------------------------------ main
def main(paper, write_json=True):
    paper = Path(paper)
    refs, man = references()
    runs, A2, B2, pq2 = pr.d2_load(refs, man)
    if not runs:
        return
    for r in runs:
        r['host'] = host_of(man[r['task_id']])
    runs4, A4, B4 = d4_load(refs, man)
    pq = dict(pq2); pq.update(probes('d4_probe.jsonl'))
    A, B = A2 + A4, B2 + B4
    runs = enrich(runs + runs4, A, B, pq)
    core = json.loads((PV / 'search_required_core.json').read_text())
    sub = subsets(set(core['idcon_hard']['table_decided']))
    summ = {k: summary(runs, f) for k, f in sub.items()}
    vbs_netsym, vbs_comp = {}, {}
    for k, f in sub.items():
        tasks = {r['task_id'] for r in runs if f(r)}
        vbs_netsym[k] = len(tasks - {r['task_id'] for r in runs if f(r) and r['method'] in SOUND
                                     and r['net_sym'] is not None and r['net_sym'] <= 2.0})
        vbs_comp[k] = {str(b): len(tasks - {r['task_id'] for r in runs if f(r) and r['method'] in SOUND and ok_within(r, b)})
                       for b in BUDGETS}
    nq = collections.defaultdict(list)
    for r in runs:
        nq[(r['suite'], r['method'])].append(r['nq'])
    nqs = {f'{s}|{m}': dict(mean=statistics.mean(v), max=max(v), over2=sum(x > 2 for x in v), runs=len(v))
           for (s, m), v in nq.items()}
    ph = collections.defaultdict(collections.Counter)
    for r in runs:
        if r['stopA']:
            ph[f"{r['suite']}|{r['method']}"][r['stopA']] += 1
            if r['host'] == 'cite_pubmed':
                ph[f"pubmed|{r['method']}"][r['stopA']] += 1
    fw = first_witness(A, refs, man)
    if fw is None:
        saved = PV / 'analyses_reanalysis.json'
        fw = json.loads(saved.read_text())['first_witness'] if saved.exists() else {}
    res = dict(summary=summ, vbs_netsym=vbs_netsym, vbs_comp=vbs_comp, queries=nqs,
               phases={k: dict(v) for k, v in ph.items()}, first_witness=fw,
               divergent=divergent_by_rule(refs, man), matcher=matcher(refs), variance=variance(refs, man, runs),
               hom=hom(refs), memory=memory(refs, runs, sub), failures=failure_kinds(runs), db_b=db_sample_b(refs),
               loads=loads(), certified_wrong=sum(r['cert_wrong'] for r in runs),
               witnesses4=sum(len(r.get('mappings') or []) for r in A4))
    res['probe'] = {f'{h}|{m}': v for (h, m), v in pq.items() if h in ('cite_cora', 'cite_pubmed', 'hprd', 'ifc_clinic', 'ifc_duplex')}
    if write_json:
        (PV / 'analyses_reanalysis.json').write_text(json.dumps(res, indent=1, sort_keys=True, default=str))
        figure_data(runs, res, sub)
    (paper / 'results_macros_re.tex').write_text(macros(res, summ))
    single_table(paper, summ, vbs_netsym, res)
    phases_table(paper, ph)
    completion_table(paper, summ, res, vbs_comp)
    queries_table(paper, nqs)
    fmorders_table(paper, fw, res['divergent'])
    ifc_table(paper, summ, res)
    variance_table(paper, res['variance'])
    hom_table(paper, res['hom'])
    fullwidth(paper)
    print('RE-ANALYSES WRITTEN', paper)


def figure_data(runs, res, sub):
    """Inputs of the paper's figures (drawn by pvldb_figures.py)."""
    groups = {'hardcore': 'IdCon-Hard core', 'hprdx': 'IdCon-HPRD-X', 'cora': 'IdCon-Cite: Cora', 'pubmed': 'IdCon-Cite: PubMed',
              'hprd': 'IdCon-HPRD', 'ifc': 'IdCon-IFC'}
    curves = {}
    for k, title in groups.items():
        f = sub[k]
        tasks = len({r['task_id'] for r in runs if f(r)})
        meth = {}
        for m in SOUND:
            v = [r for r in runs if r['method'] == m and f(r)]
            if not v:
                continue
            rer = all(rerun_at_10(m, r['suite']) for r in v)
            ts = sorted(r['seconds'] if r['c2'] else r['t_correct'] for r in v
                        if r['c2'] or (rer and r['t_correct'] is not None))
            meth[m] = dict(times=ts, rerun=rer, name=NAMES[m].replace('K\\`{u}zu', 'Kùzu'))
        mt = res['matcher'].get(f'{k}|percall|1')
        if mt:
            meth['sunluo'] = dict(times=mt['times'], rerun=True, name='Sun–Luo matcher')
        curves[k] = dict(title=title, tasks=tasks, methods=meth)
    div = res['divergent']
    bars = []
    for s, lab in (('idcon_hprd', 'HPRD'), ('idcon_hprd_x', 'HPRD-X'), ('idcon_cite', 'Cite')):
        for scn, sl in (('spec_true', 'own label'), ('spec_wrong', 'other label')):
            d = div[s]; n = d.get(f'{scn}|tasks', 0)
            bars.append(dict(group=lab, label=sl, tasks=n, divergent=d.get(f'{scn}|unknown', 0), forced=d.get(f'{scn}|forced', 0),
                             multi=None))
    d = div['idcon_ifc']
    for scn, sl in (('door_width', 'door width'), ('fire_separation', 'fire separation'), ('egress', 'egress'),
                    ('alarm_zone', 'alarm zone')):
        n = d.get(f'{scn}|tasks', 0)
        bars.append(dict(group='IFC', label=sl, tasks=n, divergent=d.get(f'{scn}|unknown', 0), forced=d.get(f'{scn}|forced', 0),
                         multi=d.get(f'{scn}|multi', 0), reachU=d.get(f'{scn}|reachU', 0)))
    probe = {}
    for (key, v) in res['probe'].items():
        h, m = key.split('|')
        probe.setdefault(h, {})[m] = 1000 * v
    (PV / 'figure_data.json').write_text(json.dumps(dict(curves=curves, divergence=bars, probe=probe,
                                                         host_size={'ifc_clinic': 1692, 'cite_cora': 2708, 'hprd': 9460,
                                                                    'cite_pubmed': 19717}), indent=1))


def macros(res, summ):
    M = ''
    for s, sk in SK.items():
        if s not in summ:
            continue
        for m, v in summ[s].items():
            mk = MK[m]
            M += macro(f're{sk}{mk}NetSym', fmt(v['par2netsym'])) + macro(f're{sk}{mk}Clipped', v['clipped'])
            M += macro(f're{sk}{mk}Two', v['c2']) + macro(f're{sk}{mk}Par', fmt(v['par2']))
            M += macro(f're{sk}{mk}Ten', v['c10'] if v['rerun'] else '--') + macro(f're{sk}{mk}Runs', v['runs'])
            for bud, bk in ((0.5, 'Half'), (1.0, 'One'), (2.0, 'Two'), (10.0, 'Ten')):
                M += macro(f're{sk}{mk}C{bk}', '--' if v['comp'][bud] is None else v['comp'][bud])
        cand = {m: v for m, v in summ[s].items() if m in SOUND and v['par2netsym'] is not None}
        if cand:
            M += macro(f're{sk}BestNetSym', NAMES[min(cand, key=lambda m: cand[m]['par2netsym'])])
        sound = {m: v for m, v in summ[s].items() if m in SOUND}
        if sound:
            M += macro(f're{sk}Best', NAMES[min(sound, key=lambda m: sound[m]['par2'])])
        M += macro(f're{sk}VbsNetSym', res['vbs_netsym'][s])
        for bud, bk in ((0.5, 'Half'), (1.0, 'One'), (2.0, 'Two'), (5.0, 'Five'), (10.0, 'Ten')):
            M += macro(f're{sk}VbsC{bk}', res['vbs_comp'][s][str(bud)])
            c = {m: v['comp'][bud] for m, v in summ[s].items() if m in SOUND and v['comp'][bud] is not None}
            if c:
                lead = max(c, key=lambda m: (c[m], -summ[s][m]['par2']))
                M += macro(f're{sk}Lead{bk}', NAMES[lead]) + macro(f're{sk}Lead{bk}N', c[lead])
    q = res['queries']
    for m, mk in MK.items():
        for s, sk in (('idcon_hard', 'Hard'), ('idcon_hprd', 'Hprd'), ('idcon_cite', 'Cite'), ('idcon_ifc', 'Ifc')):
            v = q.get(f'{s}|{m}')
            if v:
                M += macro(f'reQ{sk}{mk}Max', v['max']) + macro(f'reQ{sk}{mk}Over', v['over2'])
                M += macro(f'reQ{sk}{mk}Mean', f"{v['mean']:.2f}")
    p = res['phases'].get('pubmed|sat_cadical', {})
    for st in ('setup', 'existence', 'counterexample', 'after'):
        M += macro(f'rePubSat{st.capitalize()}', p.get(st, 0))
    M += macro('reSatSetupHard', res['phases'].get('idcon_hard|sat_cadical', {}).get('setup', 0))
    fw = res['first_witness']
    for m, mk in MK.items():
        for s, sk in (('idcon_hard', 'Hard'), ('idcon_hprd', 'Hprd'), ('idcon_hprd_x', 'Hprdx'), ('idcon_cite', 'Cite'),
                      ('idcon_ifc', 'Ifc')):
            v = fw.get(f'{s}|{m}')
            if v:
                M += macro(f'reFw{sk}{mk}Wrong', v.get('wrong', 0)) + macro(f'reFw{sk}{mk}Ans', v.get('answered', 0))
                M += macro(f'reFw{sk}{mk}Pct', pct(v.get('wrong', 0), v.get('answered', 0)))
    for s, sk in (('idcon_hard', 'Hard'), ('idcon_hprd', 'Hprd'), ('idcon_ifc', 'Ifc')):
        rates = [100 * v.get('wrong', 0) / v['answered'] for k, v in fw.items()
                 if k.startswith(s + '|') and k.split('|')[1] in pr.TWO_QUERY and v.get('answered')]
        if rates:
            M += macro(f'reFw{sk}Min', f'{min(rates):.1f}') + macro(f'reFw{sk}Max', f'{max(rates):.1f}')
    div = res['divergent']
    for s, sk in (('idcon_hprd', 'Hprd'), ('idcon_hprd_x', 'Hprdx'), ('idcon_cite', 'Cite')):
        d = div[s]
        for scn, sck in (('spec_true', 'True'), ('spec_wrong', 'Wrong')):
            M += macro(f'reDiv{sk}{sck}', d.get(f'{scn}|unknown', 0)) + macro(f'reDiv{sk}{sck}N', d.get(f'{scn}|tasks', 0))
    d = div['idcon_ifc']
    tot = collections.Counter()
    for k, v in d.items():
        tot[k.split('|')[1]] += v
    KEYN = {'tasks': 'Tasks', 'unknown': 'Div', 'forced': 'Forced', 'reachU': 'ReachU', 'multi': 'Multi',
            'SATISFIES': 'LabS', 'VIOLATES': 'LabV', 'UNKNOWN': 'LabU', 'EMPTY': 'LabE'}
    for key, kn in KEYN.items():
        M += macro(f'reIfc{kn}', f'{tot[key]:,}')
    for scn, sck in (('door_width', 'Door'), ('fire_separation', 'Fire'), ('egress', 'Egress'), ('alarm_zone', 'Zone')):
        for key, kn in KEYN.items():
            M += macro(f'reIfc{sck}{kn}', d.get(f'{scn}|{key}', 0))
    gen = json.loads((ROOT / 'data/processed/idcon_ifc/generation_report.json').read_text())
    for mdl, mk in (('clinic', 'Clinic'), ('duplex', 'Duplex')):
        g = gen['models'][mdl]
        for key in ('entities', 'edges', 'spaces', 'anchors', 'door', 'wall', 'corridor'):
            M += macro(f'reIfc{mk}{key.capitalize()}', f'{g[key]:,}')
    mt = res['matcher']
    for k, kk in (('hprd', 'Hprd'), ('hprdx', 'Hprdx'), ('cite', 'Cite'), ('cora', 'Cora'), ('pubmed', 'Pubmed'),
                  ('ifc', 'Ifc'), ('hardplain', 'HardPlain')):
        for mode, prop, ak in (('resident', 1, 'Res'), ('percall', 1, 'Call'), ('resident', 0, 'ResPlain'), ('percall', 0, 'CallPlain')):
            v = mt.get(f'{k}|{mode}|{prop}')
            if v:
                M += macro(f'reSl{kk}{ak}Two', v['c2']) + macro(f'reSl{kk}{ak}Ten', v['c10']) + macro(f'reSl{kk}{ak}Par', fmt(v['par2']))
                M += macro(f'reSl{kk}{ak}Runs', v['runs'])
    M += macro('reSlWrong', sum(v['wrong'] for v in mt.values())) + macro('reSlReplayFail', sum(v['replay_fail'] for v in mt.values()))
    # D2 methods on the IdCon-Hard plain tasks, for the matcher comparison
    va = res['variance']
    for s, sk in (('idcon_hprd', 'Hprd'), ('idcon_hprd_x', 'Hprdx'), ('idcon_cite', 'Cite')):
        for m in ('lad_state', 'whole_cp', 'sat_cadical'):
            pars = [va.get(f'{ph}|{s}|{m}', {}).get('par2') for ph in ('D2', 'R1', 'R2')]
            pars = [x for x in pars if x is not None]
            if pars:
                M += macro(f'reVar{sk}{MK[m]}Min', fmt(min(pars))) + macro(f'reVar{sk}{MK[m]}Max', fmt(max(pars)))
    order = []
    for ph in ('D2', 'R1', 'R2'):
        a, b = va.get(f'{ph}|idcon_hprd_x|whole_cp', {}).get('par2'), va.get(f'{ph}|idcon_hprd_x|sat_cadical', {}).get('par2')
        if a is not None and b is not None:
            order.append('CP-SAT' if a < b else 'SAT')
    M += macro('reVarHprdxOrder', '/'.join(order) if order else '--')
    M += macro('reVarReps', len(order))
    hm = res['hom']
    for s, sk in (('idcon_hprd', 'Hprd'), ('idcon_hprd_x', 'Hprdx'), ('idcon_cite', 'Cite'), ('idcon_ifc', 'Ifc')):
        v = hm.get(s, {})
        for key in ('tasks', 'changed', 'undecided', 'to_unknown', 'from_empty'):
            M += macro(f'reHom{sk}{key.replace("_", "").capitalize()}', v.get(key, 0))
    mem = res['memory']
    if mem:
        M += macro('reMemRuns', mem['runs']) + macro('reMemCorrect', mem['correct']) + macro('reMemCorrectA', mem['correctA'])
        M += macro('reMemMachine', f"{mem['machine'].get('vcpus')} vCPUs, {round((mem['machine'].get('mem_mb') or 0) / 1024)}\\,GB")
        ch = [k for k, m in mem['leaders_if_counted'].items() if m != min(
            (mm for mm in res['summary'][k] if mm in SOUND), key=lambda mm: res['summary'][k][mm]['par2'])]
        M += macro('reMemLeaderChanges', len(ch))
    fk = res['failures']
    for m in DB + ['sat_incremental']:
        tot = collections.Counter()
        for k, v in fk.items():
            if k.endswith('|' + m):
                tot.update(v)
        for kind in ('timeout', 'planner', 'memory', 'other'):
            M += macro(f'reFail{MK[m]}{kind.capitalize()}', tot.get(kind, 0))
    for m in DB:
        M += macro(f'reDbB{MK[m]}N', res['db_b'].get(f'{m}|n', 0)) + macro(f'reDbB{MK[m]}Correct', res['db_b'].get(f'{m}|correct', 0))
    for h, hk in (('cite_cora', 'Cora'), ('cite_pubmed', 'Pubmed'), ('hprd', 'Hprd'), ('ifc_clinic', 'Clinic')):
        for m in NEW + pr.TWO_QUERY:
            v = res['probe'].get(f'{h}|{m}')
            if v is not None:
                M += macro(f'rePr{hk}{MK[m]}', fmt(1000 * v, 1 if v < 0.01 else 0))
    ld = res['loads']
    for key, v in ld.items():
        h, m = key.split('|')
        if m in DB:
            M += macro(f"reLoad{h.capitalize()}{MK[m]}", fmt(v))
    M += macro('reCertWrongAll', res['certified_wrong']) + macro('reWitnessesD', f"{res['witnesses4']:,}")
    # LAD per-call cost on PubMed
    for r in jl(PV / 'd2_probe.w0.jsonl'):
        if r['host'] == 'cite_pubmed' and r['method'] == 'lad_state':
            tot_ms = 1000 * statistics.median(x['seconds'] for x in r['reps'])
            proc = 1000 * statistics.median((sum(x['proc']) if isinstance(x['proc'], list) else x['proc']) for x in r['reps'])
            raw = json.loads((PV / 'exec_path_probe_raw.json').read_text())
            bare = 1000 * statistics.median(x['process'] for x in raw if x['host'] == 'pubmed' and not x['root'])
            M += macro('reLadPubTotal', fmt(tot_ms)) + macro('reLadPubProc', fmt(proc)) + macro('reLadPubAdapter', fmt(tot_ms - proc))
            M += macro('reLadPubBare', fmt(bare)) + macro('reLadPubDomain', fmt(proc - bare))
            M += macro('reLadPubAttachShare', f'{100 * (tot_ms - bare) / tot_ms:.0f}')
    M += macro('reHprdLadAnswered', summ['hprd']['lad_state']['c2'])
    return M


# ------------------------------------------------------------------ tables
def tab(spec):
    return r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}' + spec + '}', r'\end{tabular*}'


def single_table(paper, summ, vbs_netsym, res):
    b, e = tab('l' + ' rrrr' * 4)
    T = [r'\begin{table*}[t]',
         r'\caption{Main results on one machine (D2 and D4; one run per task). 2\,s: correct runs; PAR-2: ancestor-equal, ms; '
         r'Net: PAR-2 of the same 2\,s runs less the per-call probe cost; 10\,s: after a 10\,s rerun. Bold: best certified. '
         r'$^{\ast}$D3 matcher (host-file conversion not timed), not ranked.}',
         r'\label{tab:single}', r'\centering\footnotesize\setlength{\tabcolsep}{2pt}', b, r'\toprule',
         ' & ' + ' & '.join(f"\\multicolumn{{4}}{{c}}{{{t} ({summ[k]['lad_state']['runs']})}}" for k, t in SUITES) + r'\\',
         ''.join(f'\\cmidrule(lr){{{2 + 4 * i}-{5 + 4 * i}}}' for i in range(4)),
         'Method' + ' & 2\\,s & PAR-2 & Net & 10\\,s' * 4 + r'\\', r'\midrule']
    for m in ORDER:
        if m in ('sat_incremental', 'first_match'):
            T.append(r'\midrule')
        cells = []
        for k, _ in SUITES:
            v = summ[k].get(m)
            if v is None:
                cells += ['--'] * 4
                continue
            sound = {mm: x for mm, x in summ[k].items() if mm in SOUND}
            b1 = min(sound, key=lambda mm: sound[mm]['par2'])
            bn = min((mm for mm in sound if sound[mm]['par2netsym'] is not None), key=lambda mm: sound[mm]['par2netsym'])
            p = fmt(v['par2']); pn = fmt(v['par2netsym'])
            if m == b1:
                p = f'\\textbf{{{p}}}'
            if m == bn and v['par2netsym'] is not None:
                pn = f'\\textbf{{{pn}}}'
            cells += [str(v['c2']), p, pn, str(v['c10']) if v['rerun'] else '--']
        T.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    T.append(r'\midrule')
    cells = ['--'] * 4
    for k, _ in SUITES[1:]:
        v = res['matcher'].get(f'{k}|percall|1')
        cells += [str(v['c2']), fmt(v['par2']), '--', str(v['c10'])] if v else ['--'] * 4
    T.append(SL + ' & ' + ' & '.join(cells) + r'\\')
    vb = res['vbs_comp']
    T.append('VBS unanswered' + ''.join(f" & {vb[k]['2.0']} & -- & {vbs_netsym[k]} & {vb[k]['10.0']}" for k, _ in SUITES) + r'\\')
    T += [r'\bottomrule', e, r'\end{table*}']
    (paper / 'tables/single.tex').write_text('\n'.join(T) + '\n')


def phases_table(paper, ph):
    sus = [('idcon_hard', 'Hard'), ('idcon_hprd', 'HPRD'), ('idcon_hprd_x', 'HPRD-X'), ('idcon_cite', 'Cite'), ('pubmed', 'PubMed')]
    b, e = tab('l' + 'r' * len(sus))
    T = [r'\begin{table}[t]',
         r'\caption{Where unanswered 2\,s runs stop: encoding / existence query / counterexample query / after the last call returned (PubMed is part of Cite).}',
         r'\label{tab:phases}', r'\centering\scriptsize\setlength{\tabcolsep}{1pt}', b, r'\toprule',
         r'Method & ' + ' & '.join(t for _, t in sus) + r'\\', r'\midrule']
    for m in pr.TWO_QUERY + NEW:
        cells = []
        for s, _ in sus:
            c = ph.get(f'{s}|{m}', {})
            cells.append('/'.join(str(c.get(x, 0)) for x in ('setup', 'existence', 'counterexample', 'after')))
        T.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    T += [r'\bottomrule', e, r'\end{table}']
    (paper / 'tables/phases.tex').write_text('\n'.join(T) + '\n')


def completion_table(paper, summ, res, vbs_comp):
    bud = (0.5, 1.0, 2.0, 10.0)
    b, e = tab('l' + ' rrrr' * 4)
    T = [r'\begin{table*}[t]',
         r'\caption{Correct runs within 0.5, 1, 2 and 10\,s on one machine (10\,s only for methods rerun at 10\,s). Bold: most per column. $^{\ast}$As in Table~\ref{tab:single}.}',
         r'\label{tab:completion}', r'\centering\scriptsize\setlength{\tabcolsep}{2pt}', b, r'\toprule',
         ' & ' + ' & '.join(f"\\multicolumn{{4}}{{c}}{{{t} ({summ[k]['lad_state']['runs']})}}" for k, t in SUITES) + r'\\',
         ''.join(f'\\cmidrule(lr){{{2 + 4 * i}-{5 + 4 * i}}}' for i in range(4)),
         'Method' + ' & 0.5 & 1 & 2 & 10' * 4 + r'\\', r'\midrule']
    for m in SOUND:
        cells = []
        for k, _ in SUITES:
            if m not in summ[k]:
                cells += ['--'] * 4
                continue
            c = summ[k][m]['comp']
            best = {x: max(v['comp'][x] for mm, v in summ[k].items() if mm in SOUND and v['comp'][x] is not None) for x in bud}
            cells += ['--' if c[x] is None else (f'\\textbf{{{c[x]}}}' if c[x] == best[x] else str(c[x])) for x in bud]
        T.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    T.append(r'\midrule')
    cells = ['--'] * 4
    for k, _ in SUITES[1:]:
        v = res['matcher'].get(f'{k}|percall|1')
        cells += [str(v['comp'][x]) for x in bud] if v else ['--'] * 4
    T.append(SL + ' & ' + ' & '.join(cells) + r'\\')
    T.append('VBS unanswered' + ''.join(' & ' + ' & '.join(str(vbs_comp[k][str(x)]) for x in bud) for k, _ in SUITES) + r'\\')
    T += [r'\bottomrule', e, r'\end{table*}']
    (paper / 'tables/completion.tex').write_text('\n'.join(T) + '\n')


def queries_table(paper, nqs):
    sus = [('idcon_hard', 'Hard'), ('idcon_hprd', 'HPRD'), ('idcon_hprd_x', 'HPRD-X'), ('idcon_cite', 'Cite')]
    b, e = tab('l' + 'r' * len(sus))
    T = [r'\begin{table}[t]',
         r'\caption{Engine calls per 2\,s run: mean / maximum / runs with more than two calls.}',
         r'\label{tab:queries}', r'\centering\scriptsize\setlength{\tabcolsep}{1pt}', b, r'\toprule',
         r'Method & ' + ' & '.join(t for _, t in sus) + r'\\', r'\midrule']
    for m in pr.TWO_QUERY + NEW:
        cells = []
        for s, _ in sus:
            v = nqs.get(f'{s}|{m}')
            cells.append(f"{v['mean']:.2f} / {v['max']} / {v['over2']}" if v else '--')
        T.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    T += [r'\bottomrule', e, r'\end{table}']
    (paper / 'tables/queries.tex').write_text('\n'.join(T) + '\n')


def fmorders_table(paper, fw, div):
    sus = [('idcon_hard', 'Hard'), ('idcon_hprd', 'HPRD'), ('idcon_hprd_x', 'HPRD-X'), ('idcon_cite', 'Cite'), ('idcon_ifc', 'IFC')]
    b, e = tab('l' + 'r' * len(sus))
    T = [r'\begin{table}[t]',
         r'\caption{Match-then-read under six search orders (2\,s): wrong first witnesses / runs whose first query returned one. '
         r'Bottom: divergent tasks by observation rule.}',
         r'\label{tab:fmorders}', r'\centering\scriptsize\setlength{\tabcolsep}{1pt}', b, r'\toprule',
         r'First witness of & ' + ' & '.join(t for _, t in sus) + r'\\', r'\midrule']
    for m in pr.TWO_QUERY:
        cells = []
        for s, _ in sus:
            v = fw.get(f'{s}|{m}', {})
            a = v.get('answered', 0)
            cells.append(f"{v.get('wrong', 0)}/{a}" if a else '--')
        T.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    T.append(r'\midrule')
    for scn, lab in (('spec_true', r'Divergent, own label'), ('spec_wrong', r'Divergent, other label')):
        cells = ['--']
        for s in ('idcon_hprd', 'idcon_hprd_x', 'idcon_cite'):
            d = div[s]
            cells.append(f"{d.get(scn + '|unknown', 0)}/{d.get(scn + '|tasks', 0)}")
        cells.append('--')
        T.append(lab + ' & ' + ' & '.join(cells) + r'\\')
    T += [r'\bottomrule', e, r'\end{table}']
    (paper / 'tables/fmorders.tex').write_text('\n'.join(T) + '\n')


def ifc_table(paper, summ, res):
    v = summ.get('ifc')
    if not v:
        return
    d = res['divergent']['idcon_ifc']
    fams = [('door_width', 'Door width'), ('fire_separation', 'Fire separation'), ('egress', 'Egress'), ('alarm_zone', 'Alarm zone')]
    b, e = tab('lrrrrrr')
    T = [r'\begin{table}[t]',
         r'\caption{IdCon-IFC by requirement: tasks, tasks with more than one identity, divergent (forced), tasks reaching $U$ (missing property), and labels \Sat/\Vio/\Unk/\Emp.}',
         r'\label{tab:ifc}', r'\centering\scriptsize\setlength{\tabcolsep}{1pt}', b, r'\toprule',
         r'Requirement & Tasks & $>$1 id. & Div.\ (forced) & Reach $U$ & Labels\\', r'\midrule']
    for scn, lab in fams:
        g = lambda k: d.get(f'{scn}|{k}', 0)
        T.append(f"{lab} & {g('tasks')} & {g('multi')} & {g('unknown')} ({g('forced')}) & {g('reachU')} & "
                 f"{g('SATISFIES')}/{g('VIOLATES')}/{g('UNKNOWN')}/{g('EMPTY')}\\\\")
    T += [r'\bottomrule', e, r'\end{table}']
    (paper / 'tables/ifc.tex').write_text('\n'.join(T) + '\n')
    # methods on IdCon-IFC (appendix)
    b, e = tab('lrrrr')
    T = [r'\begin{table}[t]', r'\caption{Methods on IdCon-IFC (one machine, 2\,s; 10\,s after a rerun). $^{\ast}$D3 matcher, as in Table~\ref{tab:single}.}',
         r'\label{tab:ifcmethods}', r'\centering\scriptsize\setlength{\tabcolsep}{1pt}', b, r'\toprule',
         f"Method ({v['lad_state']['runs']} tasks) & 2\\,s & PAR-2 & Net & 10\\,s\\\\", r'\midrule']
    for m in ORDER:
        x = v.get(m)
        if not x:
            continue
        T.append(f"{NAMES[m]} & {x['c2']} & {fmt(x['par2'])} & {fmt(x['par2netsym'])} & {x['c10'] if x['rerun'] else '--'}\\\\")
    mt = res['matcher'].get('ifc|percall|1')
    if mt:
        T.append(f"{SL} & {mt['c2']} & {fmt(mt['par2'])} & -- & {mt['c10']}\\\\")
    T += [r'\bottomrule', e, r'\end{table}']
    (paper / 'tables/ifcmethods.tex').write_text('\n'.join(T) + '\n')


def variance_table(paper, va):
    sus = [('idcon_hprd', 'HPRD'), ('idcon_hprd_x', 'HPRD-X'), ('idcon_cite', 'Cite')]
    b, e = tab('l' + 'r' * len(sus))
    T = [r'\begin{table}[t]', r'\caption{Run-to-run variation on one machine: PAR-2 (ms) of D2 / repeat 1 / repeat 2.}',
         r'\label{tab:variance}', r'\centering\scriptsize\setlength{\tabcolsep}{1pt}', b, r'\toprule',
         r'Method & ' + ' & '.join(t for _, t in sus) + r'\\', r'\midrule']
    for m in ('lad_state', 'whole_cp', 'sat_cadical'):
        cells = []
        for s, _ in sus:
            cells.append(' / '.join(fmt(va.get(f'{ph}|{s}|{m}', {}).get('par2')) for ph in ('D2', 'R1', 'R2')))
        T.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    T += [r'\bottomrule', e, r'\end{table}']
    (paper / 'tables/variance.tex').write_text('\n'.join(T) + '\n')


def hom_table(paper, hm):
    sus = [('idcon_hprd', 'HPRD'), ('idcon_hprd_x', 'HPRD-X'), ('idcon_cite', 'Cite'), ('idcon_ifc', 'IFC')]
    b, e = tab('l' + 'r' * len(sus))
    T = [r'\begin{table}[t]', r'\caption{Labels under homomorphic matching (GQL and SQL/PGQ default) that differ from the injective reference.}',
         r'\label{tab:hom}', r'\centering\scriptsize\setlength{\tabcolsep}{1pt}', b, r'\toprule',
         r' & ' + ' & '.join(t for _, t in sus) + r'\\', r'\midrule']
    rows = [('Assessed tasks', 'tasks'), ('Label changed', 'changed'), (r'\quad to \Unk', 'to_unknown'),
            (r'\quad from \Emp', 'from_empty'), ('Undecided (60\\,s)', 'undecided')]
    for lab, key in rows:
        T.append(lab + ' & ' + ' & '.join(str(hm.get(s, {}).get(key, 0)) for s, _ in sus) + r'\\')
    T += [r'\bottomrule', e, r'\end{table}']
    (paper / 'tables/hom.tex').write_text('\n'.join(T) + '\n')


def fullwidth(paper):
    """Make every table span the column (table) or the page (table*)."""
    def conv(text):
        if r'\begin{tabular*}' in text:
            return text
        text = re.sub(r'\\begin\{tabular\}\{(.*)\}\s*$', lambda m: r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}' + m.group(1) + '}',
                      text, flags=re.M)
        return text.replace(r'\end{tabular}', r'\end{tabular*}')
    for p in sorted((paper / 'tables').glob('*.tex')):
        if p.name == 'refs_fw.tex':
            continue
        t = p.read_text()
        n = conv(t)
        if n != t:
            p.write_text(n)
    src = pr.SHARED / 'tables/refs.tex'
    if src.exists():
        (paper / 'tables/refs_fw.tex').write_text(conv(src.read_text()))


if __name__ == '__main__':
    main(sys.argv[1])
