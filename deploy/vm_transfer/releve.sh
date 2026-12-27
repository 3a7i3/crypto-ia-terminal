#!/usr/bin/env bash
# VM-TRANSFER-01 — relevé de cat-operators avant son transfert vers une nouvelle VM.
#   sudo bash releve.sh
# LECTURE SEULE : n'arrête, ne démarre et ne modifie rien. Écrit un seul fichier texte dans le dossier du compte.
# Aucune valeur de secret : les réglages sensibles sont masqués, les fichiers de clés sont seulement nommés.
# sudo sert à mesurer la taille des dossiers réservés aux services.
set -uo pipefail
umask 077
[[ $(hostname -s) == cat-operators ]] || { echo "ARRÊT — VM différente de cat-operators."; exit 1; }
[[ $EUID == 0 ]] || { echo "ARRÊT — lancer avec sudo."; exit 1; }
ACCOUNT=${SUDO_USER:-root}
HOME_DIR=$(getent passwd "$ACCOUNT" | cut -d: -f6)
OUT=$HOME_DIR/releve-transfert-$(date -u +%Y%m%dT%H%MZ).txt
ETC=/etc/systemd/system
META=http://metadata.google.internal/computeMetadata/v1

mask() {
  sed -E \
    -e '/(token|secret|passw|api_?key|private_?key|authkey|bearer|credential|cookie)/I s/=.*/=<masqué>/' \
    -e 's/[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z.]+/<adresse>/g' \
    -e 's/[A-Za-z0-9.-]+\.ts\.net/<tailnet>/g' \
    -e 's#://[^/@ ]+@#://<masqué>@#g'
}
t() { printf '\n## %s\n' "$*"; }
meta() { curl -sf -m 3 -H 'Metadata-Flavor: Google' "$META/$1" || echo inconnu; }
size() { nice -n 19 ionice -c3 timeout 120 du -xh --max-depth="$2" "$1" 2>/dev/null | sort -rh | head -"$3"; }

report() {
  echo "VM-TRANSFER-01 relevé du $(date -u +%FT%TZ)"
  t "VM"
  echo "type $(basename "$(meta instance/machine-type)") ; zone $(basename "$(meta instance/zone)")"
  echo "adresse externe : $([[ $(meta instance/network-interfaces/0/access-configs/0/external-ip) == inconnu ]] && echo non || echo oui)"
  echo "adresse interne : $(meta instance/network-interfaces/0/ip)"
  echo "noms des métadonnées :"; meta instance/attributes/
  echo "droits de l'instance :"; meta instance/service-accounts/default/scopes
  nproc; free -m; uptime; df -hT -x tmpfs -x devtmpfs; lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT
  grep -vE '^\s*(#|$)' /etc/fstab
  . /etc/os-release; echo "$PRETTY_NAME ; noyau $(uname -r)"
  /usr/bin/python3 -V; node -v; readlink -f /usr/local/bin/node

  t "Place occupée"
  size / 2 45
  for d in /var/lib /srv /opt "$HOME_DIR" /var/log; do echo "- $d"; size "$d" 3 40; done

  t "Services et minuteries du projet"
  systemctl list-units --all --no-legend --plain 'cat-*' 'crypto-*' 'lab01*' | awk '{print $1,$3,$4}'
  systemctl list-unit-files --no-legend 'cat-*' 'crypto-*' 'lab01*' | awk '{print $1,$2}'
  echo "- autres services actifs au démarrage"
  systemctl list-unit-files --no-legend --state=enabled --type=service,timer,socket | awk '{print $1}' | grep -vE '^(cat-|crypto-)'
  echo "- en échec"; systemctl --failed --no-legend --plain | awk '{print $1}'

  t "Contenu des unités (hors API et web, déjà relevés)"
  for f in "$ETC"/cat-*.service "$ETC"/cat-*.timer "$ETC"/cat-*.socket "$ETC"/cat-*.path "$ETC"/crypto-*.socket "$ETC"/cat-*.d/*.conf; do
    [[ -f $f ]] || continue
    echo "# $f"; grep -vE '^\s*(#|;|$)' "$f"
  done
  echo "- derniers réglages de l'API et du web"
  for u in crypto-operator-api crypto-operator-web; do
    for f in "$ETC/$u.service.d/"*-main.conf "$ETC/$u.service.d/"*host-cat-operators.conf "$ETC/$u.service.d/"*readonly.conf "$ETC/$u.service.d/"4*.conf; do
      [[ -f $f ]] && { echo "# $f"; grep -vE '^\s*(#|$)' "$f"; }
    done
  done

  t "Tâches planifiées hors systemd"
  for u in "$ACCOUNT" root; do echo "- $u"; crontab -u "$u" -l 2>/dev/null | grep -vE '^\s*(#|$)'; done
  ls /etc/cron.d

  t "Comptes et groupes ajoutés"
  awk -F: '$3>=900 && $3<60000 || $1 ~ /^cat/ {print $1,$3,$4,$6,$7}' /etc/passwd
  awk -F: '$1 ~ /^cat/ {print $1,$3,$4}' /etc/group
  ls /etc/sudoers.d

  t "Dossiers de données : propriétaires et premier niveau"
  for d in /var/lib/cat-* /srv/* /opt/cat-* /etc/cat-* /var/backups/cat-* /run/cat /run/cat-*; do
    [[ -e $d ]] || continue
    stat -c '%A %U:%G %n' "$d"
    [[ -d $d ]] && find "$d" -mindepth 1 -maxdepth 2 -printf '   %M %u:%g %y %8s %TY-%Tm-%Td %P -> %l\n' 2>/dev/null | sort -k6 | head -40
  done
  echo "- $HOME_DIR"; find "$HOME_DIR" -mindepth 1 -maxdepth 2 -printf '   %M %u:%g %y %8s %TY-%Tm-%Td %P -> %l\n' 2>/dev/null | sort -k6 | head -160
  echo "- scripts dans /usr/local"; find /usr/local/bin /usr/local/sbin -maxdepth 1 -printf '%M %u %8s %f -> %l\n'

  t "Pilote PAPER"
  cat "$HOME_DIR/mdl/tick.env" 2>/dev/null
  ls -la "$HOME_DIR/mdl/paper" "$HOME_DIR"/mdl/paper/*/ 2>/dev/null | head -70
  /usr/bin/python3 -I - "$HOME_DIR/mdl" <<'PY'
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
try:
    env = dict(line.strip().split("=", 1) for line in (root / "tick.env").open() if "=" in line)
    book = json.loads((root / "paper" / env["TICK_EPOCH"] / "book.json").read_text())["book"]
    print("liquide", round(book["cash"], 2), "ouvertes", len(book["open"]), "en attente", len(book["pending"]), "fermées", len(book["trades"]))
except Exception as error:
    print("livre illisible :", type(error).__name__)
PY

  t "Fichiers de secrets : noms et droits seulement"
  find "$HOME_DIR" /etc/cat-* /opt/cat-* /srv /root -xdev -maxdepth 6 -type f \
    \( -name '.env*' -o -name '*.env' -o -name '*.pem' -o -name '*.key' -o -name '*credential*' -o -name '*token*' -o -name 'id_*' \) \
    -not -path '*/node_modules/*' -not -path '*/site-packages/*' -not -path '*/.git/*' -printf '%M %u:%g %6s %TY-%Tm-%Td %p\n' 2>/dev/null | head -60

  t "Réseau"
  ss -Hltnp | awk '{print $4,$6}' | sort -u
  echo "- unités qui citent une adresse interne"; grep -lE '10\.128\.|100\.[0-9]+\.' "$ETC"/*.service "$ETC"/*.socket "$ETC"/*/*.conf 2>/dev/null
  command -v tailscale >/dev/null && { tailscale version | head -1; tailscale serve status; tailscale status --json | /usr/bin/python3 -I -c '
import json, sys
me = json.load(sys.stdin)["Self"]
print("tailscale", "en ligne" if me["Online"] else "hors ligne", "; expiration de la clé :", me.get("KeyExpiry", "aucune"))'; }
  ufw status 2>/dev/null | head -20
  echo; echo FIN-RELEVE
}

echo "Relevé en cours, deux à cinq minutes. Rien n'est modifié."
report 2>&1 | mask > "$OUT"
chown "$ACCOUNT" "$OUT"
grep -q '^FIN-RELEVE$' "$OUT" || { echo "RELEVE INCOMPLET : $OUT"; exit 1; }
echo "RELEVE-OK. Fichier à télécharger :"
echo "$OUT"
