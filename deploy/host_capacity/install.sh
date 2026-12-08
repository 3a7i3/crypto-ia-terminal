#!/bin/bash
# DATA-04 — installe le publieur de capacités sur UNE VM, au commit <SHA>.
#   cat-operators : sudo bash install.sh <SHA> operator
#     → /var/lib/cat-host-capacity/cat-operators.json (+ drop-in API 45-host-capacity.conf, sans redémarrage)
#   agents        : sudo bash install.sh <SHA> agents
#     → /srv/cat-agents/reports/host-capacity/agents.json, rapatrié par cat-agents-pull (rien à changer côté opérateur)
# Retour arrière : sudo bash install.sh --uninstall  (les mesures déjà écrites sont gardées)
# Lecture seule de /proc et /sys ; aucun accès réseau (PrivateNetwork) ; aucune écriture hors du dossier de sortie.
set -euo pipefail
cd "$(dirname "$0")"
if [ "${1:-}" = --uninstall ]; then
  systemctl disable --now cat-host-capacity.timer 2>/dev/null || true
  rm -f /etc/systemd/system/cat-host-capacity.service /etc/systemd/system/cat-host-capacity.timer
  systemctl daemon-reload; echo "DESINSTALLE (mesures conservées)"; exit 0
fi
SHA=${1:?SHA requis}; ROLE=${2:?rôle requis : operator ou agents}
[[ $SHA =~ ^[0-9a-f]{40}$ ]] || { echo "SHA invalide"; exit 1; }
case "$ROLE" in
  operator) HOST=cat-operators; USER_=lecanada26; OUT=/var/lib/cat-host-capacity
            [ -d /opt/cat-app/releases ] || { echo "ERREUR : ce n'est pas la VM opérateur"; exit 1; } ;;
  agents)   HOST=agents; USER_=cat-obs-ro; OUT=/srv/cat-agents/reports/host-capacity
            [ "$(hostname)" = agents ] || { echo "ERREUR : ce n'est pas la VM agents"; exit 1; } ;;
  *) echo "rôle inconnu : $ROLE"; exit 1 ;;
esac
id "$USER_" >/dev/null
R=/opt/cat-host-capacity/$SHA
if [ ! -f "$R/observability/host_capacity.py" ]; then
  T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
  git clone -q --no-checkout https://github.com/3a7i3/crypto-ia-terminal.git "$T/c"
  git -C "$T/c" -c advice.detachedHead=false checkout -q --detach "$SHA"
  [ "$(git -C "$T/c" rev-parse HEAD)" = "$SHA" ] || { echo "HEAD ≠ $SHA"; exit 1; }
  install -d -m 755 "$R/observability"
  install -m 644 "$T/c/observability/host_capacity.py" "$R/observability/host_capacity.py"
  : > "$R/observability/__init__.py"; chmod 644 "$R/observability/__init__.py"
fi
install -d -o "$USER_" -g "$USER_" -m 755 "$OUT"
sed -e "s|@CODE_SHA@|$SHA|g" -e "s|@USER@|$USER_|g" -e "s|@HOST@|$HOST|g" -e "s|@ROLE@|$ROLE|g" -e "s|@OUT@|$OUT|g" \
  cat-host-capacity.service > /etc/systemd/system/cat-host-capacity.service
install -o root -g root -m 644 cat-host-capacity.timer /etc/systemd/system/
if [ "$ROLE" = operator ]; then
  D=/etc/systemd/system/crypto-operator-api.service.d
  [ -d "$D" ] || { echo "ERREUR : $D absent"; exit 1; }
  printf '[Service]\nEnvironment=OPERATOR_HOST_CAPACITY_FILES=cat-operators=%s/cat-operators.json,agents=/srv/cat-obs/reports/host-capacity/agents.json\n' "$OUT" \
    > "$D/45-host-capacity.conf"
  echo "drop-in API : $D/45-host-capacity.conf (pris en compte au prochain redémarrage de l'API)"
fi
systemctl daemon-reload
systemctl start cat-host-capacity.service
systemctl enable --now cat-host-capacity.timer
cat "$OUT/$HOST.json"; echo
echo "HOST-CAPACITY-OK $HOST $SHA"
