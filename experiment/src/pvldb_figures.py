"""Figures of the PVLDB paper, drawn from results/pvldb/figure_data.json (written by pvldb_reanalysis.py).

    python pvldb_figures.py <paper_dir>      # writes <paper_dir>/figures/fig_completion.pdf, fig_divergence.pdf, fig_percall.pdf

Plain matplotlib; no number is computed here that the tables do not also report.
"""
import json, sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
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


if __name__ == '__main__':
    main(sys.argv[1])
