#!/usr/bin/env bash
# EX-MKT-05 — bascule de l'API opérateur et de l'interface vers un commit de main, après install.sh.
#   sudo bash bascule.sh <sha40>       prépare, bascule, vérifie ; retour arrière automatique au moindre écart
#   sudo bash bascule.sh --rollback    remet la version servie avant la dernière bascule
# Remplace les deux fichiers « …-main.conf » du mécanisme CAT-MAIN et ajoute 42-market-radar.conf.
# Ne touche ni PAPER, ni un collecteur, ni les données. ./dist et DIST_SHA256SUMS sont livrés à côté du script.
set -Eeuo pipefail
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $(hostname -s) =~ ^cat-(operators|workers01)$ || -f /etc/cat-vm-transfer/installe ]] || fail "VM différente de cat-operators et cat-workers01."
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
REPO=https://github.com/3a7i3/crypto-ia-terminal.git
API=crypto-operator-api.service; WEB=crypto-operator-web.service; SOCK=/run/cat-operator-web.sock
ACCOUNT=lecanada26; RELEASES=/home/$ACCOUNT/crypto-install/releases; WEB_RELEASES=/opt/cat-app/releases
RUNTIME_FE=$WEB_RELEASES/CAT-FOOTPRINT-FINANCE-V6-RC1/frontend
RADAR=/var/lib/cat-market-radar/radar.json; BARS=/run/cat-market-radar/bougies
CONTEXT=/var/lib/cat-market-radar/contexte/contexte.json
TAPE=/var/lib/cat-market-tape; TAPE_LIVE=/run/cat-market-tape
BOOKS=/var/lib/cat-market-books; BOOKS_LIVE=/run/cat-market-books
ETC=/etc/systemd/system; ENV_CONF=$ETC/$API.d/42-market-radar.conf
BACKUPS=/var/backups/cat-market-radar; LAST=$BACKUPS/derniere
BASE=http://127.0.0.1:8090
exec 9>/run/lock/cat-main-release.lock; flock -n 9 || fail "Une bascule est déjà en cours."

one_conf() { local f=("$ETC/$1.d/"z*z-main.conf); [[ ${#f[@]} == 1 && -f ${f[0]} ]] && printf '%s' "${f[0]}"; }
REL_API=$(one_conf "$API") && REL_WEB=$(one_conf "$WEB") || fail "Fichiers -main.conf introuvables ou multiples."
dist_of() { sed -n "s#^BindReadOnlyPaths=\(.*\)/dist:$RUNTIME_FE/dist.*#\1/dist#p" "$1"; }
dir_of() { sed -n 's/^WorkingDirectory=//p' "$1"; }
sha_of() { sha256sum < "$1" | cut -d' ' -f1; }
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 8 -X "${2:-GET}" "$BASE$1" || true; }
web() { curl -sS --fail --max-time 8 --unix-socket "$SOCK" "http://localhost$1"; }
web_sha() { web "$1" 2>/dev/null | sha256sum | cut -d' ' -f1; }
wait_ok() { local _; for _ in $(seq 1 30); do "$@" >/dev/null 2>&1 && return 0; sleep 1; done; return 1; }
serves() { [[ $(web_sha /paper-live/market) == "$1" ]]; }
healthy() { curl -sf --max-time 3 "$BASE/healthz"; }
paper() { sha256sum /run/cat/current/session.json 2>/dev/null | cut -c1-12 || true; }

restore() {
  local bk; bk=$(readlink "$LAST") || return 1
  [[ -f $bk/api.conf && -f $bk/web.conf ]] || return 1
  install -m 0644 "$bk/api.conf" "$REL_API"; install -m 0644 "$bk/web.conf" "$REL_WEB"
  if [[ -f $bk/env.conf ]]; then install -m 0644 "$bk/env.conf" "$ENV_CONF"; else rm -f "$ENV_CONF"; fi
  systemctl daemon-reload
  systemctl restart "$API" && wait_ok healthy || return 1
  systemctl restart "$WEB"
  wait_ok serves "$(sha_of "$(dist_of "$REL_WEB")/index.html")"
}
if [[ ${1:-} == --rollback ]]; then
  restore || fail "Retour arrière incomplet : systemctl status $API $WEB"
  rm -f "$LAST"
  echo "RETOUR-OK version servie : $(dir_of "$REL_API")"; exit 0
fi

sha=${1:-}; [[ $sha =~ ^[0-9a-f]{40}$ ]] || fail "Usage : sudo bash bascule.sh <sha40> | --rollback"
s12=${sha:0:12}; api_dir=$RELEASES/CAT-MAIN-$s12-api; web_rel=$WEB_RELEASES/CAT-MAIN-$s12
[[ $(cat "$here/SHA") == "$sha" ]] || fail "L'interface livrée ne vient pas de ce commit."
( cd "$here/dist" && sha256sum --quiet --check "$here/DIST_SHA256SUMS" ) || fail "Interface livrée incomplète ou modifiée."
systemctl is-active --quiet "$API" && systemctl is-active --quiet "$WEB" || fail "API ou web arrêté avant la bascule."
prev_api=$(dir_of "$REL_API"); prev_dist=$(dist_of "$REL_WEB")
[[ -d $prev_api && -f $prev_dist/index.html ]] || fail "Version servie introuvable sur le disque."
[[ $prev_api != "$api_dir" ]] || fail "Ce commit est déjà servi."
[[ $(systemctl show "$API" -p WorkingDirectory --value) == "$prev_api" ]] || fail "L'API ne suit pas $REL_API."
serves "$(sha_of "$prev_dist/index.html")" || fail "La page servie n'est pas celle de $prev_dist."
[[ -n $(find "$RADAR" -mmin -30 2>/dev/null) && -d $BARS && -f $CONTEXT ]] || fail "Collecteur du Marché absent ou en retard : install.sh d'abord."
[[ -d $TAPE && -n $(find "$TAPE_LIVE/etat.json" -mmin -2 2>/dev/null) ]] || fail "Collecteur des transactions absent ou en retard : son install.sh d'abord."

work=$(mktemp -d); trap 'rm -rf -- "${work:?}"' EXIT
if [[ ! -d $api_dir ]]; then
  git clone -q --filter=blob:none --no-checkout "$REPO" "$work/repo" || fail "GitHub injoignable."
  git -C "$work/repo" merge-base --is-ancestor "$sha" origin/main 2>/dev/null || fail "Ce code n'est pas dans main."
  rm -rf "$api_dir.tmp"; install -d -m 0755 "$api_dir.tmp"
  git -C "$work/repo" archive "$sha" | tar -x -C "$api_dir.tmp"
  chown -R root:root "$api_dir.tmp"; chmod -R a+rX,go-w "$api_dir.tmp"; mv "$api_dir.tmp" "$api_dir"
fi
py=$(systemctl show "$API" -p ExecStart --value | sed -n 's/^{ path=\([^ ;]*\).*/\1/p')
[[ -x $py ]] || fail "Python de l'API introuvable."
runuser -u "$ACCOUNT" -- env -C "$api_dir" "$py" -B -c 'import observability.operator_api.app' \
  || fail "La nouvelle API ne se charge pas avec le Python installé."
# Un fichier relié à /run (relevé en direct, comme f01/quality.json) change sans cesse : le lien est gardé tel quel,
# jamais écrasé, et exclu du contrôle des empreintes.
mapfile -t linked < <(cd "$prev_dist" && find . -type l -lname '/run/*' -printf '%P\n' | sort)
sums=$work/sums; cp -- "$here/DIST_SHA256SUMS" "$sums"; cp -r -- "$here/dist" "$work/dist"
for f in "${linked[@]}"; do
  rm -f -- "$work/dist/$f"
  awk -v f="$f" '{ n = substr($0, 67); sub(/^\.\//, "", n); if (n != f) print }' "$sums" > "$sums.tmp"; mv -- "$sums.tmp" "$sums"
done
if [[ ! -d $web_rel ]]; then
  # Les anciens fichiers restent servis aux téléphones qui ont encore l'ancienne page.
  rm -rf "$web_rel.tmp"; install -d -m 0755 "$web_rel.tmp/server"
  cp -a -- "$prev_dist" "$web_rel.tmp/dist"; cp -r --no-preserve=ownership,mode -- "$work/dist/." "$web_rel.tmp/dist/"
  cp -- "$api_dir/frontend/scripts/web01_local_frontend_server.mjs" "$web_rel.tmp/server/"
  chown -R root:root "$web_rel.tmp"; chmod -R a+rX,go-w "$web_rel.tmp"; mv "$web_rel.tmp" "$web_rel"
fi
( cd "$web_rel/dist" && sha256sum --quiet --check "$sums" ) || fail "Copie de l'interface incomplète."

# Toute route sans paramètre qui répond aujourd'hui doit encore répondre après.
# Seule exception : la profondeur, refusée tant que son collecteur n'est pas mis à jour.
mapfile -t routes < <(sed -n 's/^@app.get("\([^"{]*\)".*/\1/p' "$prev_api/observability/operator_api/app.py" | sort -u)
alive=(); for r in "${routes[@]}"; do
  [[ $r != */meo/perp-depth && $(code "$r") == 200 ]] && alive+=("$r"); done
(( ${#alive[@]} >= 3 )) || fail "Trop peu de routes répondent avant la bascule (${#alive[@]})."
paper_before=$(paper)

bk=$BACKUPS/$(date -u +%Y%m%dT%H%M%SZ)-avant-$s12; install -d -m 0700 "$BACKUPS" "$bk"
cp -p "$REL_API" "$bk/api.conf"; cp -p "$REL_WEB" "$bk/web.conf"; [[ ! -f $ENV_CONF ]] || cp -p "$ENV_CONF" "$bk/env.conf"
ln -sfn "$bk" "$LAST"
step="écriture des réglages"
recover() {
  trap - ERR INT TERM; echo "ÉCHEC — $step. Retour à la version précédente…" >&2
  if restore; then echo "Version précédente remise et vérifiée." >&2
  else echo "RETOUR INCOMPLET : systemctl status $API $WEB" >&2; fi
  exit 1
}
trap recover ERR INT TERM
put() { local t; t=$(mktemp "$1.XXXXXX"); printf '%s\n' "${@:2}" > "$t"; chmod 0644 "$t"; mv -f -- "$t" "$1"; }
put "$ENV_CONF" "[Service]" "Environment=OPERATOR_SCANNER_RADAR_PATH=$RADAR" "Environment=OPERATOR_MARKET_CANDLES_DIR=$BARS" \
  "Environment=OPERATOR_MARKET_CONTEXT_PATH=$CONTEXT" \
  "Environment=OPERATOR_MARKET_TAPE_DIR=$TAPE" "Environment=OPERATOR_MARKET_TAPE_LIVE_DIR=$TAPE_LIVE" \
  "Environment=OPERATOR_MARKET_BOOKS_DIR=$BOOKS" "Environment=OPERATOR_MARKET_BOOKS_LIVE_DIR=$BOOKS_LIVE"
put "$REL_API" "# CAT MAIN $s12" "[Service]" "WorkingDirectory=$api_dir" "BindReadOnlyPaths=$api_dir"
put "$REL_WEB" "# CAT MAIN $s12" "[Service]" "BindReadOnlyPaths=" "BindReadOnlyPaths=$web_rel/dist:$RUNTIME_FE/dist:rbind" \
  "BindReadOnlyPaths=$web_rel/server/web01_local_frontend_server.mjs:$RUNTIME_FE/scripts/web01_local_frontend_server.mjs:rbind"
systemctl daemon-reload

step="démarrage de l'API"; systemctl restart "$API"; wait_ok healthy
[[ $(systemctl show "$API" -p WorkingDirectory --value) == "$api_dir" ]]
answers() { [[ $(code "$1") == 200 ]]; }
for r in "${alive[@]}"; do step="route $r"; wait_ok answers "$r"; done
step="classement du Scanner"; answers /api/operator/v1/market/scanner-radar
step="positions et historique"; answers /api/operator/v1/market/context
step="signaux du Radar"; answers /api/operator/v1/market/signals
symbol=$(find "$BARS" -name '*_USDT.json' -printf '%f\n' | sort | head -1); symbol=${symbol%.json}
step="bougies de $symbol"; answers "/api/operator/v1/market/candles?symbol=$symbol&interval=5m"
for view in live micro footprint profile derivatives venues; do
  step="transactions : $view"; answers "/api/operator/v1/market/tape/$view?symbol=BTC_USDT"
done
# Carnets et adresses : contrôlés quand le collecteur les publie ; sinon l'écran dit la panne.
[[ ! -f $TAPE_LIVE/carnet-BTC_USDT.json ]] || { step="carnets"; answers "/api/operator/v1/market/tape/orders?symbol=BTC_USDT"; answers "/api/operator/v1/market/tape/bookmap?symbol=BTC_USDT"; }
[[ ! -f $TAPE_LIVE/traders.json ]] || { step="adresses"; answers "/api/operator/v1/market/tape/traders?symbol=BTC_USDT"; }
[[ ! -f $BOOKS_LIVE/etat.json ]] || { step="DOM en direct"; answers "/api/operator/v1/market/tape/dom?symbol=BTC_USDT"; }
step="lecture seule"; [[ $(code /api/operator/v1/market/scanner-radar POST) == 405 ]]

step="démarrage de l'interface"; systemctl restart "$WEB"; wait_ok serves "$(sha_of "$here/dist/index.html")"
while read -r h f; do step="fichier $f"; f=${f#\*}; f=${f#./}; [[ $f == index.html || $(web_sha "/$f") == "$h" ]]; done < "$sums"
step="Scanner à travers l'interface"; web /api/operator/v1/market/scanner-radar > /dev/null
trap - ERR INT TERM

[[ $(paper) == "$paper_before" ]] && echo "session PAPER : identique" || echo "session PAPER : fichier renouvelé, à regarder"
echo "profondeur du carnet : HTTP $(code '/api/operator/v1/meo/perp-depth?contract=3') (503 attendu tant que son collecteur est l'ancien)"
echo "MARCHE-BASCULE-OK commit $s12, ${#alive[@]} routes vérifiées, ${#linked[@]} fichier(s) en direct gardé(s). Retour arrière : sudo bash $here/bascule.sh --rollback"
