# RADAR-OPT-01 : protocole V2, figé avant toute modification fonctionnelle

Écrit le 2026-12-31T19:58:41Z. Aucun code de R2 ou R3 n'existait à cette heure. Les seuils ne changeront pas après observation. Portée : L1 à L4.

## 1. Variantes

| Nom | Départ | Contenu | Branche |
|---|---|---|---|
| R0 | 0e8a490a2017908bfcaf3f7203bf762f02e5354e | version actuelle de référence | (inchangée) |
| R1 | 1bc44bae1db34efb90faf035b2d7df66c5b7da1d | PR #768, non modifiée | (inchangée) |
| R2 | R0 | calcul incrémental seul | perf/radar-opt-01-r2 |
| R3 | R1 | calcul incrémental et PR #768 | perf/radar-opt-01-r3 |

L'option est **éteinte par défaut** ; R2 et R3 sont mesurées option allumée, contrôle tournant de quatre instruments compris.

## 2. Équivalence (bloquant : zéro différence)

Comparés à R0, pour les mêmes réponses, la même heure et le même départ : tous les fichiers publiés octet pour octet, le résumé affiché, les
erreurs, le code de sortie, la liste des URL demandées (chemin, paramètres, plages), et leur ordre par exchange pour un seul lecteur. L'ordre entre
fils n'est pas déterministe chez R0 ; il est comparé avec un lecteur unique dans les simulations.

Les fichiers internes (index, curseur, diagnostic, preuves) sont listés à part et exclus de la comparaison métier.

Essais : 32 passes réelles enchaînées ; les sept cas construits ; simulation d'au moins 26 h minute par minute ; frontières sur l'univers complet ;
interruptions à chaque étape ; index altérés ; comparaison intégrale de tous les instruments. Une divergence corrigée par le contrôle tournant compte
comme divergence.

## 3. Mesure de performance

- Processus neuf par essai, un processeur réservé, horloge simulée, aucune attente réseau. Aucun essai sur cat-workers01.
- Bloc = la même entrée pour R0, R1, R2, R3. Quatre ordres (carré équilibré : chaque version occupe chaque place et suit chaque autre une fois),
  en nombre égal, mélangés avec une graine fixée. Échauffement : un essai par version et par processeur, jamais enregistré.
- Aucun essai enregistré n'est écarté. Nombre de blocs fixé ici, sans prolongation.
- Passes de performance sans sonde ; phases et comptes dans des campagnes séparées.

| Situation | Entrées | Blocs | Graine |
|---|---|---:|---:|
| Ordinaire (principale) | 29 passes réelles | 116 | 501 |
| Quart d'heure | passes 4 et 18 | 48 | 502 |
| Démarrage à froid, bougies absentes | 4 heures de départ | 96 | 503 |
| Repli complet, tous les index invalides | 4 passes | 96 | 504 |
| Construction initiale, fichiers présents sans index | 4 passes | 16 | 505 |
| Reprises, corrections, trous, fichiers abîmés | 7 cas | 56 | 506 |
| Contrôle tournant éteint, pour isoler son coût | 4 passes | 16 | 507 |

**Statistique** : logarithme du rapport de CPU dans chaque bloc ; moyenne par entrée. Avec plus de cinq entrées, l'intervalle à 95 % rééchantillonne les
entrées ; sinon il rééchantillonne les blocs dans chaque entrée et ne vaut que pour ces entrées. 10 000 tirages, graine 1, bornes bilatérales.

## 4. Critères figés

| # | Critère | Règle |
|---|---|---|
| C1 | Équivalence | 0 différence |
| C2 | Appels réseau | 0 différence |
| C3 | Corruption, donnée partielle, faux succès | 0 |
| C4 | Contrôles | aucun retiré ; reprise d'un contrôle seulement selon le contrat, § 3 |
| C5 | Mémoire, R2 et R3 face à R0 | borne haute de l'écart moyen du pic, plus tous les fichiers internes en mémoire vive, au plus **10 Mo** (ordinaire, quart d'heure, froid, repli : chacun) |
| C6 | Démarrage à froid, R2 et R3 face à R0 | borne haute de l'écart de CPU au plus **+5 %** |
| C7 | Repli complet, R2 et R3 face à R0 | borne haute de l'écart de CPU au plus **+5 %** |
| C8 | Gain ordinaire, R3 face à R1 | borne basse de la baisse de CPU au moins **30 %** |
| C9 | Quart d'heure, R2 face à R0 et R3 face à R1 | borne haute de l'écart de CPU au plus **+5 %** |

Un seuil dont l'intervalle ne permet pas de conclure est **non démontré**, donc non tenu.

**Choix entre R2 et R3** : R2 est préférée si elle tient C1 à C7 et C9, si sa baisse face à R1 a aussi une borne basse d'au moins 30 %, et si le CPU
ordinaire de R3 n'est pas plus bas que le sien de plus de 5 % (borne haute de l'avantage de R3). Sinon R3 si elle tient tout. Sinon R1 seule.

## 5. Arrêt

Une différence trouvée pendant le développement est corrigée et **déclarée** dans les essais, avec sa cause. Une différence pendant la campagne finale
donne FAIL à la campagne ; elle n'est pas effacée par une relance.
