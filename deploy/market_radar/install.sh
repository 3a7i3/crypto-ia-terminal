#!/usr/bin/env bash
# EX-MKT-05 — collecteur du Marché : une passe publique de six exchanges par minute (aucune clé, aucun ordre).
#   sudo bash install.sh <sha40>       installe ou met à jour, vérifie une passe réelle, puis active la minuterie
#   sudo bash install.sh --status      lecture seule
#   sudo bash install.sh --uninstall   arrête et retire les unités (garde /var/lib/cat-market-radar et le code)
# Le code vient de main ; les unités sont celles livrées à côté de ce script.
# Ne touche ni l'API, ni le web, ni un autre service. Un échec remet l'état précédent.
set -Eeuo pipefail
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $(hostname -s) == cat-operators || -f /etc/cat-vm-transfer/installe ]] || fail "VM différente de cat-operators."
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
REPO=https://github.com/3a7i3/crypto-ia-terminal.git
N=cat-market-radar; ACCOUNT=cat-market; OPT=/opt/$N; ETC=/etc/systemd/system
OUT=/var/lib/$N/radar.json; BARS=/run/$N/bougies; CONTEXT=/var/lib/$N/contexte
status() {
  systemctl show "$N.service" -p Result,ExecMainStatus,ExecMainStartTimestamp,ExecMainExitTimestamp
  echo "minuterie : $(systemctl is-active "$N.timer" || true)"
  echo "code : $(readlink "$OPT/current" || echo aucun)"
  [[ ! -f $OUT ]] || echo "classement : $(stat -c '%s o, écrit à %y' "$OUT")"
  [[ ! -d $CONTEXT/quarts ]] || echo "relevés : $(find "$CONTEXT/quarts" -name '*.json' | wc -l) quarts d'heure gardés"
  [[ ! -d $BARS ]] || echo "bougies : $(find "$BARS" -name '*.json' | wc -l) fichiers"
}
case ${1:-} in
  --status) status; exit 0 ;;
  --uninstall)
    systemctl disable --now "$N.timer" 2>/dev/null || true
    systemctl stop "$N.service" 2>/dev/null || true
    rm -f "$ETC/$N.timer" "$ETC/$N.service"; systemctl daemon-reload
    echo "MARCHE-COLLECTE-RETIREE. Gardés : /var/lib/$N et $OPT."; exit 0 ;;
esac
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
[[ -f $here/$N.service && -f $here/$N.timer ]] || fail "Unités absentes à côté du script."
sha=${1:-}; [[ $sha =~ ^[0-9a-f]{40}$ ]] || fail "Usage : sudo bash install.sh <sha40> | --status | --uninstall"
[[ -x /usr/bin/python3 ]] || fail "/usr/bin/python3 absent."
/usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || fail "Python 3.10 ou plus récent requis."
READER=$(systemctl show -p User --value crypto-operator-api.service)
[[ -n $READER ]] || fail "Compte de crypto-operator-api introuvable."

work=$(mktemp -d); touched=0; previous=$(readlink "$OPT/current" 2>/dev/null || true)
was_active=$(systemctl is-active "$N.timer" 2>/dev/null || true)
undo() {
  local code=$?
  trap - EXIT
  if [[ $code != 0 && $touched == 1 ]]; then
    systemctl disable --now "$N.timer" 2>/dev/null || true
    systemctl stop "$N.service" 2>/dev/null || true
    rm -f "$ETC/$N.timer" "$ETC/$N.service"
    if [[ -n $previous && -f $work/$N.service && -f $work/$N.timer ]]; then
      ln -sfn "$previous" "$OPT/current.tmp" && mv -Tf "$OPT/current.tmp" "$OPT/current"
      install -m 0644 "$work/$N.service" "$work/$N.timer" "$ETC/"
      systemctl daemon-reload
      [[ $was_active != active ]] || systemctl enable --now "$N.timer"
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
  git -C "$work/repo" archive "$sha" observability/__init__.py observability/scanner_radar \
    | tar -x -C "$rel.tmp" || fail "Ce sha ne contient pas le collecteur."
  chown -R root:root "$rel.tmp"; chmod -R a+rX,go-w "$rel.tmp"; mv "$rel.tmp" "$rel"
fi
id "$ACCOUNT" >/dev/null 2>&1 \
  || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$ACCOUNT"

[[ ! -f $ETC/$N.service ]] || cp -p "$ETC/$N.service" "$work/"
[[ ! -f $ETC/$N.timer ]] || cp -p "$ETC/$N.timer" "$work/"
touched=1
systemctl stop "$N.timer" 2>/dev/null || true
systemctl stop "$N.service" 2>/dev/null || true
ln -sfn "$rel" "$OPT/current.tmp" && mv -Tf "$OPT/current.tmp" "$OPT/current"
install -m 0644 "$here/$N.service" "$here/$N.timer" "$ETC/"
systemctl daemon-reload

echo "Première passe réelle, cinq minutes au plus…"
start=$(date +%s)
systemctl start "$N.service" || { journalctl -u "$N.service" -n 15 --no-pager -o cat >&2; fail "Première passe en échec."; }
# Le lecteur de l'API valide lui-même le fichier : même contrat, et lisible par son compte.
runuser -u "$READER" -- env -C "$rel" /usr/bin/python3 -B -s -E - "$OUT" "$BARS" "$start" "$CONTEXT/contexte.json" <<'PY' || fail "Publication refusée."
import json, sys
from pathlib import Path
from observability.scanner_radar import context, signals
from observability.scanner_radar.contract import validate
out, bars, start = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
doc = validate(json.loads(out.read_bytes()))
files = list(bars.glob("*.json"))
assert doc["generated_ms"] >= start * 1000, "classement non renouvelé"
assert files, "aucune bougie publiée"
for path in files:
    json.loads(path.read_bytes())
held = context.validate(json.loads(Path(sys.argv[4]).read_bytes()))
assert held["generated_ms"] >= start * 1000 and held["assets"], "contexte non renouvelé"
told = signals.validate(json.loads(Path(sys.argv[4]).with_name(signals.NAME).read_bytes()))
assert told["window_end_ms"] == doc["window"]["end_ms"], "signaux non renouvelés"
print("signaux", told["market"]["unusual"], "inhabituelles sur", told["market"]["ranked"])
print("positions ouvertes", len(held["assets"]), "· relevés sur 24 h", held["history"]["day_read"])
print("couverture", doc["coverage"], "· bougies", len(files))
print("contrats lus", {v["venue"]: f'{v["read"]}/{v["contracts"]}' for v in doc["venues"]})
PY
echo "durée de la passe : $(( $(date +%s) - start )) s"
systemctl enable --now "$N.timer"
echo "MARCHE-COLLECTE-OK code ${sha:0:12}, une passe par minute. Retour arrière : sudo bash $0 --uninstall"
