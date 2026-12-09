#!/bin/bash
# STAB-1 — un tick horaire du Pilote multi-actif, lancé par cat-mdl-paper-tick.timer. SANS sudo.
# Même séquence que le script cron précédent : collect universe → tick --multi (publish) → verify.
# Ajout : chaque passage, réussi ou non, se termine par un constat de santé
#   /var/lib/cat-mdl-paper/pilote-health.json (étape en échec, code de sortie, paires, historique 7 j).
# Le SHA du moteur et l'epoch viennent de ~/mdl/tick.env (TICK_SHA=…, TICK_EPOCH=MDL-PAPER-NN → racine ~/mdl/paper/$TICK_EPOCH) ; le module de santé de /opt/cat-pilote-health/current.
set -uo pipefail
# Les variables CAT_* ne servent qu'aux tests ; l'unité systemd n'en définit aucune.
MDL=${CAT_MDL_HOME:-/home/lecanada26/mdl}
PY=${CAT_MDL_PY:-/home/lecanada26/crypto-install/releases/85376c5e7725c9fa45f8d05fb0051f25a127aba4/.venv/bin/python}
HEALTH=${CAT_PILOTE_HEALTH_PY:-/opt/cat-pilote-health/current/observability/pilote_health.py}
UNI=$MDL/datasets/universe
PUB=${CAT_PILOTE_PUB:-/var/lib/cat-mdl-paper}
STARTED=$(date -u +%Y-%m-%dT%H:%M:%SZ)
STEP=PREPARE; SHA=UNKNOWN; PAIRS_OK=; PAIRS_FAILED=; SKIPPED=0

finish() {
  local code=$?
  (( SKIPPED )) && exit 0
  local status=FAIL; [[ $code == 0 && $STEP == DONE ]] && status=OK
  [[ $code == 0 && $STEP != DONE ]] && code=1
  local args=(record --pub "$PUB" --status "$status" --step "$STEP" --started "$STARTED" --exit-code "$code" --code-sha "$SHA")
  [[ -n $PAIRS_OK ]] && args+=(--pairs-ok "$PAIRS_OK")
  [[ -n $PAIRS_FAILED ]] && args+=(--pairs-failed "$PAIRS_FAILED")
  [[ -w $PUB && -f $HEALTH ]] && /usr/bin/python3 -I "$HEALTH" "${args[@]}" || echo "SANTÉ NON ÉCRITE ($PUB ou $HEALTH)"
  [[ $status == OK ]] && echo MDL-PAPER-TICK-OK || echo "MDL-PAPER-TICK-FAIL étape=$STEP code=$code"
  exit "$code"
}
trap finish EXIT
set -e

[[ $EUID != 0 || -n ${CAT_MDL_HOME:-} ]] || { echo "Lancer SANS sudo."; exit 1; }
exec 9>"$MDL/paper.lock"; flock -n 9 || { echo "tick déjà en cours"; SKIPPED=1; exit 0; }
# shellcheck source=/dev/null
. "$MDL/tick.env"
SHA=${TICK_SHA:?TICK_SHA absent de $MDL/tick.env}
[[ $SHA =~ ^[0-9a-f]{40}$ ]] || { echo "TICK_SHA invalide"; exit 1; }
EPOCH=${TICK_EPOCH:?TICK_EPOCH absent de $MDL/tick.env}
[[ $EPOCH =~ ^MDL-PAPER-[0-9]{2}$ ]] || { echo "TICK_EPOCH invalide"; exit 1; }
ROOT=$MDL/paper/$EPOCH
SRC=$MDL/src/${SHA:0:12}
if [[ ! -d $SRC ]]; then
  git clone --quiet --no-checkout https://github.com/3a7i3/crypto-ia-terminal.git "$SRC"
  git -C "$SRC" fetch --quiet origin "$SHA"
  git -C "$SRC" -c advice.detachedHead=false checkout --quiet "$SHA"
fi
[[ $(git -C "$SRC" rev-parse HEAD) == "$SHA" ]] || { echo "ARRÊT : HEAD différent"; exit 1; }
mkdir -p "$ROOT" "$UNI"
cd "$SRC"
export OBS_LOG_ROOT=$ROOT/logs

STEP=COLLECT
"$PY" -m research.decision_lab.collect.mdl_collect universe --out "$UNI" >>"$ROOT/collect.log" 2>&1
RUN=$(ls -1dt "$UNI"/*/ | head -1)
ls -1dt "$UNI"/*/ | tail -n +4 | xargs -r rm -rf
LINE=$(grep -F "MDL-UNIVERSE-OK ${RUN%/} " "$ROOT/collect.log" | tail -1 || true)
[[ $LINE =~ ok=([0-9]+)\ failed=([0-9]+) ]] && { PAIRS_OK=${BASH_REMATCH[1]}; PAIRS_FAILED=${BASH_REMATCH[2]}; }
mapfile -t FILES < <(ls -1 "$RUN"candles-kraken-*.json)
(( ${#FILES[@]} > 0 )) || { echo "ARRÊT : aucune bougie collectée ($RUN)"; exit 1; }

STEP=TICK
PUBARG=(); [[ -w $PUB ]] && PUBARG=(--publish "$PUB")
"$PY" -m research.decision_lab.paper tick --multi --root "$ROOT" --candles "${FILES[@]}" \
  --meo-states "$MDL/archive/meo-states" --code-sha "$SHA" "${PUBARG[@]}" 2> >(tee -a "$ROOT/console.log" >&2)

STEP=VERIFY
"$PY" -m research.decision_lab.paper verify --root "$ROOT"
echo "$(date -u +%FT%TZ) univers: $RUN (${#FILES[@]} paires)"
STEP=DONE
