#!/usr/bin/env bash
# Coffre des clés : installe la commande « cat-cles » et la publication de l'état. Ne demande et ne touche aucune clé.
#   sudo bash install.sh <sha40>       installe ou met à jour
#   sudo bash install.sh --uninstall   retire la commande et la publication ; les clés rangées restent
set -Eeuo pipefail
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $(hostname -s) == cat-workers01 ]] || fail "Ce n'est pas cat-workers01."
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
REPO=https://github.com/3a7i3/crypto-ia-terminal.git
OPT=/opt/cat-coffre; ETC=/etc/systemd/system; BIN=/usr/local/sbin/cat-cles
remove() {
  systemctl disable --now cat-coffre.timer 2>/dev/null || true
  rm -f /etc/systemd/system/cat-coffre.service /etc/systemd/system/cat-coffre.timer /usr/local/sbin/cat-cles /opt/cat-coffre/current
  rm -rf /run/cat-coffre
  systemctl daemon-reload
}
if [[ ${1:-} == --uninstall ]]; then remove; echo "COFFRE-RETIRE. Les clés déjà rangées restent en place."; exit 0; fi
sha=${1:-}; [[ $sha =~ ^[0-9a-f]{40}$ ]] || fail "Usage : sudo bash install.sh <sha40> | --uninstall"
READER=$(systemctl show -p User --value crypto-operator-api.service)
[[ -n $READER ]] || fail "Compte de crypto-operator-api introuvable."

activate() {
  ln -sfn "$1" "$OPT/current.tmp" && mv -Tf "$OPT/current.tmp" "$OPT/current"
  install -m 0644 "$1/cat-coffre.service" "$1/cat-coffre.timer" "$ETC/"
  ln -sfn "$OPT/current/cat-cles.sh" "$BIN"
  systemctl daemon-reload; systemctl enable --now cat-coffre.timer; systemctl start cat-coffre.service
}
work=$(mktemp -d); previous=$(readlink "$OPT/current" 2>/dev/null || true); touched=0
undo() {
  local code=$?; trap - EXIT
  if [[ $code != 0 && $touched == 1 ]]; then
    remove
    if [[ -n $previous ]]; then activate "$previous" && echo "Version précédente remise." >&2; else echo "Rien n'est resté installé." >&2; fi
  fi
  rm -rf -- "${work:?}"; exit "$code"
}
trap undo EXIT
rel=$OPT/releases/${sha:0:12}
if [[ ! -d $rel ]]; then
  git clone -q --filter=blob:none --no-checkout "$REPO" "$work/repo" || fail "GitHub injoignable."
  git -C "$work/repo" merge-base --is-ancestor "$sha" origin/main 2>/dev/null || fail "Ce code n'est pas dans main."
  git -C "$work/repo" archive "$sha" observability/key_vault.py deploy/coffre deploy/market_tape/cle-coinalyze.sh | tar -x -C "$work"
  rm -rf -- "${rel:?}.tmp"; install -d -m 0755 "$rel.tmp"
  install -m 0644 "$work/observability/key_vault.py" "$work"/deploy/coffre/cat-coffre.{service,timer} "$rel.tmp/"
  install -m 0755 "$work/deploy/coffre/cat-cles.sh" "$work/deploy/market_tape/cle-coinalyze.sh" "$rel.tmp/"
  mv "$rel.tmp" "$rel"
fi
touched=1
activate "$rel"
runuser -u "$READER" -- /usr/bin/python3 -I -c 'import json; json.load(open("/run/cat-coffre/etat.json"))' || fail "L'API ne pourra pas lire l'état."
"$BIN"
echo "COFFRE-OK code ${sha:0:12}. Retour arrière : sudo bash $0 --uninstall"
