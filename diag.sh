#!/bin/bash
# Diagnostic lecture seule : version servie, agents, temps de réponse de chaque GET de l'app. Ne modifie rien.
API=crypto-operator-api.service
echo "== version servie =="
systemctl show $API -p WorkingDirectory --value
readlink -f /opt/cat-app/current 2>/dev/null; sha256sum /opt/cat-app/current/dist/index.html 2>/dev/null | cut -c1-16
systemctl show $API -p ExecStart --value | grep -o 'workers[= ][0-9]*\|uvicorn[^;]*' | head -2
echo "== charge =="; uptime; nproc
echo "== agents =="
systemctl is-active cat-obs-market.timer cat-obs-dpa.timer cat-obs-cartographer.timer cat-obs-expert.timer cat-obs-expert-meo.timer cat-meo-pull.timer cat-agents-on-commit.timer 2>/dev/null | paste -sd' '
echo "== temps de réponse (s) =="
for p in chain-health hosts storage-inventory data-catalogue pilote/state meo/spot-overview meo/spot-history meo/market-states meo/publications meo/live snapshot; do
  printf '%-22s %s\n' "$p" "$(curl -s -o /dev/null -m 20 -w '%{http_code} %{time_total} %{size_download}o' http://127.0.0.1:8090/api/operator/v1/$p)"
done
echo "== chain-health brut (début) =="; curl -s -m 20 http://127.0.0.1:8090/api/operator/v1/chain-health | head -c 600; echo
echo DIAG-OK
