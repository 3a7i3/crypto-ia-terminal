#!/bin/bash
# 2026-12-09 (décision Mathieu) : arrêter et désactiver les agents d'observation sur cat-operators.
# Garde unités, checkouts et rapports (/srv/cat-obs, /srv/cat-agents) : rien n'est supprimé.
# Aucun de ces services n'alimente la chaîne MEO → Pilote (chain-health ne les lit pas).
# Usage : sudo bash stop-agents.sh            → arrête et désactive, affiche AGENTS-STOP-OK
#         sudo bash stop-agents.sh --rollback → réactive les timers, affiche AGENTS-RESTART-OK
set -euo pipefail
[[ $EUID == 0 ]] || { echo "Lancer avec sudo."; exit 1; }
TIMERS="cat-obs-market.timer cat-obs-dpa.timer cat-obs-cartographer.timer cat-obs-expert.timer cat-obs-expert-meo.timer cat-meo-pull.timer cat-agents-on-commit.timer"
SERVICES="cat-obs-follow.service cat-obs-dpa.service cat-obs-cartographer.service cat-obs-market.service cat-obs-expert.service cat-obs-expert-meo.service cat-meo-pull.service cat-agents-on-commit.service"
present() { for u in "$@"; do systemctl cat "$u" >/dev/null 2>&1 && echo "$u"; done; }
if [[ ${1:-} == --rollback ]]; then
  T=$(present $TIMERS); [[ -n $T ]] && systemctl enable --now $T
  systemctl list-timers 'cat-obs-*' 'cat-meo-pull*' 'cat-agents-*' --no-pager || true
  echo AGENTS-RESTART-OK; exit 0
fi
T=$(present $TIMERS); S=$(present $SERVICES)
echo "Timers trouvés : ${T:-aucun}"
[[ -n $T ]] && systemctl disable --now $T
[[ -n $S ]] && systemctl stop $S || true
[[ -n $S ]] && systemctl disable $S 2>/dev/null || true
left=0; for u in $T $S; do st=$(systemctl is-active "$u" || true); printf '  %-32s %s\n' "$u" "$st"; [[ $st == active ]] && left=1; done
[[ $left == 0 ]] || { echo "ARRÊT : un agent tourne encore"; exit 1; }
for i in 1 2 3; do code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8090/api/operator/v1/chain-health || true); [[ $code == 200 ]] && break; sleep 3; done
curl -s http://127.0.0.1:8090/api/operator/v1/chain-health | python3 -c 'import json,sys; d=json.load(sys.stdin); print("chaîne :", " ".join(l["key"]+"="+l["status"] for l in d["links"]))' || echo "chaîne : lecture impossible"
echo "Retour arrière : sudo bash $0 --rollback"
echo AGENTS-STOP-OK
