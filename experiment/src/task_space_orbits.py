"""Embedding multiplicity on the IdCon task identity space, up to query symmetry.

The stage-2 Glasgow counts (results/revision_r1/hprd_embedding_counts.jsonl) give, per
query, the number of embeddings under the third-party semantics (every query vertex
matches its own label) and on the IdCon identity space (checked roles free, the other
roles restricted to their label).  This script divides the identity-space count by the
number of automorphisms of the query that preserve the label of every unchecked role
and map checked roles to checked roles (the symmetries of the identity space), so that
'more than one orbit' means genuinely different placements on the same space on which
divergence and first-match errors are measured.  Needs the upstream query files
(tools/fetch_sunluo_hprd.sh, fetch_cemr_queries.sh).

    python task_space_orbits.py      -> results/pvldb/task_space_orbits.json
"""
import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import networkx as nx  # noqa: E402
from networkx.algorithms.isomorphism import GraphMatcher, categorical_node_match  # noqa: E402
from external_hprd import parse  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def main():
    counts = [json.loads(l) for l in (ROOT / 'results/revision_r1/hprd_embedding_counts.jsonl').read_text().splitlines()]
    out = {}
    for suite, qdir in (('idcon_hprd', ROOT / 'data/raw/hprd_sun_luo/query_graph'),
                        ('idcon_hprd_x', ROOT / 'data/raw/cemr_hprd/query_graph')):
        anc = {a['group_id']: a for a in json.loads((ROOT / 'data/processed' / suite / 'ancestors.json').read_text())}
        rows = [r for r in counts if r['suite'] == suite]
        multi = nontrivial = lower = 0
        per = []
        for r in rows:
            lab, edges = parse(qdir / r['query'])
            checked = set(anc[r['group_id']]['checked_roles'])
            g = nx.Graph()
            for u, l in lab.items():
                g.add_node(u, l=('CHECKED' if u in checked else l))
            g.add_edges_from(edges)
            aut = sum(1 for _ in GraphMatcher(g, g, node_match=categorical_node_match('l', None)).isomorphisms_iter())
            c = r['idcon_space']['count'] or 0
            orbits = c / aut
            multi += orbits > 1
            nontrivial += aut > 1
            lower += not r['idcon_space']['complete']
            per.append(dict(group_id=r['group_id'], count=c, complete=r['idcon_space']['complete'], aut=aut, orbits=orbits))
        out[suite] = dict(queries=len(rows), more_than_one_orbit=multi, nontrivial_aut=nontrivial,
                          count_is_lower_bound=lower, per_query=per)
        print(suite, len(rows), 'orbits>1', multi, 'nontrivial Aut', nontrivial, 'lower bounds', lower)
    (ROOT / 'results/pvldb/task_space_orbits.json').write_text(json.dumps(out, indent=1))


if __name__ == '__main__':
    main()
