#!/bin/bash
# É5 V4 — partie OPÉRATEUR : le relais GET-only vers la VM agents laisse aussi passer
# GET /api/operator/v1/meo/publications (flux MEO HISTORICAL, déjà servi par l'API).
# À lancer sur cat-operators : sudo bash deploy/agents_vm/operator/install-meo-relay-operateur.sh
# Ne touche ni à l'API, ni aux collecteurs, ni au web. Seule l'instance 18090 est redémarrée (quelques ms).
# Retour arrière : sudo bash deploy/agents_vm/operator/install-meo-relay-operateur.sh --rollback <dossier de sauvegarde>
set -euo pipefail
cd "$(dirname "$0")"
[ "$(hostname)" = cat-operators ] || { echo "ERREUR : ce n'est pas la VM opérateur"; exit 1; }
BIN=/usr/local/sbin/cat-market-relay
if [ "${1:-}" = --rollback ]; then
  B=${2:?dossier de sauvegarde requis}; [ -f "$B/cat-market-relay" ] || { echo "sauvegarde introuvable"; exit 1; }
  install -o root -g root -m 755 "$B/cat-market-relay" "$BIN"
  systemctl restart cat-market-relay@18090.service; echo "ROLLBACK-OK"; exit 0
fi
# Garde : on ne remplace que la version G3 connue (sinon arrêt, rien n'est modifié).
BASE_RELAY=57e5680a4a3241a37381ad06b05d0cbec2efc865a7c2acdc264ce0ad9a399f3a
if [ "$(sha256sum "$BIN" | cut -c1-64)" != "$BASE_RELAY" ]; then
  diff -u "$BIN" cat-market-relay.py || true
  echo "ARRÊT : relais installé ≠ version G3 connue ; rien n'est modifié. Envoyer ce diff."; exit 2
fi
TS=$(date -u +%Y%m%dT%H%M%SZ); B=/var/backups/cat-meo-relay-$TS; install -d -m 700 "$B"
cp -p "$BIN" "$B/"; sha256sum "$B"/* | tee "$B/SHA256SUMS"
install -o root -g root -m 755 cat-market-relay.py "$BIN"
systemctl restart cat-market-relay@18090.service
sleep 1
systemctl is-active cat-market-relay@18090.service
# Vérification du passage : depuis la VM agents (seule source autorisée), via install-meo-expert.sh
# (la copie doit dire "UPDATED"). /meo/live et toute autre route restent refusées (403).
echo "Sauvegarde : $B"
echo MEO-RELAIS-OPERATEUR-OK
