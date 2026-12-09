#!/bin/bash
# UNE SEULE VM (décision opérateur 2026-12-09 01:20Z) : les agents d'observation tournent sur
# cat-operators, plus sur la VM agents. Mêmes unités, mêmes missions, mêmes runners (obs-*-ro-01) :
# l'historique continue. Les rapports s'écrivent directement là où l'API les lit (/srv/cat-obs),
# donc le rapatriement (cat-agents-pull) et le relais vers la VM agents (cat-market-relay@*) s'arrêtent.
#
# Usage, sur cat-operators :  sudo bash deploy/agents_vm/install-one-vm.sh <SHA de main, 40 hex>
# Retour arrière          :  sudo bash deploy/agents_vm/install-one-vm.sh --rollback
#   (arrête les agents locaux, relance relais + rapatriement ; la VM agents reprend si elle tourne encore)
set -euo pipefail
cd "$(dirname "$0")"
[ "$(hostname)" = cat-operators ] || { echo "ERREUR : à lancer sur cat-operators"; exit 1; }
[[ $EUID == 0 ]] || { echo "Lancer avec sudo."; exit 1; }
R=/srv/cat-obs
TIMERS="cat-obs-market.timer cat-obs-dpa.timer cat-obs-cartographer.timer cat-obs-expert.timer cat-obs-expert-meo.timer cat-meo-pull.timer cat-agents-on-commit.timer"
SERVICES="cat-obs-follow.service cat-obs-dpa.service cat-obs-cartographer.service cat-obs-market.service cat-obs-expert.service cat-obs-expert-meo.service cat-meo-pull.service cat-agents-on-commit.service"
RELAYS="cat-market-relay@18090.service cat-market-relay@28906.service"
HC=/etc/systemd/system/crypto-operator-api.service.d/45-host-capacity.conf

if [ "${1:-}" = --rollback ]; then
  systemctl disable --now $TIMERS 2>/dev/null || true
  systemctl enable --now $RELAYS cat-agents-pull.timer
  [ -f "$HC.multi-vm" ] && mv -f "$HC.multi-vm" "$HC"
  systemctl daemon-reload
  echo "ROLLBACK-OK : agents locaux arrêtés, relais et rapatriement relancés (drop-in capacités restauré, pris au prochain redémarrage de l'API)"
  exit 0
fi

SHA=${1:?SHA requis}; [[ $SHA =~ ^[0-9a-f]{40}$ ]] || { echo "SHA invalide"; exit 1; }
CK=$R/checkout/$SHA
id cat-obs-ro >/dev/null && getent group cat-obs-read >/dev/null || { echo "ARRÊT : cat-obs-ro ou cat-obs-read absent"; exit 1; }

echo "== 1/5 code (checkout détaché $SHA) =="
install -d -o root -g root -m 755 $R/checkout
if [ ! -d "$CK/.git" ]; then
  git clone -q --no-checkout https://github.com/3a7i3/crypto-ia-terminal.git "$CK.new"
  git -C "$CK.new" -c advice.detachedHead=false checkout -q --detach "$SHA"
  mv "$CK.new" "$CK"; chmod -R a+rX,go-w "$CK"
fi
[ "$(git -C "$CK" rev-parse HEAD)" = "$SHA" ] || { echo "HEAD ≠ $SHA"; exit 1; }

echo "== 2/5 dossiers (rapports lisibles par l'API via le groupe cat-obs-read) =="
install -d -o cat-obs-ro -g cat-obs-ro -m 750 $R/upstream $R/meo-feed
for d in reports follow agent-reports/observation/data-provenance-auditor \
         agent-reports/observation/data-provenance-auditor/mission \
         agent-reports/observation/market-observer agent-reports/observation/expert-agent; do
  [ -d "$R/$d" ] || install -d -o cat-obs-ro -g cat-obs-read -m 2750 "$R/$d"
done
if [ ! -d $R/upstream/.git ]; then
  sudo -u cat-obs-ro git -C $R/upstream init -q
  sudo -u cat-obs-ro git -C $R/upstream remote add origin https://github.com/3a7i3/crypto-ia-terminal.git
fi

echo "== 3/5 scripts et unités (chemins /srv/cat-agents → $R, sans proxy) =="
render() { sed -e "s#/srv/cat-agents#$R#g" -e "s/@CODE_SHA@/$SHA/g" -e 's/(VM agents)/(cat-operators)/' -e 's/VM agents/cat-operators/g' \
               -e 's/^Group=cat-obs-ro$/Group=cat-obs-read/' \
               -e '/cat-agents-proxy-/d' "$1"; }
for s in cat-obs-follow cat-agents-on-commit cat-obs-prune; do
  render "$s" > "/usr/local/sbin/$s"; chown root:root "/usr/local/sbin/$s"; chmod 755 "/usr/local/sbin/$s"
done
for u in $SERVICES ${TIMERS}; do render "$u" > "/etc/systemd/system/$u"; chmod 644 "/etc/systemd/system/$u"; done
systemctl daemon-reload

echo "== 4/5 fin du multi-VM : rapatriement et relais arrêtés (fichiers conservés) =="
systemctl disable --now cat-agents-pull.timer $RELAYS 2>/dev/null || true
if [ -f "$HC" ] && grep -q 'agents=' "$HC"; then
  cp -p "$HC" "$HC.multi-vm"
  printf '[Service]\nEnvironment=OPERATOR_HOST_CAPACITY_FILES=cat-operators=/var/lib/cat-host-capacity/cat-operators.json\n' > "$HC"
  systemctl daemon-reload
  echo "capacités : seule cat-operators sera lue (au prochain redémarrage de l'API)"
fi

echo "== 5/5 premier passage de chaque agent =="
systemctl start cat-meo-pull.service || true
systemctl start cat-obs-market.service || true
systemctl start cat-agents-on-commit.service || true
systemctl start cat-obs-expert.service cat-obs-expert-meo.service || true
systemctl enable --now $TIMERS
for u in cat-obs-market cat-obs-dpa cat-obs-cartographer cat-obs-expert cat-obs-expert-meo cat-meo-pull; do
  printf '  %-22s %s\n' "$u" "$(systemctl show "$u" -p Result --value)"
done
for a in market-observer data-provenance-auditor repository-cartographer; do
  printf '  API %-24s %s\n' "$a" "$(curl -s --max-time 5 "http://127.0.0.1:8090/api/operator/v1/agent-invocations/$a" | python3 -c 'import json,sys;d=json.load(sys.stdin);print(d.get("connection"),d.get("last_result"))' 2>/dev/null || echo '?')"
done
systemctl list-timers 'cat-obs-*' 'cat-meo-pull*' 'cat-agents-*' --no-pager
echo "ONE-VM-AGENTS-OK $SHA"
