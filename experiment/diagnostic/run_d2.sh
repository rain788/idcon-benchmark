#!/usr/bin/env bash
# D2 orchestration: probe, pass A (2 s), pass B (10 s); one worker; nothing else runs.
# The VM sandbox ends every process when a shell call returns, so the jobs run in
# resumable chunks of at most CHUNK seconds; a run cut by the chunk limit is not
# recorded and is run again from the start in the next chunk.
set -u
cd "$(dirname "$0")"
PY=${IDCON_PY:-python3}
CHUNK=${CHUNK:-165}
R=../results/pvldb
LOG=$R/d2_orchestrate.log
# default stack (8 MB): an unlimited stack made Glasgow, LAD2025 and CaDiCaL fail with SIGBUS on this VM (Amendment D2-B)
chunk() {  # $1 = label, rest = args; returns 0 when the stage completed
  local label=$1; shift
  echo "$(date -u +%FT%TZ) CHUNK $label" >> $LOG
  # one worker: a single default-Glasgow process on PubMed peaks at about 3.5 GB (Amendment D2-B)
  timeout $CHUNK "$PY" single_machine.py "$@" --worker 0 --workers 1 >> $R/d2_$label.w0.out 2>&1
  local r0=$?
  echo "$(date -u +%FT%TZ) END   $label rc=$r0" >> $LOG
  [ $r0 -eq 0 ] && touch $R/d2_$label.done
}
if [ ! -f $R/d2_probe.done ]; then chunk probe probe
elif [ ! -f $R/d2_A.done ]; then chunk A run A
elif [ ! -f $R/d2_B.done ]; then
  [ -f $R/d2_pairs_B.json ] || "$PY" single_machine.py pairs >> $LOG 2>&1
  chunk B run B
else echo "$(date -u +%FT%TZ) FINISHED" >> $LOG; echo FINISHED
fi
