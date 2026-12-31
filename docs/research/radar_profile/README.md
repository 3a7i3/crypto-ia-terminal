# RADAR-PROFILE-01 : mesurer le coût d'une passe du Scanner Radar

Instrument de mesure, éteint par défaut. Il n'est pas activé dans `deploy/market_radar/cat-market-radar.service`.

## Journal `market-radar-profile/1`

`python -m observability.scanner_radar.collect … --profile FICHIER.jsonl` ajoute une ligne JSON par passe.

- `stages` : étapes successives. `wall_time_ns` et `process_cpu_time_ns` se comparent directement à la passe entière. Une étape non
  exécutée garde `call_count: 0` et des durées `null`.
- `operations` : travail fait dans les fils, en colonnes (`columns`, `rows` ; `profiling.operations(ligne)` les rend lisibles), par étape,
  exchange et catégorie. `thread_cpu_time_ns` exclut les opérations imbriquées. `wall_time_ns` est **cumulé sur les fils** et contient
  l'attente du verrou de Python : il peut dépasser la durée de la passe et ne sert pas à chercher la latence. `process_cpu_time_ns` y est
  `null` : ce compteur additionnerait le travail des autres fils.
- `timing` : heure prévue, départ réel, publication, fin, rendez-vous manqués. `planned_utc` est déduit de la cadence livrée
  (seconde 20 de chaque minute) ; systemd 249 ne transmet pas l'heure du déclenchement.
- `kernel` : périodes freinées par la limite de CPU et pression CPU du service, lues dans son groupe de contrôle ; `null` si illisibles.
- `status` : `OK`, `DEGRADED` (publié, avec une panne), `FAILED` (rien publié), `ERROR`, `INTERRUPTED`, `SKIPPED` (passe déjà en cours),
  `REFUSED` (destination invalide). Une passe tuée par le système est déclarée `INTERRUPTED` par la passe suivante, grâce à la marque
  `.FICHIER.jsonl.encours`.
- Environ 13 Ko par passe, 22 au quart d'heure, soit 18 Mo par jour. À 64 Mo, l'écriture s'arrête et le dit sur la sortie d'erreur ; rien n'est effacé.
- Jamais d'adresse, de réponse, de message d'erreur ni de nom de crypto.

## Banc hors machine

`tools/radar_profile_bench.py` rejoue 32 passes réelles enregistrées le 2026-12-29 entre 14:25Z et 14:59Z (réponses publiques des six
exchanges, archive `radar_passes.tar.xz`, SHA-256 `5858790fc96482fc4282963d9c035e5c2e27bb57738f18676670fa99e875c31d`, gardée hors du dépôt).
Aucun exchange n'est appelé. Les tests de l'intégration continue n'en ont pas besoin.

## Refaire les mesures de la contre-revue et tous les tableaux

Aucun outil ne contient de chemin local : cache, dossiers des versions et résultats sont des arguments. Aucun exchange n'est appelé.

```bash
# 1. surcoût de la mesure : blocs appariés, ordre tiré au sort
python tools/radar_profile_overhead.py CACHE TRAVAIL RESULTATS/surcout/directe.jsonl --arms off,on --blocks 50 --seed 101
python tools/radar_profile_overhead.py CACHE TRAVAIL2 RESULTATS/surcout/amplifiee.jsonl --arms off,x10,x20 --blocks 18 --seed 202
# 2. cas de reprise et de panne, puis comparaison des versions
python tools/radar_variant_bench.py scenarios CACHE CAS --code DOSSIER_R0
python tools/radar_variant_campaign.py CACHE CAS TRAVAIL3 RESULTATS/variantes/temps.jsonl --code R0=DOSSIER_R0 --code R1=DOSSIER_R1
#    puis --probe phases vers phases.jsonl et --probe counts vers comptes.jsonl
# 3. tous les tableaux, depuis les seuls résultats bruts
python tools/radar_profile_report.py RESULTATS TABLEAUX
```

Les temps d'une passe sondée (`phases`, `counts`) ne servent jamais au CPU total. `R1` est comparée sans être modifiée : les sondes
entourent ses fonctions depuis l'extérieur.
