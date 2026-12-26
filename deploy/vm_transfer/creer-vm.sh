#!/usr/bin/env bash
# VM-TRANSFER-01 — crée la nouvelle VM. À lancer dans Cloud Shell, avec le projet du nouveau compte sélectionné.
#   bash creer-vm.sh            montre ce qui sera créé, ne crée rien
#   bash creer-vm.sh --creer    crée la VM (payante dès cet instant)
# e2-standard-2 : 2 processeurs comme l'ancienne, 8 Go de mémoire au lieu de 16 (1,9 Go utilisés au relevé du 25/12).
set -euo pipefail
NAME=cat-operators; ZONE=us-central1-a; TYPE=e2-standard-2; DISK=50GB
project=$(gcloud config get-value project 2> /dev/null)
[[ -n $project && $project != "(unset)" ]] || { echo "ARRÊT — aucun projet sélectionné."; exit 1; }
echo "Projet $project : VM $NAME, $TYPE, disque $DISK, zone $ZONE, Ubuntu 22.04"
[[ ${1:-} == --creer ]] || { echo "Rien n'est créé. Pour créer : bash creer-vm.sh --creer"; exit 0; }
gcloud services enable compute.googleapis.com --quiet
if [[ -n $(gcloud compute instances list --filter="name=$NAME" --format='value(name)') ]]; then
  echo "ARRÊT — une VM $NAME existe déjà dans ce projet."; exit 1
fi
# Ni compte de service ni clé : la machine ne lit que des données publiques.
gcloud compute instances create "$NAME" --zone="$ZONE" --machine-type="$TYPE" \
  --image-family=ubuntu-2204-lts --image-project=ubuntu-os-cloud \
  --boot-disk-size="$DISK" --boot-disk-type=pd-balanced \
  --no-service-account --no-scopes --deletion-protection
echo "VM-CREEE. Ouvre maintenant sa fenêtre SSH depuis la page Instances de VM."
