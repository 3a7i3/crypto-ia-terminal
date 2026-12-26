#!/usr/bin/env bash
# VM-TRANSFER-01, sur la NOUVELLE VM — installe la machine avec des données neuves, de l'une des deux façons.
#   sudo bash installer.sh neuve                 tout depuis GitHub, sans rien prendre à l'ancienne VM (peut être relancé)
#   sudo bash installer.sh reparer               refait le Python des carnets et relance la préparation du Pilote
#   sudo bash installer.sh adresse [compte]      ensuite : connecte Tailscale et donne l'adresse de l'app
# ou, depuis l'archive de exporter.sh :
#   sudo bash installer.sh acces                 installe Tailscale et donne le lien de connexion
#   sudo bash installer.sh recevoir              reçoit l'archive envoyée par l'ancienne VM
#   sudo bash installer.sh machine               installe et démarre la machine (peut être relancé après un échec)
# Refuse de tourner sur l'ancienne VM. Retour arrière : supprimer la nouvelle VM, l'ancienne n'est jamais touchée.
set -Eeuo pipefail
umask 022
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
trap 'echo "ARRÊT — ligne $LINENO : $BASH_COMMAND. La même commande peut être relancée." >&2' ERR
[[ $(hostname -s) == cat-operators || -f /etc/cat-vm-transfer/installe ]] || fail "La nouvelle VM doit s'appeler cat-operators."
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
MARK=/etc/cat-vm-transfer; IN=/var/tmp/cat-transfert; ARC=$IN/transfert-cat.tar.gz
# Moteur PAPER : version corrigée qui ne relit plus toute l'archive à chaque heure (PR #724).
ENGINE_SHA=6f1a08d60eb986e086f25d9d8ddcb1491ca800c4
# « neuve » : version de tout le reste (collecteurs, API, interface, unités).
CODE_SHA=69f8c0507a098642ee6e9e22c146a0140417c5d7
REPO=https://github.com/3a7i3/crypto-ia-terminal.git
ACCOUNT=lecanada26; MDL=/home/$ACCOUNT/mdl; ETC=/etc/systemd/system
[[ -e $MARK || ! -d /opt/cat-app ]] || fail "C'est l'ANCIENNE VM, rien n'a été fait. Colle la commande dans la fenêtre de la nouvelle."
[[ $(. /etc/os-release; echo "$VERSION_ID") == 22.04 ]] || fail "Ubuntu 22.04 requis (Python 3.10)."

ts_name() { # adresse Tailscale de cette VM, vide si elle n'est pas connectée
  tailscale status --json 2> /dev/null | /usr/bin/python3 -I -c 'import json,sys
d=json.load(sys.stdin); n=(d.get("Self") or {}).get("DNSName","").rstrip(".")
print(n if d.get("BackendState","Running")=="Running" and n.endswith(".ts.net") else "")' 2> /dev/null || true; }
ts_login() { # compte Tailscale auquel cette VM est rattachée
  tailscale status --json 2> /dev/null | /usr/bin/python3 -I -c 'import json,sys
d=json.load(sys.stdin); print(d["User"][str(d["Self"]["UserID"])]["LoginName"])' 2> /dev/null || true; }
as() { runuser -u "$ACCOUNT" -- env -C "/home/$ACCOUNT" HOME="/home/$ACCOUNT" UV_PYTHON_INSTALL_DIR="/home/$ACCOUNT/crypto-install/python" PATH=/usr/local/bin:/usr/bin:/bin "$@"; }
python_carnets() { # le collecteur des carnets exige Python 3.11 (asyncio.timeout) ; versions relevées sur l'ancienne VM
  local v=/home/$ACCOUNT/flux-btc-multi-lab/venv
  if ! as "$v/bin/python" -c 'import sys, ccxt; sys.exit(sys.version_info < (3, 11) or ccxt.__version__ != "4.5.97")' 2> /dev/null; then
    rm -rf -- "${v:?}"
    as uv venv -q --python-preference only-managed --python 3.11 "$v"
    as uv pip install -q --python "$v/bin/python" ccxt==4.5.97
  fi
  as "$v/bin/python" -c 'import asyncio, ccxt.pro; asyncio.timeout'
}
pilote() { # prépare le tableau de stratégies, puis lance le tick ; reprend seul après un redémarrage de la VM
  cat > /usr/local/sbin/cat-transfert-pilote <<PILOTE
#!/bin/bash
set -euo pipefail
. $MDL/tick.env
R=$MDL/paper/\$TICK_EPOCH/roster.json
[[ -s \$R ]] || systemctl start cat-mdl-factory.service
[[ -s \$R ]] || { echo "Tableau de stratégies absent : le PAPER reste arrêté."; exit 1; }
systemctl enable --now cat-mdl-paper-tick.timer
echo PILOTE-PRET
PILOTE
  chmod 0755 /usr/local/sbin/cat-transfert-pilote
  cat > "$ETC/cat-transfert-pilote.service" <<'UNITE'
[Unit]
Description=CAT · première préparation du Pilote PAPER (sans effet une fois le tick horaire activé)
After=network-online.target
Wants=network-online.target
ConditionPathExists=!/etc/systemd/system/timers.target.wants/cat-mdl-paper-tick.timer
StartLimitIntervalSec=1d
StartLimitBurst=6
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/cat-transfert-pilote
TimeoutStartSec=infinity
# Une mise à jour automatique d'Ubuntu peut couper l'attente (systemd se relance) : reprendre une minute après.
Restart=on-failure
RestartSec=60
[Install]
WantedBy=multi-user.target
UNITE
  # Processeurs plus lents que prévu : 50 minutes peuvent ne pas suffire.
  install -d -m 0755 "$ETC/cat-mdl-factory.service.d"
  printf '[Service]\nTimeoutStartSec=3h\n' > "$ETC/cat-mdl-factory.service.d/60-duree.conf"
  systemctl daemon-reload
  systemctl enable -q cat-transfert-pilote.service
  systemctl start --no-block cat-transfert-pilote.service
}
publish() {
  # Sur un réseau où la publication n'est pas permise, la commande affiche un lien et attend sans fin.
  timeout 240 tailscale serve --bg --https=443 unix:/run/cat-operator-web.sock || fail "Publication Tailscale refusée. Envoie une capture."
  ! grep -qx cat-or-live-web.service "$MARK/actives" || tailscale serve --bg --https=8443 http://127.0.0.1:18908
}

case ${1:-} in
acces)
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq && apt-get install -y -qq curl git ca-certificates > /dev/null
  command -v tailscale > /dev/null || { curl -fsSL https://tailscale.com/install.sh -o /root/tailscale-install.sh; sh /root/tailscale-install.sh > /dev/null; }
  echo "Ouvre le lien ci-dessous et connecte-toi avec le même compte Tailscale que ton téléphone."
  tailscale up --hostname=cat-operators-2
  echo "ACCES-OK $(tailscale ip -4)"
  exit 0 ;;
adresse)
  [[ -f $MARK/installe ]] || fail "Installer d'abord la machine : sudo bash installer.sh neuve"
  command -v tailscale > /dev/null || { curl -fsSL https://tailscale.com/install.sh -o /root/tailscale-install.sh; sh /root/tailscale-install.sh > /dev/null; }
  want=${2:-} # compte Tailscale attendu, facultatif
  if [[ -z $(ts_name) || ( -n $want && $(ts_login) != "$want" ) ]]; then
    tailscale logout 2> /dev/null || true
    echo "Ouvre le lien ci-dessous et connecte-toi à Tailscale${want:+ avec le compte $want}."
    tailscale up --hostname=cat-operators-2
    for _ in $(seq 1 15); do [[ -n $(ts_name) ]] && break; sleep 1; done
  fi
  [[ -z $want || $(ts_login) == "$want" ]] || fail "Connecté avec $(ts_login) au lieu de $want. Relance la même commande et change de compte sur la page Tailscale."
  name=$(ts_name); [[ -n $name ]] || fail "Tailscale n'est pas connecté."
  publish
  echo "ADRESSE-OK https://$name"
  exit 0 ;;
reparer)
  [[ -f $MARK/installe ]] || fail "Installer d'abord la machine : sudo bash installer.sh neuve"
  systemctl stop cat-meo-perp-depth.service
  python_carnets
  systemctl start cat-meo-perp-depth.service
  pilote
  echo "REPARATION-OK. Les carnets reviennent en une minute, le premier calcul PAPER dans 30 à 60 minutes."
  exit 0 ;;
recevoir)
  install -d -m 0700 "$IN"
  echo "En attente de l'archive envoyée par l'ancienne VM…"
  tailscale file get --wait --conflict=overwrite "$IN"
  # L'empreinte est un second fichier : il peut arriver juste après.
  for _ in $(seq 1 60); do [[ -f $ARC && -f $ARC.sha256 ]] && break; sleep 2; tailscale file get --conflict=overwrite "$IN" || true; done
  ( cd "$IN" && sha256sum --quiet -c transfert-cat.tar.gz.sha256 ) || fail "Archive absente ou incomplète : renvoie-la."
  echo "RECEPTION-OK empreinte $(cut -c1-12 "$ARC.sha256")"
  exit 0 ;;
machine|neuve) ;;
*) fail "Usage : sudo bash installer.sh neuve | reparer | adresse | acces | recevoir | machine" ;;
esac

[[ ! -e $MARK/installe ]] || fail "Déjà installée. Contrôle : sudo bash controler.sh"
work=$(mktemp -d); trap 'rm -rf -- "${work:?}"' EXIT
meta=$work/transfert

# --- « neuve » : même disposition que l'ancienne machine, entièrement refaite depuis GitHub ---
depuis_github() {
  local sha=$CODE_SHA s12=${CODE_SHA:0:12} H=/home/$ACCOUNT C=/home/$ACCOUNT/crypto-install u d
  local V=$C/releases/85376c5e7725c9fa45f8d05fb0051f25a127aba4 W=/opt/cat-app/releases
  local F=$W/CAT-FOOTPRINT-FINANCE-V6-RC1/frontend
  (( $(df --output=avail -BG / | tail -1 | tr -dc 0-9) >= 12 )) || fail "Moins de 12 Go libres."
  install -d -m 0755 "$MARK"

  echo "1/6 comptes et outils"
  export DEBIAN_FRONTEND=noninteractive
  apt-get -o DPkg::Lock::Timeout=600 update -qq
  apt-get -o DPkg::Lock::Timeout=600 install -y -qq curl git ca-certificates > /dev/null
  getent group cat-obs-read > /dev/null || groupadd --system cat-obs-read
  id "$ACCOUNT" > /dev/null 2>&1 || useradd --create-home --shell /bin/bash --user-group "$ACCOUNT"
  chmod 0750 "$H"
  for u in cat-scanner-svc:/var/lib/cat-scanner cat-obs-ro:/home/cat-obs-ro cat-scanner-universe:/nonexistent cat-meo:/nonexistent cat-market:/nonexistent; do
    id "${u%%:*}" > /dev/null 2>&1 || useradd --system --no-create-home --home-dir "${u#*:}" --shell /usr/sbin/nologin --user-group "${u%%:*}"
  done
  usermod -aG cat-obs-read cat-obs-ro
  get() { curl -fsSL --retry 5 --retry-delay 3 -o "$1" "$2"; echo "$3  $1" | sha256sum --quiet -c || fail "Téléchargement abîmé : ${2##*/}"; }

  echo "2/6 code, Python, Node et interface (environ 5 minutes)"
  git clone -q --no-checkout "$REPO" "$work/repo" || fail "GitHub injoignable."
  git -C "$work/repo" fetch -q origin "$sha" || fail "Version introuvable sur GitHub."
  put() { # destination, chemins : le code de cette version, en lecture seule pour les services
    local to=$1; shift
    [[ ! -d $to ]] || return 0
    rm -rf -- "${to:?}.tmp"; install -d -m 0755 "$to.tmp"
    git -C "$work/repo" archive "$sha" "$@" | tar -x -C "$to.tmp"
    chown -R root:root "$to.tmp"; chmod -R a+rX,go-w "$to.tmp"; mv "$to.tmp" "$to"
  }
  for d in market-radar market-tape meo meo-overview meo-observatory meo-perp-depth pilote-health host-capacity scanner-universe; do
    put "/opt/cat-$d/releases/$s12" observability agent_bench paper_trading deploy docs/contracts
    ln -sfn "/opt/cat-$d/releases/$s12" "/opt/cat-$d/current"
  done
  install -d -m 0755 /usr/local/lib/cat-storage-inventory
  install -m 0644 /opt/cat-meo/current/observability/storage_inventory.py /usr/local/lib/cat-storage-inventory/
  install -d -o "$ACCOUNT" -g "$ACCOUNT" -m 0755 "$C" "$C/releases" "$C/python" "$C/presentation" "$V" "$H/flux-btc-multi-lab" "$MDL"
  put "$C/releases/CAT-MAIN-$s12-api"

  get "$work/uv.tgz" https://github.com/astral-sh/uv/releases/download/0.11.32/uv-x86_64-unknown-linux-gnu.tar.gz aab924fd522efd06f1c5f3b93a243864fc453132c94b2dc49f1371b528a4b967
  tar -xzf "$work/uv.tgz" -C "$work"; install -m 0755 "$work/uv-x86_64-unknown-linux-gnu/uv" /usr/local/bin/uv
  as uv python install -q --no-bin 3.11
  [[ -x $V/.venv/bin/python ]] || as uv venv -q --python-preference only-managed --python 3.11 "$V/.venv"
  as uv pip install -q --python "$V/.venv/bin/python" -r "$C/releases/CAT-MAIN-$s12-api/deploy/app_unify_u8/requirements-operator-api.lock.txt"
  python_carnets

  get "$work/node.tgz" https://nodejs.org/dist/v24.22.2/node-v24.22.2-linux-x64.tar.gz 361718c444e49af2ca5a110c83ba6a8901143f23ab285ebbef0341f391f482a9
  tar -xzf "$work/node.tgz" -C "$work"; install -m 0755 "$work/node-v24.22.2-linux-x64/bin/node" /usr/local/bin/node
  if [[ ! -d $W/CAT-MAIN-$s12 ]]; then
    # L'interface est fabriquée par le compte sans droits, dans un dossier jetable.
    install -d -o "$ACCOUNT" -g "$ACCOUNT" -m 0755 "$work/fe"; chmod 0755 "$work"
    git -C "$work/repo" archive "$sha" frontend | runuser -u "$ACCOUNT" -- tar -x -C "$work/fe"
    npm() { runuser -u "$ACCOUNT" -- env -C "$work/fe/frontend" HOME="$work/fe" PATH="$work/node-v24.22.2-linux-x64/bin:/usr/bin:/bin" npm "$@"; }
    npm ci --no-audit --no-fund --silent && npm run build --silent > "$work/fe.log" 2>&1 || { tail -15 "$work/fe.log" >&2; fail "L'interface ne se fabrique pas."; }
    rm -rf -- "${W:?}/CAT-MAIN-$s12.tmp"; install -d -m 0755 "$W/CAT-MAIN-$s12.tmp/server"
    cp -R --no-preserve=ownership "$work/fe/frontend/dist" "$W/CAT-MAIN-$s12.tmp/dist"
    cp --no-preserve=ownership "$work/fe/frontend/scripts/web01_local_frontend_server.mjs" "$W/CAT-MAIN-$s12.tmp/server/"
    install -d -m 0755 "$F/dist"; cp -R --no-preserve=ownership "$work/fe/frontend/scripts" "$F/"
    chmod -R a+rX,go-w "$W"; mv "$W/CAT-MAIN-$s12.tmp" "$W/CAT-MAIN-$s12"
  fi

  echo "3/6 réglages et dossiers de données vides"
  local G=/opt/cat-meo/current/deploy
  install -m 0644 "$G"/vm_transfer/unites/*.{service,timer,socket} "$G"/market_radar/cat-*.{service,timer} "$G"/market_tape/cat-*.service \
    "$G"/mdl_paper/cat-*.{service,timer} "$G"/operator_meo/cat-*.{service,timer} "$G"/host_capacity/cat-*.timer \
    "$G"/meo_observatory/cat-*.timer "$ETC/"
  install -d -m 0755 "$ETC/crypto-operator-api.service.d" "$ETC/crypto-operator-web.service.d"
  # Un seul fichier z…z-main.conf par service : c'est celui que les mises à jour (bascule.sh) remplacent.
  printf '%s\n' "# CAT MAIN $s12" "[Service]" "WorkingDirectory=$C/releases/CAT-MAIN-$s12-api" "BindReadOnlyPaths=$C/releases/CAT-MAIN-$s12-api" \
    > "$ETC/crypto-operator-api.service.d/zz-main.conf"
  printf '%s\n' "# CAT MAIN $s12" "[Service]" "BindReadOnlyPaths=" "BindReadOnlyPaths=$W/CAT-MAIN-$s12/dist:$F/dist:rbind" \
    "BindReadOnlyPaths=$W/CAT-MAIN-$s12/server/web01_local_frontend_server.mjs:$F/scripts/web01_local_frontend_server.mjs:rbind" \
    > "$ETC/crypto-operator-web.service.d/zz-main.conf"
  printf '%s\n' "[Service]" "Environment=OPERATOR_SCANNER_RADAR_PATH=/var/lib/cat-market-radar/radar.json" \
    "Environment=OPERATOR_MARKET_CANDLES_DIR=/run/cat-market-radar/bougies" "Environment=OPERATOR_MARKET_CONTEXT_PATH=/var/lib/cat-market-radar/contexte/contexte.json" \
    "Environment=OPERATOR_MARKET_TAPE_DIR=/var/lib/cat-market-tape" "Environment=OPERATOR_MARKET_TAPE_LIVE_DIR=/run/cat-market-tape" \
    > "$ETC/crypto-operator-api.service.d/42-market-radar.conf"
  for d in host-capacity mdl-paper meo-depth meo-observatory storage-history; do install -d -o "$ACCOUNT" -g "$ACCOUNT" -m 0755 "/var/lib/cat-$d"; done
  install -d -o "$ACCOUNT" -g "$ACCOUNT" -m 0700 /var/lib/cat-paper-balance
  install -d -o cat-scanner-svc -g cat-scanner-svc -m 0750 /var/lib/cat-scanner /var/lib/cat-scanner/live-store
  install -d -o cat-scanner-svc -g cat-scanner-svc -m 0755 /var/lib/cat-storage-inventory
  install -d -o cat-scanner-universe -g cat-scanner-universe -m 0755 /var/lib/cat-scanner-universe /var/lib/cat-scanner-universe/runs /var/lib/cat-meo-overview
  install -d -o cat-meo -g cat-meo -m 0755 /srv/cat-meo /srv/cat-meo/live
  install -d -m 0755 /srv/cat-obs /etc/cat-meo
  install -d -o cat-obs-ro -g cat-obs-read -m 0750 /srv/cat-obs/reports
  install -d -o cat-obs-ro -g cat-obs-read -m 2750 /srv/cat-obs/reports/runs /srv/cat-obs/reports/locks
  # Même contrôle que deploy/operator_meo/install.sh : le code de capture doit être celui qui a été qualifié.
  local digest; digest=$(cd /opt/cat-meo/current && runuser -u cat-meo -- /usr/bin/python3 -B -s -E -m observability.radar_composite.kraken_trade_pilot code-sha256)
  [[ $digest == 194fcaeaeb096c0c99c3d2a63115f4b7be9dda88f858e7309346595fba279004 ]] || fail "Code de capture Kraken différent du code qualifié."
  printf 'CODE_SHA256=%s\nMEO_BOOK=1\n' "$digest" > /etc/cat-meo/meo-btc.env
  for d in mdl-paper-tick.sh mdl-factory.sh mdl-archive-states.sh; do install -o "$ACCOUNT" -g "$ACCOUNT" -m 0755 "$G/mdl_paper/$d" "$MDL/"; done

  # Le reste du script attend ces fichiers, comme s'ils venaient de l'archive.
  install -d "$meta"
  printf '%s\n' cat-host-capacity.timer cat-market-radar.timer cat-market-tape.service cat-mdl-archive-states.timer cat-mdl-factory.timer \
    cat-mdl-paper-tick.timer cat-meo-btc.service cat-meo-live.service cat-meo-observatory.service cat-meo-observatory-report.timer \
    cat-meo-overview.timer cat-meo-perp-depth.service cat-scanner-universe.timer cat-storage-refresh.timer \
    crypto-operator-api.service crypto-operator-web.service crypto-operator-web.socket > "$meta/actives"
  # L'ancienne machine s'arrête à MDL-PAPER-04.
  echo TICK_EPOCH=MDL-PAPER-04 > "$meta/tick.env"
  echo "CAT-MAIN-$s12-api" > "$meta/version"
  cp "$G/vm_transfer/routes-neuve" "$meta/routes"
  mapfile -t actives < "$meta/actives"
  systemctl stop "${actives[@]}" 2> /dev/null || true
}

depuis_archive() {
[[ -f $ARC ]] || fail "Archive absente : lancer d'abord « recevoir »."
( cd "$IN" && sha256sum --quiet -c transfert-cat.tar.gz.sha256 ) || fail "Archive abîmée."
tar -xzf "$ARC" -C "$work" transfert
self=$(curl -sf -m 5 -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/instance/id) || fail "Identité de cette VM illisible."
[[ -n $self && $self != "$(cat "$meta/ancienne-vm")" ]] || fail "C'est l'ancienne VM. Rien n'a été fait."
name=$(ts_name)
old=$(cat "$meta/ancien-nom")
[[ -n $name && $name != "$old" ]] || fail "Tailscale pas prêt : lancer d'abord « acces »."
install -d -m 0755 "$MARK"

echo "1/6 comptes"
while read -r g; do getent group "$g" > /dev/null || groupadd --system "$g"; done < "$meta/groupes"
while IFS=: read -r u g home shell more; do
  if ! id "$u" > /dev/null 2>&1; then
    getent group "$g" > /dev/null || groupadd "$g"
    if [[ $u == "$ACCOUNT" ]]; then useradd --create-home --home-dir "$home" --shell "$shell" --gid "$g" "$u"; chmod 0750 "$home"
    else useradd --system --no-create-home --home-dir "$home" --shell "$shell" --gid "$g" "$u"; fi
  fi
  [[ -z $more ]] || usermod -aG "$more" "$u"
done < "$meta/comptes"

echo "2/6 code et réglages"
mapfile -t actives < "$meta/actives"
systemctl stop "${actives[@]}" 2> /dev/null || true
tar -xzpf "$ARC" -C / --exclude=transfert
# Les dossiers intermédiaires créés par tar appartiennent à root : ceux du compte lui reviennent.
for d in "/home/$ACCOUNT/crypto-install" "/home/$ACCOUNT/crypto-install/releases" "/home/$ACCOUNT/crypto-install/python" \
         "$MDL" "$MDL/src" /home/$ACCOUNT/*/; do [[ ! -d $d ]] || chown "$ACCOUNT:$ACCOUNT" "$d"; done
grep -rlF -- "$old" "$ETC"/cat-* "$ETC"/crypto-* /etc/cat-* 2> /dev/null | while read -r f; do sed -i "s/${old//./\\.}/$name/g" "$f"; done || true
! grep -rqF -- "$old" "$ETC"/cat-* "$ETC"/crypto-* /etc/cat-* || fail "L'ancienne adresse reste dans un réglage."

echo "3/6 dossiers de données vides"
tar -xpf "$meta/dossiers.tar" -C / --no-overwrite-dir --skip-old-files 2> /dev/null || tar -xpf "$meta/dossiers.tar" -C /
}

if [[ $1 == neuve ]]; then depuis_github; else depuis_archive; fi
install -d -o "$ACCOUNT" -g "$ACCOUNT" -m 0755 "$MDL/paper" "$MDL/archive" "$MDL/datasets" "$MDL/runs" "$MDL/src"
src=$MDL/src/${ENGINE_SHA:0:12}
if [[ $(runuser -u "$ACCOUNT" -- git -C "$src" rev-parse HEAD 2> /dev/null) != "$ENGINE_SHA" ]]; then
  rm -rf -- "${src:?}"
  runuser -u "$ACCOUNT" -- git clone --quiet --no-checkout https://github.com/3a7i3/crypto-ia-terminal.git "$src"
  runuser -u "$ACCOUNT" -- git -C "$src" fetch --quiet origin "$ENGINE_SHA"
  runuser -u "$ACCOUNT" -- git -C "$src" -c advice.detachedHead=false checkout --quiet "$ENGINE_SHA"
fi
# Nouvelle époque PAPER : jamais le même nom que l'ancienne machine, pour ne pas confondre leurs registres.
# shellcheck source=/dev/null
. "$meta/tick.env"
epoch=$(printf 'MDL-PAPER-%02d' $(( 10#${TICK_EPOCH##*-} + 1 )))
printf 'TICK_SHA=%s\nTICK_EPOCH=%s\n' "$ENGINE_SHA" "$epoch" > "$MDL/tick.env"; chown "$ACCOUNT:$ACCOUNT" "$MDL/tick.env"
install -d -m 0755 /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=1G\n' > /etc/systemd/journald.conf.d/50-cat.conf
systemctl restart systemd-journald

echo "4/6 démarrage des collecteurs"
systemctl daemon-reload
later=(cat-mdl-paper-tick.timer crypto-operator-api.service crypto-operator-web.socket crypto-operator-web.service)
now=(); for u in "${actives[@]}"; do [[ " ${later[*]} " == *" $u "* ]] || now+=("$u"); done
systemctl enable -q "${now[@]}"
# La vue du marché part de l'univers des paires, qui n'est sinon relevé que tous les quarts d'heure.
systemctl start cat-scanner-universe.service || echo "  univers des paires incomplet pour l'instant, nouvel essai automatique dans le quart d'heure"
systemctl start --no-block "${now[@]}"
overview=/var/lib/cat-meo-overview/overview.json
for _ in $(seq 1 60); do [[ -s $overview ]] && break; sleep 5; done
[[ -s $overview ]] || { journalctl -u cat-meo-overview -n 10 --no-pager -o cat >&2; fail "Pas encore d'observation du marché après 5 minutes. Relancer « machine » plus tard."; }

echo "5/6 application"
systemctl enable -q crypto-operator-api.service crypto-operator-web.socket crypto-operator-web.service
systemctl start crypto-operator-api.service || { journalctl -u crypto-operator-api -n 15 --no-pager -o cat >&2; fail "L'API ne démarre pas."; }
systemctl start crypto-operator-web.socket crypto-operator-web.service || { journalctl -u crypto-operator-web -n 15 --no-pager -o cat >&2; fail "L'interface ne démarre pas."; }
install -m 0644 "$meta/routes" "$meta/actives" "$meta/version" "$MARK/"
# « neuve » laisse Tailscale à « adresse » : le compte connecté peut ne pas être le bon.
name=; [[ $1 == neuve ]] || { name=$(ts_name); publish; }

echo "6/6 Pilote PAPER $epoch"
# Sans tableau de stratégies, le moteur les autoriserait toutes : la fabrique passe donc avant le premier tick.
pilote
printf '%s\n' "$epoch" > "$MARK/epoch"; date -u +%FT%TZ > "$MARK/installe"
echo "MACHINE-INSTALLEE, époque $epoch. La fabrique de stratégies travaille environ 30 minutes avant le premier calcul PAPER."
[[ -n $name ]] && echo "Nouvelle adresse de l'app : https://$name" || echo "Dernière étape, l'adresse de l'app : sudo bash installer.sh adresse"
echo "Contrôle dans 10 minutes, puis dans 2 heures : sudo bash controler.sh"
