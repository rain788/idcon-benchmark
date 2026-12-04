"""IdCon-IFC-L: egress-route requirement checks of 5 to 21 roles on real building models
(design record: results/pvldb/design_d6.json).

    python external_ifc_l.py build          # writes data/processed/idcon_ifc_l/

Same IFC models as IdCon-IFC (tools/fetch_ifc.sh; CC BY 4.0).  The host extends the IdCon-IFC
host (spaces, doors, windows, walls; physical space boundaries, door/window-wall fillings, wall
connections) by *openings*: two spaces that share a virtual space boundary (a room-separation
line, IfcRelSpaceBoundary with PhysicalOrVirtualBoundary = VIRTUAL) are joined through one
opening entity.  IFC 2x3 first-level boundaries carry no partner reference, so the two halves of
a virtual boundary are paired geometrically: their base segments, placed in world coordinates,
have midpoints within 0.6 m and horizontal extents within 0.2 m.  An opening's width is the
horizontal length of its boundary.

A *connector* is a door or an opening; the movement graph joins two spaces through a connector.
For every room X (a space bounded by a door that is neither a corridor nor a stair) with a finite
connector distance d(X) to a stair, two patterns are anchored at X (h = d(X)):
  route        X - c1 - s1 - c2 - s2 ... - c_h - s_h                   (2h+1 roles)
  route_rated  route plus a wall w_i bounding each intermediate space s_i (3h roles)
Domains: c_i doors and openings; s_i (i < h) spaces other than stairs; s_h stairs; w_i walls.
Checked roles and observations (from the models):
  c_i   connector width >= 0.9 m S, < 0.9 m V; a door without OverallWidth U
  w_i   Pset_WallCommon.FireRating >= 1 h S, < 1 h V, missing or unparsable U
d(X) is a breadth-first distance in the movement graph; no solver is called during generation.
Every admissible identity is an injective route of exactly h connectors from X to a stair, so
the checks read 'every shortest egress route from X has wide enough connectors' and, for route_rated, 'every wall of every intermediate space on such a route is
fire rated'.  Thresholds are nominal; the checks illustrate requirement semantics and are not
code-compliance verdicts.
"""
import collections, hashlib, json, sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import external_ifc as E          # noqa: E402

OUT = ROOT / 'data/processed/idcon_ifc_l'
S, U, V = 0, 1, 2
FAMILIES = ['route', 'route_rated']
PAIR_MID, PAIR_EXT = 0.6, 0.2


def _segment(r):
    import ifcopenshell.util.placement as up
    g = r.ConnectionGeometry
    if g is None:
        return None
    s = g.SurfaceOnRelatingElement
    M = np.array(up.get_local_placement(r.RelatingSpace.ObjectPlacement))
    if s.is_a('IfcSurfaceOfLinearExtrusion'):
        P = np.array(up.get_axis2placement(s.Position))
        c = s.SweptCurve.Curve
        if not c.is_a('IfcPolyline'):
            return None
        pts = [list(p.Coordinates) + [0.0] * (3 - len(p.Coordinates)) for p in c.Points]
    elif s.is_a('IfcCurveBoundedPlane'):
        P = np.array(up.get_axis2placement(s.BasisSurface.Position))
        cc = s.OuterBoundary
        pts = []
        for sg in (cc.Segments if cc.is_a('IfcCompositeCurve') else [cc]):
            cv = sg.ParentCurve if sg.is_a('IfcCompositeCurveSegment') else sg
            if cv.is_a('IfcPolyline'):
                pts += [list(p.Coordinates) + [0.0] * (3 - len(p.Coordinates)) for p in cv.Points]
        if not pts:
            return None
    else:
        return None
    return np.array([(M @ P @ np.array(p + [1.0]))[:3] for p in pts])


def openings(path):
    """Pairs of spaces joined by a virtual boundary: [(gid_a, gid_b, width, midpoint)]."""
    import ifcopenshell
    import ifcopenshell.util.unit as uu
    m = ifcopenshell.open(str(path))
    sc = uu.calculate_unit_scale(m)
    items = []
    for r in m.by_type('IfcRelSpaceBoundary'):
        if r.PhysicalOrVirtualBoundary != 'VIRTUAL' or r.RelatingSpace is None:
            continue
        w = _segment(r)
        if w is None:
            continue
        w = w * sc
        items.append((r.RelatingSpace.GlobalId, w.mean(0), np.ptp(w, axis=0)))
    out = {}
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            if a[0] != b[0] and np.linalg.norm(a[1] - b[1]) < PAIR_MID and \
                    np.linalg.norm(a[2][:2] - b[2][:2]) < PAIR_EXT:
                key = tuple(sorted((a[0], b[0])))
                width = float(max(np.linalg.norm(a[2][:2]), np.linalg.norm(b[2][:2])))
                if key not in out or width > out[key][0]:
                    out[key] = (width, ((a[1] + b[1]) / 2).tolist())
    return [(k[0], k[1], round(v[0], 4), [round(c, 6) for c in v[1]]) for k, v in sorted(out.items())]


def host(mk):
    h = E.host(mk)
    gid = {inf['gid']: i for i, inf in enumerate(h['info'])}
    kind, info, xyz, edges = list(h['kind']), list(h['info']), list(h['xyz']), set(map(tuple, h['edges']))
    for a, b, width, mid in openings(E.RAW / E.MODELS[mk]['file']):
        if a not in gid or b not in gid:
            continue
        o = len(kind)
        kind.append('opening'); info.append(dict(gid=f'{a}|{b}', cls='VirtualBoundaryPair', width=width))
        xyz.append(mid)
        for s in (gid[a], gid[b]):
            edges.add((min(s, o), max(s, o)))
    return dict(model=mk, kind=kind, info=info, xyz=xyz, edges=sorted(edges), source=h['source'], sha256=h['sha256'])


def width_state(inf):
    w = inf.get('width')
    return U if w is None else (S if w >= E.WIDTH_MIN - 1e-9 else V)


def build():
    for d in ('hosts', 'patterns', 'tables'):
        (OUT / d).mkdir(parents=True, exist_ok=True)
    manifest, report = [], {}
    for mk in E.MODELS:
        h = host(mk)
        n = len(h['kind']); K = h['kind']
        (OUT / 'hosts' / f'{mk}.json').write_text(json.dumps(dict(
            model=mk, source=h['source'], source_sha256=h['sha256'], source_commit=E.SOURCE_COMMIT,
            candidate_xyz=h['xyz'], candidate_edges=[list(e) for e in h['edges']], kind=K, info=h['info'])))
        adj = [set() for _ in range(n)]
        for u, v in h['edges']:
            adj[u].add(v); adj[v].add(u)
        space = lambda i: K[i] in ('space', 'corridor', 'stair')
        conn = [i for i in range(n) if K[i] in ('door', 'opening')]
        mv = collections.defaultdict(set)
        for c in conn:
            ss = [v for v in adj[c] if space(v)]
            for a in ss:
                for b in ss:
                    if a != b:
                        mv[a].add(b)
        stairs = [i for i in range(n) if K[i] == 'stair']
        dist = {s: 0 for s in stairs}
        queue = collections.deque(stairs)
        while queue:
            x = queue.popleft()
            for y in sorted(mv[x]):
                if y not in dist:
                    dist[y] = dist[x] + 1; queue.append(y)
        rooms = [i for i in range(n) if K[i] == 'space' and any(K[v] == 'door' for v in adj[i])]
        anchors = [r for r in rooms if r in dist and dist[r] >= 1]
        inter = [i for i in range(n) if K[i] in ('space', 'corridor')]
        walls = [i for i in range(n) if K[i] == 'wall']
        report[mk] = dict(entities=n, edges=len(h['edges']), openings=K.count('opening'), rooms=len(rooms),
                          anchors=len(anchors), unreachable=len(rooms) - len(anchors),
                          distance=dict(sorted(collections.Counter(dist[r] for r in anchors).items())))
        wcol = [width_state(h['info'][u]) if K[u] in ('door', 'opening') else U for u in range(n)]
        rcol = [E.rating_state(h['info'][u]) if K[u] == 'wall' else U for u in range(n)]
        for a in anchors:
            for fam in FAMILIES:
                hops = dist[a]
                doms = {0: [a]}; edges = []; checked = {}
                prev = 0
                for i in range(1, hops + 1):
                    c, s = 2 * i - 1, 2 * i
                    doms[c] = conn; doms[s] = stairs if i == hops else inter
                    edges += [(prev, c), (c, s)]
                    checked[c] = 'width'
                    prev = s
                if fam == 'route_rated':
                    k0 = 2 * hops + 1
                    for i in range(1, hops):
                        w = k0 + i - 1
                        doms[w] = walls; edges.append((2 * i, w)); checked[w] = 'rating'
                k = max(doms) + 1
                gid = f'ifcl_{mk}_{a}'; tid = f'{gid}__{fam}'
                (OUT / 'patterns' / f'{tid}.json').write_text(json.dumps(dict(
                    host_file=f'data/processed/idcon_ifc_l/hosts/{mk}.json', role_count=k,
                    role_edges=[[r, s, None, False] for r, s in edges], registered_positions={},
                    coordinate_tolerance=1e-9, length_tolerance=1e-3, domain_complete=True, injective=True,
                    role_domains={str(r): d for r, d in doms.items()})))
                tables = {str(r): (wcol if rule == 'width' else rcol) for r, rule in checked.items()}
                (OUT / 'tables' / f'{tid}.json').write_text(json.dumps(dict(role_states=tables, global_state=0)))
                manifest.append(dict(task_id=tid, group_id=gid, family=f'ifcl_{mk}', query_set=fam, entities=n,
                                     roles=k, construction='requirement', variant='label_domains', scenario=fam,
                                     params=dict(anchor=a, anchor_gid=h['info'][a]['gid'],
                                                 anchor_name=h['info'][a].get('name'), hops=hops,
                                                 checked=sorted(checked)),
                                     identity_file=f'data/processed/idcon_ifc_l/patterns/{tid}.json',
                                     tables_file=f'data/processed/idcon_ifc_l/tables/{tid}.json'))
    (OUT / 'manifest.json').write_text(json.dumps(manifest, indent=0))
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(OUT.rglob('*.json')) if p.name != 'input_hashes.json'}
    (OUT / 'input_hashes.json').write_text(json.dumps(hashes, indent=0))
    (OUT / 'generation_report.json').write_text(json.dumps(dict(models=report, tasks=len(manifest),
                                                                source_commit=E.SOURCE_COMMIT), indent=1))
    print(json.dumps(report), len(manifest), 'tasks')


if __name__ == '__main__':
    if sys.argv[1:] == ['build']:
        build()
