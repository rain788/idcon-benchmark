"""D6 IDS: how many roles do the specifications of public IDS rule sets relate? (design_d6.json)

An IDS 1.0 specification constrains the entities selected by its applicability; a partOf facet
relates the entity to one container entity (aggregate, group, nest, void, or a spatial container),
so a specification relates 1 + (number of partOf facets) entities.
Inputs (downloaded by the caller into one folder per source):
  bsi_examples    buildingSMART IDS repository, Documentation/Examples (*.ids)
  bsi_testcases   buildingSMART IDS repository, Documentation/ImplementersDocumentation/TestCases (*.ids)
  vienna          TU Wien 'IDS dataset for code compliance checking in context of the City of Vienna'
                  (doi:10.48436/krhhx-xyz91, CC BY 4.0), standard and extended archives
    python ids_stats.py DIR [DIR ...]  ->  JSON on stdout
"""
import collections, json, sys, xml.etree.ElementTree as ET
from pathlib import Path


def local(tag):
    return tag.rsplit('}', 1)[-1]


def stats(files):
    specs = []
    for f in files:
        try:
            root = ET.parse(f).getroot()
        except ET.ParseError:
            continue
        for sp in root.iter():
            if local(sp.tag) != 'specification':
                continue
            parts = sum(1 for e in sp.iter() if local(e.tag) == 'partOf')
            app = next((e for e in sp if local(e.tag) == 'applicability'), None)
            req = next((e for e in sp if local(e.tag) == 'requirements'), None)
            facets = collections.Counter(local(e.tag) for e in (list(app) if app is not None else []) + (list(req) if req is not None else []))
            specs.append(dict(file=f.name, roles=1 + parts, facets=dict(facets)))
    return specs


if __name__ == '__main__':
    out = {}
    for d in sys.argv[1:]:
        files = sorted(Path(d).rglob('*.ids')) + sorted(Path(d).rglob('*.IDS'))
        s = stats(files)
        out[Path(d).name] = dict(files=len(files), specifications=len(s),
                                 roles=dict(sorted(collections.Counter(x['roles'] for x in s).items())),
                                 facets=dict(sum((collections.Counter(x['facets']) for x in s), collections.Counter())))
    print(json.dumps(out, indent=1))
