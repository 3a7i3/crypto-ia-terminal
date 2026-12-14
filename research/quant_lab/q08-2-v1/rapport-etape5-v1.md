# CAT Q08.2 — Qualification des mesures de flux, étape 5 (captures existantes)

Rédigé le 2026-12-12 vers 15:30Z. Marché unique : Kraken BTC/USDT spot, carnet WS v2 en profondeur 10.
Ce rapport est une recherche. Il n'active rien, ne branche rien au Wallet et ne modifie ni PAPER ni la production.

## 1. Réponse courte à la question finale

> Dans quelles conditions de marché notre machine peut-elle reconstruire fidèlement les événements de liquidité, et dans quelles conditions doit-elle reconnaître qu'elle ne dispose plus d'une information suffisamment fiable ?

Les verdicts portent sur J2, soit 1 900 minutes et 140 tranches, avec des régimes calibrés sur J1 puis figés.

- **Transactions (C1).** Elles sont fidèles dans tous les régimes mesurés : 1 900 minutes sur 1 900, borne basse à 95 % de 99,84 %. Sur les 233 tranches, on compte 0 trou d'identifiant et 0 conflit de contenu.
- **Carnet synchronisé (C2).** Il est fidèle dans tous les régimes mesurés : 1 898 minutes sur 1 900, borne basse de 99,67 %. Les 13 451 565 mises à jour ont toutes un CRC32 valide, et aucune inversion native n'apparaît. Les 2 minutes en échec sont deux silences de transport de plus de 2 s, que la machine marque déjà inconnus.
- **Delta par côté (C4).** On ne relève aucune divergence avec le REST public : 188 523 fenêtres de 1 s, 37 521 de 5 s, 2 912 de 60 s et 396 de 300 s, écart de CVD maximal égal à 0. Le verdict reste DEGRADED pour une seule raison : 9 % des minutes ne sont pas vérifiables par construction (voir §5.4).
- **Carnet juste avant une transaction (C5).** Il est fidèle en marché calme ou normal (VERIFIED, bornes basses 99,2 % et 95,9 %). Il se dégrade dès que l'activité monte : forte activité 85 %, forte volatilité 88 %, profondeur dégradée 90 %, tous DEGRADED. En régime extrême, il tombe à 71 % sur 55 minutes, verdict UNKNOWN faute d'effectif. La cause dominante est un balayage qui atteint des niveaux absents du top 10 visible.
- **Disponibilité locale (C3).** Le P99 vaut 249 ms en calme et 323 ms en normal (VERIFIED). Il monte à 650–738 ms dans les régimes actifs, ce qui reste sous 2 s (DEGRADED).
- **Variations de liquidité (C6).** Elles sont décrites mais pas expliquées. La part du volume exécuté retrouvée dans une baisse visible au même instant passe de 100 % en calme à 80 % en extrême. La cause d'une baisse non exécutée (annulation ou modification) reste UNKNOWN dans tous les régimes, parce que le flux public ne la donne pas.

La machine doit dire qu'elle ne sait pas dans six cas :

1. un niveau exécuté n'était pas dans le top 10 visible avant le groupe ;
2. aucun message carnet ne porte le même horodatage natif µs que la transaction ;
3. le transport est silencieux depuis plus de 2 s, ou la session est coupée ;
4. avant le premier snapshot, et après la fin de capture ;
5. pour le delta, toute minute qui n'est pas encadrée par deux transactions connues ;
6. toujours, pour attribuer une cause à une baisse non exécutée.

## 2. Données, code et empreintes

| Élément | Valeur |
|---|---|
| Copie opérateur | `~/q08-2-data/copie-20261212T115151Z/`, 767 tranches (233 couples carnet+trades) ; `MANIFEST.sha256` 06bb9068…adf3, `slices.txt` 9fc933f2…efc |
| Période des couples | 2026-12-10 00:14Z → 2026-12-12 11:18Z (le carnet brut n'est conservé que 2 jours) |
| REST public | 15 pages `/0/public/Trades` récupérées une seule fois (≥ 1,2 s entre pages), `pages.log` cdac1273…829ab |
| Code | branche `claude/project-thread-saakus`, commit 9de67f13bc14bf84a92c81164dc32fcd5ff066ec (PR #684, CI verte) |
| Rejeu | `run.py archive` sur la VM, nice 19, durée 2 h 18 min 55 s, RSS max 580 Mo, code retour 0, 233/233 QUALIFIED |
| Index des rapports par tranche | `~/q08-2-dev/9de67f13/archive/index.json` f42be203…51fb (un sha256 par rapport) |
| Calibration J1 (figée) | `~/q08-2-dev/9de67f13/matrix/calibration.json` 592a860d410fca00b715e01e4da3b55c5cf6b0af5772e6441c82df6e4b53f834 |
| Matrice J2 | `~/q08-2-dev/9de67f13/matrix/matrix.json` 6175cbf680ab9932d012af3a756b534334ef470910a86e23e6f27f30813d7a31 |

Les rapports par tranche (15 Mo) et la matrice restent sur la VM. Les chiffres de ce document en sont tirés tels quels.

## 3. Méthode (rappel du protocole v0.1, appliqué sans changement)

- **Unité statistique.** L'unité est la minute native complète. La première et la dernière minute de chaque tranche sont exclues comme partielles (466 minutes). Il reste 3 186 minutes.
- **Calibration causale.** J1 couvre les minutes avant 2026-12-11T00:14:39Z, soit 1 286 minutes. Les seuils P50/P90/P99 y sont calculés, figés et hachés, puis appliqués à J2 (1 900 minutes). Aucune distribution de J2 ne sert à classer J2.
- **Régimes.** Les étiquettes ne sont pas exclusives. Sur J2, 1 670 minutes portent 1 étiquette, 69 en portent 2, 39 en portent 3, 21 en portent 4, 7 en portent 5, et 94 n'en portent aucune.
- **Verdicts de taux** (C1, C2, C5). La borne est un Clopper-Pearson unilatéral à 95 %.
  - VERIFIED si la borne basse est ≥ 95 %.
  - DEGRADED si elle est ≥ 80 %.
  - INVALID si la borne haute est < 80 %.
  - UNKNOWN sinon, ou si l'effectif est inférieur à 60 minutes ou à 5 tranches.
- **C3.** VERIFIED si le P99 de disponibilité locale est ≤ 500 ms, DEGRADED s'il est ≤ 2 s.
- **C4.** INVALID à la moindre divergence. VERIFIED si la couverture est ≥ 95 % des minutes, DEGRADED sinon.
- **C6.** Descriptif seulement, avec `verdict_causal = UNKNOWN`.
- **Ordre interne.** Aucun ordre interne n'est inventé entre événements de même horodatage. L'analyse se fait par groupe natif µs, et le pré-état est l'état avant le premier message du groupe.

### Seuils J1 figés (extraits de calibration.json)

| Variable par minute | P50 | P90 | P99 |
|---|---|---|---|
| trades | 2 | 11 | 40 |
| BTC exécutés | 0,0036 | 0,2439 | 2,385 |
| messages carnet | 4 467 | 6 025 | 7 440 |
| amplitude mid (bp) | 9,72 | 21,76 | 42,60 |
| \|rendement\| (bp) | 5,53 | 15,37 | 34,37 |
| accélération (bp) | 7,99 | 22,57 | 45,06 |
| spread max (bp) | 6,11 | 10,08 | 17,30 |
| largeur top 10 min (bp) | 4,14 | 5,19 | 7,45 |

Le marché est mince. La moitié des minutes de J1 comptent au plus 2 transactions, et le P99 n'est que de 40 transactions par minute.

## 4. Matrice de qualification (J2)

| Régime | min | tranches | trades | C1 trans. | C2 carnet | C3 temps | C4 delta | C5 pré-état | C6 part expliquée |
|---|---|---|---|---|---|---|---|---|---|
| 1 calme | 905 | 127 | 766 | VERIFIED 905/905 | VERIFIED 904/905 | VERIFIED P99 249 ms | DEGRADED 0 div., couv. 89,8 % | VERIFIED 560/561 (≥ 99,2 %) | 100 % |
| 2 normal | 571 | 132 | 1 529 | VERIFIED 571/571 | VERIFIED 571/571 | VERIFIED P99 323 ms | DEGRADED 0 div., couv. 90,9 % | VERIFIED 463/475 (≥ 95,9 %) | 99,5 % |
| 3 forte activité | 226 | 92 | 3 827 | VERIFIED 226/226 | VERIFIED 225/226 | DEGRADED P99 649 ms | DEGRADED 0 div., couv. 93,8 % | DEGRADED 192/226 (80,5–88,7 %) | 89,6 % |
| 4 carnet agité sans déplacement | 3 | 3 | 3 | UNKNOWN (n=3) | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | — |
| 5 accélération directionnelle | 47 | 28 | 701 | UNKNOWN (n=47) | UNKNOWN | DEGRADED P99 720 ms | UNKNOWN | UNKNOWN 40/45 | 94,4 % |
| 6 forte volatilité | 93 | 43 | 1 453 | VERIFIED 93/93 | VERIFIED 93/93 | DEGRADED P99 738 ms | DEGRADED 0 div., couv. 91,4 % | DEGRADED 76/86 (81,1–93,6 %) | 89,4 % |
| 7 profondeur dégradée | 140 | 46 | 2 036 | VERIFIED 140/140 | VERIFIED 140/140 | DEGRADED P99 720 ms | DEGRADED 0 div., couv. 92,9 % | DEGRADED 119/132 (84,8–94,1 %) | 85,2 % |
| 8 extrême | 59 | 31 | 1 399 | UNKNOWN (n=59) | UNKNOWN (n=59) | DEGRADED P99 735 ms | UNKNOWN | UNKNOWN 39/55 (59,2–80,8 %) | 79,8 % |
| toutes minutes J2 | 1 900 | 140 | 6 721 | VERIFIED (≥ 99,84 %) | VERIFIED (≥ 99,67 %) | DEGRADED P99 512 ms | DEGRADED 0 div., couv. 91,0 % | VERIFIED 1 375/1 425 (≥ 95,6 %) | 90,9 % |
| 0 état inconnu | 0 | — | — | UNKNOWN (aucune minute) | | | | | |

Notes de lecture :

- Le régime extrême manque le seuil d'effectif d'une seule minute (59 au lieu de 60). Son intervalle C5, de 59 % à 81 %, chevauche la limite des 80 % : il ne peut pas être classé DEGRADED.
- Pour C6, la part expliquée vaut `execution_compatible / (execution_compatible + executed_not_visible)`, en BTC exécutés.
- La latence native→réception du carnet a un P50 de 60 ms partout. Son P99 passe de 172 ms en calme à 360–374 ms en régime actif, et son maximum observé est de 3 480 ms.

## 5. Ce qui fait échouer chaque capacité

### 5.1 C5 : pourquoi le pré-état devient insuffisant en régime actif

Sur J2, 4 332 groupes natifs de transactions se décomposent ainsi :

| Statut | Groupes | BTC |
|---|---|---|
| MATCHED | 4 276 | — |
| PARTIAL : un niveau exécuté hors du top 10 visible avant le groupe | 37 | 47,55 |
| NO_NATIVE_BOOK_GROUP : aucun message carnet au même µs | 18 | 0,52 |
| PARTIAL : baisse visible inférieure à la quantité exécutée | 1 | 0,10 |
| UNKNOWN_PRE, OUTSIDE_BOOK (minutes complètes de J2) | 0 | 0 |

Les 37 groupes PARTIAL touchent souvent de nombreux niveaux : 10 à 34 niveaux pour 24 d'entre eux. Ce sont des balayages qui dépassent la profondeur 10.

La limite est structurelle. Avec un abonnement de profondeur 10, la machine ne peut pas connaître la quantité qui reposait au-delà du 10e niveau. Elle doit donc déclarer ces groupes insuffisants. Les estimer serait une invention.

Sur toute l'archive (J1+J2), on compte 8 774 MATCHED, 64 PARTIAL, 38 NO_NATIVE_BOOK_GROUP et 28 OUTSIDE_BOOK. Ces derniers sont des transactions en bord de tranche, hors de la plage du carnet capturé.

### 5.2 C2 : les deux minutes perdues

- 2026-12-11 21:04Z, tranche `20261211T210223Z` : transport silencieux plus de 2 s (`TRANSPORT_SILENT_2S`).
- 2026-12-12 03:02Z, tranche `20261212T025457Z` : même cause.

Dans les deux cas, un seul groupe tombe dans la zone inconnue, et la machine l'a classé inconnu au lieu de le compter juste.

### 5.3 C1 : intégrité des transactions

Sur les 233 tranches, on relève :

- 0 trou d'identifiant ;
- une seule série continue par tranche ;
- 0 conflit de contenu ;
- 0 inversion d'identifiant dans l'ordre de réception.

### 5.4 C4 : pourquoi la couverture plafonne à 91 %

Aucune des 1 729 minutes couvertes de J2 ne diverge, ni par identifiants, ni par volume acheteur, ni par volume vendeur, ni par delta. Les 171 minutes non couvertes se répartissent ainsi :

| Raison | Minutes |
|---|---|
| Entre la souscription et la première transaction live : le code ne vérifie qu'à partir de la première transaction live | 86 |
| Minute à cheval sur le bord de la série d'identifiants | 63 |
| Après la dernière transaction de la tranche | 22 |
| REST n'encadrant pas la fenêtre | 0 |

Ce plafond vient d'un choix volontairement prudent, pas d'une erreur de mesure : une minute n'est déclarée juste que si deux transactions connues l'encadrent. Le REST public permettrait d'étendre cette couverture, en prouvant qu'il n'y a eu aucune transaction entre le dernier identifiant WS et le suivant. La piste est rangée en recommandation (§8) et ne fait pas partie de cette étape.

### 5.5 C3 : disponibilité locale

Le délai de disponibilité est mesuré entre l'horodatage natif et la réception locale du dernier message nécessaire, carnet ou transaction. Il double à peu près entre le régime calme (P50 59 ms) et les régimes actifs (P50 110–137 ms). Le maximum est de 1,75 s, en régime normal.

## 6. Registre des anomalies de l'étape 5

| ID | Constat | Preuve | Gravité | Suite proposée |
|---|---|---|---|---|
| E01 | Couverture C4 limitée par le choix « encadré par deux transactions WS » | §5.4, 171 minutes classées | faible (aucune divergence) | Q09, recherche : encadrement par REST |
| E02 | 2 silences de transport > 2 s ; latence carnet max 3,48 s | §5.2 | faible, détecté | aucune |
| E03 | 10 tranches STOPPED côté carnet (dont 7 aussi côté trades, ou trades en cours) : arrêts du service de capture | `capture_status` des rapports | information | aucune ; épisodes marqués inconnus |
| E04 | Balayages au-delà du top 10 : C5 DEGRADED en régime actif | §5.1, 37 groupes, 47,55 BTC | structurelle (profondeur 10) | à décider : profondeur plus grande = changement du collecteur, décision séparée |
| E05 | 18 groupes sans message carnet au même µs (0,52 BTC) | §5.1 | faible | décrire seulement ; cause non observable |
| E06 | 28 groupes dont le pré-état date de plus de 2 s natives (marché calme, pas d'erreur) | drapeau `PRE_OLDER_THAN_2S_NATIVE` | information | garder le drapeau visible |
| E07 | `checksum_ok` = mises à jour + snapshots (13 451 565 + 233 = 13 451 798) | compteurs C2 | cohérent | aucune |
| E08 | Régime extrême à 59 minutes, un seul point sous le seuil | §4 | limite d'effectif | accumuler, ne pas abaisser le seuil |

Les anomalies A01–A11 de l'audit v0.1, qui portent sur Q08, restent valables. Q08 n'a pas été modifié.

## 7. Limites

- **Périmètre.** Un seul marché (BTC/USDT Kraken, mince), environ 2,4 jours, et 1,3 jour en évaluation. Les régimes sont relatifs à ce marché : « forte activité » y signifie plus de 11 transactions par minute.
- **Aucun événement de stress réel.** Le régime extrême reste UNKNOWN faute d'effectif.
- **Profondeur 10 seulement.** Rien n'est dit au-delà du 10e niveau.
- **C6 ne distingue aucune cause.** Annulation, modification et absorption ne se distinguent pas avec le flux public.
- **Suite de fautes.** Les 174 injections, 18 classes et 0 changement silencieux ont été mesurés sur une seule tranche réelle, celle du 12/10. Ils n'ont pas été rejoués sur les 233.
- **Horodatage.** Le REST a un pas de 100 ns et le WS de 1 µs. Les lignes REST sont placées par le temps WS de leur identifiant, jamais l'inverse.

## 8. Recommandations pour Q09 (aucune n'est lancée)

1. **Utiliser le statut C5 par groupe comme drapeau « information suffisante ».** Un futur consommateur (A07, reçus d'exécution) lirait MATCHED / PARTIAL / NO_NATIVE_BOOK_GROUP au lieu de supposer le carnet juste. Ce serait une recherche d'abord ; tout branchement demande une décision.
2. **Étendre C4 par encadrement REST** (E01). Le travail est hors ligne, sans nouvelle collecte, sur les pages déjà récupérées.
3. **Atteindre l'effectif du régime extrême** par accumulation passive. Cela ne demande aucun nouveau collecteur : il suffit de recopier le carnet brut avant sa purge à 2 jours, avec le même script de copie, soit environ 1,4 Go compressés par copie de 48 h de carnet et 7 jours de trades. Chaque copie demande ton GO.
4. **Lever E04 par une profondeur plus grande** (25 ou 100). C'est un changement du collecteur de production, donc une décision séparée. Ce n'est pas proposé maintenant.

## 9. Reproduction

Sur cat-operators, en utilisateur lecanada26, sans sudo :

```bash
# rejeu des 233 couples (≈ 2 h 20 à nice 19)
bash ~/q08-2-dev/etape5.sh 9de67f13bc14bf84a92c81164dc32fcd5ff066ec
# matrice (≈ 3 s)
cd ~/q08-2-dev/9de67f13/src && python3 -B research/quant_lab/q08-2-v1/matrix.py \
  --reports ~/q08-2-dev/9de67f13/archive --calib-end 2026-12-11T00:14:39Z --out <nouveau-dossier>
sha256sum <nouveau-dossier>/*.json   # doit redonner 592a860d… et 6175cbf6…
```

Tests : `python -m pytest tests/quant_lab_q08_2` (30 tests). Ils tournent dans la CI de la PR #684 ; la VM n'a pas pytest.

## 10. Journal des décisions

| Heure (UTC) | Décision |
|---|---|
| 2026-12-12 06:33 | Mission Q08.2 reçue (Mathieu) : audit en lecture seule d'abord |
| 07:00 | GO « copie + développement isolé » |
| 07:49 | Suite de fautes sur la tranche réelle du 12/10 : 0 changement silencieux |
| 11:51 | Copie réalisée et vérifiée (COPIE-OK) |
| 12:24 | GO étape 5 sur les données existantes, sans nouvelle collecte |
| 12:28 | Rejeu lancé au commit 9de67f13 (le rejeu précédent, au commit ecce0723, a été arrêté avant d'aboutir) |
| 14:47 | Rejeu terminé, 233/233 ; matrice produite à 15:11 |

## 11. Garde-fous respectés

Le travail s'est fait sans aucun des éléments suivants :

- ordre ;
- stratégie ;
- Wallet ;
- modification PAPER ;
- modification de production ;
- modification de Q01–Q08 ;
- contrôle désactivé ;
- suppression ;
- secret ;
- élargissement à un autre exchange ;
- agent ;
- test de charge ;
- nouvelle collecte.

Le seul trafic exchange a été celui des 15 pages REST publiques, espacées d'au moins 1,2 s et récupérées une seule fois. Les tests synthétiques sont dans `tests/quant_lab_q08_2` et ne se mélangent pas aux observations réelles (`evidence_kind` dans chaque rapport).
