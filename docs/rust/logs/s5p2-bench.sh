#!/bin/zsh
# usage: bench.sh <tag> <python>   runs python, old binding, new binding measures
set -u
S=/private/tmp/claude-502/session-2b/s5p2
C=/private/tmp/claude-502/session-2b/s5p/corpus
cd "/Users/zazu/Desktop/Projects/Stock Filing app/.claude/worktrees/build-session-2"
TAG=$1; PY=$2
for run in python old new; do
  echo "$TAG $run start $(uptime)" >> $S/bench-load.log
  case $run in
    python) FA_CORE=python $PY scripts/bench_calc.py measure $C --out $S/bench-$TAG-python.json --reps 7 --skip-build ;;
    old) PYTHONPATH=$S/old-binding-314 FA_CORE=rust $PY scripts/bench_calc.py measure $C --out $S/bench-$TAG-old-binding.json --reps 7 --skip-build ;;
    new) FA_CORE=rust $PY scripts/bench_calc.py measure $C --out $S/bench-$TAG-new-binding.json --reps 7 --skip-build ;;
  esac > $S/bench-$TAG-$run.log 2>&1
  echo "$TAG $run end exit=$? $(uptime)" >> $S/bench-load.log
done
