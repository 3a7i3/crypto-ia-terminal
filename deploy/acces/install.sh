#!/usr/bin/env bash
# Fait passer l'accès distant de Claude (Desktop Commander) sur un compte sans droits d'administrateur.
#   sudo bash install.sh             bascule, vérifie, et revient en arrière au moindre écart
#   sudo bash install.sh --retour    remet l'accès d'avant, sous le compte lelapacifij
# À lancer depuis la fenêtre SSH de Google, pas depuis Claude : l'accès de Claude est coupé quelques secondes.
# Ton compte garde sudo. Ses autres services (relevés cat-hist…, aperçus) continuent sans changement, mais Claude ne pourra
# plus lire ni modifier les fichiers rangés dans /home/lelapacifij.
set -Eeuo pipefail
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $(hostname -s) == cat-workers01 ]] || fail "Ce n'est pas cat-workers01."
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
if grep -q '/desktop-commander\.service' /proc/self/cgroup; then fail "Lancer depuis la fenêtre SSH de Google."; fi
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
OLD=lelapacifij; NEW=cat-acces; H=/home/lelapacifij; STATE=/var/lib/cat-acces; OPT=/opt/cat-acces; UNIT=/etc/systemd/system/cat-acces.service
DEVICE=.desktop-commander-device/device.json; CONFIG=.claude-server-commander/config.json
uid=$(id -u "$OLD")
old() { runuser -u "$OLD" -- env XDG_RUNTIME_DIR="/run/user/$uid" systemctl --user "$@"; }
# La session de l'appareil est renouvelée au fil du temps : elle suit le service, dans un sens comme dans l'autre.
back() {
  systemctl disable --now "$NEW.service" 2>/dev/null || true
  if [[ -s $STATE/$DEVICE ]]; then
    runuser -u "$OLD" -- sh -c 'umask 077; cat > "$1.tmp" && mv -f -- "$1.tmp" "$1"' _ "$H/$DEVICE" < "$STATE/$DEVICE"
  fi
  rm -f /etc/systemd/system/cat-acces.service; rm -rf /var/lib/cat-acces/.desktop-commander-device; systemctl daemon-reload
  old enable --now desktop-commander.service
}
if [[ ${1:-} == --retour ]]; then back; echo "RETOUR-OK : accès d'avant remis, avec les droits de $OLD."; exit 0; fi
[[ $# == 0 ]] || fail "Usage : sudo bash install.sh | --retour"
[[ -f $here/$NEW.service ]] || fail "Unité absente à côté du script."
if systemctl is-active --quiet "$NEW.service"; then fail "Déjà en place."; fi
node=$(ls -d "$H"/.local/opt/node-v*-linux-x64); dc=$(ls -d "$H"/.local/opt/desktop-commander-*)
[[ -x $node/bin/node && -f $dc/node_modules/@wonderwhy-er/desktop-commander/dist/index.js ]] || fail "Desktop Commander introuvable, ou plusieurs versions."
[[ -s $H/$DEVICE && -s $H/$CONFIG ]] || fail "Réglages de Desktop Commander introuvables."
old is-active --quiet desktop-commander.service || fail "L'accès actuel ne tourne pas : rien n'est changé."

getent passwd "$NEW" >/dev/null || useradd --system --user-group --no-create-home --home-dir "$STATE" --shell /usr/sbin/nologin "$NEW"
[[ $(id -nG "$NEW") == "$NEW" ]] || fail "Le compte $NEW a des groupes inattendus : $(id -nG "$NEW")"
# Programmes copiés hors du dossier personnel et rendus non modifiables par le compte qui les lance.
rm -rf /opt/cat-acces.tmp; install -d -m 0755 "$OPT.tmp"
cp -R --preserve=mode,links -- "$node" "$OPT.tmp/node"; cp -R --preserve=mode,links -- "$dc" "$OPT.tmp/desktop-commander"
chown -R root:root "$OPT.tmp"; chmod -R u-s,g-s,a+rX,go-w "$OPT.tmp"; rm -rf /opt/cat-acces; mv "$OPT.tmp" "$OPT"
install -d -o "$NEW" -g "$NEW" -m 0700 "$STATE" "$STATE/.desktop-commander-device" "$STATE/.claude-server-commander"

test_file=
recover() {
  local code=$?; trap - EXIT
  [[ -z $test_file ]] || rm -f -- "${test_file:?}"
  if [[ $code != 0 ]]; then echo "ÉCHEC. Retour à l'accès d'avant…" >&2; back && echo "Accès d'avant remis." >&2; fi
  exit "$code"
}
trap recover EXIT
old disable --now desktop-commander.service
install -o "$NEW" -g "$NEW" -m 0600 "$H/$DEVICE" "$STATE/$DEVICE"
install -o "$NEW" -g "$NEW" -m 0600 "$H/$CONFIG" "$STATE/$CONFIG"
install -m 0644 "$here/$NEW.service" "$UNIT"
systemctl daemon-reload; systemctl enable --now "$NEW.service"

echo "Vérification, une minute et demie au plus…"
connected() {
  local pid
  while read -r pid; do
    if ss -Htnp state established 2>/dev/null | grep ':443 ' | grep "pid=$pid," >/dev/null; then return 0; fi
  done < "/sys/fs/cgroup$(systemctl show -p ControlGroup --value "$NEW.service")/cgroup.procs"
  return 1
}
ok=0; for _ in $(seq 1 12); do sleep 5; if connected; then ok=1; break; fi; done
[[ $ok == 1 ]] || fail "Le nouvel accès ne se connecte pas."
sleep 15
systemctl is-active --quiet "$NEW.service" || fail "Le nouvel accès s'est arrêté."
[[ $(systemctl show -p NRestarts --value "$NEW.service") == 0 ]] || fail "Le nouvel accès redémarre sans cesse."
# Faux secret rangé comme une vraie clé : le nouveau compte ne doit pas pouvoir le lire, ni passer administrateur.
test_file=$(mktemp /etc/cat-acces-essai.XXXXXX); chmod 0600 "$test_file"; echo faux-secret > "$test_file"
as_new() { runuser -u "$NEW" -- "$@"; }
if as_new cat "$test_file" >/dev/null 2>&1; then fail "Le nouveau compte lit un fichier réservé à root."; fi
if as_new sudo -n true >/dev/null 2>&1; then fail "Le nouveau compte peut devenir administrateur."; fi
if as_new test -r "$H"; then fail "Le nouveau compte lit $H."; fi
# L'ancienne copie de la session ne sert plus ; --retour la remet depuis le nouvel accès.
rm -f /home/lelapacifij/.desktop-commander-device/device.json
echo "ACCES-OK : Claude passe par $NEW, sans droits d'administrateur. Retour arrière : sudo bash $0 --retour"
