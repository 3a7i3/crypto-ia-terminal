#!/bin/bash
# STAB-1 — archive horaire des états MEO scellés (HH:07), ex-crontab. SANS sudo. Le collecteur est stdlib.
# Audit 2026-12-10 : lancé depuis la copie du code au SHA du tick (~/mdl/tick.env), plus depuis une copie hors Git.
set -euo pipefail
MDL=${CAT_MDL_HOME:-/home/lecanada26/mdl}
# shellcheck source=/dev/null
. "$MDL/tick.env"
SHA=${TICK_SHA:?TICK_SHA absent de $MDL/tick.env}
[[ $SHA =~ ^[0-9a-f]{40}$ ]] || { echo "TICK_SHA invalide"; exit 1; }
SRC=$MDL/src/${SHA:0:12}
[[ $(git -C "$SRC" rev-parse HEAD) == "$SHA" ]] || { echo "ARRÊT : copie du code $SRC absente ou ≠ $SHA"; exit 1; }
exec /usr/bin/python3 -I "$SRC/research/decision_lab/collect/mdl_collect.py" archive-states --dst "$MDL/archive/meo-states"
