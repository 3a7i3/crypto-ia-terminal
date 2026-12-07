#!/bin/bash
# Installe (ou met à jour) les agents de la VM agents sur un commit de main.
# Usage, sur la VM agents : sudo bash deploy/agents_vm/install.sh <SHA de main, 40 hex>
# - checkout git détaché /srv/cat-agents/checkout/<SHA> (les anciens restent : retour arrière
#   = relancer ce script avec l'ancien SHA) ;
# - unités rendues avec ce SHA, timers : Market Observer 10 min, DPA/Cartographer à chaque
#   commit (vérification toutes les 2 min) + passage quotidien ; Expert Agent toutes les 2 min
#   (un avis par nouveau cycle, sans réseau) ; copie GET du flux MEO toutes les 2 min et avis de
#   l'Expert sur chaque nouvelle tranche MEO toutes les 5 min ; export GET des rapports.
set -euo pipefail
SHA=${1:?SHA requis}; [[ $SHA =~ ^[0-9a-f]{40}$ ]] || { echo "SHA invalide"; exit 1; }
[ "$(hostname)" = agents ] || { echo "ERREUR : ce n'est pas la VM agents"; exit 1; }
cd "$(dirname "$0")"
R=/srv/cat-agents; CK=$R/checkout/$SHA
id cat-obs-ro >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin cat-obs-ro
install -d -o root -g root -m 755 $R $R/checkout
for d in upstream follow reports agent-reports agent-reports/observation \
         agent-reports/observation/data-provenance-auditor agent-reports/observation/data-provenance-auditor/mission \
         agent-reports/observation/market-observer agent-reports/observation/expert-agent meo-feed; do install -d -o cat-obs-ro -g cat-obs-ro -m 750 "$R/$d"; done
if [ ! -d "$CK/.git" ]; then
  git clone -q --no-checkout https://github.com/3a7i3/crypto-ia-terminal.git "$CK.new"
  git -C "$CK.new" -c advice.detachedHead=false checkout -q --detach "$SHA"
  mv "$CK.new" "$CK"; chmod -R a+rX,go-w "$CK"
fi
[ "$(git -C "$CK" rev-parse HEAD)" = "$SHA" ] || { echo "HEAD ≠ $SHA"; exit 1; }
if [ ! -d $R/upstream/.git ]; then
  sudo -u cat-obs-ro git -C $R/upstream init -q
  sudo -u cat-obs-ro git -C $R/upstream remote add origin https://github.com/3a7i3/crypto-ia-terminal.git
fi
install -o root -g root -m 755 cat-obs-follow cat-obs-prune cat-agents-on-commit /usr/local/sbin/
install -o root -g root -m 755 cat-agents-report-export.py /usr/local/sbin/cat-agents-report-export
for u in cat-obs-follow.service cat-obs-dpa.service cat-obs-cartographer.service cat-obs-market.service cat-obs-expert.service cat-obs-expert-meo.service cat-meo-pull.service; do
  sed "s/@CODE_SHA@/$SHA/g" "$u" > "/etc/systemd/system/$u"; chmod 644 "/etc/systemd/system/$u"
done
install -o root -g root -m 644 cat-obs-dpa.timer cat-obs-cartographer.timer cat-obs-market.timer cat-obs-expert.timer \
  cat-obs-expert-meo.timer cat-meo-pull.timer \
  cat-agents-on-commit.service cat-agents-on-commit.timer cat-agents-report-export.service \
  cat-agents-proxy-8090.socket cat-agents-proxy-8090.service cat-agents-proxy-18906.socket cat-agents-proxy-18906.service \
  /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now cat-agents-proxy-8090.socket cat-agents-proxy-18906.socket cat-agents-report-export.service
systemctl restart cat-agents-report-export.service
systemctl start cat-obs-market.service cat-obs-dpa.service cat-obs-cartographer.service || true
systemctl start cat-meo-pull.service || true
systemctl start cat-obs-expert.service cat-obs-expert-meo.service || true
journalctl -u cat-obs-market -u cat-obs-dpa -u cat-obs-cartographer -u cat-obs-expert -u cat-obs-expert-meo -u cat-meo-pull -n 20 --no-pager -o cat | grep -o '"outcome": "[A-Z]*"\|"code_sha": "[0-9a-f]*"' | sort | uniq -c
systemctl enable --now cat-obs-market.timer cat-obs-dpa.timer cat-obs-cartographer.timer cat-obs-expert.timer \
  cat-obs-expert-meo.timer cat-meo-pull.timer cat-agents-on-commit.timer
systemctl list-timers 'cat-*' --no-pager
echo "INSTALL-OK $SHA"
