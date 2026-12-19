#!/bin/bash
# D6 continuation after WSL2 I/O stall (amendments D6-F, D6-G):
# 1. Finish R2 worker 3
# 2. Repair Phase B (DuckDB ifcl_clinic anomaly + Neo4j ServiceUnavailable) via fix_b.py
# 3. Run DB1 (4 workers), DB4 (1 worker), PROFILE (duckdb, kuzu, neo4j), C (4 workers)
# 4. Run remaining 2 REF tasks (on disk)
set -u
cd "$(dirname "$0")"
. ~/idcon/venv/bin/activate
export LD_LIBRARY_PATH=$(cd ../third_party/runtime_libs && pwd) OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export NEO4J_HOME=~/idcon/neo4j/neo4j-community-5.26.17 JAVA_HOME=$(ls -d ~/idcon/neo4j/jdk-21*)
export IDCON_DUCKDB_TEMP=/mnt/d/idcon_duckdb_tmp
rm -rf /tmp/idcon_duckdb_tmp* /mnt/d/idcon_duckdb_tmp* 2>/dev/null || true
OUT=../results/pvldb; LOG=$OUT/d6_orchestrate.log
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }

phase() {
  local p=$1 n=$2 pids=()
  log "phase $p start workers $n"
  for ((w=0; w<n; w++)); do
    ( for t in 1 2 3 4 5 6; do [ -e "$OUT/d6_$p.w$w.done" ] && break; python d6.py run "$p" --worker "$w" --workers "$n" >> "$OUT/d6_$p.w$w.out" 2>&1; done ) &
    pids+=($!)
  done
  wait "${pids[@]}"
  log "phase $p end"
}

# 1. Finish R2 worker 3
if [ ! -e "$OUT/d6_R2.w3.done" ]; then
  log "R2 w3 resume"
  for t in 1 2 3 4 5 6; do [ -e "$OUT/d6_R2.w3.done" ] && break; python d6.py run R2 --worker 3 --workers 4 >> "$OUT/d6_R2.w3.out" 2>&1; done
  log "phase R2 end"
fi

# 2. Fix B (DuckDB ifcl_clinic + Neo4j B)
if [ ! -e "$OUT/d6_fix_b.done" ]; then
  log "fix_b start"
  python fix_b.py >> "$OUT/d6_fix_b.out" 2>&1 && touch "$OUT/d6_fix_b.done"
  log "fix_b end"
fi

# 3. DB1 (4 workers) and DB4 (1 worker)
if [ ! -e "$OUT/d6_DB1.w0.done" ] || [ ! -e "$OUT/d6_DB1.w1.done" ] || [ ! -e "$OUT/d6_DB1.w2.done" ] || [ ! -e "$OUT/d6_DB1.w3.done" ]; then
  phase DB1 4
fi
if [ ! -e "$OUT/d6_DB4.w0.done" ]; then
  phase DB4 1
fi

# 4. PROFILE
if [ ! -e "$OUT/d6_profile.done" ]; then
  log "profile start"
  python db_profile.py duckdb >> "$OUT/d6_profile.out" 2>&1
  python db_profile.py kuzu >> "$OUT/d6_profile.out" 2>&1
  python neo4j_store.py start >> "$OUT/d6_neo4j.out" 2>&1
  python db_profile.py neo4j >> "$OUT/d6_profile.out" 2>&1
  python neo4j_store.py stop >> "$OUT/d6_neo4j.out" 2>&1
  touch "$OUT/d6_profile.done"
  log "profile end"
fi

# 5. Phase C (60 s reruns)
if [ ! -e "$OUT/d6_C.w0.done" ] || [ ! -e "$OUT/d6_C.w1.done" ] || [ ! -e "$OUT/d6_C.w2.done" ] || [ ! -e "$OUT/d6_C.w3.done" ]; then
  python d6.py pairs C >> "$LOG" 2>&1
  phase C 4
fi

# 6. Remaining REF tasks
if [ ! -e "$OUT/d6_refclose_rest.done" ]; then
  log "REF remaining start"
  mkdir -p ~/idcon/reftmp
  export IDCON_TMP=~/idcon/reftmp
  python - <<'PY'
import json
from pathlib import Path
OUT = Path('../results/pvldb')
done = set()
for p in sorted(OUT.glob('d6_refclose.w*.jsonl')):
    for l in p.read_text().splitlines():
        try: done.add(json.loads(l)['task_id'])
        except Exception: pass
skip = {'h_regular_n8192_q96_induced_plain__perturbed', 'h_regular_n16384_q128_induced_constrained__perturbed'} | done
tasks = [x for x in json.loads((OUT / 'd6_refclose_tasks.json').read_text()) if x['task_id'] not in skip]
print('REF remaining tasks:', [x['task_id'] for x in tasks])
for i in range(2):
    Path(f'/tmp/refclose_rest_{i}.json').write_text(json.dumps(tasks[i::2]))
PY
  (cd .. && python independent/idcheck.py run /tmp/refclose_rest_0.json results/pvldb/d6_refclose.w0.jsonl 3600 3600 >> results/pvldb/d6_refclose.w0.out 2>&1) &
  p0=$!
  (cd .. && python independent/idcheck.py run /tmp/refclose_rest_1.json results/pvldb/d6_refclose.w1.jsonl 3600 3600 >> results/pvldb/d6_refclose.w1.out 2>&1) &
  p1=$!
  wait "$p0" "$p1"
  touch "$OUT/d6_refclose_rest.done"
  log "REF remaining end"
fi

log "run_d6d finished"
