"""Figures of the PVLDB paper, drawn from results/pvldb/figure_data.json (written by pvldb_reanalysis.py).

    python pvldb_figures.py <paper_dir>      # writes <paper_dir>/figures/fig_completion.pdf, fig_divergence.pdf, fig_percall.pdf

Use --controls for the current PVLDB figures, based on the verified analysis summaries.
"""
import json, sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, Rectangle  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'results/pvldb/figure_data.json'
# one colour per method across all figures (Okabe-Ito based; grey for the comparators drawn thin)
COL = {'lad_state': '#0072B2', 'glasgow_staged': '#56B4E9', 'glasgow': '#9ecae1', 'whole_cp': '#E69F00',
       'traditional_cp': '#F0C674', 'sat_cadical': '#009E73', 'sat_incremental': '#7fc9a7', 'asp_cautious': '#CC79A7',
       'enum_glasgow': '#bbbbbb', 'enum_nx': '#bbbbbb', 'kuzu_cypher': '#D55E00', 'duckdb_sql': '#8c510a',
       'sunluo': '#555555'}
SHOW = ['lad_state', 'glasgow_staged', 'whole_cp', 'sat_cadical', 'sat_incremental', 'asp_cautious', 'kuzu_cypher',
        'duckdb_sql', 'sunluo']
LS = {'sunluo': (0, (4, 2)), 'sat_incremental': (0, (1.5, 1)), 'duckdb_sql': (0, (5, 1.5, 1, 1.5))}


def style():
    plt.rcParams.update({'font.size': 7, 'axes.labelsize': 7, 'axes.titlesize': 7, 'legend.fontsize': 6.5,
                         'xtick.labelsize': 6.5, 'ytick.labelsize': 6.5, 'axes.spines.top': False,
                         'axes.spines.right': False, 'pdf.fonttype': 42, 'ps.fonttype': 42, 'axes.titlelocation': 'left',
                         'legend.frameon': False, 'lines.linewidth': 1.1, 'savefig.bbox': 'tight', 'savefig.pad_inches': 0.02})


def secs(x, _):
    return f'{x:g}'


def completion(d, out):
    groups = ['hardcore', 'hprdx', 'cora', 'pubmed']
    fig, axes = plt.subplots(1, 4, figsize=(7.0, 2.25), sharey=True)
    handles = {}
    for ax, g in zip(axes, groups):
        c = d['curves'][g]
        n = c['tasks']
        for m in SHOW:
            if m not in c['methods']:
                continue
            v = c['methods'][m]
            end = 10.0 if v['rerun'] else 2.0
            ts = [t for t in v['times'] if t <= end]
            xs = [0.01] + [max(t, 0.01) for t in ts] + [end]
            ys = [0] + [100 * (i + 1) / n for i in range(len(ts))] + [100 * len(ts) / n]
            h, = ax.step(xs, ys, where='post', color=COL[m], linestyle=LS.get(m, '-'),
                         lw=1.6 if m in ('lad_state', 'sat_cadical') else 1.0)
            handles[m] = (h, v['name'])
        ax.axvline(2.0, color='#999999', lw=0.6, ls=':')
        ax.set_xscale('log'); ax.set_xlim(0.01, 10); ax.set_ylim(-2, 102)
        ax.xaxis.set_major_formatter(FuncFormatter(secs))
        ax.set_xticks([0.01, 0.1, 1, 10])
        if ax is not axes[0]:
            ax.set_xticklabels(['', '0.1', '1', '10'])
        ax.set_title(f"{c['title']} ({n})")
    axes[0].set_ylabel('tasks answered correctly (%)')
    hs = [handles[m] for m in SHOW if m in handles]
    fig.subplots_adjust(wspace=0.1, bottom=0.36)
    fig.supxlabel('time budget per task (s, log scale)', y=0.19, fontsize=7)
    fig.legend([h for h, _ in hs], [n for _, n in hs], loc='lower center', ncol=5, bbox_to_anchor=(0.5, -0.01),
               handlelength=2.4, columnspacing=1.2)
    fig.savefig(out)
    plt.close(fig)


def divergence(d, out):
    bars = d['divergence']
    fig, ax = plt.subplots(figsize=(3.35, 2.15))
    labels, forced, other, ys = [], [], [], []
    y = 0
    prev = None
    for b in bars:
        if prev is not None and b['group'] != prev:
            y += 0.6
        prev = b['group']
        n = max(b['tasks'], 1)
        forced.append(100 * b['forced'] / n); other.append(100 * (b['divergent'] - b['forced']) / n)
        labels.append(f"{b['group']}: {b['label']}"); ys.append(y)
        y += 1
    ax.barh(ys, forced, color='#D55E00', height=0.7, label='forced ($\\{S,V\\}$): any single match is wrong')
    ax.barh(ys, other, left=forced, color='#F4B183', height=0.7, label='divergent, some identity in $U$')
    for yy, f, o in zip(ys, forced, other):
        ax.text(f + o + 1.5, yy, f'{f + o:.0f}%', va='center', fontsize=6.5)
    ax.set_yticks(ys); ax.set_yticklabels(labels)
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xlabel('tasks whose identities disagree (%)')
    ax.legend(loc='lower left', bbox_to_anchor=(-0.02, 1.0), ncol=1, handlelength=1.2)
    fig.savefig(out)
    plt.close(fig)


def percall(d, out):
    hosts = ['ifc_clinic', 'cite_cora', 'hprd', 'cite_pubmed']
    names = {'ifc_clinic': 'Clinic', 'cite_cora': 'Cora', 'hprd': 'HPRD', 'cite_pubmed': 'PubMed'}
    size = d['host_size']
    fig, ax = plt.subplots(figsize=(3.35, 2.0))
    meth = ['lad_state', 'glasgow', 'glasgow_staged', 'whole_cp', 'sat_cadical', 'sat_incremental', 'kuzu_cypher', 'duckdb_sql']
    label = {'lad_state': 'LAD', 'glasgow': 'Glasgow', 'glasgow_staged': 'Glasgow-staged', 'whole_cp': 'CP-SAT',
             'sat_cadical': 'SAT', 'sat_incremental': 'SAT-inc', 'kuzu_cypher': 'Kùzu', 'duckdb_sql': 'DuckDB'}
    ends = []
    for m in meth:
        xs, ys = [], []
        for h in hosts:
            v = d['probe'].get(h, {}).get(m)
            if v is not None:
                xs.append(size[h]); ys.append(max(v, 0.05))
        if xs:
            ax.plot(xs, ys, marker='o', ms=2.5, color=COL[m], linestyle=LS.get(m, '-'), lw=1.0)
            ends.append([ys[-1], xs[-1], m])
    ends.sort()
    for i in range(1, len(ends)):          # keep end labels apart (factor 1.45 on the log axis)
        ends[i][0] = max(ends[i][0], ends[i - 1][0] * 1.45)
    for y, x, m in ends:
        ax.text(x * 1.08, y, label[m], color=COL[m], va='center', fontsize=6)
    ax.set_xscale('log'); ax.set_yscale('log')
    ax.set_xticks([size[h] for h in hosts]); ax.set_xticklabels([f"{names[h]}\n{size[h] / 1000:.1f}k" for h in hosts])
    ax.minorticks_off()
    ax.yaxis.set_major_formatter(FuncFormatter(lambda x, _: f'{x:g}'))
    ax.set_xlim(1300, 60000)
    ax.set_ylabel('cost of one call (ms)')
    ax.set_xlabel('host graph (entities)')
    fig.savefig(out)
    plt.close(fig)


def main(paper):
    style()
    d = json.loads(DATA.read_text())
    fd = Path(paper) / 'figures'
    fd.mkdir(parents=True, exist_ok=True)
    completion(d, fd / 'fig_completion.pdf')
    divergence(d, fd / 'fig_divergence.pdf')
    percall(d, fd / 'fig_percall.pdf')
    print('FIGURES WRITTEN', fd)


# Current PVLDB paper. Coordinates are in PDF points at the printed column widths.
INK = '#18232D'
BLUE = '#1865A5'
ORANGE = '#C45016'
TEAL = '#007D70'
VIOLET = '#784B96'
SLATE = '#47596C'
GUIDE = '#C8D1D9'
DASH = (0, (3.5, 2))
DOT = (0, (1.1, 1.6))
METHODS = {
    'lad_state': ('LAD', ORANGE, 's', '-'),
    'glasgow_staged': ('Staged', SLATE, 'v', (0, (4, 1.6, 1, 1.6))),
    'sat_cadical': ('SAT', BLUE, 'o', '-'),
    'sat_incremental': ('SAT-inc', VIOLET, 'D', DASH),
    'sunluo': ('Sun–Luo', TEAL, '^', DOT),
}
PLOT_STYLE = {
    'font.family': 'sans-serif', 'font.sans-serif': ['Arial', 'Liberation Sans', 'DejaVu Sans'],
    'font.size': 8, 'mathtext.fontset': 'stix', 'axes.labelsize': 8,
    'axes.linewidth': .52, 'axes.edgecolor': INK, 'axes.labelcolor': INK,
    'axes.spines.top': True, 'axes.spines.right': True, 'axes.labelpad': 2,
    'axes.axisbelow': True, 'text.color': INK, 'xtick.color': INK, 'ytick.color': INK,
    'xtick.labelsize': 7.3, 'ytick.labelsize': 7.3,
    'xtick.major.size': 2.2, 'ytick.major.size': 2.2,
    'xtick.major.width': .5, 'ytick.major.width': .5,
    'xtick.major.pad': 2, 'ytick.major.pad': 2,
    'legend.frameon': False, 'legend.fontsize': 7.8, 'legend.borderpad': 0,
    'legend.handletextpad': .45, 'legend.columnspacing': 1.45,
    'pdf.fonttype': 42, 'ps.fonttype': 42, 'svg.fonttype': 'none',
    'svg.hashsalt': 'IdCon', 'savefig.bbox': None, 'hatch.linewidth': .45,
    'path.simplify': False, 'lines.solid_capstyle': 'butt',
}


def canvas(height, width=504):
    return plt.figure(figsize=(width / 72, height / 72), facecolor='white')


def panel(fig, left, right, bottom=37, top=124):
    w, h = fig.get_size_inches() * 72
    return fig.add_axes([left / w, bottom / h, (right - left) / w, (top - bottom) / h])


def subcaption(ax, letter, title):
    pos = ax.get_position()
    fig = ax.figure
    fig.text(pos.x0 + pos.width / 2, 5.7 / (72 * fig.get_figheight()),
             r'$\mathbf{(' + letter + ')}$ ' + title, family='STIXGeneral', fontsize=9.4,
             ha='center', va='center')


def key(fig, handles, center, *, gap=1.45, length=2.2, y=7, size=7.8):
    w, h = fig.get_size_inches() * 72
    fig.legend(handles=handles, ncol=len(handles), loc='center', fontsize=size,
               bbox_to_anchor=(center / w, 1 - y / h), handlelength=length, columnspacing=gap)


def save_plot(fig, output, stem):
    for ext, metadata in [('pdf', {'CreationDate': None}), ('svg', {'Date': None})]:
        fig.savefig(output / f'{stem}.{ext}', metadata={'Creator': 'IdCon benchmark', **metadata})
    plt.close(fig)


def line_style(color, marker, dash):
    return dict(color=color, marker=marker, linestyle=dash, lw=1.25, markersize=3.35,
                markerfacecolor='white', markeredgewidth=.85, markeredgecolor=color)


def time_axis(ax, *, seconds=False, compact=False, ylabel=None):
    ax.set_ylim(-3.5, 103.5)
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.grid(axis='y', color=GUIDE, linewidth=.45, linestyle=(0, (2.4, 2.4)))
    if ylabel:
        ax.set_ylabel(ylabel)
    else:
        ax.tick_params(labelleft=False)
    if seconds:
        ax.set_xlim(0, 2000)
        ax.set_xticks([0, 500, 1000, 1500, 2000], ['0', '0.5', '1', '1.5', '2'])
        ax.set_xlabel('Elapsed time (s)')
    else:
        ax.set_xscale('log')
        ax.set_xlim(3, 2000)
        ticks = [5, 50, 500, 2000] if compact else [5, 20, 100, 500, 2000]
        ax.set_xticks(ticks, [f'{v:,}' for v in ticks])
        ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
        ax.set_xlabel('Time (ms, log scale)' if compact else 'Elapsed time (ms, log scale)')


def curve(ax, times, denominator, spec, phase=0):
    """Plot every observed event. Symbols distinguish coincident curves in print."""
    name, color, marker, dash = spec
    times = np.sort(np.asarray(times, dtype=float))
    assert 0 <= len(times) <= denominator and denominator > 0
    assert np.all((times >= 0) & (times <= 2000))
    start = 0 if ax.get_xscale() == 'linear' else 1
    x = np.r_[start, times, 2000]
    y = 100 * np.r_[0, np.arange(1, len(times) + 1), len(times)] / denominator
    # Mark real completions at roughly equal distances on the printed curve.
    # Omit points touching the frame, especially the artificial 0 and 2 s bounds.
    points = ax.transData.transform(np.column_stack((times, y[1:-1])))
    distance = np.hypot(*np.diff(points, axis=0).T).cumsum()
    targets = np.arange(.10 + phase * .035, 1, .235)
    indices = np.searchsorted(distance, targets * distance[-1]) + 1 if len(distance) else []
    marks = [i + 1 for i in np.unique(indices).astype(int)
             if ax.bbox.xmin + 3.5 < points[i, 0] < ax.bbox.xmax - 3.5]
    line, = ax.step(x, y, where='post', label=name, markevery=marks,
                    **line_style(color, marker, dash))
    return line


def restore_plot(transitions, out):
    fig = canvas(93, 240)
    ax = panel(fig, 0, 240, 0, 93)
    ax.set(xlim=(0, 240), ylim=(0, 93))
    ax.set_axis_off()
    for x, heading in [(1, 'Masked'), (57, 'Rooms'), (158, 'After restoring the zone')]:
        ax.text(x, 87, heading, ha='left' if x == 1 else 'center', va='center', weight='bold')
    ax.hlines(80, .5, 239.5, color=INK, lw=.55)
    swatches = [
        Patch(facecolor=BLUE, label=r'Only $S$'),
        Patch(facecolor='#F5B469', edgecolor='#B55413', lw=.45, label=r'Only $V$'),
        Patch(facecolor='#D5CBE7', edgecolor='#826AA5', lw=.45, hatch='////', label=r'Both $S$ and $V$'),
    ]
    left, width = 77, 162
    for y, support in zip([69, 51, 33], ['U', 'SU', 'SUV']):
        counts = [transitions.get(f'{support}_{state}', 0) for state in ('S', 'V', 'SV')]
        total = sum(counts)
        ax.text(1, y, r'$\{' + ','.join(support) + r'\}$', fontsize=8.9, va='center')
        ax.text(57, y, str(total), ha='center', va='center', fontsize=8.3)
        x = left
        for n, swatch in zip(counts, swatches):
            if not n:
                continue
            size = width * n / total
            bar = Rectangle((x, y - 6.6), size, 13.2)
            bar.update_from(swatch)
            ax.add_patch(bar)
            # A knockout keeps the printed count legible over the hatching.
            bg = dict(facecolor=swatch.get_facecolor(), edgecolor='none', pad=.45) if swatch.get_hatch() else None
            ax.text(x + size / 2, y, str(n), ha='center', va='center', weight='bold',
                    color='white' if swatch is swatches[0] else INK, fontsize=7.9, bbox=bg)
            x += size
    for fraction, align in [(0, 'left'), (.5, 'center'), (1, 'right')]:
        ax.text(left + width * fraction, 19.8, f'{fraction:.0%}', ha=align, va='center', fontsize=7.1)
    key(fig, swatches, 120, length=1.55, gap=2.2, y=87, size=8)
    save_plot(fig, out, 'fig_restore')


def endpoints_plot(data, out):
    fig = canvas(144)
    den = sum(row['n'] for name, row in data['archive']['strata'].items() if name.startswith('hprd_'))
    modes = [('repeat', 'Calls', ORANGE, 's'), ('stream', 'Stream', BLUE, 'o')]
    for i, mode in enumerate(['eager', 'staged']):
        ax = panel(fig, 33 + 158 * i, 175 + 158 * i)
        time_axis(ax, seconds=True, ylabel='HPRD tasks reached (%)' if i == 0 else None)
        for j, (kind, label, color, marker) in enumerate(modes):
            obs = data['glasgow'][f'{mode}_{kind}']
            for k, (event, dash) in enumerate([('D', '-'), ('M', DASH)]):
                curve(ax, obs[event]['times'], den, (label, color, marker, dash), j + k * 2)
        subcaption(ax, 'ab'[i], mode.capitalize() + ' setup')
    handles = [Line2D([], [], label=lab, **line_style(c, m, '-')) for _, lab, c, m in modes]
    handles.extend([Line2D([], [], color=INK, lw=1.2, ls=ls, label=lab)
                    for lab, ls in [('Map', DASH), ('Verdict', '-')]])
    key(fig, handles, 183, gap=2.1)
    ax = panel(fig, 371, 493)
    time_axis(ax, ylabel='Diagnosed (%)')
    den = data['archive']['strata']['cite_Conflict']['n']
    lines = []
    for i, name in enumerate(['sunluo', 'sat_incremental', 'lad_call']):
        spec = METHODS['lad_state' if name == 'lad_call' else name]
        lines.append(curve(ax, data['cite']['conflict'][name]['D']['times'], den, spec, i))
    key(fig, lines, 430, gap=1.0, length=1.85, size=7.5)
    subcaption(ax, 'c', 'Cite conflicts')
    save_plot(fig, out, 'fig_endpoints')


def costs_plot(routes, out):
    fig = canvas(136)
    ax = panel(fig, 22, 139, top=116)
    ax.set(xlim=(0, 90), ylim=(-.55, 1.55))
    ax.set_yticks([1, 0], ['Call', 'Host'])
    ax.set_xticks([0, 20, 40, 60, 80])
    ax.set_xlabel('Mean added time (ms)')
    ax.grid(axis='x', color=GUIDE, lw=.45, linestyle=(0, (2.4, 2.4)))
    # The sub-millisecond components are too narrow to label inside the bars.
    # Align the unscaled component values with the bars on the same two rows.
    detail = panel(fig, 145, 250, top=116)
    detail.set(xlim=(0, 105), ylim=ax.get_ylim())
    detail.axis('off')
    centers = [12, 49, 88]
    parts = [('Load', BLUE), ('Initialize', '#E18426'), ('Outside', '#ACBED0')]
    for x, (label, color) in zip(centers, parts):
        detail.add_patch(Rectangle((x - 6, 1.46), 12, .09, fc=color, ec='none'))
        detail.text(x, 1.72, label, ha='center', va='bottom', fontsize=7.6, weight='bold')
    detail.hlines(.5, 0, 105, colors=GUIDE, lw=.55)
    for y, method in [(1, 'lad_call'), (0, 'lad_host')]:
        obs = routes[method]
        total, native = obs['width_extra'], obs['native_width']
        assert native['search'] == 0
        values = [native['load'], native['init'], total - native['load'] - native['init']]
        left = 0
        for x, (_, color), value in zip(centers, parts, values):
            ax.barh(y, value, left=left, height=.5, color=color)
            detail.text(x, y, f'{value:.2f}', va='center', ha='center', fontsize=8)
            left += value
        ax.annotate(f'{total:.1f}', (total, y), xytext=(2, 0), textcoords='offset points',
                    va='center', fontsize=7.6, weight='bold',
                    bbox=dict(facecolor='white', edgecolor='none', pad=.25))
    fig.text(125 / 504, 5.7 / 136, r'$\mathbf{(a)}$ LAD follow-ups after a satisfying map',
             family='STIXGeneral', fontsize=9.4, ha='center', va='center')
    ax = panel(fig, 284, 496, top=116)
    ax.set(xlim=(-1.5, 101.5), ylim=(0, 100), xlabel='Width checks (%)', ylabel='Mean time (ms)')
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.grid(axis='y', color=GUIDE, lw=.45, linestyle=(0, (2.4, 2.4)))
    for method, label, color, marker, dash in [
            ('lad_call', 'LAD call', ORANGE, 's', '-'), ('sat_call', 'SAT call', BLUE, 'o', '-'),
            ('lad_host', 'LAD host', ORANGE, '^', DASH), ('host_or', 'SAT host', BLUE, 'D', DASH)]:
        r = routes[method]['rules']
        ax.plot([0, 100], [r['route_rated'], r['route']], label=label, **line_style(color, marker, dash))
    mix = routes['comparisons']['perCall']['mixture']
    cross = mix['cross']
    cost = mix['route']['first'] * cross / 100 + mix['route_rated']['first'] * (1 - cross / 100)
    ax.vlines(cross, 0, cost, color=SLATE, lw=.75, ls=DOT)
    ax.plot(cross, cost, 'o', mec='white', mew=.65, ms=4.8, color=INK, zorder=6)
    ax.annotate(f'{cross:.1f}%', (cross, cost), xytext=(cross, 73), ha='center', fontsize=8,
                weight='bold', arrowprops=dict(arrowstyle='-', color=INK, lw=.65, shrinkB=3))
    key(fig, ax.lines[:4], 390, length=1.95, gap=1.1, size=7.6)
    subcaption(ax, 'b', 'Diagnosis cost by workload mix')
    save_plot(fig, out, 'fig_costs')


def diagnostics_plot(data, by_size, out):
    fig = canvas(144)
    ax = panel(fig, 40, 193, bottom=41)
    groups = [('enum_nx', 'Enum-VF2'), ('neo4j_cypher', 'Neo4j'),
              ('kuzu_cypher', 'Kùzu'), ('duckdb_sql', 'DuckDB')]
    cols = [(role, n) for role, _, n in by_size[groups[0][0]]]
    cmap = matplotlib.colors.LinearSegmentedColormap.from_list('completion', ['#F1F4F7', '#95BCD5', '#185A91'])
    scale = panel(fig, 79, 154, bottom=135, top=139)
    scale.pcolormesh(np.linspace(0, 1, 128)[None, :], cmap=cmap, edgecolors='face', linewidth=.25)
    scale.axis('off')
    for x, align, label in [(76, 'right', '0%'), (157, 'left', '100%')]:
        fig.text(x / 504, 137 / 144, label, ha=align, va='center', fontsize=7.4)
    for y, (method, _) in enumerate(groups):
        assert cols == [(role, n) for role, _, n in by_size[method]]
        for x, (_, done, n) in enumerate(by_size[method]):
            p = done / n
            ax.add_patch(Rectangle((x - .5, y - .5), 1, 1, fc=cmap(p), ec='white', lw=.85))
            ax.text(x, y, f'{p * 100:.0f}', ha='center', va='center', fontsize=7.8,
                    color='white' if p >= .74 else INK)
    ax.set_xlim(-.5, len(cols) - .5)
    ax.set_ylim(len(groups) - .5, -.5)
    ax.set_xticks(range(len(cols)), [f'{role}\n({n})' for role, n in cols])
    ax.set_yticks(range(len(groups)), [label for _, label in groups], fontsize=7.7)
    ax.set_xlabel('Roles (rooms in group)', labelpad=1.4)
    ax.tick_params(length=0, pad=2)
    for spine in ax.spines.values():
        spine.set_visible(False)
    subcaption(ax, 'a', 'Rated routes')
    for i, (name, base) in enumerate([('Kùzu', 'kuzu_cypher'), ('DuckDB', 'duckdb_sql')]):
        ax = panel(fig, 231 + 139 * i, 354 + 139 * i)
        time_axis(ax, ylabel='Diagnosed (%)' if not i else None)
        prefix = base.split('_')[0]
        specs = [(base, 'Full', SLATE, 's', DOT), (prefix + '_pruned', 'Pruned', ORANGE, '^', DASH),
                 (prefix + '_seeded', 'Seeded', BLUE, 'o', '-')]
        for j, (method, *spec) in enumerate(specs):
            obs = data[method]
            curve(ax, obs['times'], obs['n'], spec, j)
        subcaption(ax, 'bc'[i], name)
    key(fig, ax.lines, 362, gap=2.2)
    save_plot(fig, out, 'fig_diagnostics')


def archive_plot(archive, out):
    fig = canvas(157)
    suites = [('hardcore', 'Hard core'), ('hprdx', 'HPRD-X'), ('pubmed', 'PubMed')]
    for i, (suite, name) in enumerate(suites):
        ax = panel(fig, 31 + 117 * i, 133 + 117 * i, top=136)
        time_axis(ax, compact=True, ylabel='Diagnosed (%)' if i == 0 else None)
        obs = archive['initial'][suite]
        for j, (method, spec) in enumerate(METHODS.items()):
            curve(ax, obs[method], obs['n'], spec, j)
        subcaption(ax, 'abc'[i], name)
    key(fig, ax.lines, 197, gap=1.65)
    ax = panel(fig, 393, 502, top=136)
    ax.set(ylim=(0, 60), xlim=(-.51, 2.51), xlabel='Budget (s)')
    ax.set_xticks([0, 1, 2], ['2', '10', '60'])
    ax.set_yticks([0, 20, 40, 60])
    ax.grid(axis='y', color=GUIDE, lw=.45, linestyle=(0, (2.4, 2.4)))
    handles = []
    for i, (name, method, hatch) in enumerate([('Stage', 'glasgow_staged', '///'),
                                              ('Sat', 'sat_cadical', ''), ('Inc', 'sat_incremental', '...')]):
        label, color, _, _ = METHODS[method]
        heights = archive['hardx'][name]
        bars = ax.bar(np.arange(3) + (i - 1) * .28, heights, width=.26, color=color,
                      edgecolor='white', linewidth=.25, hatch=hatch, label=label)
        ax.bar_label(bars, padding=1.4, fontsize=7.1)
        handles.append(bars)
    key(fig, handles, 447, gap=.8, length=1.15, size=7.15)
    subcaption(ax, 'd', 'Hard-X tasks')
    save_plot(fig, out, 'fig_completion6')


def controls(paper):
    """Build all five quantitative figures from the verified analysis summaries."""
    paper = Path(paper)
    data = json.loads((paper / 'analysis_summary_controls.json').read_text(encoding='utf8'))
    audit = json.loads((paper / 'analysis_summary_workstation.json').read_text(encoding='utf8'))['audit']
    out = paper / 'figures'
    out.mkdir(exist_ok=True)
    with matplotlib.rc_context(PLOT_STYLE):
        restore_plot(data['bindings']['clinic']['transitions'], out)
        endpoints_plot(data, out)
        costs_plot(data['routes'], out)
        diagnostics_plot(data['db'], audit['by_size'], out)
        archive_plot(data['archive'], out)


def export_artwork(paper, folder):
    """Export the Clinic diagram and quantitative figures from their PDF and SVG originals."""
    import shutil
    import subprocess
    import tempfile

    stems = {'01_task': 'fig1_task', '02_restore': 'fig_restore', '03_endpoints': 'fig_endpoints',
             '04_costs': 'fig_costs', '05_diagnostics': 'fig_diagnostics', 'A1_completion': 'fig_completion6'}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for fmt in ['PDF', 'SVG', 'PNG_1200dpi']:
            (work / fmt).mkdir()
        for number, stem in stems.items():
            name = 'Fig' + number
            master = work / 'PDF' / (name + '.pdf')
            vector = work / 'SVG' / (name + '.svg')
            for target in (master, vector):
                shutil.copyfile(paper / 'figures' / (stem + target.suffix), target)
            subprocess.run(['pdftoppm', '-singlefile', '-png', '-r', '1200', str(master),
                            str(work / 'PNG_1200dpi' / name)], check=True)
        for fmt in ['PDF', 'SVG', 'PNG_1200dpi']:
            shutil.copytree(work / fmt, folder / fmt, dirs_exist_ok=True)


if __name__ == '__main__':
    if '--comparison' in sys.argv or '--controls' in sys.argv:
        controls(sys.argv[1])
    else:
        main(sys.argv[1])
