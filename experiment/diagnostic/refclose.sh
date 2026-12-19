#!/bin/bash
# D6 REF: closure of open reference negatives (design_d6.json).  Waits until phase N has started
# (four-worker phases are over), then runs the independent CNF/DRAT check with 3,600 s solve and
# 3,600 s proof-check budgets, two tasks at a time.  Reads no prediction.
cd ~/idcon/exp && . ~/idcon/venv/bin/activate
if [ ! -x third_party/build/drat-trim ]; then
  (cd /tmp && rm -rf drat-trim && git clone -q https://github.com/marijnheule/drat-trim && cd drat-trim && make -s && cp drat-trim ~/idcon/exp/third_party/build/) 
  (cd /tmp/drat-trim && git rev-parse HEAD) > results/pvldb/d6_drat_trim_commit.txt
fi
OUT=results/pvldb
while ! grep -q "phase N start" $OUT/d6_orchestrate.log 2>/dev/null; do sleep 60; done
echo "$(date -u +%FT%TZ) REF start" >> $OUT/d6_orchestrate.log
python - <<'PY'
import json
t = json.load(open('results/pvldb/d6_refclose_tasks.json'))
for i in range(2):
    json.dump(t[i::2], open(f'/tmp/refclose_{i}.json', 'w'))
PY
for i in 0 1; do python independent/idcheck.py run /tmp/refclose_$i.json $OUT/d6_refclose.w$i.jsonl 3600 3600 > $OUT/d6_refclose.w$i.out 2>&1 & done
wait
echo "$(date -u +%FT%TZ) REF end" >> $OUT/d6_orchestrate.log
