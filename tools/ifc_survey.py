"""Which public IFC sample models can carry IdCon's topological requirement patterns? (D6)

For each model: spaces, doors, doors that bound at least one / two spaces through physical
IfcRelSpaceBoundary, and virtual boundaries.  The patterns need door-space boundaries on both sides.
    python ifc_survey.py MODEL.ifc [...]   (models of buildingsmart-community/Community-Sample-Test-Files,
                                            commit 31eb1dd0a0406fb9ebf0ebd823b48e1ec95afc08)
"""
import collections, json, sys
import ifcopenshell

out = {}
for f in sys.argv[1:]:
    m = ifcopenshell.open(f)
    c = collections.Counter()
    virt = 0
    for r in m.by_type('IfcRelSpaceBoundary'):
        e = r.RelatedBuildingElement
        if r.PhysicalOrVirtualBoundary == 'VIRTUAL':
            virt += 1
        if e is not None and e.is_a('IfcDoor') and r.RelatingSpace is not None:
            c[(e.id(), r.RelatingSpace.id())] += 1
    per = collections.Counter(d for d, _ in c)
    doors = m.by_type('IfcDoor')
    out[f.split('/')[-1]] = dict(spaces=len(m.by_type('IfcSpace')), doors=len(doors),
                                 doors_one_space=sum(1 for d in doors if per[d.id()] >= 1),
                                 doors_two_spaces=sum(1 for d in doors if per[d.id()] >= 2),
                                 boundaries=len(m.by_type('IfcRelSpaceBoundary')), virtual=virt)
print(json.dumps(out, indent=1))
