# V04-FINAL · rapport de qualification hors ligne

**14 décembre 2026.** Mandat V04-FINAL, roadmap [#690](https://github.com/3a7i3/crypto-ia-terminal/issues/690).
Base `main@d5049bd210c4deccfd39f0885bbb31de25bb2a59`. Révision testée : `261e418` (correctif d'arrêt, §7 bis) ; mesures F08 du banc et suite complète à `9e03735`.
Après `261e418`, la PR n'ajoute que de la documentation et des preuves.

**Nature : SOURCE et LABORATOIRE.**
- Aucune plateforme réelle n'a été jointe.
- Rien n'a été fait sur un VPS, en production ou en fusion.
- Aucun ordre ni capital n'est en jeu.
- Aucun seuil R4 n'a été modifié.
- [PR #691](https://github.com/3a7i3/crypto-ia-terminal/pull/691) n'a pas été touchée.

**Légende :**
- **[M]** mesuré ici ;
- **[K]** repris du kit sans pouvoir le revérifier ;
- **[I]** inféré.

## 1. Entrées vérifiées avant toute modification

| Contrôle | Résultat |
|---|---|
| `sha256sum -c SHA256SUMS` à la racine du kit | [M] 14/14 OK, archive `39c60882…03a9bc` |
| Empreintes de `CAT-V04-R51C.zip` (archive interne) | [M] 13/13 OK, `fixed.py` identique à `candidat/perp_depth.py` |
| HEAD du dépôt et `origin/main` | [M] `d5049bd…` dans les deux cas : aucune divergence, rien à intégrer |
| `git hash-object` des 3 fichiers de base | [M] `8d1d6f83…`, `677485b6…`, `0deb2472…` : identiques à INDEX.md, et `cmp` octet à octet identique à `base/` |
| `git apply --check candidat/api-R4.patch` | [M] s'applique. Il n'a pas été appliqué tel quel (§3, C6) |

## 2. Ce que la PR change

| Composant | Fichier | Source |
|---|---|---|
| Collecteur | `observability/perp_depth.py` | candidat R5.1B + corrections §3 |
| Lecteur strict | `observability/operator_api/depth_health.py` | lecteur R4 adapté (§3) |
| Route | `observability/operator_api/app.py` (`get_perp_depth` seule) | patch R4 sans le 8ᵉ lien |
| Vue Marché | `frontend/src/views/AssetMarket.tsx`, `frontend/src/lib/depthAge.ts` | §3 C1 |
| Exploitation | `deploy/meo_perp_depth/` (modèle d'unité, procédure) | §6 |
| Preuves | `tests/perp_depth_v04/`, `frontend/src/test/AssetMarketFreshness.test.tsx`, `research/v04_final/` | F01–F08 |

Ce que la PR ne change pas :
- `chain_health_reader.py` ;
- `HomeView.tsx` ;
- `PerpDepth.tsx`, dont le blob reste `0deb2472…` ;
- aucun workflow CI, aucune dépendance ;
- `meo_market_lab.py` et `meo_candles.py`, qui importent toujours `ASSETS` et `VENUES` ;
- `deploy/meo_candles/essai.sh`, qui épingle l'empreinte de `perp_depth.py` via une URL à SHA fixe `bb40a665`.

## 3. Contre-revue de l'architecture proposée : faiblesses démontrées et corrections

**C1 — La vue à modifier n'est pas la bonne (bloquant pour l'objectif).** Le mandat limite la vue à
`PerpDepth.tsx`. Or ce composant **n'est plus monté depuis #689** (`7b5a56e`) :
- `MeoSpotOverview.tsx` a perdu `<PerpDepth now={now}/>` ;
- `grep` ne trouve plus aucun import de `PerpDepth`.

Le panneau Marché réellement servi est `AssetMarket.tsx` (`MeoTerminalView`, `/paper-live/market`).
Modifier `PerpDepth.tsx` seul aurait donné zéro effet visible.

*Correction :* appliquer les règles §2.5 à `AssetMarket.tsx`, sans nouveau tableau de bord. Le sélecteur
et les huit lignes sont conservés. `PerpDepth.tsx` reste intact : il est classé UNKNOWN/RETIRE candidat
et n'est pas supprimé (CLAUDE.md §5).

**C2 — Le verrou d'inode ne garantit pas l'unicité, comme le mandat l'annonçait.** Chaque instance du
candidat verrouille son *propre* fichier temporaire. Deux instances publient donc en alternance.

*Correction :*
- Un verrou d'écrivain exclusif `.books.json.writer` est pris avant tout réseau.
- Il est complété par la détection d'un producteur historique (main), qui ne verrouille rien : l'inode ou le mtime change en 2,5 s.

*Preuves [M] :*
- `test_second_launch_…_refused_before_any_network` : 0 client créé ;
- `test_two_processes_one_writer` ;
- `test_legacy_writer_without_lock_is_detected` ;
- en bac à sable, l'intrus est refusé aux 2 cycles.

**C3 — Le lecteur R4 annonce à tort « sans collecteur » quand la lecture croise un remplacement.** Il
ouvre l'inode A. Le producteur publie B puis relâche A. Le lecteur teste alors A : A n'est plus verrouillé.

*Mesure [M]* (`bench_full.py`, 200 remplacements/s, lecteur R4 original du kit, 6 passes) :
- lecteur R4 : **24 faux « sans collecteur » sur 24 648 lectures** (0 à 10 selon la passe) ;
- lecteur V04 : **0 sur les mêmes 24 648 lectures**.

Par ailleurs, `test_reads_during_replacement…` a fait 5 235 lectures pendant les remplacements, sans aucune indisponibilité.

*Correction :* relecture une fois si l'inode du chemin a changé. Le test
`test_read_racing_a_replacement_…` injecte l'entrelacement de façon déterministe. À la cadence réelle de
1 Hz, le phénomène est rare mais existe.

**C4 — La vue rejetait toute publication si l'horloge du téléphone retardait de plus de 2 s.**
`AssetMarket` testait `published_ms > Date.now()+2000`, puis calculait l'âge avec l'horloge du
téléphone. Avec −1 h, la vue restait en « Lecture interrompue ». Avec +1 h, tout était périmé.

*Correction :* le contrat `perp-depth/2` fournit `age_ms` côté serveur. Le client ajoute
`max(Δperformance.now, ΔDate.now)` mesuré depuis le **début** de la requête, ce qui compte tout le
transport. L'ancien contrat garde le comportement historique, pour déployer la vue d'abord.

*Preuves [M] :* tests ±1 h et contrôles visuels « horloge +1 h / −1 h » à 360 et 412 px.

**C5 — Le lecteur R4 recopiait tout le contenu d'une ligne OK** (`dict(row, …)`) : des champs non
validés pouvaient être servis.

*Correction :* liste blanche des champs. Conséquence documentée : les champs `bands` et `flow` du
laboratoire `meo_market_lab` ne sont plus servis par l'API. Le collecteur de production ne les a jamais
produits, donc les onglets Profondeur ±0,25 à 10 % et Flux affichent « — » ou « Flux non reçu », comme
aujourd'hui en production.

**C6 — Le patch R4 ajoutait un 8ᵉ lien à `chain-health`.** C'est incompatible avec les gardes à sept
liens (mandat §2.4).

*Correction :* la couverture et les états sont publiés dans la réponse perp-depth (`coverage` sur 40),
à partir du même instantané. Les sept liens sont prouvés par
`test_chain_health_keeps_its_seven_links…`, en bac à sable (`links` aux 5 étapes) et en visuel.

**C7 — SIGTERM n'était pas géré.** Python termine le processus sans exécuter les `finally`, donc
`_shutdown` ne s'exécutait jamais sur `systemctl stop`.

*Mesure [M] :* l'ancien collecteur sort en 0,001 s avec le code −15, sans nettoyage.

*Correction :* le gestionnaire annule la tâche, ferme les clients et sort en 0 avec « ressources
libérées ». La sortie mesurée prend de 0,02 à 0,4 s, et reste bornée à `CLOSE_TIMEOUT` (10 s) même si
une fermeture bloque. Une erreur de fermeture est visible : code ≠ 0 et `fermeture : TimeoutError`.

**C10 — Masque de signaux hérité (trouvé par la suite complète).** Un parent qui bloque SIGTERM le
transmet au processus qu'il lance (fork/exec). Le collecteur devenait alors sourd à `systemctl stop` :
il fallait attendre TimeoutStopSec (90 s) puis SIGKILL, sans nettoyage.

*Correction :* `_main` débloque SIGTERM et SIGINT.

*Preuve [M] :* `test_sigterm_still_works_when_the_parent_blocked_it`. Ce test échoue en 30 s sans la
correction et passe avec.

**C8 — L'ordre de bascule impose un 503.** Le lecteur strict ne peut pas servir le producteur
historique, qui ne verrouille pas. L'API et le collecteur doivent donc basculer ensemble. L'ordre
d'INDEX.md (vue, puis lecteur, puis producteur) est juste. En bac à sable, il produit **un 503
`UNLOCKED` explicite de 3,3 à 3,6 s** à l'aller et de 0,8 à 1,0 s au retour, et aucun 200 sur un
instantané orphelin (116 sondes).

**C9 — Points non démontrés par l'architecture, laissés ouverts :**
- `flock(LOCK_SH)` depuis l'API sous `ProtectSystem=strict` (unité U8 du dépôt) : non vérifiable ici, à relever (PROCEDURE §0).
- L'effet du quota sur la cadence. Sous 0,75 cœur, le banc voit 7 à 10 périodes bridées et un intervalle de publication maximal de 1,76 à 1,93 s, contre 1,01 s sans quota, alors que la moyenne n'est que de 0,10 cœur.
  - [I] En production, R5.1C mesurait environ 0,72 cœur sur le service réel. Près du quota, le bridage peut pousser l'âge de publication au-delà de 2 s, donc produire un 503 `STALE`.
  - Il faut le mesurer sur l'hôte avant toute endurance.

## 4. Matrice F01–F08 : résultat, premier échec, cause, correction, preuve

| ID | Résultat | Premier échec rencontré → cause → correction |
|---|---|---|
| F01 | **PASS** | Voir le détail ci-dessous. |
| F02 | **PASS**, 33 tests | Voir le détail ci-dessous. |
| F03 | **PASS** | Aucun échec. Voir le détail ci-dessous. |
| F04 | **PASS**, 15 tests | Voir le détail ci-dessous. |
| F05 | **PASS**, 34 tests | Voir le détail ci-dessous. |
| F06 | **PASS**, 32 tests | Voir le détail ci-dessous. |
| F07 | **PASS** : 8 tests vue et 25/25 contrôles visuels | Voir le détail ci-dessous. |
| F08 | **PASS partiel**, explicitement ouvert | Voir le détail ci-dessous. |

**F01 — Installation propre, imports, inventaire.** Résultat :
- venv Python 3.11.18 (version de la CI) avec `requirements-ci.txt` ;
- ccxt 4.5.97, fastapi 0.136.1, uvicorn 0.46.0 ;
- `npm ci` sur Node 22.23.5 ;
- consommateurs de la route : AssetMarket (modifié), HomeView MarketCard (compatible, test inchangé), PerpDepth (non monté) ;
- CI non modifiée ;
- porte ruff 0.15.8 : 0 nouvelle violation ;
- vitest : 96 fichiers, 1 108 réussis, 147 ignorés ;
- `npm run build`, `test:runtime` 33/33, `npm audit` 0 vulnérabilité, `git diff --check` OK ;
- suite pytest complète : §7.

Premier échec : la suite pytest complète, lancée en root dans ce conteneur, est très lente dans
`test_schedule_gov02_installer.py`, qui exécute réellement les installeurs shell. Cause : environnement
root. Correction : ce fichier sans rapport est exclu localement et laissé à la CI.

**F02 — Livres malformés, rejet avant publication ou null justifié.** 33 tests, chacun exécuté deux fois
pour vérifier que le motif est déterministe. Cas couverts : vide, inversé, croisé, verrouillé, doublon,
NaN, infini, quantité nulle ou négative, booléen, texte, niveau tronqué, taille invalide, corruption ou
désordre **hors bande**, bande partielle (`None`), bord inclusif.

Premier échec : le cas de débordement attendait `invalid scaled amount` et a reçu `non-finite volume`.
Cause : test mal construit, car la somme déborde avant le produit. Correction : deux cas distincts, l'un
sur la somme, l'autre sur le produit. Les deux sont bien rejetés.

**F03 — Rejeu OKX deux fois face à la référence R5.** Résultats [M] :
- 81 entrées comptées ;
- référence et candidat acceptent 81/81, avec 0 rejet ;
- **81/81 lignes identiques**, dans les deux ordres ;
- chaîne du collecteur : 81 arrivées, 81 acceptées, génération 1, 0 bande partielle ;
- **SHA-256 canonique `06cae9f8…68f4110f` identique sur 4 exécutions.**

Seul champ volatil exclu : la session uuid de `book_ref`. Réseau refusé, horloge fixée sur la capture.
La capture reste dans le kit, hors Git.

**F04 — 40 couples simulés.**
- Binance : exactement 3 clients, 3 chargements et 3 fermetures, 0 watch. L'état `ExchangeNotAvailable (3/3, exhausted)` reste stable, et les 35 autres couples restent OK : l'infrastructure n'est pas déclarée en panne.
- MEXC lent : `stale` sans prix, avec un « depuis » stable.
- Échec initial puis retour : OK seulement après le retour.
- Rupture de flux : la génération de `book_ref` augmente et « OK depuis » redémarre.
- Redémarrage : nouvelle session, aucun OK hérité.
- Bitfinex : 9 cas d'adaptateur.

Premier échec : l'assertion `open_sessions == 1` était écrite après l'arrêt. Cause : test mal placé.
Correction : on vérifie 3 créés, 3 fermés et 0 ouvert.

**F05 — Seuils, horloges, identité et fichier.** Résultats :
- 1 999 et 2 000 ms donnent OK, 2 001 ms donne `stale`, sur la réception comme sur la source ;
- source absente : la ligne est marquée `receipt` ;
- futur (réception ou source) : refusé ;
- identité incorrecte (venue, instrument, session, tag, JSON) : `unverified` ;
- fichier absent, déverrouillé, malformé, non-objet, futur, périmé, trop grand ou trop imbriqué : 503 avec la cause ;
- contrat HTTP : `no-store`, GET seul (405 sinon).

Premier échec : des fixtures publiaient *avant* la réception, ce qui donnait légitimement `future`.
Cause : test. Correction : publication postérieure à la réception.

**F06 — Concurrence et cycle de vie.** Résultats :
- second écrivain refusé avant tout réseau ;
- producteur historique détecté ;
- 5 235 lectures pendant 200 remplacements/s, 0 indisponibilité ;
- SIGTERM réel en sous-processus : sortie en 0,13 s avec le code 0 ; sessions fermées = créées ; 0 `.tmp` ; verrou relâché ; ancien instantané refusé ;
- fermeture lente de 0,5 s : sortie bornée ; fermeture bloquée : sortie en 1 s, code ≠ 0, erreur visible ;
- SIGKILL : l'instantané orphelin est refusé et les temporaires sont nettoyés au lancement suivant ;
- **annulation aux 3 phases (connect, wait, close) sur les 8 vrais adaptateurs ccxt.pro, 24 cas** : session aiohttp fermée, aucune tâche restante.

Aucun échec au premier passage isolé. Le test de course déterministe a été ajouté après la mesure C3.

Deux échecs sont ensuite apparus dans la **suite complète** :
1. SIGTERM ignoré. Cause : masque de signaux hérité de tests antérieurs (C10). Correction dans le code.
2. Le test de course patchait un module rechargé ailleurs. Cause : le test lui-même. Correction : il patche le module réellement utilisé par `assess`.

**F07 — API et vue mobile à 360 et 412 px.** Résultats :
- motif court et « depuis » ;
- requête suspendue : aucun prix, lignes en « Périmé » ;
- hors ligne : 8 lignes « Interrompu » ;
- retour : reprise ;
- arrière-plan puis retour : relecture immédiate ;
- horloge ±1 h : rien ne change ;
- collecteur arrêté : 503 `UNLOCKED`, aucun prix ;
- 7 liens ;
- aucun débordement horizontal.

Premier échec : C4, un vrai défaut de la vue, corrigé. Ensuite, des sélecteurs de test ambigus et un
module `playwright` non résolu en ESM (environnement, lien local non versionné).

**F08 — Banc complet, quota 0,75 cœur, installation et restauration.** Résultats :
- banc de 60 s, libre et sous quota cgroup v1 de 75 000/100 000 µs : **reproduit** ;
- 2 cycles aller-retour en bac à sable, ancien service et API restaurés.

Ce qui reste ouvert : le décodage WS, TLS, JSON et ccxt n'est pas reproduit (C9). Le coût réel n'est
donc pas établi.

Premiers échecs :
1. L'API du bac à sable ne démarrait pas (`agent_bench` absent de la livraison partielle). Correction : `PYTHONPATH` inclut le dépôt.
2. Le premier ordre de bascule servait l'ancienne API sur le nouveau collecteur. Correction : ordre INDEX §2.
3. Le « depuis » d'un couple `stale` avançait à chaque livre en retard. Cause : il était dérivé de la dernière source. Correction : le producteur publie le début de la série en retard.

## 5. Mesures F08 (banc simulé, révision `9e03735`)

Débits R5.1C : 30 924 arrivées en ~70 s. Carnets de 400 niveaux par côté. MEXC avec 1 400 ms de retard
de source. Binance en échec. Fichiers : `results/f08_bench_free.json`, `results/f08_bench_quota0.75.json`.

| Mesure (60 s, coût après démarrage) | Sans quota | Quota 0,75 cœur |
|---|---|---|
| CPU du collecteur (cœurs) | 0,096 | 0,095 |
| RSS maximale | 104 564 Kio | 104 676 Kio |
| Arrivées = acceptées / rejets / erreurs | 24 767 / 0 / 0 | 24 752 / 0 / 0 |
| Publications ; intervalle p50/p95/p99 ; maximum (ms) | 59 ; 1 002 / 1 010 / 1 010 ; 1 010 | 60 ; 1 003 / 1 010 / 1 775 ; 1 775 |
| Périodes bridées / total | — | 7 / 602 (0,16 s) |
| Première publication valide | 2,0 s | 2,0 s |
| Observations de couples (60 lectures × 40) | ok 1 815, stale 215, ExchangeNotAvailable 290 | ok 1 885, stale 145, ExchangeNotAvailable 290 |
| Âge des lignes OK, p50/p95/p99 (ms) | 470 / 714 / 1 977 | 229 / 1 733 / 1 919 |
| Sortie SIGTERM | 0,16 s, code 0 | 0,23 s, code 0 |

Lecture des dénominateurs :
- Les arrivées comptent les retours de `watch_order_book`.
- La publication garde seulement le dernier état. L'écart entre arrivées et publications n'est pas une perte.
- L'âge mesure la donnée. La durée de calcul et la cadence de publication sont mesurées séparément.

[I] Avec 0,10 cœur ici contre environ 0,72 cœur mesuré en R5.1C, l'essentiel du coût réel est hors de
`measure()` et de la publication. Le gain de ce rejeu ne s'extrapole pas au service complet.

**Répétition installation et restauration** (`results/f08_rehearsal.json`, refaite à `261e418`, 2 cycles, 117 sondes à
250 ms ; à `9e03735` : 116 sondes, 3,3/3,5 s puis 1,0/0,8 s). Fenêtres observées, cycle 1 puis cycle 2 :

| Fenêtre | Durée |
|---|---|
| 200 raw (ancien) | — |
| Arrêt de l'ancienne API (connexion refusée) | 0,25 s |
| 503 UNLOCKED | 3,5 s, puis 3,6 s |
| 200 perp-depth/2 | — |
| 503 UNLOCKED (retour) | 0,8 s, puis 0,8 s |
| Arrêt de la nouvelle API (connexion refusée) | 0,25 s |
| 200 raw (ancien, restauré) | — |

**`unsafe_200_from_unlocked` = 0.**

## 6. Exploitation

- [`deploy/meo_perp_depth/cat-meo-perp-depth.service.template`](../../../deploy/meo_perp_depth/cat-meo-perp-depth.service.template) :
  - il garde les limites du kit (75 %, 1 200 M, 6 h, always, 20 s, SIGTERM, 90 s) ;
  - les inconnues sont laissées en `@@…@@`, testées ;
  - aucun durcissement n'est inventé.
- [`deploy/meo_perp_depth/PROCEDURE.md`](../../../deploy/meo_perp_depth/PROCEDURE.md) donne :
  - les inconnues à relever, avec leurs commandes en lecture seule ;
  - la répétition obligatoire sur copie ;
  - l'ordre de l'aller et celui du retour, tels que répétés ;
  - le renouvellement toutes les 6 h ;
  - la mesure par cgroup, séparée de toute garde. La garde de #691 n'est pas branchée.

## 7. Suite pytest complète

Commande CI (`-m "not performance and not slow" tests/`), Python 3.11, révision `9e03735`. Le fichier
`tests/agent_bench/test_schedule_gov02_installer.py` est exclu localement (installeurs réels en root,
voir F01). Résultat et analyse des échecs : voir [`results/pytest_full_summary.md`](results/pytest_full_summary.md).

## 7 bis. Échec CI après livraison : arrêt bloqué (C11)

**Constat [M].** Sur `9f08f85`, 25 contrôles CI étaient verts. Trois jobs pytest ont été annulés
au bout de 6 h : TEST REGRESSION GATE, codecov et coveralls. Les trois étaient bloqués dans
`test_f04_scenarios.py`, pendant l'arrêt de `collect()`. Le job `test` était passé, le blocage est
donc intermittent. Mes exécutions locales étaient toutes passées.

**Cause [M].** Sous Python 3.11, `asyncio.wait_for` renvoie le résultat interne au lieu de propager
l'annulation quand celle-ci arrive dans la même itération que la complétion du `watch_order_book`
(CPython gh-86296, corrigé en 3.12). La boucle d'observation repartait alors, et `gather` ne se
terminait jamais. Reproduction : 3 arrêts bloqués sur 16 arrêts à instant aléatoire. En
production, `systemctl stop` aurait attendu `TimeoutStopSec`, puis SIGKILL, sans nettoyage.

Second défaut trouvé en écrivant le test : `gather` propage la première annulation d'un
observateur sans attendre les autres. Un observateur qui consomme une annulation restait orphelin
et continuait d'utiliser un client déjà fermé.

**Correction (`261e418`).**
- `_bounded` utilise `asyncio.timeout`, qui s'exécute dans la tâche appelante et conserve
  l'annulation.
- `_stop` annule puis rejoint les tâches, et ré-annule celles qui ont consommé une annulation.
- `_venue` rejoint chaque observateur avant de fermer le client.

**Preuves [M].**
- 0 blocage sur 150 arrêts à instant aléatoire (contre 3 sur 16 avant).
- `test_stop_never_hangs_whatever_the_cancel_instant` échoue sans le correctif.
- `test_stop_is_bounded_when_a_venue_consumes_the_cancellation` échoue sans la jointure des
  observateurs.
- Les deux tests tournent dans un thread borné : une régression fait échouer le test au lieu de
  bloquer la CI pendant 6 h.
- 121 tests V04 verts. Gate ruff (0.15.8) : 0 nouvelle violation.
- Répétition d'installation et de restauration refaite : `unsafe_200_from_unlocked` = 0, les
  7 maillons conservés, sortie du nouveau collecteur en 16 ms.

Le banc F08 n'a pas été refait. La boucle de publication est inchangée ; seul le chemin d'arrêt a
changé.

## 8. Trois verdicts distincts

| Question | Verdict |
|---|---|
| **Protection à l'arrêt** | **Démontrée hors ligne.** <br>• SIGTERM : sortie bornée, ressources libérées. <br>• Instantané sans producteur : toujours refusé (503). <br>• Un seul écrivain. <br>• Aucun OK hérité après redémarrage. <br>• Retour arrière répété deux fois. |
| **Qualité par couple** | **Démontrée sur données simulées et sur la capture OKX.** <br>• Validation complète. <br>• Motifs sûrs et horodatés. <br>• Bande non couverte = null. <br>• Seuil R4 de 2 000 ms au milliseconde près. <br>• Couverture sur 40 sans retrait. <br>• Binance visible sans fausse panne globale. <br>Non démontrée sur les 8 plateformes réelles. |
| **Endurance et reprise** | **Non démontrée.** <br>• Reprise logique prouvée (rupture, redémarrage, nouvelle session). <br>• Endurance de 6 h, renouvellement, puis 30 min : à démontrer sur l'hôte. <br>• Risque de bridage près du quota (C9). |

## 9. Limites restantes

1. Aucune mesure réelle : exchanges injoignables depuis ce banc, et `cat-operators` hors d'atteinte. Le coût ccxt, WS et TLS ainsi que la fraîcheur réelle restent ouverts.
2. Les inconnues d'hôte de PROCEDURE §0. En particulier, `flock` sous la sandbox de l'API.
3. La cause de l'indisponibilité Binance et les retards MEXC sur DOGE et SUI : hors chemin critique, au backlog.
4. `PerpDepth.tsx` : code mort à classer (RETIRE candidat). Décision opérateur requise, non faite ici.
5. Les champs laboratoire `bands` et `flow` ne sont pas servis par le lecteur strict (C5).

## 10. Reproduire

```bash
KIT=/chemin/du/kit/extrait          # sha256sum -c SHA256SUMS doit passer
git checkout 261e418
python3.11 -m venv .venv && . .venv/bin/activate && pip install -r requirements-ci.txt ruff==0.15.8
V04_KIT=$KIT pytest -q tests/perp_depth_v04                               # F02–F06, F08 modèle, F03
python -I research/v04_final/replay_okx.py --kit $KIT --out /tmp/f03       # F03, empreinte 06cae9f8…
python research/v04_final/bench_full.py --seconds 60 [--quota 0.75] --kit $KIT --out /tmp/f08
python research/v04_final/sandbox_rehearsal.py --out /tmp/f08 --cycles 2
python scripts/ci/ruff_baseline_gate.py check
cd frontend && npm ci && npx vitest run && npm run build
# F07 visuel : API V04 sur :8090 lisant tests/perp_depth_v04/fake_collector.py, vite sur :3000
V04_VISUAL_OUT_DIR=/tmp/f07 V04_STOP_COLLECTOR_CMD="kill -TERM <pid>" node scripts/capture_v04_depth_visual.mjs
```

## 11. Décisions proposées (séparées)

1. **Fusion** : accepter la PR après contre-revue, en particulier sur C1 (vue AssetMarket plutôt que PerpDepth), C2, C3 et C5. La fusion ne vaut pas déploiement.
2. **Installation** : décision distincte, après :
   - le relevé en lecture seule de PROCEDURE §0 (dont `flock` sous la sandbox de l'API et le nombre de cœurs) ;
   - une mesure par cgroup sur le service réel avant toute endurance.

   La campagne de 24 h reste une décision ultérieure.
