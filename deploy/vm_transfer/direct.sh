#!/usr/bin/env bash
# VM-TRANSFER-01 — envoi direct de l'archive entre les deux VM par SSH, sans Tailscale ni téléphone.
#   sudo bash direct.sh recevoir   nouvelle VM : affiche un code court, attend l'archive, puis installe la machine
#   sudo bash direct.sh envoyer    ancienne VM : demande ce code et envoie l'archive
# Le code sert une seule fois : il donne la clé SSH d'un compte provisoire qui ne peut que déposer un fichier,
# et il chiffre l'archive. Le compte est supprimé dès la réception.
set -Eeuo pipefail
umask 077
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
[[ $(hostname -s) == cat-operators ]] || fail "VM différente de cat-operators."
BOX=/var/lib/cat-depot; IN=/var/tmp/cat-transfert; HOMEDIR=/home/lecanada26
work=$(mktemp -d); trap 'rm -rf -- "${work:?}"' EXIT

# Clé SSH ed25519 calculée à partir du code : les deux VM obtiennent la même sans se l'envoyer.
key() { # code -> $work/id et $work/id.pub
  CODE=$1 /usr/bin/python3 -I - "$work" <<'PY'
import base64, hashlib, os, struct, subprocess, sys
seed = hashlib.scrypt(os.environ["CODE"].encode(), salt=b"cat-vm-transfer-ssh", n=2**14, r=8, p=1, dklen=32)
der = bytes.fromhex("302e020100300506032b657004220420") + seed
pub = subprocess.run(["openssl", "pkey", "-inform", "DER", "-pubout", "-outform", "DER"],
                     input=der, capture_output=True, check=True).stdout[-32:]
s = lambda b: struct.pack(">I", len(b)) + b
blob = s(b"ssh-ed25519") + s(pub)
priv = b"\x00" * 8 + blob + s(seed + pub) + s(b"cat")
priv += bytes(range(1, 1 + (-len(priv)) % 8))
raw = b"openssh-key-v1\0" + s(b"none") + s(b"none") + s(b"") + struct.pack(">I", 1) + s(blob) + s(priv)
b64 = base64.b64encode(raw).decode()
lines = "\n".join(b64[i:i + 70] for i in range(0, len(b64), 70))
with open(sys.argv[1] + "/id", "w") as f:
    f.write("-----BEGIN OPENSSH PRIVATE KEY-----\n" + lines + "\n-----END OPENSSH PRIVATE KEY-----\n")
with open(sys.argv[1] + "/id.pub", "w") as f:
    f.write("ssh-ed25519 " + base64.b64encode(blob).decode() + "\n")
PY
}
crypt() { CODE=$code openssl enc "$@" -aes-256-ctr -pbkdf2 -iter 200000 -md sha256 -pass env:CODE; }

case ${1:-} in
recevoir)
  [[ ! -d /opt/cat-app || -e /etc/cat-vm-transfer ]] || fail "Ceci est l'ANCIENNE VM. Colle cette commande dans la fenêtre lelapacifij@."
  [[ ! -e /etc/cat-vm-transfer/installe ]] || fail "La machine est déjà installée ici."
  [[ -f installer.sh ]] || fail "installer.sh absent de ce dossier."
  pkill -f 'tailscale file get' 2> /dev/null || true
  ip=$(curl -sf -m 5 -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/instance/network-interfaces/0/access-configs/0/external-ip) \
    || fail "Cette VM n'a pas d'adresse publique."
  # 80 bits, sans lettres ambiguës.
  code=$(/usr/bin/python3 -I -c 'import secrets; print("".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(17)))')
  key "$code"
  clean() { pkill -u cat-depot 2> /dev/null || true; userdel cat-depot 2> /dev/null || true; rm -rf -- /var/lib/cat-depot "${work:?}"; }
  trap clean EXIT
  userdel cat-depot 2> /dev/null || true
  rm -rf -- /var/lib/cat-depot
  useradd --system --no-create-home --home-dir "$BOX" --shell /bin/sh --password '*' cat-depot
  install -d -o cat-depot -g cat-depot -m 0700 "$BOX" "$BOX/.ssh"
  printf 'restrict,command="cat > %s/partiel && mv %s/partiel %s/archive" %s' "$BOX" "$BOX" "$BOX" "$(cat "$work/id.pub")" > "$BOX/.ssh/authorized_keys"
  chown cat-depot:cat-depot "$BOX/.ssh/authorized_keys"
  printf '\n\n   CODE A COPIER :   %s/%s\n\n' "$ip" "$code"
  echo "Laisse cette fenêtre ouverte. En attente de l'ancienne VM (une heure au plus)…"
  for _ in $(seq 1 1800); do [[ -f $BOX/archive ]] && break; sleep 2; done
  [[ -f $BOX/archive ]] || fail "Rien reçu en une heure. Recolle la même commande."
  install -d -m 0700 "$IN"
  crypt -d < "$BOX/archive" | tar -xf - -C "$IN" transfert-cat.tar.gz transfert-cat.tar.gz.sha256 || fail "Archive illisible : recolle la même commande."
  ( cd "$IN" && sha256sum --quiet -c transfert-cat.tar.gz.sha256 ) || fail "Archive incomplète : recolle la même commande."
  clean
  echo "RECEPTION-OK, installation de la machine…"
  bash installer.sh machine ;;
envoyer)
  [[ -d /opt/cat-app && ! -e /etc/cat-vm-transfer ]] || fail "Ceci est la NOUVELLE VM. Colle cette commande dans la fenêtre lecanada26@."
  cd "$HOMEDIR"
  sha256sum --quiet -c transfert-cat.tar.gz.sha256 || fail "Copie absente ou abîmée."
  read -r -p "Colle ici le CODE affiché par la nouvelle VM, puis Entrée : " line < /dev/tty
  line=$(tr -d '[:space:]' <<< "$line"); ip=${line%%/*}; code=${line##*/}
  [[ $ip =~ ^[0-9]+(\.[0-9]+){3}$ && $code =~ ^[a-z2-9]{17}$ ]] || fail "Code mal copié : il ressemble à 34.1.2.3/abcdefgh… Recolle la commande."
  key "$code"
  ssh=(ssh -i "$work/id" -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=15 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR)
  timeout 15 bash -c "exec 3<> /dev/tcp/$ip/22" 2> /dev/null || fail "La nouvelle VM ne répond pas sur le port 22. Envoie-moi cette capture."
  echo "Envoi de $(du -h transfert-cat.tar.gz | cut -f1), quelques minutes au plus…"
  # shellcheck disable=SC2029
  tar -cf - transfert-cat.tar.gz transfert-cat.tar.gz.sha256 | crypt -e | "${ssh[@]}" "cat-depot@$ip" depot || fail "Envoi refusé. Envoie-moi cette capture."
  echo "ENVOI-OK. Tout continue seul dans l'autre fenêtre." ;;
*) fail "Usage : sudo bash direct.sh recevoir | envoyer" ;;
esac
