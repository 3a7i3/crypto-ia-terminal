#!/usr/bin/env bash
# PR 768 — Radar du marché seulement, sur cat-workers01.
#   bash installer-768.sh prevol SHA           lecture seule, avec ou sans sudo ; ne change rien
#   sudo bash installer-768.sh installer SHA   prévol, installation, contrôles ; tout échec remet 0924a1bed318
#   sudo bash installer-768.sh retour          remet 0924a1bed318
# SHA : commit de main qui contient la PR 768. Seule la minuterie cat-market-radar est mise à jour : aucun autre service, ni API, ni écran, ni PAPER.
set -Eeuo pipefail
AVANT=0924a1bed318
CODE_AVANT=60d14c26ad45a7bf01c23147835bb09d147703e9ded9b39351fbabf65028a11c     # code installé, relu le 2 janvier 2027
CODE_768=df8cfe5f1b7f3d9e617d489a7af4fd0afefce185852383a0f3a67b829f434b10       # code de la fusion 48f0b10a
SERVICE_SHA=c3d40207a7c6f690bbd47e6358436044202225880edc9028d574e3f4aa19c891    # unités identiques avant et après
TIMER_SHA=fdd3ef6cae54b76ac7dacf636a5b78325d4d9131d57b2ab510fe2e01500cbb48
SCRIPT_SHA=82f3403406198d2d25131d9375d794aa2995692fa429b9be3f722b0465ad1b70     # deploy/market_radar/install.sh du dépôt
TAPE_769=add86bb2773a                                                           # ordre décidé : 769 et ses 24 h d'abord
N=cat-market-radar; OPT=/opt/$N; ETC=/etc/systemd/system; OUT=/var/lib/$N/radar.json
TRACE=/var/backups/$N-768; REPO=https://github.com/3a7i3/crypto-ia-terminal.git; SUR=/root/radar-768; TEMP=
ICI=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd); MODE=${1:-}; SHA=${2:-}
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
trap '[[ -z $TEMP ]] || rm -rf -- "$TEMP"' EXIT
[[ $(hostname -s) == cat-workers01 ]] || fail "Ce n'est pas cat-workers01."

radar() { basename "$(readlink "$OPT/current" || echo aucun)"; }
somme() { sha256sum < "$1" | cut -d' ' -f1; }
code() { (cd "$1" && find . -type f -name '*.py' | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -d' ' -f1); }
paquet() { [[ $(somme "$ICI/install.sh") == "$SCRIPT_SHA" && $(somme "$ICI/$N.service") == "$SERVICE_SHA" && $(somme "$ICI/$N.timer") == "$TIMER_SHA" ]] || fail "Paquet incomplet ou modifié."; }
unites() { [[ $(somme "$ETC/$N.service") == "$SERVICE_SHA" && $(somme "$ETC/$N.timer") == "$TIMER_SHA" ]]; }
others() {  # services permanents ; les passages courts (oneshot) sont écartés
  local s
  for s in $(systemctl list-units --type=service --state=running --no-legend --plain 'cat-*' 'crypto-*' | awk '{print $1}' | sort); do
    [[ $s == "$N.service" || $(systemctl show "$s" -p Type --value) == oneshot ]] || echo "$s $(systemctl show "$s" -p MainPID --value)"
  done
}
finir() {  # plus de nouvelle passe, puis fin normale de celle en cours : aucune passe coupée
  local _
  systemctl stop "$N.timer"
  for _ in $(seq 1 110); do [[ $(systemctl show "$N.service" -p ActiveState --value) =~ ^(inactive|failed)$ ]] && return 0; sleep 3; done
  return 1
}
prevol() {
  local free mem hour since
  [[ $SHA =~ ^[0-9a-f]{40}$ ]] || fail "SHA complet de main attendu."
  paquet
  [[ -f /etc/cat-vm-transfer/installe ]] || fail "Marque /etc/cat-vm-transfer/installe absente : install.sh refuserait."
  [[ $(radar) == "$AVANT" ]] || fail "Radar attendu $AVANT, trouvé $(radar)."
  [[ $(code "$OPT/releases/$AVANT") == "$CODE_AVANT" ]] || fail "Code installé modifié : pas de retour sûr."
  unites || fail "Unités systemd différentes de celles attendues."
  systemctl is-active --quiet "$N.timer" || fail "La minuterie du Radar est arrêtée."
  [[ -n $(find "$OUT" -mmin -4 2>/dev/null) ]] || fail "Le Radar n'a rien publié depuis quatre minutes."
  [[ $(basename "$(readlink /opt/cat-market-tape/current || echo aucun)") == "$TAPE_769" ]] || fail "La 769 n'est pas en place : l'ordre décidé la met avant."
  since=$(systemctl show cat-market-tape.service -p ActiveEnterTimestamp --value); since=$(date -d "$since" +%s)
  (( $(date +%s) - since >= 86400 )) || fail "Le collecteur tourne depuis moins de 24 h : attendre la fin de la mesure de la 769."
  ! systemctl is-active --quiet cat-mdl-factory.service || fail "Calcul de nuit en cours : attendre sa fin."
  hour=$((10#$(date -u +%H%M))); (( hour < 230 || hour >= 530 )) || fail "Entre 02:30 et 05:30 UTC, le calcul de nuit gêne."
  hour=$((10#$(date -u +%M) % 15)); (( hour >= 4 && hour <= 9 )) || fail "Lancer 4 à 9 minutes après un quart d'heure (par exemple h:04 à h:09)."
  free=$(df --output=avail -BG /var/lib | tail -1 | tr -dc 0-9); (( free >= 5 )) || fail "Moins de 5 Go libres."
  mem=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo); (( mem >= 1000 )) || fail "Moins de 1 Go de mémoire disponible."
  TEMP=$(mktemp -d); mkdir "$TEMP/code"
  git clone -q --filter=blob:none --no-checkout "$REPO" "$TEMP/repo" || fail "GitHub injoignable."
  git -C "$TEMP/repo" cat-file -e "$SHA^{commit}" 2>/dev/null || fail "Commit inconnu dans le dépôt."
  git -C "$TEMP/repo" merge-base --is-ancestor "$SHA" origin/main 2>/dev/null || fail "Ce code n'est pas dans main."
  git -C "$TEMP/repo" archive "$SHA" observability/__init__.py observability/scanner_radar | tar -x -C "$TEMP/code"
  [[ $(code "$TEMP/code") == "$CODE_768" ]] || fail "Ce commit ne porte pas le code relu de la 768."
  echo "PREVOL-768-OK radar $(radar), code relu, $free Go libres, $mem Mo disponibles, charge $(cut -d' ' -f1-3 /proc/loadavg)"
}
retour() {
  local start
  [[ $(code "$OPT/releases/$AVANT") == "$CODE_AVANT" ]] || fail "RETOUR IMPOSSIBLE : ancienne version modifiée."
  if [[ $(radar) != "$AVANT" ]] || ! unites; then
    finir || systemctl stop "$N.service" || true
    ln -sfn "$OPT/releases/$AVANT" "$OPT/current.tmp" && mv -Tf "$OPT/current.tmp" "$OPT/current"
    install -m 0644 "$ICI/$N.service" "$ICI/$N.timer" "$ETC/"
    systemctl daemon-reload
    start=$(date +%s)
    systemctl start "$N.service" || { systemctl enable --now "$N.timer" || true; fail "RETOUR INCOMPLET : première passe en échec. Voir journalctl -u $N"; }
    [[ $(stat -c %Y "$OUT") -ge $start ]] || { systemctl enable --now "$N.timer" || true; fail "RETOUR INCOMPLET : classement non renouvelé."; }
  fi
  systemctl enable --now "$N.timer"
  [[ $(radar) == "$AVANT" ]] && systemctl is-active --quiet "$N.timer" || fail "RETOUR INCOMPLET : systemctl status $N.timer"
  echo "RETOUR-768-OK radar $(radar)"
}
root() {  # travaille sur une copie réservée à root, contrôlée avant toute exécution
  [[ $EUID == 0 ]] || fail "Lancer avec sudo."
  exec 8>/run/lock/radar-768.lock; flock -n 8 || fail "Ce script tourne déjà."
  paquet
  if [[ $ICI != "$SUR" ]]; then
    install -d -m 0700 "$SUR"; install -m 0600 "$ICI/install.sh" "$ICI/$N.service" "$ICI/$N.timer" "$ICI/installer-768.sh" "$SUR/"; ICI=$SUR
    paquet
  fi
}
annuler() { trap - ERR INT TERM; (retour) || true; fail "768 non installée : ${1:-interruption}"; }
case $MODE in
  prevol) prevol ;;
  retour) root; retour ;;
  installer)
    root; prevol
    install -d -m 0755 "$TRACE"; cp -p "$ETC/$N.service" "$ETC/$N.timer" "$TRACE/"; others > "$TRACE/services-avant.txt"; date -u +%s > "$TRACE/debut"
    trap 'annuler "erreur ou interruption"' ERR INT TERM
    finir || annuler "la passe en cours ne finit pas"
    bash "$ICI/install.sh" "$SHA" || annuler "voir le message ci-dessus"
    [[ $(radar) == "${SHA:0:12}" && $(code "$OPT/current/") == "$CODE_768" ]] && unites || annuler "version, code ou unités inattendus"
    systemctl is-active --quiet "$N.timer" || annuler "minuterie arrêtée"
    trap - ERR INT TERM
    others > "$TRACE/services-apres.txt"; date -u +%s > "$TRACE/fin"
    if diff "$TRACE/services-avant.txt" "$TRACE/services-apres.txt"; then echo "autres services : aucun redémarré"; else echo "À REGARDER : d'autres services ont changé (lignes ci-dessus)."; fi
    echo "Heures pour le bilan : début $(cat "$TRACE/debut"), fin $(cat "$TRACE/fin")"
    echo "INSTALLATION-768-OK ${SHA:0:12}. Retour : sudo bash $ICI/installer-768.sh retour" ;;
  *) fail "Usage : prevol SHA | installer SHA | retour" ;;
esac
