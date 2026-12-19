#!/bin/bash
# D6 orchestration on the workstation (design record: results/pvldb/design_d6.json).
# Phases in order; each worker restarts after a crash (a run whose worker died twice is recorded as a
# resource failure, see d6.py); the orchestration log is results/pvldb/d6_orchestrate.log.
set -u
cd "$(dirname "$0")"
. ~/idcon/venv/bin/activate
export LD_LIBRARY_PATH=$(cd ../third_party/runtime_libs && pwd) OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export NEO4J_HOME=~/idcon/neo4j/neo4j-community-5.26.17 JAVA_HOME=$(ls -d ~/idcon/neo4j/jdk-21*)
OUT=../results/pvldb; LOG=$OUT/d6_orchestrate.log
log() { echo "$(date -u +%FT%TZ) $*" | tee -a $LOG; }
phase() {   # phase NAME WORKERS
  local p=$1 n=$2 pids=()
  log "phase $p start workers $n"
  for ((w=0; w<n; w++)); do
    ( for t in 1 2 3 4 5 6; do [ -e $OUT/d6_$p.w$w.done ] && break; python d6.py run $p --worker $w --workers $n >> $OUT/d6_$p.w$w.out 2>&1; done ) &
    pids+=($!)
  done
  wait "${pids[@]}"
  log "phase $p end"
}
step=${1:-all}
if [ "$step" = all ] || [ "$step" = A ]; then
  [ -e $OUT/d6_neo4j_store.done ] || { log "neo4j store build"; python neo4j_store.py build >> $OUT/d6_neo4j.out 2>&1 && touch $OUT/d6_neo4j_store.done; }
  phase A 4
fi
if [ "$step" = all ] || [ "$step" = N ]; then
  log "neo4j start"; python neo4j_store.py start >> $OUT/d6_neo4j.out 2>&1
  phase N 1
  python d6.py pairs B >> $LOG 2>&1
  phase B 4
  python neo4j_store.py stop >> $OUT/d6_neo4j.out 2>&1; log "neo4j stop"
fi
if [ "$step" = all ] || [ "$step" = C ]; then
  python d6.py pairs C >> $LOG 2>&1
  phase C 4
fi
if [ "$step" = all ] || [ "$step" = R ]; then
  phase R1 4; phase R2 4
fi
if [ "$step" = all ] || [ "$step" = DB ]; then
  phase DB1 4; phase DB4 1
  log "profile"; python db_profile.py duckdb >> $OUT/d6_profile.out 2>&1; python db_profile.py kuzu >> $OUT/d6_profile.out 2>&1
  python neo4j_store.py start >> $OUT/d6_neo4j.out 2>&1; python db_profile.py neo4j >> $OUT/d6_profile.out 2>&1
  python neo4j_store.py stop >> $OUT/d6_neo4j.out 2>&1; log "profile end"
fi
log "run_d6 $step finished"
