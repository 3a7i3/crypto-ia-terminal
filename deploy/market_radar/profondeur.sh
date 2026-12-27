#!/usr/bin/env bash
# EX-MKT-05, étape 2 — collecteur de profondeur B-03, après bascule.sh.
#   sudo bash profondeur.sh <sha40>       arrête l'ancien collecteur, démarre celui de ce commit, vérifie ;
#                                         retour automatique si la moitié des 40 couples ne répond pas
#   sudo bash profondeur.sh --rollback    remet l'ancien collecteur (l'écran reste alors « indisponible »)
# L'unité d'origine et ses limites ne changent pas : un seul drop-in par service, 50-market-radar.conf.
# L'observatoire temporel lit cette publication : son format passe de HISTORICAL à B03, ses données sont gardées.
set -Eeuo pipefail
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $(hostname -s) == cat-operators || -f /etc/cat-vm-transfer/installe ]] || fail "VM différente de cat-operators."
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
U=cat-meo-perp-depth.service; O=cat-meo-observatory.service; API=crypto-operator-api.service
ETC=/etc/systemd/system; D_U=$ETC/$U.d/50-market-radar.conf; D_O=$ETC/$O.d/50-market-radar.conf
DATA=/var/lib/cat-meo-depth; BOOKS=$DATA/books.json; CURRENT=/var/lib/cat-meo-observatory/current.json
URL='http://127.0.0.1:8090/api/operator/v1/meo/perp-depth?contract=3'
exec 9>/run/lock/cat-main-release.lock; flock -n 9 || fail "Une bascule est déjà en cours."
argv() { systemctl show "$1" -p ExecStart --value | sed -n 's/^.*argv\[\]=\(.*\) ; ignore_errors=.*$/\1/p'; }
inode() { stat -c '%i %Y' "$BOOKS" 2>/dev/null || true; }
replaced() { local a; a=$(inode); sleep 3; [[ $(inode) != "$a" ]]; }
wait_for() { local n=$1 _; shift; for _ in $(seq 1 "$n"); do "$@" && return 0; sleep 1; done; return 1; }
observed() { [[ $(sed -n 's/.*"input_format": *"\([A-Z0-9]*\)".*/\1/p' <(tr ',' '\n' < "$CURRENT")) == "$1" ]] \
  && [[ $(sed -n 's/.*"last_read_state": *"\([A-Z0-9_]*\)".*/\1/p' <(tr ',' '\n' < "$CURRENT")) == OK ]]; }

restore() {
  systemctl stop "$U"; rm -f "$D_U" "$D_O"
  rmdir "$ETC/$U.d" "$ETC/$O.d" 2>/dev/null || true
  systemctl daemon-reload; systemctl start "$U"; systemctl restart "$O"
  wait_for 30 replaced
}
if [[ ${1:-} == --rollback ]]; then
  restore || fail "L'ancien collecteur ne publie pas : journalctl -u $U -n 40"
  echo "RETOUR-OK ancien collecteur relancé. La profondeur reste indisponible à l'écran avec la nouvelle API."; exit 0
fi

sha=${1:-}; [[ $sha =~ ^[0-9a-f]{40}$ ]] || fail "Usage : sudo bash profondeur.sh <sha40> | --rollback"
rel=/home/lecanada26/crypto-install/releases/CAT-MAIN-${sha:0:12}-api
[[ $(systemctl show "$API" -p WorkingDirectory --value) == "$rel" ]] || fail "L'API ne sert pas ce commit : bascule.sh d'abord."
[[ ! -e $D_U && ! -e $D_O ]] || fail "Déjà fait."
systemctl is-active --quiet "$U" && systemctl is-active --quiet "$O" || fail "Collecteur ou observatoire arrêté."
old=$(argv "$U"); py=${old%% *}; account=$(systemctl show "$U" -p User --value)
[[ $old == *"/observability/perp_depth.py $BOOKS" && -x $py && $account != root && -n $account ]] || fail "Unité $U inattendue."
watch=$(argv "$O"); [[ $watch == *"--input $BOOKS --input-format HISTORICAL "* ]] || fail "Unité $O inattendue."
runuser -u "$account" -- env -C "$rel" "$py" -B -s -E -c 'import ccxt.pro, observability.perp_depth, observability.meo_levels, observability.meo_observatory.policy' \
  || fail "Le nouveau collecteur ne se charge pas avec le Python installé."

step="arrêt de l'ancien collecteur"
recover() {
  trap - ERR INT TERM; echo "ÉCHEC — $step. Retour à l'ancien collecteur…" >&2
  journalctl -u "$U" -n 12 --no-pager -o cat >&2 || true
  if restore; then echo "Ancien collecteur relancé." >&2; else echo "RETOUR INCOMPLET : systemctl status $U" >&2; fi
  exit 1
}
trap recover ERR INT TERM
systemctl stop "$U"
if replaced; then step="un autre programme écrit encore $BOOKS"; false; fi
install -d -m 0755 "$ETC/$U.d" "$ETC/$O.d"
printf '[Service]\nWorkingDirectory=%s\nExecStart=\nExecStart=%s -B -s -E -m observability.perp_depth %s\n' "$rel" "$py" "$BOOKS" > "$D_U"
printf '[Service]\nExecStart=\nExecStart=%s\n' "${watch/--input-format HISTORICAL/--input-format B03}" > "$D_O"
chmod 0644 "$D_U" "$D_O"; systemctl daemon-reload
step="démarrage du nouveau collecteur"; systemctl start "$U"
covered() { ok=$(curl -s --max-time 5 "$URL" | /usr/bin/python3 -c 'import json,sys; print(json.load(sys.stdin)["coverage"]["ok"])' 2>/dev/null) && (( ok >= 20 )); }
step="moins de 20 couples frais sur 40 après deux minutes"; wait_for 120 covered
step="verrou d'écriture absent"; ! flock -n "$DATA/.books.json.writer" true
step="observatoire"; systemctl restart "$O"; wait_for 45 observed B03
trap - ERR INT TERM
echo "PROFONDEUR-OK $ok couples frais sur 40, observatoire en format B03. Retour arrière : sudo bash $0 --rollback"
