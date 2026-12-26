#!/usr/bin/env bash
# MEO-INST-01 — indicateurs par catégorie, une passe REST publique par minute (aucune clé, aucun ordre).
#   sudo bash install.sh <sha40>        code dans /opt/cat-meo-indicators/releases/<sha12>, unité + timer, démarrage
#   sudo bash install.sh --uninstall    arrête et retire le timer et l'unité (garde /var/lib/cat-meo-indicators)
# L'API lit /var/lib/cat-meo-indicators (défaut de GET /meo/indicators) : aucun drop-in API, aucun redémarrage ici.
# cat-meo-perp-depth.service n'est jamais modifié : on lit seulement son User et son Python ccxt.
set -Eeuo pipefail
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $(hostname -s) == cat-operators || -f /etc/cat-vm-transfer/installe ]] || fail "VM différente de cat-operators."
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
REPO=https://github.com/3a7i3/crypto-ia-terminal.git
UNIT=cat-meo-indicators.service; TIMER=cat-meo-indicators.timer; OPT=/opt/cat-meo-indicators
DROP=/etc/systemd/system/$UNIT.d/10-lab-python.conf
if [[ ${1:-} == --uninstall ]]; then
  systemctl disable --now "$TIMER" 2>/dev/null || true
  rm -rf "/etc/systemd/system/$TIMER" "/etc/systemd/system/$UNIT" "/etc/systemd/system/$UNIT.d"; systemctl daemon-reload
  echo "Indicateurs arrêtés. Données gardées dans /var/lib/cat-meo-indicators."; exit 0
fi
sha=${1:-}; [[ $sha =~ ^[0-9a-f]{40}$ ]] || fail "Usage : sudo bash install.sh <sha40>"
exec_line=$(systemctl show -p ExecStart --value cat-meo-perp-depth.service)
PY=$(tr ' ;' '\n\n' <<<"$exec_line" | sed -n 's/^path=//p' | head -1)
[[ $PY == *python* ]] || PY=$(tr ' ;' '\n\n' <<<"$exec_line" | grep -m1 python || true)
[[ -x $PY ]] || fail "Python du laboratoire introuvable dans l'ExecStart de cat-meo-perp-depth."
RUNUSER=$(systemctl show -p User --value cat-meo-perp-depth.service); RUNUSER=${RUNUSER:-root}
[[ $RUNUSER != root ]] || fail "cat-meo-perp-depth tourne en root : refus d'en recopier l'utilisateur."
runuser -u "$RUNUSER" -- "$PY" -c 'import ccxt' || fail "ccxt absent pour $RUNUSER."
rel=$OPT/releases/${sha:0:12}
if [[ ! -d $rel ]]; then
  tmp=$(mktemp -d); trap 'rm -rf -- "${tmp:?}"' EXIT
  git clone -q --filter=blob:none --no-checkout "$REPO" "$tmp/repo"
  [[ $(git -C "$tmp/repo" rev-parse "$sha^{commit}") == "$sha" ]] || fail "sha introuvable sur GitHub."
  install -d -m 0755 "$rel.tmp"
  git -C "$tmp/repo" archive "$sha" observability deploy/meo_indicators | tar -x -C "$rel.tmp"
  [[ -f $rel.tmp/observability/meo_candles.py ]] || fail "Ce sha ne contient pas observability/meo_candles.py."
  chown -R root:root "$rel.tmp"; chmod -R a+rX,go-w "$rel.tmp"; mv "$rel.tmp" "$rel"
fi
ln -sfn "$rel" "$OPT/current.tmp" && mv -Tf "$OPT/current.tmp" "$OPT/current"
install -m 0644 "$rel/deploy/meo_indicators/$UNIT" "/etc/systemd/system/$UNIT"
install -m 0644 "$rel/deploy/meo_indicators/$TIMER" "/etc/systemd/system/$TIMER"
install -d -m 0755 "/etc/systemd/system/$UNIT.d"
printf '[Service]\nUser=%s\nExecStart=%s -B -I -c "import sys; sys.path.insert(0, \\".\\"); from observability.meo_candles import main; sys.exit(main(sys.argv[1:]))" --out /var/lib/cat-meo-indicators --code-sha %s\n' \
  "$RUNUSER" "$PY" "$sha" > "$DROP"
chmod 0644 "$DROP"; systemctl daemon-reload
systemctl start "$UNIT" || fail "Première passe en échec : journalctl -u $UNIT -n 40"
ls /var/lib/cat-meo-indicators/indicators-*.json >/dev/null || fail "Aucune publication écrite."
systemctl enable --now "$TIMER"
echo "MEO-INDICATORS-OK code ${sha:0:12}, utilisateur $RUNUSER, une passe par minute. Arrêt : sudo bash $0 --uninstall"
