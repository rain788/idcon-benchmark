#!/bin/bash
# D6 orchestration, continued (amendment D6-B): after phase A, the order of the remaining phases is
# N, B, R1, R2, DB1, DB4, PROFILE and then C (the longest), so that every phase but the 60 s reruns
# is complete as early as possible.  Phases and their contents are those of the design record.
set -u
cd "$(dirname "$0")"
. ~/idcon/venv/bin/activate
export LD_LIBRARY_PATH=$(cd ../third_party/runtime_libs && pwd) OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export NEO4J_HOME=~/idcon/neo4j/neo4j-community-5.26.17 JAVA_HOME=$(ls -d ~/idcon/neo4j/jdk-21*)
OUT=../results/pvldb; LOG=$OUT/d6_orchestrate.log
log() { echo "$(date -u +%FT%TZ) $*" | tee -a $LOG; }
phase() {
  local p=$1 n=$2 pids=()
  log "phase $p start workers $n"
  for ((w=0; w<n; w++)); do
    ( for t in 1 2 3 4 5 6; do [ -e $OUT/d6_$p.w$w.done ] && break; python d6.py run $p --worker $w --workers $n >> $OUT/d6_$p.w$w.out 2>&1; done ) &
    pids+=($!)
  done
  wait "${pids[@]}"
  log "phase $p end"
}
while [ ! -e $OUT/d6_A.w3.done ] || [ ! -e $OUT/d6_A.w2.done ] || [ ! -e $OUT/d6_A.w1.done ] || [ ! -e $OUT/d6_A.w0.done ]; do sleep 30; done
log "phase A end"
log "neo4j start"; python neo4j_store.py start >> $OUT/d6_neo4j.out 2>&1 || { log "neo4j start failed"; exit 1; }
phase N 1
python d6.py pairs B >> $LOG 2>&1
phase B 4
python neo4j_store.py stop >> $OUT/d6_neo4j.out 2>&1; log "neo4j stop"
phase R1 4; phase R2 4
phase DB1 4; phase DB4 1
log "profile"; python db_profile.py duckdb >> $OUT/d6_profile.out 2>&1; python db_profile.py kuzu >> $OUT/d6_profile.out 2>&1
python neo4j_store.py start >> $OUT/d6_neo4j.out 2>&1; python db_profile.py neo4j >> $OUT/d6_profile.out 2>&1
python neo4j_store.py stop >> $OUT/d6_neo4j.out 2>&1; log "profile end"
python d6.py pairs C >> $LOG 2>&1
phase C 4
log "run_d6b finished"
