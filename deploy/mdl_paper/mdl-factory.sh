#!/bin/bash
# Chantiers 5-6 — historique long (MEXC public, 180 j), walk-forward 14 j, tableau de stratégies par actif.
# SANS sudo. Dépose ~/mdl/paper/$TICK_EPOCH/roster.json, lu par le tick suivant. PAPER/recherche uniquement.
# Audit 2026-12-10 : versionné dans Git (était seulement sur la VM) ; chaque nuit, les runs walk-forward de plus de
# 3 nuits gardent leur rapport et leur console compressée, leurs journaux techniques (≈ 300 Mo par nuit) sont effacés.
set -euo pipefail
MDL=${CAT_MDL_HOME:-/home/lecanada26/mdl}
. "$MDL/tick.env"
SHA=$TICK_SHA; S12=${SHA:0:12}; ROOT=$MDL/paper/$TICK_EPOCH
PY=${CAT_MDL_PY:-/home/lecanada26/crypto-install/releases/85376c5e7725c9fa45f8d05fb0051f25a127aba4/.venv/bin/python}
SRC=$MDL/src/$S12; HIST=$MDL/datasets/history; WF=$MDL/runs/walkforward-$(date -u +%Y%m%dT%H%M%SZ)
[[ $EUID != 0 || -n ${CAT_MDL_HOME:-} ]] || { echo "Lancer SANS sudo."; exit 1; }
if [[ ! -d $SRC ]]; then
  git clone --quiet --no-checkout https://github.com/3a7i3/crypto-ia-terminal.git "$SRC"
  git -C "$SRC" fetch --quiet origin "$SHA"; git -C "$SRC" -c advice.detachedHead=false checkout --quiet "$SHA"
fi
[[ $(git -C "$SRC" rev-parse HEAD) == "$SHA" ]] || { echo "ARRÊT : HEAD différent"; exit 1; }
cd "$SRC"; export OBS_LOG_ROOT=$WF/logs; mkdir -p "$HIST" "$WF" "$ROOT"
"$PY" -m research.decision_lab.collect.mdl_collect history --out "$HIST" --days 180 | tail -1
RUN=$(ls -1dt "$HIST"/history-*/ | head -1)
"$PY" -m research.decision_lab.walkforward --candles "$RUN"candles-mexc-*.json --out "$WF" --code-sha "$SHA" 2>"$WF/console.log" | tail -40
"$PY" -m research.decision_lab.factory --walkforward "$WF/walkforward-report.json" --out "$ROOT/roster.json.new" && mv -f "$ROOT/roster.json.new" "$ROOT/roster.json"
for OLD in $(ls -1dt "$MDL"/runs/walkforward-*/ | tail -n +4); do
  rm -rf "${OLD}logs"
  [[ -f ${OLD}console.log ]] && gzip -f "${OLD}console.log"
done
echo MDL-FACTORY-OK
