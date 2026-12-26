#!/usr/bin/env bash
# VM-TRANSFER-01, sur la NOUVELLE VM — contrôle en lecture seule de la machine installée par installer.sh.
#   sudo bash controler.sh
set -uo pipefail
MARK=/etc/cat-vm-transfer
[[ -f $MARK/installe ]] || { echo "ARRÊT — pas de machine installée par le transfert ici."; exit 1; }
[[ $EUID == 0 ]] || { echo "ARRÊT — lancer avec sudo."; exit 1; }
bad=0; wait=0
ok() { printf '  ok       %s\n' "$*"; }
ko() { printf '  DEFAUT   %s\n' "$*"; bad=$((bad + 1)); }
later() { printf '  attendre %s\n' "$*"; wait=$((wait + 1)); }
echo "Machine installée le $(cat "$MARK/installe"), code $(cat "$MARK/version")"

echo "Services"
while read -r u; do
  if [[ $u == cat-mdl-paper-tick.timer && $(systemctl is-active "$u") != active ]]; then
    case $(systemctl is-active cat-transfert-pilote.service) in
      activating|active) later "Pilote : la fabrique prépare le tableau de stratégies" ;;
      *) ko "Pilote pas démarré : lancer « sudo cat-transfert-pilote » et laisser la fenêtre ouverte 30 minutes" ;;
    esac; continue
  fi
  [[ $(systemctl is-active "$u") =~ ^(active|activating)$ ]] || { ko "$u arrêté"; continue; }
  if [[ $u == *.timer ]]; then
    s=$(systemctl show "$u" -p Unit --value)
    [[ $(systemctl is-failed "$s") != failed ]] && ok "$u" || ko "$s en échec : $(journalctl -u "$s" -n 1 --no-pager -o cat | cut -c1-160)"
  else
    n=$(systemctl show "$u" -p NRestarts --value); n=${n:-0}
    (( n <= 5 )) && ok "$u (relances $n)" || ko "$u relancé $n fois : $(journalctl -u "$u" -n 1 --no-pager -o cat | cut -c1-160)"
  fi
done < "$MARK/actives"

echo "Données neuves"
fresh() { # fichier, âge maximal en minutes, nom
  if [[ ! -e $1 ]]; then later "$3 : pas encore écrit"
  elif [[ -n $(find "$1" -mmin "-$2") ]]; then ok "$3"; else ko "$3 : dernière écriture $(stat -c %y "$1" | cut -c1-16) UTC"; fi; }
fresh /var/lib/cat-meo-overview/overview.json 5 "vue du marché"
fresh /var/lib/cat-meo-depth/books.json 2 "profondeur des carnets"
fresh /srv/cat-meo/publications/feed.json 30 "BTC Kraken"
fresh /var/lib/cat-market-radar/radar.json 30 "Scanner Radar"
fresh /run/cat-market-tape/etat.json 3 "transactions des exchanges"
fresh /var/lib/cat-scanner-universe/scanner-universe.json 40 "univers des paires"
fresh /var/lib/cat-host-capacity/cat-operators.json 15 "mesures de la VM"
fresh /var/lib/cat-storage-inventory/storage_inventory.json 10 "inventaire du stockage"
fresh /var/lib/cat-mdl-paper/pilote-state.json 90 "Pilote PAPER $(cat "$MARK/epoch")"

echo "Application"
while read -r was r; do
  # Inventaire des décisions d'octobre, volontairement laissé sur l'ancienne VM.
  [[ $r != */storage ]] || { ok "route $r : non reprise, comme prévu"; continue; }
  now=$(curl -s -o /dev/null -m 10 -w '%{http_code}' "http://127.0.0.1:8090$r")
  [[ $was != 200 || $now == 200 ]] || later "route $r : HTTP $now, 200 attendu"
done < "$MARK/routes"
code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' --unix-socket /run/cat-operator-web.sock http://localhost/)
[[ $code == 200 ]] && ok "page de l'app" || ko "page de l'app : HTTP $code"
name=$(tailscale status --json 2>/dev/null | /usr/bin/python3 -I -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null)
want=1; ! grep -qx cat-or-live-web.service "$MARK/actives" || want=2
if [[ $name != *.ts.net ]]; then later "adresse de l'app : lancer « sudo bash installer.sh adresse »"
elif [[ $(tailscale serve status 2>/dev/null | grep -c '^|-- / proxy') -ge $want ]]; then ok "adresse https://$name"
else ko "publication Tailscale incomplète"; fi

echo "Ressources"
free -m | awk '/^Mem/ {printf "  mémoire  %d Mo utilisés sur %d\n", $3, $2}'
awk -v n="$(nproc)" '{printf "  charge   %s sur 5 min, %s sur 15 min, %d processeurs\n", $2, $3, n}' /proc/loadavg
df -h / | awk 'NR==2 {print "  disque   " $3 " utilisés sur " $2}'
echo
if (( bad )); then echo "CONTROLE-DEFAUT : $bad à corriger, $wait en attente"; exit 1; fi
(( wait )) && echo "CONTROLE-EN-COURS : aucun défaut, $wait en attente" || echo "TRANSFERT-OK"
