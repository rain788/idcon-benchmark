"""Analyses added for the revised PVLDB submission.

    python pvldb_revision.py <paper_dir>        (called by pvldb_analyses.py)

Inputs: the frozen stage records and references (as pvldb_analyses.py), the D2
single-machine rerun (results/pvldb/d2_*.jsonl, design_d2.json, amendments D2-A/B),
the D3 residency x propagation ablation (results/pvldb/ablation_runs.jsonl,
design_d3.json) and, when the task inputs are present, the witness replay of D2/D3
(results/pvldb/d2_replay.json, written here).

Writes <paper_dir>/results_macros_rev.tex and the tables
tables/single.tex (main results, one machine), tables/phases.tex (where unanswered
runs stop), tables/ablation.tex (D3), tables/strata_single.tex (IdCon-Hard strata,
one machine), tables/labels_single.tex (correct runs by reference label),
tables/errors_single.tex (runtime failures by kind), tables/negatives.tex (reference
provenance per suite), and results/pvldb/analyses_revision.json.
No frozen record is changed.
"""
import collections, glob, json, math, random, statistics, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import score_idcon as sc  # noqa: E402

ROOT = sc.ROOT
PV = ROOT / 'results/pvldb'
NAMES = {'lad_state': 'LAD', 'glasgow': 'Glasgow', 'glasgow_staged': 'Glasgow-staged',
         'whole_cp': 'CP-SAT', 'traditional_cp': 'Trad-CP', 'enum_glasgow': 'Enum-Glasgow',
         'enum_nx': 'Enum-VF2', 'asp_cautious': 'ASP-cautious', 'sat_cadical': 'SAT',
         'first_match': 'First-match'}
ORDER = list(NAMES)
SOUND = [m for m in ORDER if m != 'first_match']
TWO_QUERY = ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp', 'sat_cadical']
PASS_B = ['lad_state', 'glasgow_staged', 'whole_cp', 'sat_cadical']
S4 = [('hard', 'idcon_hard', 'Hard'), ('hprd', 'idcon_hprd', 'HPRD'),
      ('hprdx', 'idcon_hprd_x', 'HPRD-X'), ('cite', 'idcon_cite', 'Cite')]
P = {'hard': 'Hard', 'hardx': 'Hardx', 'hprd': 'Hprd', 'hprdx': 'Hprdx', 'cite': 'Cite'}
PEN = 4000.0
SHARED = next((d for d in (ROOT.parent / 'paper', ROOT.parent / '论文') if (d / 'tables').is_dir()), ROOT.parent / 'paper')
RETRY_STATS = {}
WRITE = {'json': True}


def jl(p):
    p = Path(p)
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def macro(name, value):
    return f'\\newcommand{{\\{name}}}{{{value}}}\n'


def fmt(x, d=0):
    return '--' if x is None else f'{x:,.{d}f}'


def pct(a, b, d=1):
    return '--' if not b else f'{100 * a / b:.{d}f}'


def write_table(path, lines):
    """Style the headings and group rules independently of the measured cells."""
    preamble, header = '\n'.join(lines).split(r'\toprule' + '\n', 1)
    header, body = header.split(r'\midrule', 1)
    headings = []
    for line in header.splitlines():
        if r'\multicolumn' in line:
            line = line.replace('}{c}{', r'}{c}{\bfseries ')
        elif line.endswith(r'\\'):
            cells = line[:-2].split(' & ')
            line = ' & '.join(r'\bfseries\boldmath ' + c if c else '' for c in cells) + r'\\'
        headings.append(line)
    # Retain booktabs' stronger rule below the headers and lighter rules between groups.
    body = body.replace(r'\midrule', r'\midrule[.25pt]')
    text = preamble + r'\toprule' + '\n' + '\n'.join(headings) + '\n' + r'\midrule' + body
    path.write_text(text + '\n', encoding='utf8')


# ------------------------------------------------------------------ references
def references():
    refs, man = {}, {}
    for _, study, _ in S4 + [('hardx', 'idcon_hard_x', 'Hard-X')]:
        _, r, m = sc.score(study)
        for t in r:
            r[t]['suite'] = study
        refs.update(r); man.update({t: dict(v, suite=study) for t, v in m.items()})
    return refs, man


def host_key(rec):
    if rec['suite'] == 'idcon_hard':
        return rec['group_id']
    if rec['suite'] == 'idcon_cite':
        return rec['family']
    return 'hprd'


# ------------------------------------------------------------------ D2
def d2_load(refs, man):
    A = [r for p in sorted(PV.glob('d2_runs.A.w*.jsonl')) for r in jl(p)]
    B = [r for p in sorted(PV.glob('d2_runs.B.w*.jsonl')) for r in jl(p)]
    # Amendment D2-D: a run that failed (runtime_error) was retried once in a fresh driver;
    # the retry replaces it unless it failed again.
    retry = {(r['phase'], r['task_id'], r['method']): r for r in jl(PV / 'd2_retry.jsonl')}
    RETRY_STATS.update(failed=sum(r['reason'] == 'runtime_error' for r in A + B), retried=len(retry),
                       recovered=sum(r['reason'] != 'runtime_error' for r in retry.values()))
    def merge(rows, ph):
        out = []
        for r in rows:
            k = (ph, r['task_id'], r['method'])
            if r['reason'] == 'runtime_error' and k in retry and retry[k]['reason'] != 'runtime_error':
                r = dict(retry[k])
            out.append(r)
        return out
    A, B = merge(A, 'A'), merge(B, 'B')
    probes = [r for p in sorted(PV.glob('d2_probe.w*.jsonl')) for r in jl(p)]
    per_query = {}
    for r in probes:
        q = statistics.median(v['queries'] for v in r['reps']) or 1
        per_query[(r['host'], r['method'])] = r['median'] / q
    b = {(r['task_id'], r['method']): r for r in B}
    runs = []
    for r in A:
        ref = refs[r['task_id']]
        if not ref['complete']:
            continue
        rec = man[r['task_id']]
        hk = host_key(rec)
        pq = per_query.get((hk, r['method']))
        rb = b.get((r['task_id'], r['method']))
        best = r if r['outcome'] != 'NO_ANSWER' else (rb if rb and rb['outcome'] != 'NO_ANSWER' else None)
        nq = len(best['queries'] or []) if best else 0
        net = None
        if best is not None:   # methods without a two-query interface: no fixed cost separated
            net = max(0.0, best['seconds'] - nq * pq) if pq is not None else best['seconds']
        c2 = r['outcome'] == ref['label']
        c10 = c2 or bool(rb and rb['outcome'] == ref['label'])
        cn = bool(best and best['outcome'] == ref['label'] and net is not None and net <= 2.0)
        runs.append(dict(task_id=r['task_id'], group_id=r['group_id'], suite=r['suite'], method=r['method'],
                         scenario=r['scenario'], entities=rec['entities'], variant=rec['variant'],
                         family=rec['family'], host=hk, reference=ref['label'], outcome=r['outcome'],
                         certified=r['certified'], seconds=r['seconds'], c2=c2, c10=c10,
                         rerun=rb is not None, net=net, cnet=cn,
                         wrong=r['outcome'] not in ('NO_ANSWER', ref['label']),
                         cert_wrong=r['certified'] and r['outcome'] not in ('NO_ANSWER', ref['label']),
                         par2=1000 * r['seconds'] if c2 else PEN,
                         par2net=1000 * net if cn else PEN,
                         stop=r['stop'] if r['reason'] != 'runtime_error' else None,
                         stopB=rb['stop'] if rb and rb['reason'] != 'runtime_error' else None,
                         reason=r['reason'], detail=r.get('detail') or '',
                         reasonB=rb['reason'] if rb else None, detailB=(rb or {}).get('detail') or ''))
    return runs, A, B, per_query


def anc_mean(rows, key):
    g = collections.defaultdict(list)
    for r in rows:
        g[r['group_id']].append(r[key])
    return statistics.mean(statistics.mean(v) for v in g.values()) if g else None


def summary(runs, subset):
    out = {}
    for m in ORDER:
        v = [r for r in runs if r['method'] == m and subset(r)]
        if not v:
            continue
        out[m] = dict(runs=len(v), c2=sum(r['c2'] for r in v), c10=sum(r['c10'] for r in v),
                      cnet=sum(r['cnet'] for r in v), wrong=sum(r['wrong'] for r in v),
                      cert_wrong=sum(r['cert_wrong'] for r in v), par2=anc_mean(v, 'par2'),
                      par2net=anc_mean(v, 'par2net') if m in TWO_QUERY + ['first_match'] else None,
                      rerun=m in PASS_B)
    return out


def bootstrap(runs, a, b, key='par2', draws=10000, seed=1):
    da = collections.defaultdict(list); db = collections.defaultdict(list); fam = {}
    for r in runs:
        if r['method'] == a:
            da[r['group_id']].append(r[key]); fam[r['group_id']] = r['family']
        elif r['method'] == b:
            db[r['group_id']].append(r[key])
    ids = sorted(set(da) & set(db))
    delta = {g: statistics.mean(da[g]) - statistics.mean(db[g]) for g in ids}
    by = collections.defaultdict(list)
    for g in ids:
        by[fam[g]].append(g)
    rng = random.Random(seed); s = []
    for _ in range(draws):
        s.append(statistics.mean(delta[rng.choice(v)] for k, v in sorted(by.items()) for _ in v))
    s.sort()
    return s[int(.025 * draws)], s[int(.975 * draws) - 1]


def vbs_unsolved(runs, subset, key):
    tasks = {r['task_id'] for r in runs if subset(r)}
    solved = {r['task_id'] for r in runs if subset(r) and r['method'] in SOUND and r[key]}
    return len(tasks - solved), len(tasks)


def errors_by_kind(rows):
    """Runtime failures of solver processes on the D2 machine.  A process killed by a
    signal (exit -7 SIGBUS, -9 SIGKILL, -11 SIGSEGV) or an adapter error with an empty
    or truncated solver output: on this 3.9 GB VM without swap the diagnosed cause is
    memory exhaustion (Amendment D2-B)."""
    out = collections.Counter()
    for r in rows:
        if r.get('reason') != 'runtime_error':
            continue
        d = r.get('detail') or ''
        kind = 'signal' if any(f'code -{k}' in d or f'exit code -{k}' in d for k in (7, 9, 11)) else 'failure'
        out[(r['method'], kind)] += 1
    return out


def replay_d2(runs_raw, man):
    """Replay every D2 witness against the released input (only where inputs exist)."""
    saved = PV / 'd2_replay.json'
    rec0 = man[runs_raw[0]['task_id']] if runs_raw else None
    if rec0 is None or not (ROOT / rec0['identity_file']).exists():
        return json.loads(saved.read_text()) if saved.exists() else None
    total = sum(len(r.get('mappings') or []) for r in runs_raw)
    if saved.exists() and json.loads(saved.read_text()).get('witnesses') == total:
        return json.loads(saved.read_text())   # already replayed (python pvldb_revision.py --replay to redo)
    from witness_check import replay_identity
    cache, ok, bad = {}, 0, []
    for r in sorted(runs_raw, key=lambda r: man[r['task_id']]['identity_file']):
        for y in r.get('mappings') or []:
            rec = man[r['task_id']]
            if rec['identity_file'] not in cache:
                cache.clear()
                cache[rec['identity_file']] = json.loads((ROOT / rec['identity_file']).read_text())
            if replay_identity(cache[rec['identity_file']], y):
                ok += 1
            else:
                bad.append((r['task_id'], r['method']))
    res = dict(witnesses=ok + len(bad), replayed=ok, failed=len(bad), failures=bad[:20])
    if WRITE['json']:
        saved.write_text(json.dumps(res, indent=1))
    return res


# ------------------------------------------------------------------ D3
def d3(refs):
    rows = jl(PV / 'ablation_runs.jsonl')
    if not rows:
        return None
    res = {}
    for host in sorted({r['host'] for r in rows}):
        for mode in ('percall', 'resident'):
            for prop in (0, 1):
                v = [r for r in rows if r['host'] == host and r['mode'] == mode and r['prop'] == prop]
                if not v:
                    continue
                ok = lambda r, b: r['outcome'] == refs[r['task_id']]['label'] and r['total'] <= b
                ans = [r for r in v if r['outcome'] != 'NO_ANSWER']
                q = [x for r in v for x in r['queries'] if 'total_us' in x]
                un = [r for r in v if r['outcome'] == 'NO_ANSWER']
                done = lambda r: sum(x.get('status') in ('SAT', 'UNSAT') for x in r['queries'])
                res[f'{host}|{mode}|{prop}'] = dict(
                    runs=len(v), c2=sum(ok(r, 2.0) for r in v), c10=sum(ok(r, 10.0) for r in v),
                    wrong=sum(r['outcome'] != refs[r['task_id']]['label'] for r in ans),
                    replay_fail=sum(not all(r['replay']) for r in v),
                    witnesses=sum(len(r['replay']) for r in v),
                    query_ms=statistics.median(x['roundtrip'] * 1000 for x in q) if q else None,
                    load_ms=statistics.median(x['load_us'] / 1000 for x in q) if q else None,
                    filter_ms=statistics.median(x['filter_us'] / 1000 for x in q) if q else None,
                    cand=statistics.median(x['candidates'] for x in q) if q else None,
                    par2=anc_mean([dict(group_id=r['group_id'], p=1000 * r['total'] if ok(r, 2.0) else PEN) for r in v], 'p'),
                    par10s=anc_mean([dict(group_id=r['group_id'], p=1000 * r['total'] if ok(r, 10.0) else 20000.0) for r in v], 'p'),
                    unans=len(un), unans_exist=sum(done(r) == 0 for r in un), unans_cex=sum(done(r) > 0 for r in un),
                    host_load_ms=statistics.median(r['host_load'] * 1000 for r in v if 'host_load' in r)
                    if any('host_load' in r for r in v) else None)
    return res


# ------------------------------------------------------------------ frozen-record analyses
def negatives(refs):
    idc = {}
    for p in sorted((ROOT / 'results/revision_r2').glob('idcheck.w*.jsonl')):
        for r in jl(p):
            idc[r['task_id']] = r
    out = {}
    for tag, study in (('hard', 'idcon_hard'), ('hardx', 'idcon_hard_x'), ('hprd', 'idcon_hprd'),
                       ('hprdx', 'idcon_hprd_x'), ('cite', 'idcon_cite')):
        c = collections.Counter()
        for t, r in refs.items():
            if r['suite'] != study or not r['complete']:
                continue
            c['tasks'] += 1
            negs = [k for k, v in r['states'].items() if v['status'] == 'UNSAT' and v['engine'] != 'predicate_range']
            single = [k for k in negs if not (r['states'][k].get('corroborated') or r['states'][k].get('corroborated_r1'))]
            drat = [k for k in negs if t in idc and idc[t]['states'].get(k, {}).get('how') == 'drat_verified']
            c['neg'] += len(negs); c['conf'] += len(negs) - len(single); c['drat'] += len(drat)
            if t in idc:
                c['checked'] += 1
            if single:
                c['tasks_single'] += 1
                if not all(k in drat for k in single):
                    c['tasks_single_open'] += 1
        out[tag] = dict(c)
    hh = hprdh_refs(); c = collections.Counter()
    for t, r in hh.items():
        if not r['complete']:
            continue
        c['tasks'] += 1
        negs = [k for k, v in r['states'].items() if v['status'] == 'UNSAT' and v['engine'] != 'predicate_range']
        single = [k for k in negs if not (r['states'][k].get('corroborated') or r['states'][k].get('corroborated_r1'))]
        c['neg'] += len(negs); c['conf'] += len(negs) - len(single)
        if single:
            c['tasks_single'] += 1; c['tasks_single_open'] += 1
    out['hprdh'] = dict(c)
    out['drat_total'] = sum(v.get('how') == 'drat_verified' for r in idc.values() for v in r['states'].values())
    out['checked_total'] = len(idc)
    return out


def cite_vbs_per_repeat():
    rows, refs, _ = sc.score('idcon_cite')
    ass = {t for t, r in refs.items() if r['complete']}
    res = []
    for rep in (0, 1):
        solved = {r['task_id'] for r in rows if r['repeat'] == rep and r['correct'] and r['method'] in SOUND}
        res.append(len(ass - solved))
    return res


def frozen_errors():
    """Runtime errors in the frozen stage records, split into processes killed by a signal
    (out of memory) and other failures."""
    out = {}
    for tag, study in (('hard', 'idcon_hard'), ('hprd', 'idcon_hprd'), ('hprdx', 'idcon_hprd_x'),
                       ('hardx', 'idcon_hard_x'), ('cite', 'idcon_cite')):
        c = collections.Counter(); n = collections.Counter()
        for p in sorted((ROOT / 'results' / study).glob('predictions*.jsonl')):
            for r in jl(p):
                if r['method'] in ('eg_icaf', 'lad_sv_early'):
                    continue
                n[r['method']] += 1
                if r.get('reason') == 'runtime_error':
                    d = r.get('detail') or ''
                    sig = any(f'-{k}' in d for k in (9, 7, 11)) or 'MemoryError' in d or 'Killed' in d
                    c[(r['method'], 'signal' if sig else 'other')] += 1
        out[tag] = dict(errors={f'{m}|{k}': v for (m, k), v in c.items()}, runs=dict(n))
    return out


def task_space_multiplicity():
    """Multiplicity on the IdCon task identity space (checked roles free, other roles
    restricted to their label): Glasgow counts of stage 2 and, when computed on a
    machine with the query files, the orbits under automorphisms that preserve the
    label of every unchecked role and map checked roles to checked roles."""
    counts = jl(ROOT / 'results/revision_r1/hprd_embedding_counts.jsonl')
    orb = {}
    p = PV / 'task_space_orbits.json'
    if p.exists():
        orb = json.loads(p.read_text())
    out = {}
    for suite in ('idcon_hprd', 'idcon_hprd_x'):
        rows = [r for r in counts if r['suite'] == suite]
        out[suite] = dict(queries=len(rows),
                          full_multi=sum((r['full_labels']['count'] or 0) > 1 for r in rows),
                          space_multi=sum((r['idcon_space']['count'] or 0) > 1 for r in rows),
                          space_incomplete=sum(not r['idcon_space']['complete'] for r in rows),
                          space_orbit_multi=orb.get(suite, {}).get('more_than_one_orbit'),
                          space_aut_nontrivial=orb.get(suite, {}).get('nontrivial_aut'))
    return out


# ------------------------------------------------------------------ main
def main(paper, write_json=True):
    paper = Path(paper); (paper / 'tables').mkdir(parents=True, exist_ok=True)
    WRITE['json'] = write_json
    refs, man = references()
    res = dict(negatives=negatives(refs), cite_vbs_per_repeat=cite_vbs_per_repeat(),
               frozen_errors=frozen_errors(), multiplicity=task_space_multiplicity())
    M = ''
    neg = res['negatives']
    for tag in ('hard', 'hardx', 'hprd', 'hprdx', 'cite'):
        n = neg[tag]
        for k, K in (('neg', 'Neg'), ('conf', 'Conf'), ('drat', 'Drat'), ('tasks_single', 'SingleTasks'),
                     ('tasks_single_open', 'SingleOpen'), ('tasks', 'Tasks')):
            M += macro(f'ref{P[tag]}{K}', f"{n.get(k, 0):,}")
    tot = lambda k: sum(neg[t].get(k, 0) for t in ('hard', 'hardx', 'hprd', 'hprdx', 'cite'))
    M += macro('refNegTotal', f"{tot('neg'):,}") + macro('refConfTotal', f"{tot('conf'):,}")
    M += macro('refSingleOpenTotal', tot('tasks_single_open')) + macro('refDratTotal', neg['drat_total'])
    M += macro('refCheckedTotal', neg['checked_total'])
    M += macro('citeVbsRepZero', res['cite_vbs_per_repeat'][0]) + macro('citeVbsRepOne', res['cite_vbs_per_repeat'][1])
    mu = res['multiplicity']
    for s, K in (('idcon_hprd', 'hprd'), ('idcon_hprd_x', 'hprdx')):
        M += macro(f'{K}SpaceMulti', mu[s]['space_multi']) + macro(f'{K}SpaceIncomplete', mu[s]['space_incomplete'])
        M += macro(f'{K}SpaceOrbitMulti', '--' if mu[s]['space_orbit_multi'] is None else mu[s]['space_orbit_multi'])
    # frozen error split
    fe = res['frozen_errors']
    M += macro('frozenSignalTotal', sum(v for t in fe.values() for k, v in t['errors'].items() if k.endswith('|signal')))
    M += macro('frozenOtherTotal', sum(v for t in fe.values() for k, v in t['errors'].items() if k.endswith('|other')))
    # ---- negatives table (provenance per suite)
    T = [r'\begin{table}[t]',
         r'\caption{Provenance of non-trivial negative reference states: confirmed by a second engine or re-derived with a DRAT proof; tasks whose negative rests on one engine (open: no DRAT proof).}',
         r'\label{tab:negatives}', r'\centering\footnotesize', r'\setlength{\tabcolsep}{3pt}',
         r'\begin{tabular}{lrrrrr}', r'\toprule', r' & Hard & Hard-X & HPRD & HPRD-X & Cite\\', r'\midrule']
    for k, lab in (('neg', 'Non-trivial negatives'), ('conf', '\\quad second engine'), ('drat', '\\quad DRAT proof'),
                   ('tasks_single', 'Single-engine tasks'), ('tasks_single_open', '\\quad open')):
        T.append(lab + ' & ' + ' & '.join(f"{neg[t].get(k, 0)}" for t in ('hard', 'hardx', 'hprd', 'hprdx', 'cite')) + r'\\')
    T.append('Assessed tasks & ' + ' & '.join(f"{neg[t].get('tasks', 0)}" for t in ('hard', 'hardx', 'hprd', 'hprdx', 'cite')) + r'\\')
    T += [r'\bottomrule', r'\end{tabular}', r'\end{table}']
    (paper / 'tables/negatives.tex').write_text('\n'.join(T) + '\n')
    suites_table(paper, neg)
    frozen_table(paper)
    hx = hardx_block(); res['hardx'] = hx
    hardx_table(paper, hx, res['frozen_errors'])
    M += macro('hardxVbsTwo', hx['vbs'][0]) + macro('hardxVbsTen', hx['vbs'][1]) + macro('hardxVbsSixty', hx['vbs'][2])
    for m, mk in (('lad_state', 'Lad'), ('glasgow_staged', 'Gs'), ('sat_cadical', 'Sat'), ('whole_cp', 'Cpsat')):
        for k, K in (('two', 'Two'), ('ten', 'Ten'), ('sixty', 'Sixty')):
            M += macro(f'hx{mk}{K}', fmt(hx['cum'][m][k]))
    # ---- D2
    runs, A, B, per_query = d2_load(refs, man)
    res['d2_rows'] = dict(A=len(A), B=len(B), assessed=len(runs)); res['d2_retry'] = dict(RETRY_STATS)
    if runs:
        core = json.loads((PV / 'search_required_core.json').read_text())
        decided = set(core['idcon_hard']['table_decided'])
        subsets = {'hardcore': lambda r: r['suite'] == 'idcon_hard' and r['task_id'] not in decided,
                   'hard': lambda r: r['suite'] == 'idcon_hard',
                   'hprd': lambda r: r['suite'] == 'idcon_hprd', 'hprdx': lambda r: r['suite'] == 'idcon_hprd_x',
                   'cite': lambda r: r['suite'] == 'idcon_cite',
                   'cora': lambda r: r['host'] == 'cite_cora', 'pubmed': lambda r: r['host'] == 'cite_pubmed'}
        summ = {k: summary(runs, f) for k, f in subsets.items()}
        res['d2'] = summ
        res['d2_vbs'] = {k: dict(two=vbs_unsolved(runs, f, 'c2'), ten=vbs_unsolved(runs, f, 'c10'),
                                 net=vbs_unsolved(runs, f, 'cnet')) for k, f in subsets.items()}
        res['d2_cert_wrong'] = sum(r['cert_wrong'] for r in runs)
        res['d2_replay'] = replay_d2(A + B, man)
        res['d2_probe'] = {f'{h}|{m}': v for (h, m), v in per_query.items()}
        # phases (two-query methods + first match), pass A (2 s) and pass B (10 s)
        ph = collections.defaultdict(collections.Counter)
        for r in runs:
            if r['stop']:
                ph[(r['suite'], r['method'], '2')][r['stop']] += 1
            if r['stopB']:
                ph[(r['suite'], r['method'], '10')][r['stopB']] += 1
        res['d2_phases'] = {'|'.join(k): dict(v) for k, v in ph.items()}
        # errors
        er = errors_by_kind([dict(method=x['method'], reason=x['reason'], detail=x.get('detail')) for x in A + B])
        res['d2_errors'] = {f'{m}|{k}': v for (m, k), v in er.items()}
        # strata on IdCon-Hard (one machine)
        strata = {}
        for ent in (2048, 4096, 8192):
            for var in ('plain', 'constrained'):
                v = [r for r in runs if r['suite'] == 'idcon_hard' and r['entities'] == ent and r['variant'] == var]
                par = {m: anc_mean([r for r in v if r['method'] == m], 'par2') for m in SOUND}
                par = {m: x for m, x in par.items() if x is not None}
                rank = sorted(par, key=lambda m: par[m])
                lo, hi = bootstrap(v, rank[0], rank[1])
                strata[f'{ent}|{var}'] = dict(par=par,
                                              best=rank[0], second=rank[1], ci=[lo, hi],
                                              fm=anc_mean([r for r in v if r['method'] == 'first_match'], 'par2'))
        res['d2_strata'] = strata
        # labels
        lab = collections.defaultdict(collections.Counter); labn = collections.Counter()
        for r in runs:
            if r['suite'] in ('idcon_hard', 'idcon_cite'):
                if r['method'] == 'lad_state':
                    labn[(r['suite'], r['reference'])] += 1
                lab[(r['suite'], r['method'])][r['reference']] += r['c10'] if r['method'] in PASS_B else r['c2']
        res['d2_labels'] = {'|'.join(k): dict(v) for k, v in lab.items()}
        res['d2_label_n'] = {'|'.join(k): v for k, v in labn.items()}
        M += d2_macros(res, summ, per_query)
        d2_tables(paper, res, summ)
        errors_table(paper, res['frozen_errors'], res['d2_errors'], collections.Counter(x['method'] for x in A + B))
    # ---- D3
    ab = d3(refs)
    res['d3'] = ab
    if ab:
        M += d3_macros(ab)
        d3_table(paper, ab)
    if write_json:
        (PV / 'analyses_revision.json').write_text(json.dumps(res, indent=1, sort_keys=True, default=str))
    (paper / 'results_macros_rev.tex').write_text(M)
    print('REVISION ANALYSES WRITTEN', paper)


def d2_macros(res, summ, per_query):
    M = ''
    K = {'hardcore': 'HardCore', 'hard': 'Hard', 'hprd': 'Hprd', 'hprdx': 'Hprdx', 'cite': 'Cite', 'cora': 'Cora', 'pubmed': 'Pubmed'}
    MK = {'lad_state': 'Lad', 'glasgow': 'Gl', 'glasgow_staged': 'Gs', 'whole_cp': 'Cpsat', 'traditional_cp': 'Trad',
          'enum_glasgow': 'Eg', 'enum_nx': 'Evf', 'asp_cautious': 'Asp', 'sat_cadical': 'Sat', 'first_match': 'Fm'}
    for s, sk in K.items():
        for m, mk in MK.items():
            v = summ[s].get(m)
            if not v:
                continue
            M += macro(f'sm{sk}{mk}Two', v['c2']) + macro(f'sm{sk}{mk}Ten', v['c10'] if v['rerun'] else '--')
            M += macro(f'sm{sk}{mk}Net', v['cnet']) + macro(f'sm{sk}{mk}Par', fmt(v['par2']))
            M += macro(f'sm{sk}{mk}ParNet', fmt(v['par2net'])) + macro(f'sm{sk}{mk}Runs', v['runs'])
            M += macro(f'sm{sk}{mk}Wrong', v['wrong'])
        sound = {m: v for m, v in summ[s].items() if m in SOUND}
        best = min(sound, key=lambda m: sound[m]['par2'])
        bestn = min((m for m in sound if sound[m]['par2net'] is not None), key=lambda m: sound[m]['par2net'])
        M += macro(f'sm{sk}Best', NAMES[best]) + macro(f'sm{sk}BestNet', NAMES[bestn])
        vb = res['d2_vbs'][s]
        M += macro(f'sm{sk}VbsTwo', vb['two'][0]) + macro(f'sm{sk}VbsTen', vb['ten'][0]) + macro(f'sm{sk}VbsNet', vb['net'][0])
        M += macro(f'sm{sk}Tasks', vb['two'][1])
    M += macro('smCertWrong', res['d2_cert_wrong'])
    M += macro('smFailFirst', RETRY_STATS.get('failed', 0)) + macro('smFailRecovered', RETRY_STATS.get('recovered', 0))
    M += macro('smFailLeft', RETRY_STATS.get('failed', 0) - RETRY_STATS.get('recovered', 0))
    rp = res.get('d2_replay') or {}
    M += macro('smWitnesses', f"{rp.get('witnesses', 0):,}") + macro('smReplayFail', rp.get('failed', '--'))
    M += macro('smRunsA', f"{res['d2_rows']['A']:,}") + macro('smRunsB', f"{res['d2_rows']['B']:,}")
    # probes (ms per query)
    for h, hk in (('cite_cora', 'Cora'), ('cite_pubmed', 'Pubmed'), ('hprd', 'Hprd')):
        for m, mk in MK.items():
            if (h, m) in per_query:
                M += macro(f'pr{hk}{mk}', fmt(1000 * per_query[(h, m)]))
    for ent in (2048, 8192):
        for m, mk in MK.items():
            v = [per_query[(h, mm)] for (h, mm) in per_query if mm == m and f'_n{ent}_' in h]
            if v:
                M += macro(f"prHard{ {2048: 'Small', 8192: 'Large'}[ent]}{mk}", fmt(1000 * statistics.median(v)))
    # phases totals over suites
    ph = res['d2_phases']
    for m, mk in MK.items():
        for b in ('2', '10'):
            c = collections.Counter()
            for k, v in ph.items():
                s, mm, bb = k.split('|')
                if mm == m and bb == b:
                    c.update(v)
            for st in ('setup', 'existence', 'counterexample', 'after'):
                M += macro(f'ph{mk}{"Two" if b == "2" else "Ten"}{st.capitalize()}', c.get(st, 0))
    er = res['d2_errors']
    M += macro('smErrSignal', sum(v for k, v in er.items() if k.endswith('|signal')))
    M += macro('smErrOther', sum(v for k, v in er.items() if k.endswith('|failure')))
    return M


def d2_tables(paper, res, summ):
    cols = [('hardcore', 'IdCon-Hard core'), ('hprd', 'IdCon-HPRD'), ('hprdx', 'IdCon-HPRD-X'), ('cite', 'IdCon-Cite')]
    T = [r'\begin{table*}[t]',
         r'\caption{Main results on one machine (D2: every method, one run per task, one process at a time on a dedicated 2-vCPU, 3.9\,GB VM). '
         r'IdCon-Hard is restricted to its search-required core (tasks whose label the observation tables do not decide; full suite in Table~\ref{tab:frozen}). '
         r'2\,s: correct runs within the 2\,s end-to-end budget; PAR-2: ancestor-equal, ms, 4\,s for an unanswered or wrong run. '
         r'Net: the same with the per-call fixed cost removed (end-to-end time minus queries issued $\times$ the cost of one query on a one-role pattern over the same host, measured on this machine); '
         r'for methods without a two-query interface (enumeration, ASP) no fixed cost is separated (--). '
         r'10\,s: correct within 10\,s (pass B reran unanswered runs of the four methods shown). Best certified PAR-2 per column in bold. '
         r'No certified answer contradicts a reference; first-match answers are uncertified and its wrong runs are counted as unanswered here.}',
         r'\label{tab:single}', r'\centering\footnotesize\setlength{\tabcolsep}{2.8pt}',
         r'\begin{tabular}{l' + ' rrrr' * 4 + '}', r'\toprule',
         ' & ' + ' & '.join(f"\\multicolumn{{4}}{{c}}{{{t} ({summ[k]['lad_state']['runs']})}}" for k, t in cols) + r'\\',
         ''.join(f'\\cmidrule(lr){{{2 + 4 * i}-{5 + 4 * i}}}' for i in range(4)),
         'Method' + ' & 2\\,s & PAR-2 & Net & 10\\,s' * 4 + r'\\', r'\midrule']
    for m in ORDER:
        if m == 'first_match':
            T.append(r'\midrule')
        cells = []
        for k, _ in cols:
            v = summ[k].get(m)
            sound = {mm: x for mm, x in summ[k].items() if mm in SOUND}
            b1 = min(sound, key=lambda mm: sound[mm]['par2'])
            bn = min((mm for mm in sound if sound[mm]['par2net'] is not None), key=lambda mm: sound[mm]['par2net'])
            p = fmt(v['par2']); pn = fmt(v['par2net'])
            if m == b1:
                p = f'\\textbf{{{p}}}'
            if m == bn and v['par2net'] is not None:
                pn = f'\\textbf{{{pn}}}'
            cells += [str(v['c2']), p, pn, str(v['c10']) if v['rerun'] else '--']
        T.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    T.append(r'\midrule')
    vb = res['d2_vbs']
    T.append('VBS unanswered' + ''.join(f" & {vb[k]['two'][0]} & -- & {vb[k]['net'][0]} & {vb[k]['ten'][0]}" for k, _ in cols) + r'\\')
    T += [r'\bottomrule', r'\end{tabular}', r'\end{table*}']
    (paper / 'tables/single.tex').write_text('\n'.join(T) + '\n')
    # phases table
    ph = res['d2_phases']
    sus = [('idcon_hard', 'Hard'), ('idcon_hprd', 'HPRD'), ('idcon_hprd_x', 'HPRD-X'), ('idcon_cite', 'Cite')]
    T = [r'\begin{table}[t]',
         r'\caption{Where unanswered runs stop (D2, one machine). For each two-query method: unanswered runs at 2\,s split into '
         r'set-up before the first query (encoding), existence query, and counterexample query (E/C; set-up runs are added to E and counted in brackets); '
         r'for the four methods rerun at 10\,s, the same split of the runs still unanswered at 10\,s.}',
         r'\label{tab:phases}', r'\centering\footnotesize\setlength{\tabcolsep}{2.4pt}',
         r'\begin{tabular}{ll' + 'r' * len(sus) + '}', r'\toprule', r'Method & Budget & ' + ' & '.join(t for _, t in sus) + r'\\', r'\midrule']
    for m in TWO_QUERY:
        for b in ('2', '10'):
            if b == '10' and m not in PASS_B:
                continue
            cells = []
            for s, _ in sus:
                c = ph.get(f'{s}|{m}|{b}', {})
                e = c.get('existence', 0) + c.get('setup', 0); x = c.get('counterexample', 0) + c.get('after', 0)
                su = c.get('setup', 0)
                cells.append(f'{e}/{x}' + (f' ({su})' if su else ''))
            T.append((NAMES[m] if b == '2' else '') + f' & {b}\\,s & ' + ' & '.join(cells) + r'\\')
    T += [r'\bottomrule', r'\end{tabular}', r'\end{table}']
    (paper / 'tables/phases.tex').write_text('\n'.join(T) + '\n')
    # strata (appendix)
    st = res['d2_strata']
    keys = [f'{e}|{v}' for v in ('plain', 'constrained') for e in (2048, 4096, 8192)]
    head = ['2k plain', '4k plain', '8k plain', '2k constr.', '4k constr.', '8k constr.']
    T = [r'\begin{table*}[t]',
         r'\caption{IdCon-Hard by stratum (D2), PAR-2 (ms). Bold: best; last row: 95\% ancestor-bootstrap interval of best minus runner-up ($^{\circ}$: includes 0).}',
         r'\label{tab:strata-hard}', r'\centering\scriptsize\setlength{\tabcolsep}{2.5pt}',
         r'\begin{tabular}{lrrrrrr}', r'\toprule', 'Method & ' + ' & '.join(head) + r'\\', r'\midrule']
    for m in ORDER:
        if m == 'first_match':
            T.append(r'\midrule')
        cells = []
        for k in keys:
            val = st[k]['fm'] if m == 'first_match' else st[k]['par'].get(m)
            c = fmt(val)
            if m == st[k]['best']:
                c = f'\\textbf{{{c}}}'
            cells.append(c)
        T.append(NAMES[m] + ' & ' + ' & '.join(cells) + r'\\')
    T.append(r'\midrule')
    T.append('Best vs.\\ 2nd, 95\\% CI & ' + ' & '.join(
        f"[{st[k]['ci'][0]:,.0f}, {st[k]['ci'][1]:,.0f}]" + ('$^{\\circ}$' if st[k]['ci'][0] <= 0 <= st[k]['ci'][1] else '')
        for k in keys) + r'\\')
    T += [r'\bottomrule', r'\end{tabular}', r'\end{table*}']
    (paper / 'tables/strata_single.tex').write_text('\n'.join(T) + '\n')
    # labels (Hard full, Cite)
    lab, labn = res['d2_labels'], res['d2_label_n']
    L = ['SATISFIES', 'VIOLATES', 'UNKNOWN', 'EMPTY']
    T = [r'\begin{table}[t]',
         r'\caption{Correct runs by reference label (D2; tasks in brackets); within 10\,s for methods marked $^{10}$, else 2\,s.}',
         r'\label{tab:labels}', r'\centering\footnotesize\setlength{\tabcolsep}{2.4pt}',
         r'\begin{tabular}{lrrrr rrr}', r'\toprule',
         r' & \multicolumn{4}{c}{IdCon-Hard} & \multicolumn{3}{c}{IdCon-Cite}\\', r'\cmidrule(lr){2-5}\cmidrule(lr){6-8}',
         'Method & ' + ' & '.join(f"{l[0]} ({labn.get('idcon_hard|' + l, 0)})" for l in L) + ' & '
         + ' & '.join(f"{l[0]} ({labn.get('idcon_cite|' + l, 0)})" for l in L[:3]) + r'\\', r'\midrule']
    for m in ORDER:
        if m == 'first_match':
            T.append(r'\midrule')
        a = lab.get(f'idcon_hard|{m}', {}); c = lab.get(f'idcon_cite|{m}', {})
        T.append(NAMES[m] + ('$^{10}$' if m in PASS_B else '') + ' & ' + ' & '.join(str(a.get(l, 0)) for l in L) + ' & '
                 + ' & '.join(str(c.get(l, 0)) for l in L[:3]) + r'\\')
    T += [r'\bottomrule', r'\end{tabular}', r'\end{table}']
    (paper / 'tables/labels_single.tex').write_text('\n'.join(T) + '\n')


def d3_macros(ab):
    M = ''
    H = {'cite_cora': 'Cora', 'cite_pubmed': 'Pubmed', 'hprd': 'Hprd'}
    for k, v in ab.items():
        host, mode, prop = k.split('|')
        if host not in H:
            continue
        key = f"ab{H[host]}{'Res' if mode == 'resident' else 'Call'}{'Prop' if prop == '1' else 'Plain'}"
        M += macro(key + 'Two', v['c2']) + macro(key + 'Ten', v['c10']) + macro(key + 'Par', fmt(v['par2']))
        M += macro(key + 'Query', fmt(v['query_ms'], 1)) + macro(key + 'Unans', v['unans'])
        M += macro(key + 'UnansExist', v['unans_exist']) + macro(key + 'UnansCex', v['unans_cex'])
        M += macro(key + 'Load', fmt(v['load_ms'], 0)) + macro(key + 'Runs', v['runs'])
    M += macro('abWrong', sum(v['wrong'] for v in ab.values()))
    M += macro('abWitnesses', f"{sum(v['witnesses'] for v in ab.values()):,}")
    M += macro('abReplayFail', sum(v['replay_fail'] for v in ab.values()))
    M += macro('abRuns', f"{sum(v['runs'] for v in ab.values()):,}")
    return M


def d3_table(paper, ab):
    hosts = [('cite_cora', 'Cora'), ('cite_pubmed', 'PubMed'), ('hprd', 'HPRD')]
    T = [r'\begin{table}[t]',
         r'\caption{Sun--Luo with RI and LFTJ. Each trace is scored at 2 and 10\,s, with PAR-2 penalties of 4 and 20\,s. Times are in ms. Call is median round trip. E/C counts open existence and counterexample calls at 10\,s. HPRD pools both query families.}',
         r'\label{tab:ablation}', r'\centering\scriptsize\setlength{\tabcolsep}{1.2pt}',
         r'\begin{tabular}{llrrrrrr}', r'\toprule',
         r' & & \multicolumn{2}{c}{2\,s} & \multicolumn{2}{c}{10\,s} & & \\',
         r'\cmidrule(lr){3-4}\cmidrule(lr){5-6}',
         r'Host & Arm & Done & PAR-2 & Done & PAR-2 & Call & E/C\\', r'\midrule']
    for h, H in hosts:
        first = True
        for mode, prop, lab in (('percall', 0, 'per call'), ('percall', 1, 'per call + prop.'),
                                ('resident', 0, 'resident'), ('resident', 1, 'resident + prop.')):
            v = ab.get(f'{h}|{mode}|{prop}')
            if not v:
                continue
            T.append((f"{H} ({v['runs']})" if first else '') +
                     f" & {lab} & {v['c2']} & {fmt(v['par2'])} & {v['c10']} & {fmt(v['par10s'])}"
                     f" & {fmt(v['query_ms'], 1)} & {v['unans_exist']}/{v['unans_cex']}\\\\")
            first = False
        if h != hosts[-1][0]:
            T.append(r'\midrule')
    T += [r'\bottomrule', r'\end{tabular}', r'\end{table}']
    write_table(paper / 'tables/ablation.tex', T)


# ------------------------------------------------------------------ tables derived from frozen records
def hprdh_refs():
    refs = {}
    for p in sorted((ROOT / 'data/protected/idcon_hprd_h').glob('references.w*.jsonl')):
        for r in jl(p):
            refs[r['task_id']] = r
    return refs


def suites_table(paper, neg):
    """IdCon suites with HPRD-H released as a public test split and the single-engine row."""
    src = (SHARED / 'tables/suites.tex').read_text()
    hh = hprdh_refs()
    lab = collections.Counter(r['label'] for r in hh.values() if r['complete'])
    hlab = f"{lab['SATISFIES']}/{lab['VIOLATES']}/{lab['UNKNOWN']}/{lab['EMPTY']}"
    out = []
    for line in src.splitlines():
        if line.startswith(r'\caption'):
            line = (r'\caption{IdCon suites. Labels: \Sat/\Vio/\Unk/\Emp. Priors predict the label without search (leave one ancestor out). Single-engine: tasks with a negative state from one reference engine only (open: no DRAT proof). $^\ddagger$Stage~3.}')
        elif line.startswith('Assessed refs'):
            line = line.replace('& hidden & hidden', f"& {sum(r['complete'] for r in hh.values())} & hidden")
        elif line.startswith('Labels'):
            line = line.replace('& hidden & hidden', f'& {hlab} & hidden')
            out.append(line)
            cells = []
            for t in ('hard', 'hardx', 'hprd', 'hprdx', 'cite'):
                n = neg[t]
                cells.append(f"{n.get('tasks_single', 0)} ({n.get('tasks_single_open', 0)})")
            hn = neg.get('hprdh', {})
            cells.append(f"{hn.get('tasks_single', 0)} ({hn.get('tasks_single_open', 0)})")
            out.append('Single-engine tasks (open) & ' + ' & '.join(cells) + r' & hidden\\')
            continue
        out.append(line)
    (paper / 'tables/suites.tex').write_text('\n'.join(out) + '\n')


def frozen_table(paper):
    """The frozen stage results (two repeats, stage machines), relabelled for the appendix."""
    src = (SHARED / 'tables/main.tex').read_text()
    out = []
    for line in src.splitlines():
        if line.startswith(r'\caption'):
            line = (r'\caption{Frozen stage results, 2\,s, two repeats, full suites. Columns mix machines: stage-1 VM (unmarked), stage-2 VM ($^\ast$; Glasgow-staged$^\dagger$, post hoc on Hard and HPRD), stage-3 VM (SAT$^\ddagger$). PAR-10w charges a wrong answer 20\,s; priors are counted per run.}')
        elif line.startswith(r'\label'):
            line = r'\label{tab:frozen}'
        out.append(line)
    (paper / 'tables/frozen.tex').write_text('\n'.join(out) + '\n')


def hardx_block():
    res = {}
    for budget, preds in (('2', 'main'), ('10', 'b10'), ('60', 'b60')):
        rows, refs, _ = sc.score('idcon_hard_x', preds=preds)
        ok = collections.defaultdict(set); assessed = {t for t, r in refs.items() if r['complete']}
        for r in rows:
            if r['repeat'] == 0 and r['correct']:
                ok[r['method']].add(r['task_id'])
        res[budget] = {m: sorted(v) for m, v in ok.items()}
        res['assessed'] = len(assessed)
        res['methods_' + budget] = sorted({r['method'] for r in rows})
    cum = {}
    for m in ORDER:
        a, b, c = set(res['2'].get(m, [])), set(res['10'].get(m, [])), set(res['60'].get(m, []))
        cum[m] = dict(two=len(a) if m in res['methods_2'] else None,
                      ten=len(a | b) if m in res['methods_10'] else None,
                      sixty=len(a | b | c) if m in res['methods_60'] else None)
    allsound = lambda key: set().union(*[set(res[key].get(m, [])) for m in SOUND])
    s2, s10, s60 = allsound('2'), allsound('2') | allsound('10'), allsound('2') | allsound('10') | allsound('60')
    return dict(cum=cum, vbs=[res['assessed'] - len(s2), res['assessed'] - len(s10), res['assessed'] - len(s60)],
                assessed=res['assessed'])


def hardx_table(paper, hx, fe):
    T = [r'\begin{table}[t]',
         r'\caption{IdCon-Hard-X (stage-3 VM, 8\,GB; repeat~0): correct runs within 2, 10 and 60\,s, cumulative over reruns (-- not run). OOM: runs ended by the out-of-memory killer / runs.}',
         r'\label{tab:hardx}', r'\centering\footnotesize\setlength{\tabcolsep}{3pt}',
         r'\begin{tabular}{lrrrr}', r'\toprule', f"Method ({hx['assessed']} tasks) & 2\\,s & 10\\,s & 60\\,s & OOM\\\\", r'\midrule']
    er = fe['hardx']
    for m in ORDER:
        c = hx['cum'][m]
        if c['two'] is None:
            continue
        oom = er['errors'].get(f'{m}|signal', 0)
        T.append(f"{NAMES[m]} & {fmt(c['two'])} & {fmt(c['ten'])} & {fmt(c['sixty'])} & {oom}/{er['runs'].get(m, 0)}\\\\")
    T.append(r'\midrule')
    T.append(f"VBS unanswered & {hx['vbs'][0]} & {hx['vbs'][1]} & {hx['vbs'][2]} & \\\\")
    T += [r'\bottomrule', r'\end{tabular}', r'\end{table}']
    (paper / 'tables/hardx.tex').write_text('\n'.join(T) + '\n')


def errors_table(paper, fe, d2err, d2runs):
    sus = [('hard', 'Hard'), ('hprd', 'HPRD'), ('hprdx', 'HPRD-X'), ('cite', 'Cite')]
    T = [r'\begin{table}[t]',
         r'\caption{Runtime failures, scored as unanswered. Frozen: killed by a signal / other error. D2: solver-process failures / runs (memory exhaustion on the 3.9\,GB VM).}',
         r'\label{tab:errors}', r'\centering\scriptsize\setlength{\tabcolsep}{2.4pt}',
         r'\begin{tabular}{l' + 'r' * len(sus) + 'r}', r'\toprule', r' & \multicolumn{4}{c}{Frozen stage records} & \\', r'Method & ' + ' & '.join(t for _, t in sus) + r' & D2\\', r'\midrule']
    for m in ORDER:
        cells = []
        for tag, _ in sus:
            e = fe[tag]['errors']; n = fe[tag]['runs'].get(m, 0)
            cells.append(f"{e.get(f'{m}|signal', 0)}/{e.get(f'{m}|other', 0)}" if n else '--')
        d = d2err.get(f'{m}|signal', 0) + d2err.get(f'{m}|failure', 0)
        T.append(NAMES[m] + ' & ' + ' & '.join(cells) + f' & {d}/{d2runs.get(m, 0)}' + r'\\')
    T += [r'\bottomrule', r'\end{tabular}', r'\end{table}']
    (paper / 'tables/errors.tex').write_text('\n'.join(T) + '\n')


if __name__ == '__main__':
    main(sys.argv[1])
