#!/usr/bin/env bash
# CAT MEO-BTC-01 — installe (sans démarrer) la collecte BTC/USDT trades sur cat-operators.
#   sudo bash install.sh <sha40-de-main>            installe code + unité + câblage API (rien ne démarre)
#   sudo bash install.sh <sha40> --one-slice        en plus : UNE tranche réelle de 15 min (étape 3)
#   sudo bash install.sh <sha40> --enable-loop      en plus : collecte continue (étape 4)
#   sudo bash install.sh --uninstall                arrête, retire unité et câblage API (garde /srv/cat-meo)
# Le câblage API (variable OPERATOR_MEO_PUBLICATIONS_PATH) n'a d'effet qu'avec une API qui contient la route
# /api/operator/v1/meo/publications (release CAT-MAIN de ce même sha). Aucun redémarrage d'API ici.
set -Eeuo pipefail
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $(hostname -s) == cat-operators ]] || fail "VM différente de cat-operators."
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
REPO=https://github.com/3a7i3/crypto-ia-terminal.git
EXPECTED_CAPTURE_DIGEST=194fcaeaeb096c0c99c3d2a63115f4b7be9dda88f858e7309346595fba279004  # code qualifié MEO-01 (L2 réelle 2026-11-28)
UNIT=cat-meo-btc.service; BASE=/srv/cat-meo; OPT=/opt/cat-meo; ENVF=/etc/cat-meo/meo-btc.env
API_DROP=/etc/systemd/system/crypto-operator-api.service.d/40-meo-publications.conf

if [[ ${1:-} == --uninstall ]]; then
  systemctl disable --now "$UNIT" 2>/dev/null || true
  rm -f "/etc/systemd/system/$UNIT" "$API_DROP"; systemctl daemon-reload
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
install -d -m 0755 /etc/cat-meo; printf 'CODE_SHA256=%s\n' "$digest" > "$ENVF"; chmod 0644 "$ENVF"
install -d -m 0755 -o cat-meo -g cat-meo "$BASE"
install -m 0644 "$rel/deploy/operator_meo/cat-meo-btc.service" "/etc/systemd/system/$UNIT"
printf '# CAT MEO-BTC-01 : flux des rapports (lecture seule)\n[Service]\nEnvironment=OPERATOR_MEO_PUBLICATIONS_PATH=%s/publications/feed.json\n' "$BASE" > "$API_DROP"
chmod 0644 "$API_DROP"; systemctl daemon-reload
echo "Installé : code ${sha:0:12} (capture $digest), unité $UNIT (non démarrée), câblage API posé (actif au prochain redémarrage de l'API)."

case $mode in
  --one-slice)
    echo "Tranche réelle de 15 min en cours (ne pas fermer la session)…"
    cd "$rel" && runuser -u cat-meo -- /usr/bin/python3 -B -s -E -m observability.meo_btc slice --base "$BASE" \
      --code-sha256 "$digest" --confirm-public-collection MEO01-TRADES | head -c 4000
    echo; echo "Flux : $BASE/publications/feed.json";;
  --enable-loop)
    systemctl enable --now "$UNIT"; sleep 3; systemctl is-active "$UNIT" >/dev/null || fail "Collecte non démarrée : journalctl -u $UNIT"
    echo "Collecte continue démarrée. Arrêt : sudo systemctl disable --now $UNIT";;
esac
