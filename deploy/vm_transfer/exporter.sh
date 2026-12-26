#!/usr/bin/env bash
# VM-TRANSFER-01, sur l'ANCIENNE VM — réunit le code, les réglages et les accès de la machine dans une archive.
#   sudo bash exporter.sh
# N'arrête, ne redémarre et ne modifie aucun service. Écrit deux fichiers dans le dossier du compte :
# transfert-cat.tar.gz (lisible par ce compte seulement) et son empreinte.
# Laissés sur l'ancienne VM : captures, carnets, historiques, registres PAPER, journaux, anciennes copies.
# L'archive contient des réglages privés : l'envoyer directement à la nouvelle VM, jamais dans une conversation ni sur GitHub.
set -Eeuo pipefail
umask 077
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $(hostname -s) == cat-operators ]] || fail "VM différente de cat-operators."
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
[[ ! -e /etc/cat-vm-transfer ]] || fail "Cette VM est la nouvelle : l'export se fait sur l'ancienne."
ACCOUNT=lecanada26; H=/home/$ACCOUNT; ETC=/etc/systemd/system; MDL=$H/mdl
OUT=$H/transfert-cat.tar.gz
# Cet inventaire lit des décisions d'octobre restées dans une ancienne copie : il n'a rien à lire sur une machine neuve.
SKIP=cat-storage-history-refresh
# Copié sans être démarré, comme aujourd'hui.
DORMANT=(cat-meo-indicators.service cat-meo-indicators.timer)

work=$(mktemp -d); trap 'rm -rf -- "${work:?}"' EXIT
meta=$work/transfert; install -d "$meta"

# 1. Unités actives au démarrage, et le service de chaque minuterie.
mapfile -t enabled < <(systemctl list-unit-files --no-legend --state=enabled 'cat-*' 'crypto-*' | awk '{print $1}' | grep -v "^$SKIP\." | sort)
(( ${#enabled[@]} >= 5 )) || fail "Trop peu de services actifs au démarrage (${#enabled[@]})."
units=("${enabled[@]}" "${DORMANT[@]}")
for u in "${enabled[@]}"; do [[ $u != *.timer ]] || units+=("$(systemctl show "$u" -p Unit --value)"); done
mapfile -t units < <(printf '%s\n' "${units[@]}" | sort -u)
printf '%s\n' "${enabled[@]}" > "$meta/actives"

list=$work/liste; : > "$list"
declare -A seen=()
add() { [[ -e $1 || -L $1 ]] || fail "Fichier attendu absent : $1"; [[ -n ${seen[$1]:-} ]] || { seen[$1]=1; printf '%s\n' "${1#/}" >> "$list"; }; }
for u in "${units[@]}"; do
  [[ -f $ETC/$u ]] || fail "Unité absente : $u"
  add "$ETC/$u"; [[ ! -d $ETC/$u.d ]] || add "$ETC/$u.d"
done

# 2. Code et réglages réellement utilisés par ces unités. Un chemin inconnu arrête l'export.
services=(); for u in "${units[@]}"; do [[ $u != *.service ]] || services+=("$u"); done
root_of() {
  local p=$1 rest
  case $p in
    /opt/cat-app/releases/*)          rest=${p#/opt/cat-app/releases/}; echo "/opt/cat-app/releases/${rest%%/*}" ;;
    /opt/cat-scanner-universe/checkout/*) rest=${p#/opt/cat-scanner-universe/checkout/}; echo "/opt/cat-scanner-universe/checkout/${rest%%/*}" ;;
    /opt/cat-host-capacity/*)         rest=${p#/opt/cat-host-capacity/}; echo "/opt/cat-host-capacity/${rest%%/*}" ;;
    /opt/cat-scanner/*)               echo /opt/cat-scanner ;;
    /opt/cat-*/current*)              echo "${p%%/current*}/current" ;;
    "$H"/crypto-install/releases/*)   rest=${p#"$H/crypto-install/releases/"}; echo "$H/crypto-install/releases/${rest%%/*}" ;;
    "$H"/crypto-install/python/*)     rest=${p#"$H/crypto-install/python/"}; echo "$H/crypto-install/python/${rest%%/*}" ;;
    "$H"/crypto-install/presentation*) echo "$H/crypto-install/presentation" ;;
    "$H"/*/venv/*)                    echo "${p%%/venv/*}/venv" ;;
    "$MDL"|"$MDL"/*)                  echo - ;;
    /usr/local/lib/*)                 rest=${p#/usr/local/lib/}; echo "/usr/local/lib/${rest%%/*}" ;;
    /usr/local/bin|/usr/local/sbin)   echo - ;;
    /usr/local/bin/*|/usr/local/sbin/*|/etc/cat-*) echo "$p" ;;
    /etc/*|/var/lib/*|/srv/*|/run/*)  echo - ;;
    *)                                return 1 ;;
  esac
}
mapfile -t paths < <(systemctl show "${services[@]}" -p ExecStart -p ExecStartPre -p ExecStartPost -p ExecStopPost \
    -p WorkingDirectory -p BindReadOnlyPaths -p EnvironmentFiles --value \
  | grep -oE "/(home|opt|srv|etc|var/lib|usr/local)(/[^][ ;:\"',(){}]+)+" | sort -u)
roots=()
for p in "${paths[@]}"; do
  r=$(root_of "$p") || fail "Chemin non prévu dans une unité : $p"
  [[ $r == - ]] || roots+=("$r")
done
mapfile -t roots < <(printf '%s\n' "${roots[@]}" /opt/cat-pilote-health/current | sort -u)
for r in "${roots[@]}"; do
  add "$r"
  if [[ -L $r ]]; then t=$(readlink -f "$r"); [[ -d $t ]] || fail "Lien cassé : $r"; add "$t"; fi
done
# Les environnements Python renvoient parfois vers un interpréteur rangé ailleurs, à travers des liens de dossiers.
/usr/bin/python3 -I - "${roots[@]}" > "$work/pythons" <<'PY'
import os, sys
out = set()
def follow(p):
    cur, rest, hops = "/", [x for x in p.split("/") if x], 0
    while rest:
        part = rest.pop(0)
        if part == "..":
            cur = os.path.dirname(cur)
            continue
        if part == ".":
            continue
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            hops += 1
            if hops > 40:
                sys.exit("boucle de liens : " + p)
            out.add(cur)
            to = os.readlink(cur)
            rest = [x for x in to.split("/") if x] + rest
            cur = "/" if to.startswith("/") else os.path.dirname(cur)
    if not os.path.isfile(cur):
        sys.exit("Python cassé : " + p)
    if "/bin/" in cur and not cur.startswith("/usr/bin/"):
        out.add(cur[: cur.rindex("/bin/")])
for root in sys.argv[1:]:
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in ("node_modules", "site-packages")]
        if os.path.basename(d) == "bin":
            for f in files:
                p = os.path.join(d, f)
                if f.startswith("python") and os.path.islink(p):
                    follow(p)
print("\n".join(sorted(out)))
PY
covered() { local x; for x in "${!seen[@]}"; do [[ $1 == "$x" || $1 == "$x"/* ]] && return 0; done; return 1; }
while IFS= read -r p; do
  [[ -n $p ]] || continue
  covered "$p" || case $p in /home/*|/opt/*) add "$p" ;; /usr/bin/*|/bin|/etc/alternatives/*) ;; *) fail "Python inattendu : $p" ;; esac
done < "$work/pythons"

# 3. Le Pilote : ses scripts seulement. Le code du moteur vient de GitHub, à la version choisie par installer.sh.
# shellcheck source=/dev/null
. "$MDL/tick.env"
[[ $TICK_SHA =~ ^[0-9a-f]{40}$ && $TICK_EPOCH =~ ^MDL-PAPER-[0-9]{2}$ ]] || fail "tick.env inattendu."
for f in mdl-paper-tick.sh mdl-factory.sh mdl-archive-states.sh; do add "$MDL/$f"; done
printf 'TICK_SHA=%s\nTICK_EPOCH=%s\n' "$TICK_SHA" "$TICK_EPOCH" > "$meta/tick.env"

# 4. Dossiers de données : seulement leur forme (nom, compte, droits), vides.
skeleton=$work/dossiers; : > "$skeleton"
shape() { [[ ! -d $1 ]] || printf '%s\n' "${1#/}" >> "$skeleton"; }
for d in host-capacity lab-registry mdl-paper meo-depth meo-indicators meo-observatory meo-overview paper-balance \
         scanner scanner-universe scanner-universe/runs storage-history storage-inventory; do shape "/var/lib/cat-$d"; done
for d in "" /live; do shape "/srv/cat-meo$d"; done
for d in "" /reports /reports/host-capacity /reports/locks /reports/runs /schedule /schedule/requests /schedule/state \
         /control /agent-reports /agent-reports/observation; do shape "/srv/cat-obs$d"; done
live=$(systemctl show cat-or-live-collector.service -p ReadWritePaths --value)
[[ $live =~ ^/var/lib/cat-scanner/OR-LIVE-[A-Za-z0-9]+$ && -f $live/OR_LIVE_MANAGED ]] || fail "Dossier du collecteur OR inattendu."
shape "$live"; for d in evidence live-store; do shape "$live/$d"; done
printf '%s\n' "${live#/}/OR_LIVE_MANAGED" >> "$skeleton"

# 5. Comptes des services, identité de cette VM, et ce qui répond aujourd'hui.
{ for u in "${services[@]}"; do systemctl show "$u" -p User --value; done
  ( cd /; xargs -d '\n' stat -c %U < "$skeleton" ); } | grep -vE '^(root)?$' | sort -u > "$work/comptes"
awk -F: '$1 ~ /^cat-/ {print $1}' /etc/group > "$meta/groupes"
while read -r u; do
  IFS=: read -r _ _ _ _ _ home shell < <(getent passwd "$u") || fail "Compte introuvable : $u"
  printf '%s:%s:%s:%s:%s\n' "$u" "$(id -gn "$u")" "$home" "$shell" "$(id -Gn "$u" | tr ' ' '\n' | grep '^cat-' | paste -sd, || true)"
done < "$work/comptes" > "$meta/comptes"
curl -sf -m 5 -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/instance/id > "$meta/ancienne-vm" \
  || fail "Identité de cette VM illisible."
tailscale status --json | /usr/bin/python3 -I -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' > "$meta/ancien-nom"
[[ $(cat "$meta/ancien-nom") == *.ts.net ]] || fail "Nom Tailscale inattendu."
api=$(systemctl show crypto-operator-api.service -p WorkingDirectory --value)
sed -n 's/^@app.get("\([^"{]*\)".*/\1/p' "$api/observability/operator_api/app.py" | sort -u | while read -r r; do
  printf '%s %s\n' "$(curl -s -o /dev/null -m 10 -w '%{http_code}' "http://127.0.0.1:8090$r" || true)" "$r"
done > "$meta/routes"
basename "$api" > "$meta/version"

# 6. Archive.
free=$(df --output=avail -BG "$H" | tail -1 | tr -dc 0-9); (( free >= 8 )) || fail "Moins de 8 Go libres."
echo "Écriture de l'archive, quelques minutes. Les services continuent de tourner…"
tar -cf "$meta/dossiers.tar" -C / --no-recursion -T "$skeleton"
nice -n 19 ionice -c3 tar -czf "$OUT.tmp" --exclude='*/node_modules' --exclude='*/__pycache__' \
  -C "$work" transfert -C / -T "$list"
mv -f "$OUT.tmp" "$OUT"
( cd "$H" && sha256sum "$(basename "$OUT")" > "$(basename "$OUT").sha256" )
chown "$ACCOUNT:$ACCOUNT" "$OUT" "$OUT.sha256"
echo "contenu : ${#units[@]} unités, ${#seen[@]} éléments, $(wc -l < "$skeleton") dossiers vides"
echo "EXPORT-OK $(du -h "$OUT" | cut -f1) $OUT"
echo "empreinte $(cut -c1-12 "$OUT.sha256")"
