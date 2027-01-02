# Mission en cours : clôturer la V3

Mis à jour le 2 janvier 2027, 06:15 UTC. Ce fichier dit où reprendre. Il n'autorise aucune fusion, installation ni
changement de PAPER : chaque étape demande un accord distinct de Mathieu, seul signataire des verdicts.

Priorités : [#568](https://github.com/3a7i3/crypto-ia-terminal/issues/568), `ACTIVE_CANONICAL` depuis le 11 novembre 2026.
Plan d'architecture : [#690](https://github.com/3a7i3/crypto-ia-terminal/issues/690).
Règles : [CLAUDE.md](CLAUDE.md). Lire aussi [docs/DEVELOPER_ENTRYPOINT.md](docs/DEVELOPER_ENTRYPOINT.md).

## Fusionné et installé sont deux choses

Machine : `cat-workers01`. Versions lues le 2 janvier à 06:06 UTC ; les relire avant d'agir.

| Partie | Installée | À installer |
| --- | --- | --- |
| Écran et API (Accueil V3, Market Pulse, Dérivés) | `56008dfb8cf9` (#774, avec #770 et l'écran de #772) | rien |
| Collecteur des transactions | `9d4be70a24cf` (#766, A1) | #769, fusionnée |
| Radar du marché | `0924a1bed318` | #768, fusionnée |
| Publicateur du Suivi des essais | version d'avant #772 | partie serveur de #772, script à adapter |
| Collecteur des carnets | `45797b5f2db4` | correction F01, avec #765 |

## Ordre décidé

1. Bilan A1, après la fin du relevé à 18:32 UTC : un verdict de conformité, un verdict d'attribution. L'installation de
   l'Accueil et du Marché à 05:54 UTC y est notée comme facteur de confusion.
2. Publicateur du Suivi des essais, installation séparée avec son retour arrière, avant le 4 janvier à 00:00 UTC.
3. #769, puis 24 heures de mesure.
4. #768, puis 24 heures : critères figés dans [deploy/market_radar/pr768](deploy/market_radar/pr768/CRITERES_PR768.md).
5. `MALLOC_ARENA_MAX=2` sur le collecteur, mesuré seul.
6. Décision sur #765, suspendue jusque-là.

## PR

| PR | État |
| --- | --- |
| #765 | F01 à F08 et laboratoire ; suspendue, mémoire en contre-revue |
| #753, #754, #759 à #764 | contenues dans #765 ; à fermer après sa fusion, avec accord |
| #698, #767 | gardées sans fusion, en conflit avec main |
| #695 | fermée le 2 janvier sans fusion, remplacée par l'Accueil V3 ; branche gardée |
| #775 | suite de l'Accueil : publicateur sans relecture des archives, Market Pulse dans la fraîcheur ; brouillon |

## Essais sans verdict

- A1 : relevé en cours. J+8 : contrôle le 4 janvier à 00:00 UTC.
- MICRO-01B : coupé à 22 heures sur 24, non concluant. HIST-08 : fini, rapport à écrire.
- HIST-07 : surveillance continue.
- F01 à F08 : 62 mesures, aucune qualifiée.

Un essai terminé n'est pas un essai validé.

## Ce qui n'est pas ouvert

Aucun nouveau chantier de stratégie ou d'agent, aucune nouvelle fonction graphique. PAPER continue sans changement.
Ni TESTNET, ni LIVE, ni écriture sur un exchange. La collecte adaptative (ADM-09) n'est pas approuvée.

## Historique

Les versions précédentes de ce fichier (lot 2 du 4 novembre, DOC-CANON-03 du 12 octobre, certifications L0 à L3) restent
[dans l'historique](https://github.com/3a7i3/crypto-ia-terminal/blob/48f0b10a93b2835691fe689a86aa70134893f521/CURRENT_TASK.md).
