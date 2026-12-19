#!/bin/bash
# D6 REF (rerun, amendment D6-E): re-check the open reference negatives with the
# independent CNF/DRAT check, 3,600 s solve and 3,600 s proof-check budgets, proofs on disk, two at a time.
cd ~/idcon/exp && . ~/idcon/venv/bin/activate
OUT=results/pvldb
echo "$(date -u +%FT%TZ) REF start (rerun)" >> $OUT/d6_orchestrate.log
mkdir -p ~/idcon/reftmp; export IDCON_TMP=~/idcon/reftmp
python - <<'PY'
import json
t = [x for x in json.load(open('results/pvldb/d6_refclose_tasks.json')) if x['task_id'] not in ('h_regular_n8192_q96_induced_plain__perturbed', 'h_regular_n16384_q128_induced_constrained__perturbed')]   # those two are already confirmed (empty domain)
for i in range(2):
    json.dump(t[i::2], open(f'/tmp/refclose_{i}.json', 'w'))
PY
for i in 0 1; do python independent/idcheck.py run /tmp/refclose_$i.json $OUT/d6_refclose.w$i.jsonl 3600 3600 > $OUT/d6_refclose.w$i.out 2>&1 & done
wait
echo "$(date -u +%FT%TZ) REF end" >> $OUT/d6_orchestrate.log
