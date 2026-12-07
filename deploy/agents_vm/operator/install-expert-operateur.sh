#!/bin/bash
# MOC-EXPERT-01 — partie OPÉRATEUR : rapatrier aussi les avis de l'Expert Agent pour l'API.
# À lancer sur cat-operators : sudo bash deploy/agents_vm/operator/install-expert-operateur.sh
# Ne redémarre pas l'API ; ne touche ni aux collecteurs ni au web. Retour arrière : --rollback <dossier de sauvegarde>.
set -euo pipefail
cd "$(dirname "$0")"
[ "$(hostname)" = cat-operators ] || { echo "ERREUR : ce n'est pas la VM opérateur"; exit 1; }
O=/srv/cat-obs/agent-reports/observation
if [ "${1:-}" = --rollback ]; then
  B=${2:?dossier de sauvegarde requis}; [ -f "$B/cat-agents-pull" ] || { echo "sauvegarde introuvable"; exit 1; }
  install -o root -g root -m 755 "$B/cat-agents-pull" /usr/local/sbin/cat-agents-pull
  install -o root -g root -m 644 "$B/cat-agents-pull.service" /etc/systemd/system/cat-agents-pull.service
  systemctl daemon-reload; echo "ROLLBACK-OK (dossier $O/expert-agent conservé)"; exit 0
fi
TS=$(date -u +%Y%m%dT%H%M%SZ); B=/var/backups/cat-expert-op-$TS; install -d -m 700 "$B"
cp -p /usr/local/sbin/cat-agents-pull /etc/systemd/system/cat-agents-pull.service "$B/"
sha256sum "$B"/* | tee "$B/SHA256SUMS"
# Garde : on ne remplace que la version G4 connue (sinon arrêt, rien n'est modifié).
BASE_PULL=a83045264967d4cb3efdefb0b35a88c8a4275d07da3e6b09df99bf92afd71107
BASE_UNIT=2a2ef41c4918d4606d8eb950ffc5185fe081bd7f26966b6ff2c6679075045be0
if [ "$(sha256sum /usr/local/sbin/cat-agents-pull | cut -c1-64)" != "$BASE_PULL" ] || \
   [ "$(sha256sum /etc/systemd/system/cat-agents-pull.service | cut -c1-64)" != "$BASE_UNIT" ]; then
  diff -u /usr/local/sbin/cat-agents-pull cat-agents-pull || true
  diff -u /etc/systemd/system/cat-agents-pull.service cat-agents-pull.service || true
  echo "ARRÊT : rapatriement installé ≠ version G4 connue ; rien n'est modifié. Envoyer ce diff."; exit 2
fi
G=$(stat -c %G "$O/market-observer")
install -d -o cat-obs-ro -g "$G" -m 750 "$O/expert-agent"
install -o root -g root -m 755 cat-agents-pull /usr/local/sbin/cat-agents-pull
install -o root -g root -m 644 cat-agents-pull.service /etc/systemd/system/cat-agents-pull.service
systemctl daemon-reload
systemctl start cat-agents-pull.service
journalctl -u cat-agents-pull -n 3 --no-pager -o cat
ls -la "$O/expert-agent" | head
echo "Sauvegarde : $B"
echo EXPERT-OPERATEUR-OK
