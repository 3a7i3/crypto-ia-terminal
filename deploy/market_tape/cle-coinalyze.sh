#!/usr/bin/env bash
# EX-MKT-24 — clé gratuite Coinalyze : positions, coût et liquidations de Binance et Bybit.
#   sudo bash cle-coinalyze.sh            demande la clé (elle ne s'affiche pas), l'essaie, l'enregistre, relance le collecteur
#   sudo bash cle-coinalyze.sh --retirer  efface la clé et relance le collecteur
# La clé reste dans un fichier lisible par root seul ; systemd la remet au service. Elle n'est jamais écrite à l'écran.
set -Eeuo pipefail
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
N=cat-market-tape; FOLDER=/etc/$N; FILE=$FOLDER/coinalyze.key; STATE=/run/$N/etat.json
# « systemctl show » répond « [unprintable] » pour ce réglage sous Ubuntu 22.04 : l'unité est lue telle quelle.
[[ $(systemctl cat "$N.service") == *$'\nLoadCredential=coinalyze:'* ]] || fail "Installer d'abord la version du collecteur qui lit Coinalyze."
if [[ ${1:-} == --retirer ]]; then
  rm -f "$FILE"; systemctl restart "$N.service"
  echo "COINALYZE-RETIREE"; exit 0
fi
[[ $# == 0 ]] || fail "Usage : sudo bash cle-coinalyze.sh | --retirer"
read -rsp "Colle la clé Coinalyze puis appuie sur Entrée (rien ne s'affiche) : " key; echo
key=${key//[[:space:]]/}
[[ $key =~ ^[A-Za-z0-9_-]{16,128}$ ]] || fail "Ce texte ne ressemble pas à une clé Coinalyze."
# Par l'entrée standard : la clé n'apparaît pas dans la liste des programmes.
code=$(printf 'header = "api_key: %s"\n' "$key" | curl -sS -m 15 -o /dev/null -w '%{http_code}' -K - https://api.coinalyze.net/v1/exchanges) || fail "Coinalyze injoignable."
[[ $code != 401 ]] || fail "Coinalyze refuse cette clé."
[[ $code == 200 ]] || fail "Coinalyze répond $code ; réessayer dans une minute."
install -d -m 0700 "$FOLDER"
(umask 077; printf '%s\n' "$key" >"$FILE.tmp"); mv -f "$FILE.tmp" "$FILE"
unset key
start=$(date +%s)
systemctl restart "$N.service"
echo "Clé acceptée. Première lecture, six minutes au plus…"
for _ in $(seq 1 72); do
  sleep 5
  if /usr/bin/python3 -I - "$STATE" "$start" <<'PY'
import json, sys
state, start = json.load(open(sys.argv[1])), int(sys.argv[2]) * 1000
shared = state.get("shared") or {}
if state["started_ms"] < start or not shared or not all((row["read_ms"] or 0) >= start for row in shared.values()):
    sys.exit(1)
print("cryptos lues", {name: len(row["contracts"]) for name, row in shared.items()})
PY
  then echo "COINALYZE-OK"; exit 0; fi
done 2>/dev/null
/usr/bin/python3 -I -c 'import json,sys; print({k: v["error"] for k, v in (json.load(open(sys.argv[1])).get("shared") or {}).items()})' "$STATE" >&2 || true
fail "Clé enregistrée, mais Binance et Bybit ne sont pas encore lus."
