"""Offline paired-endpoint, controlled-input and single-worker analyses for pvldb_analyses.py."""
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import re
import statistics as stats
import sys

import pvldb_r3 as pv
from pvldb_revision import write_table

ROOT = pv.ROOT
RAW = pv.PV / 'paired'
sys.path.insert(0, str(ROOT / 'independent'))
from cnf_encoding import Space, check_identity
from external_ifc import load_identity

METHODS = ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'traditional_cp',
           'sat_cadical', 'sat_incremental', 'sunluo', 'kuzu_cypher', 'duckdb_sql', 'neo4j_cypher']
SUITES = dict(hardcore='Hard core', hardx='Hard-X', hprd='HPRD', hprdx='HPRD-X',
              cite='Cite', ifc='IFC', ifcl='IFC-L')
DB = {'kuzu': 'kuzu_cypher', 'duckdb': 'duckdb_sql', 'neo4j': 'neo4j_cypher'}
HELD = ['sunluo', 'sat_incremental', 'glasgow_staged', 'glasgow']
RESIDENT = ['lad_state', 'lad_resident', 'sunluo', 'sunluo_resident']


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def med(values):
    values = list(values)
    return stats.median(values) if values else None


def ms(value):
    if value is None:
        return '--'
    return f'{value:.1f}' if value < 100 else f'{value:.0f}'


def table(paper, name, caption, cols, header, lines, wide=False):
    env = 'table*' if wide else 'table'
    data = [r'\begin{' + env + '}[t]', r'\caption{' + caption + '}', r'\label{tab:' + name + '}',
            r'\centering\scriptsize\setlength{\tabcolsep}{1.2pt}',
            r'\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}' + cols + r'@{}}', r'\toprule',
            header + r'\\', r'\midrule', *lines, r'\bottomrule', r'\end{tabular*}', r'\end{' + env + '}']
    write_table(paper / 'tables' / (name + '.tex'), data)


def row(*cells):
    return ' & '.join(map(str, cells)) + r'\\'


def endpoint(r, ref):
    """First solver response on known-positive inputs. Timeouts after a SAT can discard its mapping."""
    assert ref['complete'] and ref['label'] != 'EMPTY' and r['budget'] == 2
    qs = r['queries']
    sat = bool(qs and qs[0].get('status') == 'sat' and qs[0]['t1'] <= 2)
    done = r['outcome'] == ref['label'] and r['certified'] and r['seconds'] <= 2
    assert not done or sat, (r['method'], r['task_id'])
    return dict(group_id=r['group_id'], first=1000 * qs[0]['t1'] if sat else pv.PEN,
                full=1000 * r['seconds'] if done else pv.PEN, further=len(qs) > 1,
                certain=ref['label'] in ('SATISFIES', 'VIOLATES'), unsupported=r['reason'] == 'unsupported')


def summarize(values):
    first = [v for v in values if v['first'] < pv.PEN]
    full = [v for v in first if v['full'] < pv.PEN]
    second = [v for v in full if v['further']]
    fast = [v for v in first if v['certain'] and v['first'] <= 500]
    loss = [v for v in first if v['full'] == pv.PEN]
    av = {k: pv.anc_values([dict(group_id=v['group_id'], p=v[k]) for v in values]) for k in ('first', 'full')}
    out = dict(n=len(values), groups=len(av['first']), first=len(first), full=len(full), lost=len(loss),
               lost_certain=sum(v['certain'] for v in loss), lost_attempted=sum(v['further'] for v in loss),
               fast_certain=len(fast), fast_open=sum(v['full'] == pv.PEN for v in fast),
               median_first=med(v['first'] for v in first), n_delta=len(second),
               delta=med(v['full'] - v['first'] for v in second),
               delta_negative=med(v['full'] - v['first'] for v in second if v['certain']),
               delta_positive=med(v['full'] - v['first'] for v in second if not v['certain']),
               unsupported=sum(v['unsupported'] for v in values))
    for k in av:
        out[k + '_par'] = stats.mean(av[k].values())
    return out, av


def compare(block, refs):
    by_method = defaultdict(list)
    by_task = defaultdict(set)
    for r in block:
        t = r['task_id']
        m = r['method']
        assert t not in by_task[m]
        by_task[m].add(t)
        by_method[m].append(endpoint(r, refs[t]))
    assert len({frozenset(ids) for ids in by_task.values()}) == 1
    summary, av = {}, {}
    for m, vals in by_method.items():
        summary[m], av[m] = summarize(vals)
    ranked = [m for m, s in summary.items() if not s['unsupported']]
    for k in ('first', 'full'):
        for m in ranked:
            summary[m][k + '_rank'] = 1 + sum(summary[n][k + '_par'] < summary[m][k + '_par'] for n in ranked)
    return summary, av


def historical(refs, man):
    controls = set(read(pv.PV / 'search_required_core.json')['idcon_hard']['table_decided'])
    prior = read(ROOT / 'results/revision_r1/analyses.json')['learned_predictions']['idcon_hard']
    assert set(prior) == {t for t in man if man[t]['suite'] == 'idcon_hard'}
    pool = [r for r in pv.load('A') + pv.load('N') if r['method'] in METHODS]
    groups = defaultdict(list)
    for r in pool:
        t = r['task_id']
        if t in controls or not refs[t]['complete'] or refs[t]['label'] == 'EMPTY':
            continue
        k = next(k for k in SUITES if pv.STUDY[k] == man[t]['suite'])
        groups[k].append(r)
        if k == 'hardcore' and prior[t] != refs[t]['label']:
            groups['miss'].append(r)
    result = {}
    for k, block in groups.items():
        result[k], values = compare(block, refs)
        assert set(result[k]) == set(METHODS)
        if k == 'ifcl':
            diff = {e: pv.paired(values['lad_state'][e], values['sat_cadical'][e]) for e in ('first', 'full')}
            # On unanimous routes the two adapters have identical proof obligations.
            # Compare the residual on these pairs, avoiding a change in the task mix.
            pairs = defaultdict(dict)
            for r in block:
                if r['method'] not in ('lad_state', 'sat_cadical'):
                    continue
                v = endpoint(r, refs[r['task_id']])
                if v['certain']:
                    assert v['further'] and v['full'] < pv.PEN
                    v['extra'] = v['full'] - v['first']
                    pairs[r['task_id']][r['method']] = v
            for field, name in [('first', 'refutation_first'), ('full', 'refutation_full'), ('extra', 'unanimous')]:
                cost = pv.anc_values([dict(group_id=man[t]['group_id'],
                                           p=x['lad_state'][field] - x['sat_cadical'][field])
                                      for t, x in pairs.items()])
                diff[name] = dict(diff=stats.mean(cost.values()), ci=pv.boot(cost), n=len(cost), tasks=len(pairs))
    return result, diff


def branch_table(paper, refs, man, macros):
    """Align LAD's per-role exclusions with SAT's single disjunction on identical width checks."""
    tasks = {tid for tid, t in man.items() if t['suite'] == 'idcon_ifc_l' and
             t['scenario'] == 'route' and refs[tid]['label'] == 'SATISFIES'}
    methods = ('lad_state', 'sat_cadical')
    by_length = defaultdict(lambda: defaultdict(list))
    seen = set()
    for r in pv.load('A'):
        m, tid = r['method'], r['task_id']
        if tid not in tasks or m not in methods:
            continue
        assert (m, tid) not in seen
        seen.add((m, tid))
        h = man[tid]['params']['hops']
        v = endpoint(r, refs[tid])
        assert v['full'] < pv.PEN and all(q['status'] == 'unsat' for q in r['queries'][1:])
        calls = len(r['queries']) - 1
        assert calls == (h if m == 'lad_state' else 1)
        if m == 'lad_state':
            assert len(r['engine']) == calls + 1
            follow = r['engine'][1:]
            prep = sum(e['load_us'] + e['init_us'] for e in follow) / 1000
            assert all(e['search_us'] == 0 for e in follow)
            by_length[h]['prep'].append(prep)
            by_length[h]['outside'].append(v['full'] - v['first'] - prep)
        by_length[h][m].append(v['full'] - v['first'])
    assert seen == {(m,t) for t in tasks for m in methods}
    lines, summary = [], {}
    for h, times in sorted(by_length.items()):
        d = {key: med(values) for key, values in times.items()}
        d['n'] = len(times['lad_state'])
        summary[h] = d
        lines.append(row(h, d['n'], f'{h}/1', ms(d['lad_state']), ms(d['sat_cadical']),
                         ms(d['prep']), ms(d['outside'])))
    table(paper, 'branches', r'Unanimous $S$ on IFC-L width checks. Calls per task after the first match (LAD / SAT) '
          r'and median added time $\Delta$ in ms by distance $h$. LAD time includes load and initialization (Prep) '
          r'and time outside native counters (Other), summarized by separate medians.',
          'rrrrrrr', r'$h$ & Tasks & Calls & $\Delta_{\mathrm{LAD}}$ & $\Delta_{\mathrm{SAT}}$ & Prep & Other', lines)
    macros.update(widthUnanimous=len(tasks), widthLadCalls=sum(h*d['n'] for h,d in summary.items()),
                  widthSatCalls=len(tasks), widthThreeLad=ms(summary[3]['lad_state']),
                  widthSixLad=ms(summary[6]['lad_state']), widthThreeSat=ms(summary[3]['sat_cadical']),
                  widthSixSat=ms(summary[6]['sat_cadical']))
    return summary


def controlled(refs, man):
    output = {}
    for suite in ('hard', 'hardx'):
        rows = pv.jl(RAW / (suite + '.jsonl'))
        tasks = {t for t in man if man[t]['suite'] == pv.STUDY[suite] and man[t]['scenario'] == 'perturbed'}
        assert tasks == {x['task_id'] for x in rows} and len(rows) == len(tasks)
        empty = {t for t in man if man[t]['suite'] == pv.STUDY[suite] and refs[t]['label'] == 'EMPTY'}
        assert empty <= tasks
        invalid = {r['task_id'] for r in rows if r['violated']}
        assert empty <= invalid
        output[suite] = dict(n=len(rows), invalid=len(invalid), empty=len(empty),
                             other=sum(refs[t]['complete'] and t not in empty for t in invalid),
                             open=sum(not refs[t]['complete'] for t in invalid))
    clinic = pv.jl(RAW / 'clinic.jsonl')
    assert {t for t in man if man[t]['suite'] == 'idcon_ifc' and man[t]['scenario'] == 'alarm_zone'} == {r['task_id'] for r in clinic}
    arms = defaultdict(list)
    for r in clinic:
        ref = refs[r['task_id']]
        assert ref['identities'] == r['matches']
        if r['matches']:
            support = ''.join('SUV'[i] for i in range(3) if ref['states'][str(i)]['status'] == 'SAT')
            assert r['arms']['intact']['support'] == support
            for a, info in r['arms'].items():
                arms[a].append(info)
    output['loss'] = {}
    for a, vals in arms.items():
        states = Counter(v['support'] for v in vals)
        output['loss'][a] = dict(n=len(vals), mean=stats.mean(v['targets'] for v in vals),
                                 multi=sum(v['targets'] > 1 for v in vals),
                                 conflict=states['SV'] + states['SUV'], sure=states['S'] + states['V'],
                                 reachable_u=sum(n for s, n in states.items() if 'U' in s), sets=dict(states))
    checks = pv.jl(pv.PV / 'd6_ifcl_idcheck.jsonl')
    assert len(checks) == len({r['task_id'] for r in checks}) == sum(m['suite'] == 'idcon_ifc_l' for m in man.values())
    counts = Counter()
    for r in checks:
        ref = refs[r['task_id']]
        assert ref['label'] == r['label']
        for k, state in r['states'].items():
            assert state['status'] in ('SAT', 'UNSAT')
            assert state['how'] in (*pv.INDEP_OK, 'witness_replayed')
            assert ref['states'][k]['status'] in ('OPEN', state['status'])
        if ref['label'] == 'UNKNOWN':
            counts[''.join('SUV'[i] for i in range(3) if r['states'][str(i)]['status'] == 'SAT')] += 1
    output['route_support'] = dict(counts)
    return output


def archive_tables(paper, hist, diff, ctrl, macros):
    lines = []
    for m in METHODS:
        if m == 'kuzu_cypher':
            lines.append(r'\midrule')
        cells = [pv.NAMES[m]]
        for k in SUITES:
            d = hist[k][m]
            cells += [f"{d['first']}/{d['full']}" + (r'$^\ast$' if d['unsupported'] else ''), ms(d['delta'])]
        lines.append(row(*cells))
    titles = [rf"\multicolumn{{2}}{{c}}{{{name} ({hist[k]['lad_state']['n']})}}" for k, name in SUITES.items()]
    header = ' & ' + ' & '.join(titles) + r'\\' + '\n' + ''.join(
        rf'\cmidrule(lr){{{2*i+2}-{2*i+3}}}' for i in range(len(titles))) + '\nAdapter' + r' & $F/D$ & $\Delta$' * len(titles)
    table(paper, 'endpoints', r'Four-worker sweep. First positive response $F$ and complete diagnosis $D$ on the same nonempty tasks under one 2\,s deadline. '
          r'$\Delta$ is median time (ms) after the first response on successful runs with a follow-up call. '
          r'A dash means no such run. $^\ast$ includes unsupported metric tasks in the denominator.',
          'l' + 'rr' * len(SUITES), header, lines, wide=True)
    for name, title, fields in [
            ('rates', r'First response / diagnosis rates (\%) on the nonempty tasks in Table~\ref{tab:endpoints}. '
             r'The denominator includes all tasks in each column, including metric cases outside the Sun--Luo interface.', 'rates'),
            ('refute', r'Unanimous tasks with a first response within 0.5\,s. Each cell gives missed diagnoses / '
             r'qualifying matches for that adapter. A dash means there were no qualifying matches.', 'refute'),
            ('ranks', r'Ancestor-equal PAR-2 (ms) for first response / diagnosis on the nonempty tasks in Table~\ref{tab:endpoints}. '
             r'Parentheses give ranks on unrounded scores among fully supported rows. Equal scores share rank.', 'rank'),
            ('extra', r'Follow-up costs on nonempty tasks. Cells give the number of completed diagnoses with a further call, '
             r'then median elapsed ms after the first response for refutations / contrary witnesses. A dash marks an empty subset.', 'time')]:
        lines = []
        for m in METHODS:
            cells = [pv.NAMES[m]]
            for k in SUITES:
                d = hist[k][m]
                if fields == 'rates':
                    cells.append(f"{100*d['first']/d['n']:.1f}/{100*d['full']/d['n']:.1f}")
                elif fields == 'refute':
                    cells.append(f"{d['fast_open']}/{d['fast_certain']}" if d['fast_certain'] else '--')
                elif fields == 'rank':
                    cells.append('--' if d['unsupported'] else
                        f"{d['first_par']:.0f}/{d['full_par']:.0f} ({d['first_rank']}/{d['full_rank']})")
                else:
                    cells.append(f"{d['n_delta']}, {ms(d['delta_negative'])}/{ms(d['delta_positive'])}" if d['n_delta'] else '--')
            lines.append(row(*cells))
        table(paper, name, title, 'lrrrrrrr', 'Adapter & ' + ' & '.join(SUITES.values()), lines, wide=True)
    labels = {'exact': 'Both IDs', 'door': 'Door ID', 'intact': 'Path alone',
              'lost_edge': 'Drop last edge', 'masked': 'Path, mask zone'}
    lines = []
    for a, label in labels.items():
        d = ctrl['loss'][a]
        lines.append(row(label, f"{d['mean']:.2f}", d['multi'], f"{d['conflict']} ({100*d['conflict']/d['n']:.1f})",
                         d['reachable_u'], d['sure']))
    table(paper, 'loss', r'GlobalId-first selection on the same \lossN{} Clinic rooms. Mean distinct targets, rooms with multiple targets, '
          r'rooms reaching both $S$ and $V$ (percent), any $U$, and a certain verdict. Conflict and $U$ can overlap.',
          'lrrrrr', r'Retained information & Mean & $>1$ & Conflict (\%) & $U$ & Certain', lines)
    masked = ctrl['loss']['masked']['sets']
    macros.update(lossN=ctrl['loss']['intact']['n'], lossMulti=ctrl['loss']['intact']['multi'],
                  lossConflict=ctrl['loss']['intact']['conflict'], lossDoor=ctrl['loss']['door']['conflict'],
                  lossMixed=masked['SUV'], lossOnly=masked['U'], lossSU=masked['SU'],
                  routeOnly=ctrl['route_support']['U'], routeMixed=ctrl['route_support']['SU'])
    for k, prefix in [('hard', 'hard'), ('hardx', 'large')]:
        for field, val in ctrl[k].items():
            macros[prefix + 'Pert' + field.title()] = val
    for k, m, prefix in [('hardcore','glasgow_staged','coreStage'), ('hardcore','lad_state','coreLad'),
                         ('hprd','glasgow','proteinGl'), ('hprdx','glasgow','proteinXGl'),
                         ('cite','lad_state','citeLad'), ('cite','sat_incremental','citeInc'),
                         ('miss','lad_state','missLad'), ('miss','glasgow_staged','missStage'),
                         ('ifcl','lad_state','routeLad'), ('ifcl','sat_cadical','routeSat')]:
        d = hist[k][m]
        for key in ('n','groups','first','full','lost','lost_certain','fast_certain','fast_open','first_rank','full_rank'):
            macros[prefix + key.title().replace('_', '')] = d[key]
        macros[prefix + 'Extra'] = ms(d['delta'])
    for k, q in diff.items():
        for name, v in zip(('Diff', 'Lo', 'Hi'), [q['diff'], *q['ci']]):
            macros['route' + k.title().replace('_', '') + name] = f'{v:.1f}'
    macros['routeUnanimousTasks'] = diff['unanimous']['tasks']
    macros['routeUnanimousRooms'] = diff['unanimous']['n']
    db = [hist['ifcl'][m] for m in DB.values()]
    failed = sum(d['n'] - d['full'] for d in db)
    early = sum(d['n'] - d['first'] for d in db)
    macros.update(dbEarly=early, dbFailed=failed, dbLate=failed-early, dbEarlyPct=f'{100*early/failed:.1f}')



def sample(man, suite, n):
    seed = read(RAW / 'design.json')['seed']
    def key(g):
        return hashlib.sha256(f'{seed}:{g}'.encode()).digest()
    by_hops = defaultdict(set)
    for t in man.values():
        if t['suite'] == suite:
            by_hops[t['params'].get('hops')].add(t['group_id'])
    groups = {g for opts in by_hops.values() for g in sorted(opts, key=key)[:n]}
    return {t for t, r in man.items() if r['suite'] == suite and r['group_id'] in groups}


def verify_runs(refs, man):
    ifcl = sample(man, 'idcon_ifc_l', 3)
    hprd = sample(man, 'idcon_hprd', 12)
    held = {t for t in man if man[t]['suite'] == 'idcon_hprd_h'}
    specs = {engine: ([base, engine + '_pruned', engine + '_seeded'], ifcl, 3) for engine, base in DB.items()}
    specs['held'] = HELD, held, 1
    specs['resident'] = RESIDENT, ifcl | hprd, 3
    batches = {}
    grouped = defaultdict(list)
    for batch, (methods, ids, repeats) in specs.items():
        expected = {(rep, m, t) for rep in range(repeats) for m in methods for t in ids}
        rows = pv.jl(RAW / ('neo4j_serial.jsonl' if batch == 'neo4j' else batch + '.jsonl'))
        for r in rows:
            tid = r['task_id']
            expected.remove((r['repeat'], r['method'], tid))
            assert r['suite'] == man[tid]['suite'] and r['group_id'] == man[tid]['group_id']
            assert r['batch'] == batch and r['budget'] == 2 and refs[tid]['complete']
            if r['outcome'] != 'NO_ANSWER':
                assert r['certified'] and r['seconds'] <= 2 and r['outcome'] == refs[tid]['label'], (tid, r)
            grouped[tid].append(r)
        assert not expected, (batch, 'missing keys', len(expected))
        batches[batch] = rows
    replayed = 0
    for tid, rows in grouped.items():
        t = man[tid]
        space = Space(load_identity(t['identity_file']))
        obs = read(ROOT / t['tables_file'])
        tables = {int(k): v for k, v in obs['role_states'].items()}
        for r in rows:
            states = [check_identity(space, tables, obs['global_state'], y) for y in r['mappings']]
            assert None not in states, (tid, r['method'])
            if r['certified']:
                assert states, (tid, r['method'])
                if r['outcome'] == 'UNKNOWN':
                    assert 1 in states or {0, 2} <= set(states)
                else:
                    assert set(states) == {0 if r['outcome'] == 'SATISFIES' else 2}
            replayed += len(states)
    return batches, replayed


def spread(v):
    return str(min(v)) if min(v) == max(v) else f'{min(v)}--{max(v)}'


def repeat_table(paper, batches, refs, macros):
    db = {}
    lines = []
    for engine, base in DB.items():
        if lines:
            lines.append(r'\midrule')
        for m, form in [(base, 'Full'), (engine+'_pruned', 'Pruned'), (engine+'_seeded', 'Seeded')]:
            passes = []
            for rep in range(3):
                rows = [r for r in batches[engine] if r['method'] == m and r['repeat'] == rep]
                stats_, _ = summarize([endpoint(r, refs[r['task_id']]) for r in rows])
                stats_['failure'] = dict(Counter(pv.db_kind(r) for r in rows if not r['certified']))
                passes.append(stats_)
            db[m] = passes
            name = pv.NAMES[base] if m == base else ''
            lines.append(row(name, form, *[f"{s['first']}/{s['full']}" for s in passes],
                             spread([round(s['full_par']) for s in passes])))
            prefix = 'neo' if engine == 'neo4j' else engine
            macros[prefix + form + 'Range'] = spread([s['full'] for s in passes])
    macros.update(panelN=passes[0]['n'], panelRooms=passes[0]['groups'])
    table(paper, 'rewrites', r'One worker, \panelN{} IFC-L tasks on \panelRooms{} Clinic anchors. '
          r'Each pass gives first responses / diagnoses in 2\,s. The last column gives the range of diagnosis PAR-2 (ms).',
          'llrrrr', 'Engine & Form & Pass 1 & Pass 2 & Pass 3 & PAR-2', lines)
    return db


def held_table(paper, rows, refs, macros):
    summary, _ = compare(rows, refs)
    lines = []
    for m in HELD:
        d = summary[m]
        lines.append(row(pv.NAMES[m], d['first'], d['full'], ms(d['median_first']), ms(d['delta']),
                         f"{d['first_par']:.0f}/{d['full_par']:.0f}"))
    for m, name in [('glasgow', 'heldGl'), ('glasgow_staged', 'heldStage'), ('sunluo','heldSun'), ('sat_incremental','heldInc')]:
        macros[name + 'First'] = summary[m]['first']
        macros[name + 'Full'] = summary[m]['full']
    macros.update(heldN=d['n'], heldGroups=d['groups'])
    table(paper, 'held', r'HPRD-H on one worker (\heldN{} tasks, \heldGroups{} patterns). '
          r'$F,D$ as in Table~\ref{tab:endpoints}. Median first response, added time and PAR-2 at both endpoints in ms.',
          'lrrrrr', r'Adapter & $F$ & $D$ & First & $\Delta$ & PAR-2 ($F/D$)', lines)
    return summary


def resident_table(paper, runs, macros):
    out = {}
    lines = []
    for suite, name, short in [('idcon_hprd','HPRD','Protein'), ('idcon_ifc_l','IFC-L','Route')]:
        rows = [r for r in runs if r['suite'] == suite]
        common = {r['task_id'] for r in rows} - {r['task_id'] for r in rows if not r['certified']}
        if lines:
            lines.append(r'\midrule')
        for m, label in zip(RESIDENT, ('LAD call', 'LAD resident', 'Sun--Luo call', 'Sun--Luo resident')):
            pool = [r for r in rows if r['method'] == m]
            paired = [r for r in pool if r['task_id'] in common]
            counts = [sum(r['certified'] for r in pool if r['repeat'] == rep) for rep in range(3)]
            def timings(r, fields):
                entries = r['engine_info'][1:] if m == 'sunluo' else r['engine']
                assert entries and all(k in e for e in entries for k in fields), (r['task_id'], m)
                return sum(e[k] for e in entries for k in fields) / 1000
            def typical(f):
                per_task = defaultdict(list)
                for r in paired:
                    per_task[r['task_id']].append(f(r))
                assert all(len(times) == 3 for times in per_task.values())
                return stats.median(stats.median(times) for times in per_task.values())
            prep = ['init_us'] if m.startswith('lad') else ['filter_us', 'table_us']
            d = dict(total=typical(lambda r: r['seconds']*1000), load=typical(lambda r: timings(r, ['load_us'])),
                     init=typical(lambda r: timings(r, prep)), search=typical(lambda r: timings(r, ['search_us'])),
                     count=counts, common=len(common), tasks=len(pool)//3,
                     setup=med(r['load']*1000 for r in pool if r.get('load') is not None))
            out[suite+'|'+m] = d
            lines.append(row(name if m == 'lad_state' else '', label, spread(counts), ms(d['total']),
                             f"{d['load']:.2f}", f"{d['init']:.2f}", f"{d['search']:.2f}"))
            if m.startswith('lad'):
                prefix = 'lad' + short + ('Warm' if m.endswith('resident') else 'Cold')
                macros[prefix] = ms(d['total'])
                macros[prefix+'Search'] = f"{d['search']:.2f}"
                macros[prefix+'Load'] = f"{d['load']:.2f}"
                macros[prefix+'Init'] = f"{d['init']:.2f}"
                if d['setup'] is not None:
                    macros[prefix+'Setup'] = ms(d['setup'])
        macros['matched'+short] = d['common']
        macros['sample'+short] = d['tasks']
    table(paper, 'residentpaired', r'One worker, three passes. Done gives the range per pass. '
          r'Median task times (ms) use per-task medians on common completions '
          r'(\matchedProtein/\sampleProtein{} HPRD, \matchedRoute/\sampleRoute{} IFC-L). '
          r'Init includes LAD filtering or Sun--Luo filtering and indexing. Total includes adapter time.',
          'llrrrrr', 'Suite & Adapter & Done & Total & Load & Init & Search', lines)
    return out


def join_counts(space):
    """Bag sizes at the last expansion before r8 filtering, for the two nine-role plans."""
    adj, domain = space.adj, space.unary
    before = delayed = 0
    for b in domain[2]:
        for d in adj[b] & domain[1]:
            for e in (adj[b] & domain[3]) - {d}:
                for a in (adj[e] & domain[4]) - {b}:
                    # r0 ranges over neighbours of d. Both r5 and r8 expand from a.
                    branches = len(adj[d]) * len(adj[a]) ** 2
                    before += branches * len(adj[b] & domain[7])
                    delayed += branches * len(adj[b])
    return before, delayed


def profile_peak(record):
    profile = record['profile']
    if profile['status'] != 'ok':
        return None
    if record['engine'] == 'kuzu':
        return max(map(int, re.findall(r'NumOutputTuples:\s*(\d+)', profile['data'])))
    nodes = [profile['data']]
    sizes = []
    while nodes:
        node = nodes.pop()
        nodes.extend(node.get('children', []))
        if 'JOIN' in node.get('operator_name', ''):
            sizes.append(node['operator_cardinality'])
    return max(sizes)


def plan_table(paper, man, macros):
    rows, plans = [], {}
    panel = sample(man, 'idcon_ifc_l', 3)
    for hops in (3, 4, 6):
        if rows:
            rows.append(r'\midrule')
        for form, name in [('base', 'Full'), ('pruned', 'Pruned'), ('seeded', 'Seeded')]:
            cells = []
            tasks = set()
            for engine in ('kuzu', 'duckdb'):
                key = f'{hops}_{engine}_{form}'
                with gzip.open(RAW / 'plans' / (key + '.json.gz'), 'rt', encoding='utf8') as f:
                    record = json.load(f)
                tid = record['task_id']
                tasks.add(tid)
                assert tid in panel and man[tid]['params']['hops'] == hops and man[tid]['query_set'] == 'route_rated'
                assert record['engine'] == engine and record['form'] == form
                fetch = record['fetch']
                assert all(record[p]['query'] == fetch['query'] for p in ['explain', 'profile'])
                assert record['explain']['status'] == 'ok'
                space = Space(load_identity(man[tid]['identity_file']))
                if fetch['status'] == 'ok':
                    assert check_identity(space, {}, 0, fetch['data']) == 0
                    time = ms(1000 * fetch['seconds'])
                elif fetch['status'] == 'timeout':
                    time = 'T'
                else:
                    assert 'Buffer manager' in fetch['detail']
                    time = 'M'
                peak = profile_peak(record)
                rss = round(fetch['peak_kib']/1024)
                plans[key] = dict(task=tid, inequalities=fetch['inequalities'], fetch=fetch['status'],
                                  elapsed_ms=1000*fetch['seconds'], rss_mib=rss, peak=peak)
                cells.extend([time, rss, f'{peak:,}' if peak is not None else '--'])
            assert len(tasks) == 1
            rows.append(row(record['roles'] if form == 'base' else '', name, *cells))
        assert len({v['task'] for k, v in plans.items() if k.startswith(str(hops) + '_')}) == 1
    table(paper, 'plans', r'Rated routes, first fetch (ms), peak process RSS (MiB), and largest profiled operator output '
          r'(Rows, joins for DuckDB). T denotes 2\,s expiry, M a full buffer pool. Separate 10\,s profiles supply rows where available.',
          'rlrrrrrr', r'& & \multicolumn{3}{c}{' + pv.NAMES['kuzu_cypher'] + r'} & \multicolumn{3}{c}{DuckDB}\\' + '\n'
          + r'\cmidrule(lr){3-5}\cmidrule(lr){6-8}' + '\nRoles & Form & ms & RSS & Rows & ms & RSS & Rows', rows)
    full = plans['3_kuzu_base']
    before, delayed = join_counts(Space(load_identity(man[full['task']]['identity_file'])))
    assert before == full['peak']
    large = {}
    for phase, method in [('DB1','kuzu_pruned'), ('DB4','kuzu_4t_pruned')]:
        block = [r for r in pv.load(phase) if r['method'] == method and man[r['task_id']]['suite'] == 'idcon_ifc_l']
        large[phase] = {r['task_id'] for r in block if r['certified']}
    assert large['DB1'] == large['DB4']
    for length, label in zip((3, 4, 6), ('Short', 'Middle', 'Long')):
        tid = plans[f'{length}_kuzu_base']['task']
        macros['plan' + label + 'Room'] = man[tid]['params']['anchor']
    macros.update(planFullPred=full['inequalities'], planPrunedPred=plans['3_kuzu_pruned']['inequalities'],
                  planBefore=f'{before:,}', planAfter=f'{delayed:,}', planSeedPeak=f"{plans['3_kuzu_seeded']['peak']:,}",
                  planDuckWide=f"{plans['4_duckdb_pruned']['peak']:,}", planDuckSeed=f"{plans['4_duckdb_seeded']['peak']:,}")
    return dict(plans=plans, typed=before, delayed=delayed, same_completed=len(large['DB1']))


def main(paper):
    (paper / 'tables').mkdir(parents=True, exist_ok=True)
    frozen = read(RAW / 'sha256.json')
    for path, expected in frozen.items():
        assert digest(ROOT / path) == expected, path
    refs, man = pv.references()
    hist, diff = historical(refs, man)
    ctrl = controlled(refs, man)
    macros = {}
    archive_tables(paper, hist, diff, ctrl, macros)
    branches = branch_table(paper, refs, man, macros)
    plans = plan_table(paper, man, macros)
    refs.update(pv.pr.hprdh_refs())
    man.update({t['task_id']: dict(t, suite='idcon_hprd_h')
                for t in read(ROOT / 'data/processed/idcon_hprd_h/manifest.json')})
    batches, replayed = verify_runs(refs, man)
    counts = {b: len(v) for b, v in batches.items()}
    db = repeat_table(paper, batches, refs, macros)
    held = held_table(paper, batches['held'], refs, macros)
    resident = resident_table(paper, batches['resident'], macros)
    macros.update(pairedRuns=f'{sum(counts.values()):,}', pairedReplay=f'{replayed:,}')
    assert all(key.isalpha() for key in macros)
    result = dict(historical=hist, comparison=diff, controlled=ctrl, plans=plans, branches=branches, counts=counts,
                  replayed=replayed, rewrites=db, held=held, resident=resident)
    (paper / 'results_macros_paired.tex').write_text(''.join(pv.macro(k,v) for k,v in sorted(macros.items())), encoding='utf8')
    (paper / 'analysis_summary_paired.json').write_text(json.dumps(result, indent=2, sort_keys=True)+'\n', encoding='utf8')
    print('Paired study:', counts, 'witnesses replayed:', replayed)
