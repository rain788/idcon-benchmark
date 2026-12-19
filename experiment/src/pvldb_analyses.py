"""Post hoc analyses of the frozen records for the PVLDB submission (v1.3).

    python pvldb_analyses.py <paper_dir>

No method is rerun: every number comes from the frozen predictions, the references
and the released task inputs.  Writes <paper_dir>/results_macros_pvldb.tex, the tables
tables/firstmatch.tex and tables/citehost.tex, and results/pvldb/analyses_pvldb.json.

1. First-match decomposition.  For every suite: tasks whose admissible identities
   disagree in state (reference UNKNOWN), split by the set of reachable states; the
   tasks on which a first match is wrong whatever it finds (reachable states exactly
   {S, V}); and the observed first-match outcome on UNKNOWN tasks.
2. IdCon-Cite by host (Cora, PubMed): correct runs and ancestor-equal PAR-2 per method.
3. Candidate domains on IdCon-Cite and IdCon-HPRD from the inputs.
4. Audit of the ASP-cautious empty-domain defect fixed in v1.3: frozen ASP-cautious
   runs whose certified UNKNOWN carries no witness (the defect's signature), and
   tasks that have an empty role domain.
"""
import collections, json, math, statistics, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import score_idcon as sc  # noqa: E402

ROOT = sc.ROOT
SUITES = [('hard', 'idcon_hard', 'IdCon-Hard'), ('hardx', 'idcon_hard_x', 'IdCon-Hard-X'),
          ('hprd', 'idcon_hprd', 'IdCon-HPRD'), ('hprdx', 'idcon_hprd_x', 'IdCon-HPRD-X'),
          ('cite', 'idcon_cite', 'IdCon-Cite')]
NAMES = {'lad_state': 'LAD', 'glasgow': 'Glasgow', 'glasgow_staged': 'Glasgow-staged',
         'whole_cp': 'CP-SAT', 'traditional_cp': 'Trad-CP', 'enum_glasgow': 'Enum-Glasgow',
         'enum_nx': 'Enum-VF2', 'asp_cautious': 'ASP-cautious', 'sat_cadical': 'SAT',
         'first_match': 'First-match'}
ORDER = list(NAMES)
LEGACY = {'lad_sv_early', 'eg_icaf'}
ST = {'0': 'S', '1': 'U', '2': 'V'}


def macro(name, value):
    return f'\\newcommand{{\\{name}}}{{{value}}}\n'


def reach(ref):
    return ''.join(sorted((ST[k] for k, v in ref['states'].items() if v['status'] == 'SAT'),
                          key='SUV'.index))


def pct(a, b):
    return f'{100 * a / b:.1f}' if b else '--'


def first_match_block(rows, refs):
    comp = {t: r for t, r in refs.items() if r['complete']}
    unk = {t: r for t, r in comp.items() if r['label'] == 'UNKNOWN'}
    by_set = collections.Counter(reach(r) for r in unk.values())
    fm = [r for r in rows if r['method'] == 'first_match' and r['assessed'] and r['reference'] == 'UNKNOWN']
    out = collections.Counter()
    by_set_fm = collections.defaultdict(collections.Counter)
    for r in fm:
        k = 'correct' if r['correct'] else ('wrong' if r['answered'] else 'unanswered')
        out[k] += 1
        by_set_fm[reach(refs[r['task_id']])][k] += 1
    fm_all = [r for r in rows if r['method'] == 'first_match' and r['assessed']]
    return dict(tasks=len(comp), unknown=len(unk), reach=dict(by_set), forced=by_set.get('SV', 0),
                fm_unknown_runs=len(fm), fm=dict(out), fm_by_set={k: dict(v) for k, v in by_set_fm.items()},
                fm_runs=len(fm_all), fm_wrong=sum(r['answered'] and not r['correct'] for r in fm_all),
                fm_answered=sum(r['answered'] for r in fm_all))


def cite_hosts(rows):
    res = {}
    for host in ('cora', 'pubmed'):
        sub = [r for r in rows if r['assessed'] and r['family'] == f'cite_{host}']
        res[host] = {}
        for m in ORDER:
            mr = [r for r in sub if r['method'] == m]
            if not mr:
                continue
            anc = collections.defaultdict(list)
            for r in mr:
                anc[r['group_id']].append(r['par2_ms'])
            res[host][m] = dict(runs=len(mr), correct=sum(r['correct'] for r in mr),
                                wrong=sum(r['answered'] and not r['correct'] for r in mr),
                                par2=statistics.mean(statistics.mean(v) for v in anc.values()))
    return res


def domains(study):
    """Candidate-domain sizes from the released inputs (degree filter as in the adapters)."""
    man = json.loads((ROOT / 'data/processed' / study / 'manifest.json').read_text())
    seen, per = set(), collections.defaultdict(list)
    for rec in man:
        if rec['group_id'] in seen:
            continue
        path = ROOT / rec['identity_file']
        if not path.exists():
            return None
        seen.add(rec['group_id'])
        ident = json.loads(path.read_text())
        n = len(ident['candidate_xyz'])
        deg = [0] * n
        for u, v in ident['candidate_edges']:
            deg[u] += 1; deg[v] += 1
        qdeg = [0] * ident['role_count']
        for r, s, _, _ in ident['role_edges']:
            qdeg[r] += 1; qdeg[s] += 1
        doms = ident.get('role_domains', {})
        sizes_lab, sizes_free, logspace = [], [], 0.0
        for r in range(ident['role_count']):
            if str(r) in doms:
                k = sum(deg[u] >= qdeg[r] for u in doms[str(r)]); sizes_lab.append(k)
            else:
                k = sum(d >= qdeg[r] for d in deg); sizes_free.append(k)
            logspace += math.log10(max(k, 1))
        host = rec['family'].replace('cite_', '')
        per[host].append(dict(n=n, edges=len(ident['candidate_edges']), roles=ident['role_count'],
                              lab=statistics.median(sizes_lab) if sizes_lab else None,
                              free=statistics.median(sizes_free) if sizes_free else None,
                              logspace=logspace))
    return {h: dict(ancestors=len(v), n=v[0]['n'], edges=v[0]['edges'],
                    lab_median=statistics.median(x['lab'] for x in v if x['lab'] is not None),
                    lab_frac=statistics.median(x['lab'] for x in v if x['lab'] is not None) / v[0]['n'],
                    free_median=statistics.median(x['free'] for x in v if x['free'] is not None),
                    logspace_median=statistics.median(x['logspace'] for x in v)) for h, v in per.items()}


def asp_audit(study, rows, refs):
    asp = [r for r in rows if r['method'] == 'asp_cautious']
    sig = [r for r in asp if r['outcome'] == 'UNKNOWN' and r['n_mappings'] == 0]
    empty_refs = sum(1 for r in refs.values() if r['complete'] and r['label'] == 'EMPTY')
    asp_on_empty = [r for r in asp if r['reference'] == 'EMPTY']
    return dict(asp_runs=len(asp), signature_runs=len(sig), empty_tasks=empty_refs,
                asp_runs_on_empty=len(asp_on_empty),
                asp_answered_on_empty=sum(r['answered'] for r in asp_on_empty))


def exec_path(refs):
    """D1 execution-path diagnostic (results/pvldb/exec_path*.json[l])."""
    base = ROOT / 'results/pvldb'
    rows = [json.loads(l) for l in (base / 'exec_path.jsonl').read_text().splitlines()]
    probe = json.loads((base / 'exec_path_probe.json').read_text())
    raw = json.loads((base / 'exec_path_probe_raw.json').read_text())
    med = statistics.median
    res = {}
    for host in ('cora', 'pubmed'):
        for arm in ('lad', 'sat', 'resident'):
            v = [r for r in rows if r['host'] == host and r['arm'] == arm]
            ok = lambda r, b: r['outcome'] == refs[r['task_id']]['label'] and r['total'] <= b
            ans = [r for r in v if r['outcome'] != 'NO_ANSWER']
            calls = [c for r in v for c in r['per_call']]
            cex = [sum(r['per_call'][1:]) / sum(r['per_call']) for r in ans if len(r['per_call']) > 1 and sum(r['per_call']) > 0]
            pr = [r['total'] for r in probe if r['host'] == host and r['arm'] == arm]
            res[f'{host}_{arm}'] = dict(runs=len(v), c2=sum(ok(r, 2.0) for r in v), c10=sum(ok(r, 10.0) for r in v),
                                        wrong=sum(r['outcome'] != refs[r['task_id']]['label'] for r in ans),
                                        adapter_med=med(r['adapter'] for r in v), solver_call_med=med(calls) if calls else None,
                                        calls_med=med(r['calls'] for r in ans) if ans else None,
                                        total_med_answered=med(r['total'] for r in ans) if ans else None,
                                        cex_share_med=med(cex) if cex else None, probe_med=med(pr),
                                        parse_med=med(r['parse'] for r in v))
        for arm in ('lad', 'sat', 'resident'):
            un = [r for r in rows if r['host'] == host and r['arm'] == arm and r['outcome'] == 'NO_ANSWER']
            res[f'{host}_{arm}'].update(unanswered=len(un), unanswered_in_cex=sum(r['calls'] >= 2 for r in un))
        byt = {(r['task_id'], r['arm']): r for r in rows if r['host'] == host}
        miss = [t for (t, a), r in byt.items() if a == 'resident' and r['outcome'] == 'NO_ANSWER']
        res[f'{host}_resident_miss'] = len(miss)
        res[f'{host}_resident_miss_lad10'] = sum(byt[(t, 'lad')]['outcome'] == refs[t]['label'] for t in miss)
        res[f'{host}_resident_miss_sat10'] = sum(byt[(t, 'sat')]['outcome'] == refs[t]['label'] for t in miss)
        res[f'{host}_load'] = [r['total'] for r in probe if r['host'] == host and r['arm'] == 'resident_load'][0]
        for root in (False, True):
            w = [r for r in raw if r['host'] == host and r['root'] == root]
            res[f'{host}_raw_{"root" if root else "bare"}'] = dict(process=med(r['process'] for r in w),
                                                                   search=med(r['lad_reported'] for r in w))
    return res


def main(paper, write_json=True):
    paper = Path(paper); (paper / 'tables').mkdir(parents=True, exist_ok=True)
    res, M = {}, ''
    for tag, study, title in SUITES:
        rows, refs, manifest = sc.score(study)
        rows = [r for r in rows if r['method'] not in LEGACY]
        b = first_match_block(rows, refs)
        b['asp_audit'] = asp_audit(study, rows, refs)
        res[tag] = b
        if tag == 'cite':
            res['cite_hosts'] = cite_hosts(rows)
            b10, _, _ = sc.score(study, preds='b10')
            res['cite_hosts_b10'] = cite_hosts(b10)
            res['exec_path'] = exec_path(refs)
    # search-required core: tasks whose label the observation tables do not decide up to
    # existence (same predicate as the stage-3 sensitivity analysis, r2_analyses.table_decided)
    from r2_analyses import table_decided
    core = {}
    for tag, study, title in SUITES:
        _, refs_s, man_s = sc.score(study)
        dec = sorted(t for t, r in refs_s.items() if r['complete'] and table_decided(r, man_s[t]['scenario']))
        core[study] = dict(table_decided=dec, assessed=sum(r['complete'] for r in refs_s.values()))
        res[tag]['table_decided'] = len(dec)
    if write_json:
        (ROOT / 'results/pvldb').mkdir(parents=True, exist_ok=True)
        (ROOT / 'results/pvldb/search_required_core.json').write_text(json.dumps(core, indent=1))
    # embedding multiplicity (Glasgow counts, stage 2) from the released analyses
    an = json.loads((ROOT / 'results/revision_r1/analyses.json').read_text())
    # Domain widths need the task inputs (built locally, not distributed); without them
    # the values recorded in results/pvldb/analyses_pvldb.json are used.
    saved = ROOT / 'results/pvldb/analyses_pvldb.json'
    res['domains'] = {}
    for s in ('idcon_cite', 'idcon_hprd'):
        d = domains(s)
        if d is None:
            d = json.loads(saved.read_text())['domains'][s]
        res['domains'][s] = d
    if write_json:
        out = ROOT / 'results/pvldb'; out.mkdir(parents=True, exist_ok=True)
        (out / 'analyses_pvldb.json').write_text(json.dumps(res, indent=1, sort_keys=True))
    # ---- macros
    P = {'hard': 'Hard', 'hardx': 'Hardx', 'hprd': 'Hprd', 'hprdx': 'Hprdx', 'cite': 'Cite'}
    for tag, _, _ in SUITES:
        b, p = res[tag], 'fm' + P[tag]
        M += macro(p + 'Tasks', b['tasks']) + macro(p + 'Unknown', b['unknown'])
        M += macro(p + 'UnknownPct', pct(b['unknown'], b['tasks']))
        M += macro(p + 'Forced', b['forced']) + macro(p + 'ForcedPct', pct(b['forced'], b['tasks']))
        M += macro(p + 'UnkRuns', b['fm_unknown_runs'])
        for k in ('correct', 'wrong', 'unanswered'):
            M += macro(p + 'Unk' + k.capitalize(), b['fm'].get(k, 0))
        M += macro(p + 'Runs', b['fm_runs']) + macro(p + 'Wrong', b['fm_wrong'])
        M += macro(p + 'WrongPct', pct(b['fm_wrong'], b['fm_runs']))
        M += macro(p + 'WithU', b['unknown'] - b['forced'])
        a = b['asp_audit']
        M += macro('asp' + P[tag] + 'Signature', a['signature_runs']) + macro('asp' + P[tag] + 'EmptyTasks', a['empty_tasks'])
    for tag, _, _ in SUITES:
        M += macro('core' + P[tag] + 'Decided', res[tag]['table_decided'])
        M += macro('core' + P[tag] + 'Core', res[tag]['tasks'] - res[tag]['table_decided'])
    M += macro('aspHardEmptyRuns', res['hard']['asp_audit']['asp_runs_on_empty'])
    M += macro('aspHardEmptyAnswered', res['hard']['asp_audit']['asp_answered_on_empty'])
    M += macro('aspSignatureTotal', sum(res[t]['asp_audit']['signature_runs'] for t, _, _ in SUITES))
    M += macro('aspRunsTotal', sum(res[t]['asp_audit']['asp_runs'] for t, _, _ in SUITES))
    ch, cb = res['cite_hosts'], res['cite_hosts_b10']
    for host, H in (('cora', 'Cora'), ('pubmed', 'Pubmed')):
        for m, K in (('lad_state', 'Lad'), ('sat_cadical', 'Sat'), ('asp_cautious', 'Asp'), ('traditional_cp', 'Trad'),
                     ('whole_cp', 'Cpsat'), ('glasgow_staged', 'Gs')):
            M += macro(f'cite{H}{K}Correct', ch[host][m]['correct']) + macro(f'cite{H}{K}Runs', ch[host][m]['runs'])
            M += macro(f'cite{H}{K}Par', f"{ch[host][m]['par2']:,.0f}")
        d = res['domains']['idcon_cite'][host]
        M += macro(f'cite{H}N', f"{d['n']:,}") + macro(f'cite{H}Edges', f"{d['edges']:,}")
        M += macro(f'cite{H}LabDom', f"{d['lab_median']:,.0f}") + macro(f'cite{H}FreeDom', f"{d['free_median']:,.0f}")
        M += macro(f'cite{H}LogSpace', f"{d['logspace_median']:.0f}")
    ep = res['exec_path']
    for host, H in (('cora', 'Cora'), ('pubmed', 'Pubmed')):
        for arm, A in (('lad', 'Lad'), ('sat', 'Sat'), ('resident', 'Res')):
            e = ep[f'{host}_{arm}']
            M += macro(f'ep{H}{A}Two', e['c2']) + macro(f'ep{H}{A}Ten', e['c10']) + macro(f'ep{H}{A}Wrong', e['wrong'])
            M += macro(f'ep{H}{A}Probe', f"{1000 * e['probe_med']:,.1f}")
            M += macro(f'ep{H}{A}Adapter', f"{1000 * e['adapter_med']:,.0f}")
            M += macro(f'ep{H}{A}Call', '--' if e['solver_call_med'] is None else f"{1000 * e['solver_call_med']:,.1f}")
            M += macro(f'ep{H}{A}Cex', '--' if e['cex_share_med'] is None else f"{100 * e['cex_share_med']:.0f}")
        for arm, A in (('lad', 'Lad'), ('sat', 'Sat'), ('resident', 'Res')):
            M += macro(f'ep{H}{A}Unans', ep[f'{host}_{arm}']['unanswered']) + macro(f'ep{H}{A}UnansCex', ep[f'{host}_{arm}']['unanswered_in_cex'])
        M += macro(f'ep{H}ResMiss', ep[host + '_resident_miss']) + macro(f'ep{H}ResMissLad', ep[host + '_resident_miss_lad10'])
        M += macro(f'ep{H}ResMissSat', ep[host + '_resident_miss_sat10'])
        M += macro(f'ep{H}Load', f"{1000 * ep[host + '_load']:,.0f}")
        M += macro(f'ep{H}Parse', f"{1000 * ep[host + '_lad']['parse_med']:,.0f}")
        M += macro(f'ep{H}RawProc', f"{1000 * ep[host + '_raw_bare']['process']:,.0f}")
        M += macro(f'ep{H}RawSearch', f"{1000 * ep[host + '_raw_bare']['search']:,.0f}")
        M += macro(f'ep{H}RawRootProc', f"{1000 * ep[host + '_raw_root']['process']:,.0f}")
    cex = [ep[f'{h}_{a}']['cex_share_med'] for h in ('cora', 'pubmed') for a in ('lad', 'sat')]
    M += macro('epCexMin', f'{100 * min(cex):.0f}') + macro('epCexMax', f'{100 * max(cex):.0f}')
    for host, H in (('cora', 'Cora'), ('pubmed', 'Pubmed')):
        e = ep[f'{host}_resident']
        M += macro(f'ep{H}ResUnansFirst', e['unanswered'] - e['unanswered_in_cex'])
    dc, dp = res['domains']['idcon_cite']['cora'], res['domains']['idcon_cite']['pubmed']
    M += macro('citeSizeRatio', f"{dp['n'] / dc['n']:.1f}")
    M += macro('epRuns', sum(ep[k]['runs'] for k in ep if isinstance(ep[k], dict) and 'runs' in ep[k]))
    M += macro('epWrongTotal', sum(ep[k]['wrong'] for k in ep if isinstance(ep[k], dict) and 'wrong' in ep[k]))
    rp = json.loads((ROOT / 'results/pvldb/exec_path_replay.json').read_text())
    M += macro('epWitnesses', f"{sum(v for k, v in rp.items() if k.endswith('_ok')):,}")
    M += macro('epReplayFail', sum(v for k, v in rp.items() if k.endswith('_fail')))
    E = [r'\begin{table}[t]',
         r'\caption{Execution-path diagnostic D1 on IdCon-Cite (10\,s): correct runs, one-role probe, time outside solver processes, solver time per query (ms), share in counterexample queries.}',
         r'\label{tab:execpath}', r'\centering\footnotesize', r'\setlength{\tabcolsep}{2.2pt}',
         r'\begin{tabular}{llrrrrrr}', r'\toprule',
         r'Host & Arm & 2\,s & 10\,s & Probe & Adapter & Per query & Cex\\', r'\midrule']
    for host, H in (('cora', 'Cora'), ('pubmed', 'PubMed')):
        for arm, A in (('lad', 'LAD'), ('sat', 'SAT'), ('resident', 'Resident')):
            e = ep[f'{host}_{arm}']
            E.append(f"{H if arm == 'lad' else ''} & {A} & {e['c2']} & {e['c10']} & {1000 * e['probe_med']:,.1f} & {1000 * e['adapter_med']:,.0f} & "
                     + ('--' if e['solver_call_med'] is None else f"{1000 * e['solver_call_med']:,.1f}") + ' & '
                     + ('--' if e['cex_share_med'] is None else f"{100 * e['cex_share_med']:.0f}\\%") + r'\\')
        if host == 'cora':
            E.append(r'\midrule')
    E += [r'\bottomrule', r'\end{tabular}', r'\end{table}']
    (paper / 'tables/execpath.tex').write_text('\n'.join(E) + '\n')
    dh = res['domains']['idcon_hprd']['hprd']
    M += macro('hprdLabDom', f"{dh['lab_median']:,.0f}") + macro('hprdLogSpace', f"{dh['logspace_median']:.0f}")
    (paper / 'results_macros_pvldb.tex').write_text(M)
    # ---- table: first-match decomposition (revised: one identity space, one denominator)
    T = [r'\begin{table}[t]',
         r'\caption{Three rates on the IdCon identity space. Multiplicity: queries with more than one embedding up to query symmetry. Divergent: reference \Unk{}; forced: identities reach exactly $\{S,V\}$. First-match: LAD order, frozen 2\,s runs; unanswered runs count as not wrong.}',
         r'\label{tab:firstmatch}', r'\centering\scriptsize', r'\setlength{\tabcolsep}{2pt}',
         r'\begin{tabular}{lrrrrr}', r'\toprule',
         r' & Hard & Hard-X & HPRD & HPRD-X & Cite\\', r'\midrule']
    T.append(r'Multiple emb., third-party & -- & -- & \hprdAutoOrbitMulti/\hprdCountFullQueries & \hprdxAutoOrbitMulti/\hprdxCountFullQueries & --\\')
    T.append(r'Multiple emb., task space & -- & -- & \hprdSpaceOrbitMulti/\hprdCountFullQueries & \hprdxSpaceOrbitMulti/\hprdxCountFullQueries & --\\')
    T.append('Assessed tasks & ' + ' & '.join(str(res[t]['tasks']) for t, _, _ in SUITES) + r'\\')
    T.append(r'Divergent (\Unk{}) & ' + ' & '.join(f"{res[t]['unknown']} ({pct(res[t]['unknown'], res[t]['tasks'])}\\%)" for t, _, _ in SUITES) + r'\\')
    T.append(r'\quad forced, $\{S,V\}$ & ' + ' & '.join(f"{res[t]['forced']} ({pct(res[t]['forced'], res[t]['tasks'])}\\%)" for t, _, _ in SUITES) + r'\\')
    T.append(r'First-match wrong / runs & ' + ' & '.join(f"{res[t]['fm_wrong']}/{res[t]['fm_runs']}" for t, _, _ in SUITES) + r'\\')
    T.append(r'\quad as \% of runs & ' + ' & '.join(f"{pct(res[t]['fm_wrong'], res[t]['fm_runs'])}\\%" for t, _, _ in SUITES) + r'\\')
    T.append(r'First-match on \Unk{} (C/W/--) & ' + ' & '.join(
        '{}/{}/{}'.format(res[t]['fm'].get('correct', 0), res[t]['fm'].get('wrong', 0), res[t]['fm'].get('unanswered', 0))
        for t, _, _ in SUITES) + r'\\')
    T += [r'\bottomrule', r'\end{tabular}', r'\end{table}']
    (paper / 'tables/firstmatch.tex').write_text('\n'.join(T) + '\n')
    # ---- table: Cite by host
    C = [r'\begin{table}[t]',
         r'\caption{IdCon-Cite by host, frozen 2\,s runs (192 per host): correct runs and PAR-2 (ms); median domain sizes and $\log_{10}$ identity-space bound.}',
         r'\label{tab:citehost}', r'\centering\footnotesize', r'\setlength{\tabcolsep}{3pt}',
         r'\begin{tabular}{lrrrr}', r'\toprule',
         r' & \multicolumn{2}{c}{Cora} & \multicolumn{2}{c}{PubMed}\\', r'\cmidrule(lr){2-3}\cmidrule(lr){4-5}',
         r'Method & Correct & PAR-2 & Correct & PAR-2\\', r'\midrule']
    for m in ORDER:
        if m not in ch['cora']:
            continue
        if m == 'first_match':
            C.append(r'\midrule')
        a, b2 = ch['cora'][m], ch['pubmed'][m]
        C.append(f"{NAMES[m]} & {a['correct']} & {a['par2']:,.0f} & {b2['correct']} & {b2['par2']:,.0f}\\\\")
    dc, dp = res['domains']['idcon_cite']['cora'], res['domains']['idcon_cite']['pubmed']
    C.append(r'\midrule')
    C.append(f"Entities / edges & \\multicolumn{{2}}{{r}}{{{dc['n']:,} / {dc['edges']:,}}} & \\multicolumn{{2}}{{r}}{{{dp['n']:,} / {dp['edges']:,}}}\\\\")
    C.append(f"Label domain / free & \\multicolumn{{2}}{{r}}{{{dc['lab_median']:,.0f} / {dc['free_median']:,.0f}}} & \\multicolumn{{2}}{{r}}{{{dp['lab_median']:,.0f} / {dp['free_median']:,.0f}}}\\\\")
    C.append(f"$\\log_{{10}}$ space & \\multicolumn{{2}}{{r}}{{{dc['logspace_median']:.0f}}} & \\multicolumn{{2}}{{r}}{{{dp['logspace_median']:.0f}}}\\\\")
    C += [r'\bottomrule', r'\end{tabular}', r'\end{table}']
    (paper / 'tables/citehost.tex').write_text('\n'.join(C) + '\n')
    import pvldb_revision
    pvldb_revision.main(paper, write_json)
    import pvldb_reanalysis
    pvldb_reanalysis.main(paper, write_json)
    print('PVLDB ANALYSES WRITTEN', paper)


if __name__ == '__main__':
    if '--controls' in sys.argv:
        import pvldb_controls
        pvldb_controls.main(Path(sys.argv[1]))
    elif '--paired' in sys.argv:
        import pvldb_paired
        pvldb_paired.main(Path(sys.argv[1]))
    elif '--workstation' in sys.argv:
        import pvldb_r3
        pvldb_r3.main(sys.argv[1])
    else:
        main(sys.argv[1], write_json='--tables-only' not in sys.argv)
