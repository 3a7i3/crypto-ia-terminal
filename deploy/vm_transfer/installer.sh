#!/usr/bin/env bash
# VM-TRANSFER-01, sur la NOUVELLE VM — installe la machine depuis l'archive de exporter.sh, avec des données neuves.
#   sudo bash installer.sh acces                 installe Tailscale et donne le lien de connexion
#   sudo bash installer.sh recevoir              reçoit l'archive envoyée par l'ancienne VM
#   sudo bash installer.sh machine               installe et démarre la machine (peut être relancé après un échec)
# Refuse de tourner sur l'ancienne VM. Retour arrière : supprimer la nouvelle VM, l'ancienne n'est jamais touchée.
set -Eeuo pipefail
umask 022
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $(hostname -s) == cat-operators ]] || fail "La nouvelle VM doit s'appeler cat-operators."
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
MARK=/etc/cat-vm-transfer; IN=/var/tmp/cat-transfert; ARC=$IN/transfert-cat.tar.gz
# Moteur PAPER : version corrigée qui ne relit plus toute l'archive à chaque heure (PR #724).
ENGINE_SHA=6f1a08d60eb986e086f25d9d8ddcb1491ca800c4
ACCOUNT=lecanada26; MDL=/home/$ACCOUNT/mdl; ETC=/etc/systemd/system
[[ -e $MARK || ! -d /opt/cat-app ]] || fail "Une machine CAT est déjà installée ici : ce n'est pas la nouvelle VM."
[[ $(. /etc/os-release; echo "$VERSION_ID") == 22.04 ]] || fail "Ubuntu 22.04 requis (Python 3.10)."

case ${1:-} in
acces)
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq && apt-get install -y -qq curl git ca-certificates > /dev/null
  command -v tailscale > /dev/null || { curl -fsSL https://tailscale.com/install.sh -o /root/tailscale-install.sh; sh /root/tailscale-install.sh > /dev/null; }
  echo "Ouvre le lien ci-dessous et connecte-toi avec le même compte Tailscale que ton téléphone."
  tailscale up --hostname=cat-operators-2
  echo "ACCES-OK $(tailscale ip -4)"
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
machine) ;;
*) fail "Usage : sudo bash installer.sh acces | recevoir | machine" ;;
esac

[[ -f $ARC ]] || fail "Archive absente : lancer d'abord « recevoir »."
( cd "$IN" && sha256sum --quiet -c transfert-cat.tar.gz.sha256 ) || fail "Archive abîmée."
work=$(mktemp -d); trap 'rm -rf -- "${work:?}"' EXIT
tar -xzf "$ARC" -C "$work" transfert; meta=$work/transfert
self=$(curl -sf -m 5 -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/instance/id) || fail "Identité de cette VM illisible."
[[ -n $self && $self != "$(cat "$meta/ancienne-vm")" ]] || fail "C'est l'ancienne VM. Rien n'a été fait."
name=$(tailscale status --json | /usr/bin/python3 -I -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')
old=$(cat "$meta/ancien-nom")
[[ $name == *.ts.net && $name != "$old" ]] || fail "Tailscale pas prêt : lancer d'abord « acces »."
[[ ! -e $MARK/installe ]] || fail "Déjà installée. Contrôle : sudo bash controler.sh"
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
tailscale serve --bg --https=443 unix:/run/cat-operator-web.sock > /dev/null
tailscale serve --bg --https=8443 http://127.0.0.1:18908 > /dev/null

echo "6/6 Pilote PAPER $epoch"
# Sans tableau de stratégies, le moteur les autoriserait toutes : la fabrique passe donc avant le premier tick.
cat > /usr/local/sbin/cat-transfert-pilote <<PILOTE
#!/bin/bash
set -euo pipefail
R=$MDL/paper/$epoch/roster.json
[[ -s \$R ]] || systemctl start cat-mdl-factory.service
[[ -s \$R ]] || { echo "Tableau de stratégies absent : le PAPER reste arrêté."; exit 1; }
systemctl enable --now cat-mdl-paper-tick.timer
echo PILOTE-PRET
PILOTE
chmod 0755 /usr/local/sbin/cat-transfert-pilote
systemctl reset-failed cat-transfert-pilote.service 2> /dev/null || true
systemctl is-active --quiet cat-transfert-pilote.service || systemd-run --quiet --unit=cat-transfert-pilote --property=Type=oneshot --no-block /usr/local/sbin/cat-transfert-pilote
install -m 0644 "$meta/routes" "$meta/actives" "$meta/version" "$MARK/"
printf '%s\n' "$epoch" > "$MARK/epoch"; date -u +%FT%TZ > "$MARK/installe"
echo "MACHINE-INSTALLEE, époque $epoch. La fabrique de stratégies travaille environ 30 minutes avant le premier calcul PAPER."
echo "Nouvelle adresse de l'app : https://$name"
echo "Contrôle dans 10 minutes, puis dans 2 heures : sudo bash controler.sh"
