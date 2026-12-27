#!/bin/bash
# STAB-1 — un tick horaire du Pilote multi-actif, lancé par cat-mdl-paper-tick.timer. SANS sudo.
# Même séquence que le script cron précédent : collect universe → tick --multi (publish) → verify.
# Ajout : chaque passage, réussi ou non, se termine par un constat de santé
#   /var/lib/cat-mdl-paper/pilote-health.json (étape en échec, code de sortie, paires, historique 7 j).
# Le SHA du moteur et l'epoch viennent de ~/mdl/tick.env (TICK_SHA=…, TICK_EPOCH=MDL-PAPER-NN → racine ~/mdl/paper/$TICK_EPOCH) ; le module de santé de /opt/cat-pilote-health/current.
# Sécurité des données (audit 2026-12-10) : seuil disque (DISK), vérification de l'epoch AVANT écriture (PRECHECK),
# note de clôture write-once des epochs remplacées (CLOSE), archive compressée de chaque jeu de bougies utilisé
# (~/mdl/archive/candles/AAAAMMJJ/), purge des copies de code inutilisées (garde le SHA courant + 2 autres).
set -uo pipefail
# Les variables CAT_* ne servent qu'aux tests ; l'unité systemd n'en définit aucune.
MDL=${CAT_MDL_HOME:-/home/lecanada26/mdl}
PY=${CAT_MDL_PY:-/home/lecanada26/crypto-install/releases/85376c5e7725c9fa45f8d05fb0051f25a127aba4/.venv/bin/python}
HEALTH=${CAT_PILOTE_HEALTH_PY:-/opt/cat-pilote-health/current/observability/pilote_health.py}
UNI=$MDL/datasets/universe
CANDLE_ARCHIVE=$MDL/archive/candles
MIN_FREE_MB=${CAT_MDL_MIN_FREE_MB:-2048}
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

STEP=DISK
FREE_MB=$(df --output=avail -BM "$MDL" | tail -1 | tr -dc 0-9)
(( FREE_MB >= MIN_FREE_MB )) || { echo "ARRÊT : ${FREE_MB} Mo libres < ${MIN_FREE_MB} Mo"; exit 1; }

STEP=PREPARE
mkdir -p "$ROOT" "$UNI" "$CANDLE_ARCHIVE"
cd "$SRC"
export OBS_LOG_ROOT=$ROOT/logs

# Une epoch incohérente n'est jamais écrite par-dessus : l'échec reste visible jusqu'à décision humaine.
if [[ -f $ROOT/ledger.jsonl ]]; then
  STEP=PRECHECK
  "$PY" -m research.decision_lab.paper verify --root "$ROOT"
fi

# Epochs remplacées : une note de clôture write-once (positions ouvertes = UNRESOLVED), registres intacts.
# Un échec ici concerne une epoch ancienne : il est écrit au journal mais n'arrête pas l'epoch courante.
for OLD in "$MDL"/paper/MDL-PAPER-*/; do
  OLD=${OLD%/}
  [[ $OLD == "$ROOT" || -f $OLD/epoch-close.json || ! -f $OLD/book.json ]] && continue
  "$PY" -m research.decision_lab.paper close-note --root "$OLD" --superseded-by "$EPOCH" \
    || echo "CLOSE-NOTE-FAIL $OLD"
done

STEP=COLLECT
"$PY" -m research.decision_lab.collect.mdl_collect universe --out "$UNI" >>"$ROOT/collect.log" 2>&1
RUN=$(ls -1dt "$UNI"/*/ | head -1)
# Archive avant purge : les décisions citent l'empreinte de chaque fichier de bougies ; les octets restent ici.
DAY=$(basename "$RUN"); DAY=${DAY:0:8}
ARC=$CANDLE_ARCHIVE/$DAY/$(basename "$RUN").tar.gz
if [[ ! -f $ARC ]]; then
  mkdir -p "$CANDLE_ARCHIVE/$DAY"
  tar -czf "$ARC.tmp" -C "$RUN" . && mv "$ARC.tmp" "$ARC"
fi
ls -1dt "$UNI"/*/ | tail -n +4 | xargs -r rm -rf
LINE=$(grep -F "MDL-UNIVERSE-OK ${RUN%/} " "$ROOT/collect.log" | tail -1 || true)
[[ $LINE =~ ok=([0-9]+)\ failed=([0-9]+) ]] && { PAIRS_OK=${BASH_REMATCH[1]}; PAIRS_FAILED=${BASH_REMATCH[2]}; }
mapfile -t FILES < <(ls -1 "$RUN"candles-kraken-*.json)
(( ${#FILES[@]} > 0 )) || { echo "ARRÊT : aucune bougie collectée ($RUN)"; exit 1; }

# MKT-01B option A2 (décision Mathieu 2026-12-15 22:43Z) : copier les états MEO scellés JUSTE AVANT le calcul.
# Avec la seule minuterie HH:07, le tick de HH:02 lisait une archive copiée à (H-1):07 : aucun état admissible
# (tranche finie ≤ T et âgée de ≤ 600 s), donc S-ADV-1M s'abstenait à chaque tick régulier (640/640 le 15/12).
# Même copie write-once que cat-mdl-archive-states (qui reste en place) ; seules les tranches finies ≤ T sont
# retenues ensuite par _meo_at, une tranche future copiée ici n'est jamais lue. Un échec ne bloque pas le tick :
# il reste visible au journal (statut SOURCE_ABSENT, PARTIAL, INTEGRITY_ERROR ou LOCKED). Le statut de la copie
# n'est pas la validité du contexte : chaque décision reste jugée sur l'archive présente (état de ≤ 600 s ou UNKNOWN)
# et le journal des décisions garde l'état effectivement utilisé.
# Aucune étape « ARCHIVE » propre : pilote-health n'accepte que ses étapes déclarées ; un arrêt du service pendant la copie
# doit rester enregistré (étape COLLECT), jamais refusé par le schéma (domaine Système, inchangé ici).
ARCHIVE_PY=${CAT_MDL_ARCHIVE_PY:-/usr/bin/python3}
if "$ARCHIVE_PY" -I "$SRC/research/decision_lab/collect/mdl_collect.py" archive-states --strict \
     --dst "$MDL/archive/meo-states" ${CAT_MEO_STATES_SRC:+--src "$CAT_MEO_STATES_SRC"} >>"$ROOT/collect.log" 2>&1; then
  echo "MDL-ARCHIVE-STEP-OK $(grep -E '^MDL-ARCHIVE-(OK|DEGRADED)' "$ROOT/collect.log" | tail -1)"
else
  code=$?
  echo "MDL-ARCHIVE-STEP-FAIL code=$code $(grep -E '^MDL-ARCHIVE-(OK|DEGRADED)' "$ROOT/collect.log" | tail -1)"
fi

STEP=TICK
PUBARG=(); [[ -w $PUB ]] && PUBARG=(--publish "$PUB")
"$PY" -m research.decision_lab.paper tick --multi --root "$ROOT" --candles "${FILES[@]}" \
  --meo-states "$MDL/archive/meo-states" --code-sha "$SHA" "${PUBARG[@]}" 2> >(tee -a "$ROOT/console.log" >&2)

STEP=VERIFY
"$PY" -m research.decision_lab.paper verify --root "$ROOT"
echo "$(date -u +%FT%TZ) univers: $RUN (${#FILES[@]} paires)"

# Copies du code : le SHA courant + les 2 plus récentes (retour arrière). Le code reste dans Git. Jamais bloquant.
for D in $(ls -1dt "$MDL"/src/*/ | grep -vxF "$SRC/" | tail -n +3 || true); do
  rm -rf "$D" || echo "PURGE-FAIL $D"
done
STEP=DONE
