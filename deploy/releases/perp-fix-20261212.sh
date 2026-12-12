#!/bin/bash
# #681 profondeur perp : remet durablement MEO_PERP_DEPTH_PATH pour l'API, dans son propre drop-in
# (41-meo-perp-depth.conf, jamais réécrit par les bascules CAT-MAIN). Ne touche pas au collecteur.
#   sudo bash ~/perp-fix.sh
# Retour arrière : sudo rm /etc/systemd/system/crypto-operator-api.service.d/41-meo-perp-depth.conf && sudo systemctl daemon-reload && sudo systemctl restart crypto-operator-api
set -euo pipefail
[[ $EUID == 0 ]] || { echo "Lancer avec sudo."; exit 1; }
API=crypto-operator-api.service; D=/etc/systemd/system/$API.d; DROP=$D/41-meo-perp-depth.conf
FILE=/var/lib/cat-meo-depth/books.json
age() { python3 -c 'import json,sys,time; d=json.load(open(sys.argv[1])) if sys.argv[1]!="-" else json.load(sys.stdin); a=d["assets"]; ok=sum(r.get("status")=="ok" for v in a.values() for r in v.values()); n=sum(len(v) for v in a.values()); print(int(time.time()*1000-d["published_ms"])//1000, ok, n)' "$1"; }
echo "== 1/4 collecteur (lecture seule) =="
systemctl is-active --quiet cat-meo-perp-depth.service || { echo "ARRÊT : cat-meo-perp-depth.service inactif, rien changé"; exit 1; }
read -r A OK N < <(age "$FILE"); echo "fichier $FILE : publié il y a ${A} s, $OK/$N carnets ok"
(( A < 120 )) || { echo "ARRÊT : données du collecteur trop vieilles (${A} s), rien changé"; exit 1; }
echo "== 2/4 ancien réglage (copie de l'installation #681) =="
grep -h -iE 'depth|perp' /root/crypto-operator-api.service.d-*depth.conf.avant-flux 2>/dev/null || echo "(copie absente)"
echo "== 3/4 drop-in durable =="
WD=$(systemctl show $API -p WorkingDirectory --value)
printf '# CAT MEO profondeur perp (#681) : chemin lu par GET /api/operator/v1/meo/perp-depth (lecture seule)\n[Service]\nEnvironment=MEO_PERP_DEPTH_PATH=%s\n' "$FILE" > "$DROP.tmp"
chmod 0644 "$DROP.tmp"; mv -f "$DROP.tmp" "$DROP"; systemctl daemon-reload
systemctl show $API -p Environment --value | tr ' ' '\n' | grep -q "^MEO_PERP_DEPTH_PATH=$FILE$" || { echo "ARRÊT : variable non vue par systemd"; exit 1; }
echo "== 4/4 redémarrage de l'API et vérification =="
systemctl restart $API
for _ in $(seq 1 30); do curl -sf --max-time 3 http://127.0.0.1:8090/healthz >/dev/null && break; sleep 1; done
[[ $(systemctl show $API -p WorkingDirectory --value) == "$WD" ]] || { echo "ARRÊT : version API changée ?"; exit 1; }
CODE=$(curl -s -o /tmp/perp-depth.json -w '%{http_code}' http://127.0.0.1:8090/api/operator/v1/meo/perp-depth)
echo "perp-depth HTTP $CODE"
[[ $CODE == 200 ]] || { echo "ÉCHEC : toujours $CODE"; exit 1; }
read -r A OK N < <(age /tmp/perp-depth.json); echo "API : publié il y a ${A} s, $OK/$N carnets ok"
(( A < 120 )) || { echo "ÉCHEC : données servies trop vieilles"; exit 1; }
CODE2=$(curl -s -o /dev/null -w '%{http_code}' --unix-socket /run/cat-operator-web.sock http://localhost/api/operator/v1/meo/perp-depth)
echo "via le web : HTTP $CODE2"
curl -s http://127.0.0.1:8090/api/operator/v1/chain-health | python3 -c 'import json,sys; d=json.load(sys.stdin); print("chaîne :", " ".join(l["key"]+"="+l["status"] for l in d["links"]))'
systemctl is-active --quiet cat-meo-perp-depth.service && echo "collecteur toujours actif (non touché)"
echo PERP-OK
