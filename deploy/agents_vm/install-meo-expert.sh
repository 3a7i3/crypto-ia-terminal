#!/bin/bash
# É5 V4 — VM agents : n'installe QUE la copie GET du flux MEO et l'Expert périmètre MEO, au commit <SHA>.
# Les autres agents (Market Observer, DPA, cartographe, Expert périmètre 1) restent sur leur commit actuel.
# Usage, sur la VM agents : sudo bash deploy/agents_vm/install-meo-expert.sh <SHA de main, 40 hex>
# Retour arrière : sudo bash deploy/agents_vm/install-meo-expert.sh --uninstall  (les avis publiés sont gardés)
# Prérequis côté opérateur : le relais GET autorise /api/operator/v1/meo/publications
# (deploy/agents_vm/operator/install-meo-relay-operateur.sh). Sans lui, la copie garde l'ancien flux.
set -euo pipefail
[ "$(hostname)" = agents ] || { echo "ERREUR : ce n'est pas la VM agents"; exit 1; }
cd "$(dirname "$0")"
UNITS="cat-meo-pull.service cat-meo-pull.timer cat-obs-expert-meo.service cat-obs-expert-meo.timer"
if [ "${1:-}" = --uninstall ]; then
  systemctl disable --now cat-meo-pull.timer cat-obs-expert-meo.timer 2>/dev/null || true
  for u in $UNITS; do rm -f "/etc/systemd/system/$u"; done
  systemctl daemon-reload; echo "DESINSTALLE (dossier /srv/cat-agents/meo-feed et avis conservés)"; exit 0
fi
SHA=${1:?SHA requis}; [[ $SHA =~ ^[0-9a-f]{40}$ ]] || { echo "SHA invalide"; exit 1; }
R=/srv/cat-agents; CK=$R/checkout/$SHA
id cat-obs-ro >/dev/null
install -d -o cat-obs-ro -g cat-obs-ro -m 750 $R/meo-feed
if [ ! -d "$CK/.git" ]; then
  git clone -q --no-checkout https://github.com/3a7i3/crypto-ia-terminal.git "$CK.new"
  git -C "$CK.new" -c advice.detachedHead=false checkout -q --detach "$SHA"
  mv "$CK.new" "$CK"; chmod -R a+rX,go-w "$CK"
fi
[ "$(git -C "$CK" rev-parse HEAD)" = "$SHA" ] || { echo "HEAD ≠ $SHA"; exit 1; }
for u in cat-meo-pull.service cat-obs-expert-meo.service; do
  sed "s/@CODE_SHA@/$SHA/g" "$u" > "/etc/systemd/system/$u"; chmod 644 "/etc/systemd/system/$u"
done
install -o root -g root -m 644 cat-meo-pull.timer cat-obs-expert-meo.timer /etc/systemd/system/
systemctl daemon-reload
systemctl start cat-meo-pull.service || true
systemctl start cat-obs-expert-meo.service || true
journalctl -u cat-meo-pull -u cat-obs-expert-meo -n 6 --no-pager -o cat
systemctl enable --now cat-meo-pull.timer cat-obs-expert-meo.timer
systemctl list-timers 'cat-meo-*' 'cat-obs-expert*' --no-pager
echo "MEO-EXPERT-AGENTS-OK $SHA"
