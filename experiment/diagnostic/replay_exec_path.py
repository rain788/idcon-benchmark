"""Replay every witness of the D1 diagnostic with the independent checker
(independent/cnf_encoding.check_identity) and write results/pvldb/exec_path_replay.json."""
import collections, json, sys
from pathlib import Path
EXP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EXP / 'independent'))
from cnf_encoding import Space, check_identity, load_task  # noqa: E402

rows = [json.loads(l) for l in (EXP / 'results/pvldb/exec_path.jsonl').read_text().splitlines()]
man = {r['task_id']: r for r in json.loads((EXP / 'data/processed/idcon_cite/manifest.json').read_text())}
out = collections.Counter(); spaces = {}
for r in rows:
    maps = r.get('mappings') or []
    if not maps:
        continue
    rec = man[r['task_id']]
    ident, tables, t0 = load_task(EXP / rec['identity_file'], EXP / rec['tables_file'])
    if rec['group_id'] not in spaces:
        spaces = {rec['group_id']: Space(ident)}
    sp = spaces[rec['group_id']]
    for y in maps:
        ok = check_identity(sp, tables, t0, list(y)) is not None
        out[(r['arm'], ok)] += 1
res = {f'{a}_{"ok" if ok else "fail"}': v for (a, ok), v in sorted(out.items())}
(EXP / 'results/pvldb/exec_path_replay.json').write_text(json.dumps(res, indent=1))
print(res)
