#!/usr/bin/env bash
# EX-MKT-10 — collecteur des transactions du Marché : lecture publique continue de six exchanges (aucune clé, aucun ordre).
#   sudo bash install.sh <sha40>       installe ou met à jour, puis vérifie une à trois minutes réelles
#   sudo bash install.sh --status      lecture seule
#   sudo bash install.sh --uninstall   arrête et retire le service (garde /var/lib/cat-market-tape et le code)
# Le code vient de main ; l'unité est celle livrée à côté de ce script.
# Ne touche ni l'API, ni le web, ni un autre service. Un échec remet l'état précédent.
set -Eeuo pipefail
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $(hostname -s) =~ ^cat-(operators|workers01)$ || -f /etc/cat-vm-transfer/installe ]] || fail "VM différente de cat-operators et cat-workers01."
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
REPO=https://github.com/3a7i3/crypto-ia-terminal.git
N=cat-market-tape; ACCOUNT=cat-market; OPT=/opt/$N; ETC=/etc/systemd/system
STATE=/var/lib/$N; LIVE=/run/$N
status() {
  systemctl show "$N.service" -p ActiveState,NRestarts,ExecMainStartTimestamp,MemoryCurrent,CPUUsageNSec
  echo "code : $(readlink "$OPT/current" || echo aucun)"
  [[ ! -f $LIVE/etat.json ]] || echo "dernière écriture : $(stat -c %y "$LIVE/etat.json")"
  [[ ! -d $STATE/heures ]] || echo "heures gardées : $(find "$STATE/heures" -name '*.json' | wc -l) fichiers, $(du -sh "$STATE" | cut -f1)"
}
case ${1:-} in
  --status) status; exit 0 ;;
  --uninstall)
    systemctl disable --now "$N.service" 2>/dev/null || true
    rm -f "$ETC/$N.service"; systemctl daemon-reload
    echo "MARCHE-TRANSACTIONS-RETIREES. Gardés : $STATE et $OPT."; exit 0 ;;
esac
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
[[ -f $here/$N.service ]] || fail "Unité absente à côté du script."
sha=${1:-}; [[ $sha =~ ^[0-9a-f]{40}$ ]] || fail "Usage : sudo bash install.sh <sha40> | --status | --uninstall"
[[ -x /usr/bin/python3 ]] || fail "/usr/bin/python3 absent."
/usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || fail "Python 3.10 ou plus récent requis."
READER=$(systemctl show -p User --value crypto-operator-api.service)
[[ -n $READER ]] || fail "Compte de crypto-operator-api introuvable."
free=$(df --output=avail -BG /var/lib | tail -1 | tr -dc 0-9)
(( free >= 5 )) || fail "Moins de 5 Go libres sur le disque ($free Go)."

work=$(mktemp -d); touched=0; previous=$(readlink "$OPT/current" 2>/dev/null || true)
undo() {
  local code=$?
  trap - EXIT
  if [[ $code != 0 && $touched == 1 ]]; then
    systemctl disable --now "$N.service" 2>/dev/null || true
    rm -f "$ETC/$N.service"
    if [[ -n $previous && -f $work/$N.service ]]; then
      ln -sfn "$previous" "$OPT/current.tmp" && mv -Tf "$OPT/current.tmp" "$OPT/current"
      install -m 0644 "$work/$N.service" "$ETC/"
      systemctl daemon-reload; systemctl enable --now "$N.service"
      echo "Version précédente remise : $previous" >&2
    else
      rm -f "$OPT/current"; systemctl daemon-reload
      echo "Rien n'est resté actif." >&2
    fi
  fi
  rm -rf -- "${work:?}"
  exit "$code"
}
trap undo EXIT

rel=$OPT/releases/${sha:0:12}
if [[ ! -d $rel ]]; then
  git clone -q --filter=blob:none --no-checkout "$REPO" "$work/repo" || fail "GitHub injoignable."
  git -C "$work/repo" merge-base --is-ancestor "$sha" origin/main 2>/dev/null || fail "Ce code n'est pas dans main."
  rm -rf "$rel.tmp"; install -d -m 0755 "$rel.tmp"
  git -C "$work/repo" archive "$sha" observability/__init__.py observability/scanner_radar observability/market_tape \
    | tar -x -C "$rel.tmp" || fail "Ce sha ne contient pas le collecteur."
  chown -R root:root "$rel.tmp"; chmod -R a+rX,go-w "$rel.tmp"; mv "$rel.tmp" "$rel"
fi
id "$ACCOUNT" >/dev/null 2>&1 \
  || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$ACCOUNT"

[[ ! -f $ETC/$N.service ]] || cp -p "$ETC/$N.service" "$work/"
touched=1
systemctl stop "$N.service" 2>/dev/null || true
ln -sfn "$rel" "$OPT/current.tmp" && mv -Tf "$OPT/current.tmp" "$OPT/current"
install -m 0644 "$here/$N.service" "$ETC/"
systemctl daemon-reload
start=$(date +%s)
systemctl enable --now "$N.service"

echo "Lecture réelle des six exchanges, trois minutes au plus…"
# Contrôle fait par le compte de l'API : même contrat, et fichiers lisibles par lui.
check() {
  runuser -u "$READER" -- env -C "$rel" /usr/bin/python3 -B -s -E - "$LIVE" "$start" <<'PY'
import json, sys
from pathlib import Path
from observability.market_tape.cells import validate
live, start = Path(sys.argv[1]), int(sys.argv[2]) * 1000
state = json.loads((live / "etat.json").read_bytes())
assert state["started_ms"] >= start, "service non relancé"
read = [name for name, venue in state["venues"].items() if (venue["trades_ms"] or 0) >= start and (venue["derivatives_ms"] or 0) >= start]
missing = sorted(set(state["venues"]) - set(read))
hours = [validate(json.loads(path.read_bytes())) for path in live.glob("*_USDT.*.json")]
seen = {venue for hour in hours for venue, found in hour["venues"].items() if found["minutes"]}
assert not missing and seen >= set(state["venues"]), f"pas encore lus : {missing or sorted(set(state['venues']) - seen)}"
print("exchanges lus", {name: len(venue["contracts"]) for name, venue in state["venues"].items()})
# Carnets et adresses : dits, sans bloquer. Une source absente s'affiche comme telle à l'écran.
print("carnets lus", [name for name, venue in state["venues"].items() if (venue.get("orders_ms") or 0) >= start])
traders = state.get("traders") or {}
print("adresses Hyperliquid", "lues" if (traders.get("read_ms") or 0) >= start else f"pas encore lues ({traders.get('error')})")
PY
}
ok=0
for _ in $(seq 1 36); do
  sleep 5
  if result=$(check 2>"$work/refus"); then ok=1; break; fi
done
if [[ $ok != 1 ]]; then tail -1 "$work/refus" >&2; journalctl -u "$N.service" -n 15 --no-pager -o cat >&2; fail "Lecture incomplète."; fi
echo "$result"
systemctl is-active --quiet "$N.service" || fail "Le service s'est arrêté."
echo "MARCHE-TRANSACTIONS-OK code ${sha:0:12}, après $(( $(date +%s) - start )) s. Retour arrière : sudo bash $0 --uninstall"
