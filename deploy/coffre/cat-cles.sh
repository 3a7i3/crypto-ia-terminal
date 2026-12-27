#!/usr/bin/env bash
# Coffre des clés de CAT. Une clé se colle ici, sur la machine ; elle ne s'affiche jamais.
#   sudo cat-cles                      état de chaque clé
#   sudo cat-cles ajouter coinalyze    demande la clé, l'essaie, la range, relance le service qui l'utilise
#   sudo cat-cles retirer coinalyze    efface la clé de la machine
# Une clé de démo ou de compte réel n'est pas acceptée : aucune n'est inscrite au registre.
set -Eeuo pipefail
fail() { printf 'ARRÊT — %s\n' "$*" >&2; exit 1; }
usage="Usage : sudo cat-cles | sudo cat-cles ajouter coinalyze | sudo cat-cles retirer coinalyze"
[[ $EUID == 0 ]] || fail "Lancer avec sudo."
here=$(cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")" && pwd)
publish() { systemctl start cat-coffre.service || echo "État non publié : systemctl status cat-coffre" >&2; }
show() {
  /usr/bin/python3 -I - /run/cat-coffre/etat.json <<'PY'
import json, sys, time
names = {"ABSENT": "aucune clé", "PRESENT": "clé rangée, lisible par root seul", "UNSAFE": "DROITS TROP LARGES : retirer cette clé et la remplacer"}
for key in json.load(open(sys.argv[1]))["keys"]:
    read = f", lue il y a {max(0, int(time.time() - key['read_ms'] / 1000)) // 60} min" if key["read_ms"] else ""
    print(f"{key['label']} : {names[key['state']]}{read}")
PY
}
case "${1:-etat} ${2:-}" in
  "etat ") [[ $# -le 1 ]] || fail "$usage"; publish; show ;;
  "ajouter coinalyze"|"retirer coinalyze")
    [[ $# == 2 ]] || fail "Ne jamais écrire une clé dans la commande. $usage"
    trap publish EXIT
    if [[ $1 == ajouter ]]; then bash "$here/cle-coinalyze.sh"; else bash "$here/cle-coinalyze.sh" --retirer
      echo "Pense à supprimer aussi cette clé sur le site de Coinalyze."; fi ;;
  *) fail "$usage" ;;
esac
