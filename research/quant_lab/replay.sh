#!/usr/bin/env bash
# Run only against the pinned archive in a new working directory.
set -euo pipefail
umask 077
src=$(cd "$(dirname "$0")" && pwd)
export Q_LAB_DATA=$(realpath -e "${1:?history directory}")
out=${2:?new output directory}
mkdir -- "$out"
export Q_LAB_OUTPUT=$(realpath "$out")
export PYTHONPATH="$src/q02-v1:$src/../.."
unset PYTHONOPTIMIZE
for phase in q02-v1 q03-v1 q04-v1 q05-v1 q06-v1; do
    mkdir "$Q_LAB_OUTPUT/$phase"
    cd "$Q_LAB_OUTPUT/$phase"
    echo "$phase"
    case "$phase" in
        q02-v1)
            python3 -B "$src/$phase/q02.py" --test > tests.log
            python3 -B "$src/$phase/q02.py" > a.jsonl ;;
        q03-v1)
            python3 -B "$src/$phase/q03.py" registre.jsonl.gz
            python3 -B "$src/$phase/verify.py" ;;
        q04-v1)
            python3 -B "$src/$phase/analyse.py" > resultats.txt
            cmp resultats.txt "$src/$phase/resultats.txt"
            python3 -B "$src/$phase/controle.py" ;;
        q05-v1)
            python3 -B "$src/$phase/analyse.py" > rapport.txt
            cmp rapport.txt "$src/$phase/rapport.txt"
            python3 -B "$src/$phase/verifier.py"
            python3 -B "$src/$phase/replication.py" > replication.txt
            cmp replication.txt "$src/$phase/replication.txt" ;;
        q06-v1)
            python3 -B "$src/$phase/analyse.py" > rapport.txt
            cmp rapport.txt "$src/$phase/rapport.txt"
            python3 -B "$src/$phase/controle.py" ;;
    esac
done
echo Q02-Q06-OK
