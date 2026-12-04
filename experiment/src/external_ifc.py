"""IdCon-IFC: requirement checks on real building models (design record: results/pvldb/design_d5.json).

    python external_ifc.py build            # writes data/processed/idcon_ifc/

Sources (CC BY 4.0, buildingSMART community sample files, commit 31eb1dd0a0406fb9ebf0ebd823b48e1ec95afc08,
fetched by tools/fetch_ifc.sh into data/raw/ifc/ and checked against their SHA-256):
  Duplex_A_20110907.ifc     Duplex Apartment, architectural model
  Clinic_Architectural.ifc  Medical-Dental Clinic, architectural model (a real building, redacted)

Host graph (one per model): entities are the model's spaces, doors, windows and walls
(IfcWall, IfcWallStandardCase, IfcCurtainWall); edges are
  space -- element   a physical IfcRelSpaceBoundary between them
  door/window -- wall the element fills an opening that voids the wall (IfcRelFillsElement + IfcRelVoidsElement)
  wall -- wall       IfcRelConnectsPathElements
Coordinates are the elements' placement origins (unused by the patterns: no metric edges).

Requirement patterns, each anchored at one room X (unary domain {X}); every space bounded by
at least one door is an anchor (a structural rule; no solver is called during generation):
  door_width       X -- d -- n                    checked d: door leaf width >= 0.9 m
  fire_separation  X -- w -- c, X -- d -- c, d -- w  (c a corridor) checked w: wall fire rating >= 1 h; d: width
  egress           X -- d1 -- c -- d2 -- s        (c a corridor, s a stair) checked d1, d2: width
  alarm_zone       X -- d -- n                    checked n: same fire-alarm zone as X (Clinic only)
Observation states come from the model's own attributes and property sets:
  width       IfcDoor.OverallWidth (length unit applied): >= 0.9 m S, < 0.9 m V, missing U
  fire rating Pset_WallCommon.FireRating '<h> HR': >= 1 S, < 1 V, missing or unparsable U
  alarm zone  PSet_Revit_Other.FireAlarmZoneName of n equal to X's S, different V, missing U
The 0.9 m leaf width is a nominal threshold for an accessible door (about 32 in of clear opening);
the checks illustrate requirement semantics and are not code compliance verdicts.
"""
import hashlib, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'data/raw/ifc'
OUT = ROOT / 'data/processed/idcon_ifc'
SOURCE_COMMIT = '31eb1dd0a0406fb9ebf0ebd823b48e1ec95afc08'
MODELS = {
    'duplex': dict(file='Duplex_A_20110907.ifc',
                   sha256='b347a2c8aa8fff6db896a4417a9c50c22ac0ccd7c5cfc22b99b8d29336c606ed',
                   corridor={'Hallway', 'Foyer'}, stair={'Stair'}, zones=False),
    'clinic': dict(file='Clinic_Architectural.ifc',
                   sha256='2ac970ce065ecac4e0c9e5f453a257169e90d0067f419b7e33533a64ef837880',
                   corridor={'CORRIDOR'}, stair={'STAIR'}, zones=True),
}
WALLS = ('IfcWall', 'IfcCurtainWall')          # IfcWallStandardCase is an IfcWall
S, U, V = 0, 1, 2
WIDTH_MIN = 0.9
FAMILIES = ['door_width', 'fire_separation', 'egress', 'alarm_zone']


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def space_name(s):
    return (s.LongName or s.Name or '').strip()


def host(model_key):
    import ifcopenshell
    import ifcopenshell.util.element as ue
    import ifcopenshell.util.placement as up
    import ifcopenshell.util.unit as uu
    spec = MODELS[model_key]
    path = RAW / spec['file']
    assert sha256(path) == spec['sha256'], f'{path} does not match its recorded hash'
    m = ifcopenshell.open(str(path))
    scale = uu.calculate_unit_scale(m)
    ents = []
    for cls in ('IfcSpace', 'IfcDoor', 'IfcWindow') + WALLS:
        for e in m.by_type(cls):
            if cls == 'IfcWall' and e.is_a('IfcCurtainWall'):
                continue
            ents.append(e)
    ents = sorted({e.id(): e for e in ents}.values(), key=lambda e: e.GlobalId)
    idx = {e.id(): i for i, e in enumerate(ents)}
    edges = set()

    def add(a, b):
        if a is None or b is None or a.id() not in idx or b.id() not in idx or a.id() == b.id():
            return
        u, v = idx[a.id()], idx[b.id()]
        edges.add((min(u, v), max(u, v)))
    for r in m.by_type('IfcRelSpaceBoundary'):
        if r.PhysicalOrVirtualBoundary == 'PHYSICAL':
            add(r.RelatingSpace, r.RelatedBuildingElement)
    opening_host = {r.RelatedOpeningElement.id(): r.RelatingBuildingElement for r in m.by_type('IfcRelVoidsElement')}
    for r in m.by_type('IfcRelFillsElement'):
        add(opening_host.get(r.RelatingOpeningElement.id()), r.RelatedBuildingElement)
    for r in m.by_type('IfcRelConnectsPathElements'):
        add(r.RelatingElement, r.RelatedElement)
    xyz, kind, info = [], [], []
    for e in ents:
        try:
            mat = up.get_local_placement(e.ObjectPlacement)
            p = [float(mat[i][3]) * scale for i in range(3)]
        except Exception:
            p = [0.0, 0.0, 0.0]
        xyz.append([round(c, 6) for c in p])
        if e.is_a('IfcSpace'):
            name = space_name(e)
            kind.append('corridor' if name in spec['corridor'] else 'stair' if name in spec['stair'] else 'space')
            zone = ue.get_psets(e).get('PSet_Revit_Other', {}).get('FireAlarmZoneName') if spec['zones'] else None
            info.append(dict(gid=e.GlobalId, cls='IfcSpace', name=name, zone=zone))
        elif e.is_a('IfcDoor'):
            kind.append('door')
            w = e.OverallWidth
            info.append(dict(gid=e.GlobalId, cls='IfcDoor', width=None if w is None else round(float(w) * scale, 4)))
        elif e.is_a('IfcWindow'):
            kind.append('window')
            info.append(dict(gid=e.GlobalId, cls='IfcWindow'))
        else:
            kind.append('wall')
            fr = ue.get_psets(e).get('Pset_WallCommon', {}).get('FireRating')
            info.append(dict(gid=e.GlobalId, cls=e.is_a(), fire_rating=None if fr is None else str(fr)))
    return dict(model=model_key, source=spec['file'], sha256=spec['sha256'], xyz=xyz, kind=kind, info=info,
                edges=sorted(edges))


def width_state(inf):
    w = inf.get('width')
    return U if w is None else (S if w >= WIDTH_MIN - 1e-9 else V)


def rating_state(inf):
    fr = inf.get('fire_rating')
    m = re.match(r'\s*(\d+(?:\.\d+)?)\s*(HR|H|HOUR|HOURS)\b', fr or '', re.I)
    if not m:
        return U
    return S if float(m.group(1)) >= 1.0 else V


def zone_state(inf, anchor_zone):
    z = inf.get('zone')
    if not z or not anchor_zone:
        return U
    return S if z == anchor_zone else V


PATTERNS = {   # roles, edges, role kinds (domain), checked roles with their rule
    'door_width': dict(kinds=['anchor', 'door', 'space*'], edges=[(0, 1), (1, 2)], checked={1: 'width'}),
    'fire_separation': dict(kinds=['anchor', 'wall', 'corridor', 'door'],
                            edges=[(0, 1), (2, 1), (0, 3), (2, 3), (3, 1)], checked={1: 'rating', 3: 'width'}),
    'egress': dict(kinds=['anchor', 'door', 'corridor', 'door', 'stair'],
                   edges=[(0, 1), (1, 2), (2, 3), (3, 4)], checked={1: 'width', 3: 'width'}),
    'alarm_zone': dict(kinds=['anchor', 'door', 'space*'], edges=[(0, 1), (1, 2)], checked={2: 'zone'}),
}


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'hosts').mkdir(exist_ok=True); (OUT / 'patterns').mkdir(exist_ok=True); (OUT / 'tables').mkdir(exist_ok=True)
    manifest, report = [], {}
    for mk, spec in MODELS.items():
        h = host(mk)
        hp = OUT / 'hosts' / f'{mk}.json'
        hp.write_text(json.dumps(dict(model=mk, source=h['source'], source_sha256=h['sha256'],
                                      source_commit=SOURCE_COMMIT, candidate_xyz=h['xyz'],
                                      candidate_edges=[list(e) for e in h['edges']], kind=h['kind'], info=h['info'])))
        n = len(h['kind'])
        adj = [set() for _ in range(n)]
        for u, v in h['edges']:
            adj[u].add(v); adj[v].add(u)
        by = {k: [i for i in range(n) if h['kind'][i] == k] for k in ('door', 'wall', 'corridor', 'stair')}
        spaces = [i for i in range(n) if h['kind'][i] in ('space', 'corridor', 'stair')]
        anchors = [i for i in spaces if any(h['kind'][v] == 'door' for v in adj[i])]
        report[mk] = dict(entities=n, edges=len(h['edges']), spaces=len(spaces), anchors=len(anchors),
                          **{k: len(v) for k, v in by.items()})
        for fam in FAMILIES:
            if fam == 'alarm_zone' and not spec['zones']:
                continue
            pat = PATTERNS[fam]
            for a in anchors:
                doms = {}
                for r, kd in enumerate(pat['kinds']):
                    if kd == 'anchor':
                        doms[r] = [a]
                    elif kd == 'space*':
                        doms[r] = spaces
                    else:
                        doms[r] = by[kd]
                gid = f'ifc_{mk}_{a}'
                tid = f'{gid}__{fam}'
                pp = OUT / 'patterns' / f'{tid}.json'
                pp.write_text(json.dumps(dict(host_file=f'data/processed/idcon_ifc/hosts/{mk}.json',
                                              role_count=len(pat['kinds']),
                                              role_edges=[[r, s, None, False] for r, s in pat['edges']],
                                              registered_positions={}, coordinate_tolerance=1e-9,
                                              length_tolerance=1e-3, domain_complete=True, injective=True,
                                              role_domains={str(r): d for r, d in doms.items()})))
                tables = {}
                for r, rule in pat['checked'].items():
                    if rule == 'width':
                        col = [width_state(h['info'][u]) if h['kind'][u] == 'door' else U for u in range(n)]
                    elif rule == 'rating':
                        col = [rating_state(h['info'][u]) if h['kind'][u] == 'wall' else U for u in range(n)]
                    else:
                        az = h['info'][a].get('zone')
                        col = [zone_state(h['info'][u], az) if h['kind'][u] != 'door' else U for u in range(n)]
                    tables[str(r)] = col
                tp = OUT / 'tables' / f'{tid}.json'
                tp.write_text(json.dumps(dict(role_states=tables, global_state=0)))
                manifest.append(dict(task_id=tid, group_id=gid, family=f'ifc_{mk}', query_set=fam, entities=n,
                                     roles=len(pat['kinds']), construction='requirement', variant='label_domains',
                                     scenario=fam, params=dict(anchor=a, anchor_gid=h['info'][a]['gid'],
                                                               anchor_name=h['info'][a].get('name'),
                                                               checked=sorted(pat['checked'])),
                                     identity_file=f'data/processed/idcon_ifc/patterns/{tid}.json',
                                     tables_file=f'data/processed/idcon_ifc/tables/{tid}.json'))
    (OUT / 'manifest.json').write_text(json.dumps(manifest, indent=0))
    hashes = {str(p.relative_to(ROOT)): sha256(p) for p in sorted(OUT.rglob('*.json')) if p.name != 'input_hashes.json'}
    (OUT / 'input_hashes.json').write_text(json.dumps(hashes, indent=0))
    (OUT / 'generation_report.json').write_text(json.dumps(dict(models=report, tasks=len(manifest),
                                                                source_commit=SOURCE_COMMIT), indent=1))
    print(json.dumps(report), len(manifest), 'tasks')


_HOSTS = {}


def load_identity(path):
    """Identity record of a task; IdCon-IFC pattern files point to a shared host file."""
    rec = json.loads((ROOT / path).read_text()) if not isinstance(path, dict) else dict(path)
    if 'host_file' in rec:
        hf = rec.pop('host_file')
        if hf not in _HOSTS:
            _HOSTS.clear()
            hd = json.loads((ROOT / hf).read_text())
            _HOSTS[hf] = dict(candidate_xyz=hd['candidate_xyz'], candidate_edges=hd['candidate_edges'])
        rec.update(_HOSTS[hf])
    return rec


if __name__ == '__main__':
    if sys.argv[1:] == ['build']:
        build()
