#!/usr/bin/env bash
# CAT MEO-BTC-01 — installe (sans démarrer) la collecte BTC/USDT trades sur cat-operators.
#   sudo bash install.sh <sha40-de-main>            installe code + unité + câblage API (rien ne démarre)
#   sudo bash install.sh <sha40> --one-slice        en plus : UNE tranche réelle de 15 min (étape 3)
#   sudo bash install.sh <sha40> --enable-loop      en plus : collecte continue (étape 4) + ruban live (MEO-LIVE-01)
#   sudo bash install.sh --uninstall                arrête, retire unité et câblage API (garde /srv/cat-meo)
# Le câblage API (variables OPERATOR_MEO_PUBLICATIONS_PATH, OPERATOR_MEO_LIVE_PATH et MEO_PERP_DEPTH_PATH) n'a d'effet qu'avec une API
# qui contient les routes /api/operator/v1/meo/publications et /meo/live (release CAT-MAIN de ce même sha).
# Aucun redémarrage d'API ici. Le ruban live (cat-meo-live) ne fait que lire la tranche en cours : sans collecte,
# il affiche « INTERROMPU ».
set -Eeuo pipefail
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $(hostname -s) == cat-operators || -f /etc/cat-vm-transfer/installe ]] || fail "VM différente de cat-operators."
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
REPO=https://github.com/3a7i3/crypto-ia-terminal.git
EXPECTED_CAPTURE_DIGEST=194fcaeaeb096c0c99c3d2a63115f4b7be9dda88f858e7309346595fba279004  # code qualifié MEO-01 (L2 réelle 2026-11-28)
UNIT=cat-meo-btc.service; LIVE=cat-meo-live.service; BASE=/srv/cat-meo; OPT=/opt/cat-meo; ENVF=/etc/cat-meo/meo-btc.env
API_DROP=/etc/systemd/system/crypto-operator-api.service.d/40-meo-publications.conf
# Profondeur perp (#681) : le collecteur cat-meo-perp-depth.service (hors de ce script, jamais touché ici) écrit
# DEPTH_FILE ; l'API le lit via MEO_PERP_DEPTH_PATH. Réglage gardé dans son propre drop-in, jamais dans
# « …-main.conf » que chaque bascule CAT-MAIN (02b-upgrade.sh) réécrit : c'est ainsi qu'il a été perdu le 2026-12-12.
DEPTH_DROP=/etc/systemd/system/crypto-operator-api.service.d/41-meo-perp-depth.conf
DEPTH_FILE=/var/lib/cat-meo-depth/books.json

if [[ ${1:-} == --uninstall ]]; then
  systemctl disable --now "$LIVE" "$UNIT" 2>/dev/null || true
  rm -f "/etc/systemd/system/$UNIT" "/etc/systemd/system/$LIVE" "$API_DROP"; systemctl daemon-reload
  echo "Collecte MEO arrêtée et retirée. Données gardées dans $BASE (à effacer à la main si voulu)."; exit 0
fi
sha=${1:-}; mode=${2:-}
[[ $sha =~ ^[0-9a-f]{40}$ ]] || fail "Usage : sudo bash install.sh <sha40> [--one-slice|--enable-loop]"
[[ -z $mode || $mode == --one-slice || $mode == --enable-loop ]] || fail "Option inconnue : $mode"
command -v git >/dev/null || fail "git absent."

id cat-meo >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin cat-meo
rel=$OPT/releases/${sha:0:12}
if [[ ! -d $rel ]]; then
  tmp=$(mktemp -d); trap 'rm -rf -- "${tmp:?}"' EXIT
  git clone -q --filter=blob:none --no-checkout "$REPO" "$tmp/repo"
  [[ $(git -C "$tmp/repo" rev-parse "$sha^{commit}") == "$sha" ]] || fail "sha introuvable sur GitHub."
  install -d -m 0755 "$rel.tmp"
  git -C "$tmp/repo" archive "$sha" observability deploy/operator_meo | tar -x -C "$rel.tmp"
  [[ -f $rel.tmp/observability/meo_btc/slice.py ]] || fail "Ce sha ne contient pas observability/meo_btc."
  chown -R root:root "$rel.tmp"; chmod -R a+rX,go-w "$rel.tmp"; mv "$rel.tmp" "$rel"
fi
digest=$(cd "$rel" && runuser -u cat-meo -- /usr/bin/python3 -B -s -E -m observability.radar_composite.kraken_trade_pilot code-sha256)
[[ $digest == "$EXPECTED_CAPTURE_DIGEST" ]] || fail "Code de capture différent du code qualifié MEO-01 ($digest)."
ln -sfn "$rel" "$OPT/current.tmp" && mv -Tf "$OPT/current.tmp" "$OPT/current"
book_digest=$(cd "$rel" && runuser -u cat-meo -- /usr/bin/python3 -B -s -E -m observability.radar_composite.kraken_book_pilot code-sha256 2>/dev/null || echo absent)
# MEO_BOOK=1 : capture du carnet (É4 V2) à côté des trades, dans chaque tranche. Mettre 0 puis redémarrer
# cat-meo-btc pour l'arrêter sans toucher aux trades (A03 dit alors BOOK_NOT_CAPTURED).
install -d -m 0755 /etc/cat-meo; printf 'CODE_SHA256=%s\nMEO_BOOK=1\n' "$digest" > "$ENVF"; chmod 0644 "$ENVF"
install -d -m 0755 -o cat-meo -g cat-meo "$BASE"
install -d -m 0755 -o cat-meo -g cat-meo "$BASE/live"
install -m 0644 "$rel/deploy/operator_meo/cat-meo-btc.service" "/etc/systemd/system/$UNIT"
if [[ -f $rel/deploy/operator_meo/$LIVE ]]; then install -m 0644 "$rel/deploy/operator_meo/$LIVE" "/etc/systemd/system/$LIVE"; fi
printf '# CAT MEO-BTC-01 + MEO-LIVE-01 : flux des rapports et ruban live (lecture seule)\n[Service]\nEnvironment=OPERATOR_MEO_PUBLICATIONS_PATH=%s/publications/feed.json\nEnvironment=OPERATOR_MEO_LIVE_PATH=%s/live/trades.json\n' "$BASE" "$BASE" > "$API_DROP"
chmod 0644 "$API_DROP"
printf '# CAT MEO profondeur perp (#681) : chemin lu par GET /api/operator/v1/meo/perp-depth (lecture seule)\n[Service]\nEnvironment=MEO_PERP_DEPTH_PATH=%s\n' "$DEPTH_FILE" > "$DEPTH_DROP"
chmod 0644 "$DEPTH_DROP"; systemctl daemon-reload
echo "Installé : code ${sha:0:12} (capture $digest, carnet $book_digest), unités $UNIT et $LIVE (non démarrées), câblage API posé (actif au prochain redémarrage de l'API)."

case $mode in
  --one-slice)
    echo "Tranche réelle de 15 min en cours (ne pas fermer la session)…"
    cd "$rel" && runuser -u cat-meo -- /usr/bin/python3 -B -s -E -m observability.meo_btc slice --base "$BASE" \
      --code-sha256 "$digest" --confirm-public-collection MEO01-TRADES | head -c 4000
    echo; echo "Flux : $BASE/publications/feed.json";;
  --enable-loop)
    systemctl enable --now "$UNIT"; sleep 3; systemctl is-active "$UNIT" >/dev/null || fail "Collecte non démarrée : journalctl -u $UNIT"
    systemctl enable --now "$LIVE"; sleep 3; systemctl is-active "$LIVE" >/dev/null || fail "Ruban live non démarré : journalctl -u $LIVE"
    echo "Collecte continue et ruban live démarrés. Arrêt : sudo systemctl disable --now $LIVE $UNIT";;
esac
