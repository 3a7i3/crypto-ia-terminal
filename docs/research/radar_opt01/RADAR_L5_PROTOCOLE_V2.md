# RADAR-OPT-01 : protocole de la capture L5, version 2

**Proposé. Aucune capture réelle n'a eu lieu.** Écrit et enregistré avant le code du vérificateur, sans aucune observation réelle. Les seuils nouveaux se
figent à l'accord de GPT et Mathieu, avant la première capture. Le protocole V1 reste valable ; ce texte le complète et ne desserre aucun de ses seuils.
R3.1.1 remplace R3 dans le rejeu.

## 1. Pourquoi

Le vérificateur de la V1 rend OK pour deux lignes vides séparées de deux heures. Il contrôlait la chaîne d'empreintes, pas la surveillance.

## 2. Deux questions séparées

- **Surveillance** : a-t-on regardé chaque fichier, au bon rythme, pendant toute la durée ?
- **Matière** : y a-t-il de quoi comparer ?

Un marché immobile laisse la surveillance prouvée et la matière insuffisante : ce n'est pas une panne. OK exige les deux. Le vérificateur ne rend que OK (code
0) ou NON_CONCLUANT (code 3) ; il ne sait pas dire si R3.1.1 est juste.

## 3. Ce que la capture écrit en plus

- Début : format, durée prévue, rythme.
- Chaque ligne : horloge murale et horloge monotone.
- Chaque tour, même sans changement : son numéro, le **nombre de fichiers vus sur le disque**, une **empreinte de l'état entier** (chaque actif et son empreinte), les
  fichiers vus mais non lus, le processeur et la mémoire utilisés.
- Les actifs classés par la production, lus dans `radar.json` quand il change : c'est l'univers attendu.
- Chaque disparition, avec l'âge du fichier.
- Si un actif classé n'a pas de fichier au premier tour, la capture s'arrête tout de suite : état initial incomplet, à relancer par une personne.

Un fichier **inchangé** est compté dans le tour et dans l'empreinte d'état. Un fichier **non observé** est nommé, ou rend l'empreinte fausse.

## 4. Seuils

| # | Sujet | Règle | Origine |
|---|---|---|---|
| S1 | Durée | 26 h, à un tour près, entre le premier et le dernier tour, sur les **deux** horloges | durée du V1 § 3 ; tolérance nouvelle |
| S2 | Horloges | toujours croissantes d'un tour à l'autre ; écart entre les deux de 5 s au plus par tour | nouveau |
| S3 | Rythme | tours numérotés sans manque ; au moins 95 % du nombre prévu | nouveau |
| S4 | Trou isolé | au plus 120 s entre deux tours | nouveau, plus strict que les 10 min du V1 § 5 |
| S5 | Trous cumulés | intervalles de plus de 60 s : au plus 1 % de la durée | nouveau ; 1 % repris de L1 |
| S6 | Actif non observé | au plus 120 s pour chaque actif présent | nouveau, égal à S4 |
| S7 | État initial | tous les fichiers du disque et tous les actifs classés, en copie entière, au moins un actif | nouveau |
| S8 | Univers | les actifs classés ont un fichier pendant au moins 99 % du temps cumulé | nouveau ; 99 % repris de L1 |
| S9 | Disparition | actif sorti du classement et fichier vieux de plus de deux heures, la règle de la production | règle du Radar |
| S10 | Reconstruction | tous les fichiers relus, empreinte juste ; état égal à celui de chaque tour ; aucune ligne abîmée | L6 |
| S11 | Fin | motif « durée », et seulement si S1 tient ; nombre de tours annoncé égal au nombre lu ; rien après la fin | L6 |
| S12 | Ressources | 2 % d'un cœur sur 10 min, 200 Mo, recalculés par le vérificateur | L7, inchangé |
| M1 | Versions | au moins 99 % et au plus 101 % des publications comptées dans le journal systemd du Radar, donné par `--published` | L1 ; plafond nouveau |
| M2 | Événements | au moins une entrée, une sortie et un changement d'exchange de référence | V1 § 3 |

60 s est la durée de vie normale d'une version : au-delà, on a pu en manquer une. 120 s représente deux versions.
Minuit UTC, la nuit entière et 96 quarts d'heure sont forcément dans 26 h sans trou : S1 et S4 suffisent.
Sans `--published`, jamais OK.

## 5. Ce que le vérificateur ne prouve pas

- La chaîne protège des pannes, pas d'une personne qui referait toute la capture.
- « Inchangé » repose sur la date, la taille et le numéro du fichier, relus à chaque tour. Une copie entière toutes les deux heures le confirme.
- Deux versions publiées en moins de 20 s se confondent. Une passe dure plus de 52 s ; M1 le verrait.
- Un arrêt de l'outil, quel qu'il soit, rend la période NON CONCLUANTE. Rien n'est complété.
