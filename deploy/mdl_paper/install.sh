#!/bin/bash
# STAB-1 — le tick du Pilote et l'archive MEO passent de la crontab de lecanada26 à deux timers systemd,
# et chaque tick écrit son constat de santé (/var/lib/cat-mdl-paper/pilote-health.json). Sur cat-operators :
#   sudo bash deploy/mdl_paper/install.sh <SHA main de ce dossier> <TICK_SHA du moteur> <TICK_EPOCH, ex. MDL-PAPER-03> [--run-now]
#   Changer plus tard de moteur ou d'epoch = modifier seulement ~/mdl/tick.env (pris au tick suivant).
# Retour arrière : sudo bash deploy/mdl_paper/install.sh --uninstall   (remet la crontab sauvegardée)
set -euo pipefail
cd "$(dirname "$0")"
U=lecanada26; H=/home/$U; MDL=$H/mdl; PUB=/var/lib/cat-mdl-paper; OPT=/opt/cat-pilote-health
UNITS="cat-mdl-paper-tick.service cat-mdl-paper-tick.timer cat-mdl-archive-states.service cat-mdl-archive-states.timer cat-mdl-factory.service cat-mdl-factory.timer"
TIMERS="cat-mdl-paper-tick.timer cat-mdl-archive-states.timer cat-mdl-factory.timer"
[[ $EUID == 0 ]] || { echo "Lancer avec sudo."; exit 1; }
[[ -d /opt/cat-app/releases && -d $MDL ]] || { echo "ERREUR : ce n'est pas cat-operators (ou ~/mdl absent)"; exit 1; }
if [[ ${1:-} == --uninstall ]]; then
  systemctl disable --now $TIMERS 2>/dev/null || true
  for u in $UNITS; do rm -f "/etc/systemd/system/$u"; done
  systemctl daemon-reload
  B=$(ls -1t "$MDL"/crontab.avant-timers-* 2>/dev/null | head -1 || true)
  [[ -n $B ]] && crontab -u $U "$B" && echo "crontab restaurée depuis $B"
  [[ -f $MDL/mdl-paper-tick.cron-backup.sh ]] && install -o $U -g $U -m 0644 "$MDL/mdl-paper-tick.cron-backup.sh" "$MDL/mdl-paper-tick.sh"
  echo "DESINSTALLE (santé et journaux conservés)"; exit 0
fi
SHA=${1:?SHA requis}; TICK=${2:?TICK_SHA requis}; EPOCH=${3:?TICK_EPOCH requis}; RUN_NOW=${4:-}
[[ $SHA =~ ^[0-9a-f]{40}$ && $TICK =~ ^[0-9a-f]{40}$ ]] || { echo "SHA invalide"; exit 1; }
[[ $EPOCH =~ ^MDL-PAPER-[0-9]{2}$ ]] || { echo "TICK_EPOCH invalide"; exit 1; }
[[ -f ./mdl-paper-tick.sh && -f ../../observability/pilote_health.py ]] || { echo "lancer depuis un clone au SHA $SHA"; exit 1; }
[[ $(git -C ../.. rev-parse HEAD) == "$SHA" ]] || { echo "clone ≠ $SHA"; exit 1; }

echo "== 1/5 module de santé =="
R=$OPT/${SHA:0:12}
install -d -m 0755 "$R/observability"
install -m 0644 ../../observability/pilote_health.py "$R/observability/pilote_health.py"
ln -sfn "$R" "$OPT/current"
install -d -o $U -g $U -m 0755 "$PUB"

echo "== 2/5 scripts et SHA du moteur =="
[[ -f $MDL/mdl-paper-tick.cron-backup.sh ]] || install -o $U -g $U -m 0644 "$MDL/mdl-paper-tick.sh" "$MDL/mdl-paper-tick.cron-backup.sh"
install -o $U -g $U -m 0644 ./mdl-paper-tick.sh "$MDL/mdl-paper-tick.sh"
install -o $U -g $U -m 0644 ./mdl-archive-states.sh "$MDL/mdl-archive-states.sh"
[[ -f $MDL/mdl-factory.sh && ! -f $MDL/mdl-factory.avant-git.sh ]] && install -o $U -g $U -m 0644 "$MDL/mdl-factory.sh" "$MDL/mdl-factory.avant-git.sh"
install -o $U -g $U -m 0644 ./mdl-factory.sh "$MDL/mdl-factory.sh"
printf 'TICK_SHA=%s\nTICK_EPOCH=%s\n' "$TICK" "$EPOCH" > "$MDL/tick.env"; chown $U:$U "$MDL/tick.env"; chmod 0644 "$MDL/tick.env"

echo "== 3/5 unités systemd =="
for u in $UNITS; do install -o root -g root -m 0644 "./$u" "/etc/systemd/system/$u"; done
systemctl daemon-reload

echo "== 4/5 crontab → timers =="
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
crontab -u $U -l > "$MDL/crontab.avant-timers-$STAMP" 2>/dev/null || true
chown $U:$U "$MDL/crontab.avant-timers-$STAMP"
{ grep -v -e 'mdl-paper-tick.sh' -e 'mdl_collect.py archive-states' "$MDL/crontab.avant-timers-$STAMP" || true; } | crontab -u $U -  # grep sans ligne restante = code 1
echo "crontab restante :"; crontab -u $U -l || true
systemctl enable --now $TIMERS

echo "== 5/5 contrôle =="
if [[ $RUN_NOW == --run-now ]]; then
  systemctl start cat-mdl-paper-tick.service || true
  journalctl -u cat-mdl-paper-tick -n 8 --no-pager -o cat
  /usr/bin/python3 -I -c "import json,sys;d=json.load(open('$PUB/pilote-health.json'));r=d['last_run'];print('santé :',r['status'],r['step'],'échecs consécutifs',d['consecutive_failures'])"
fi
systemctl list-timers 'cat-mdl-*' --no-pager
echo "PILOTE-TIMERS-OK $SHA tick=$TICK epoch=$EPOCH"
