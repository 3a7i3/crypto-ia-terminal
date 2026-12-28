# F03-01 · Contrat scientifique de microstructure échantillonnée

**CAT · F03-A · version 1.0 validée · 27 décembre 2026**

Contrat validé avant F03-02. Document de spécification uniquement. Aucune qualification acquise, aucun paramètre de production modifié.

## 1. Question et périmètre

À chaque seconde UTC, quels meilleurs prix ont été enregistrés sur une place donnée ? De combien leur milieu a-t-il varié entre deux observations comparables ? Combien de comparaisons permettent réellement de répondre ?

Univers initial de l’audit CAT-F03-00-Audit.md — BTC, ETH et SOL cotés en USDT sur Bitget, Gate, HTX, KuCoin, MEXC et OKX. Le manifeste doit identifier le marché, le contrat natif, la place, l’actif, la devise de cotation et la période de validité de cette correspondance. Un nom de fichier seul ne prouve pas le type de marché. Aucun mélange de contrats, de places ou de sessions.

**Deux niveaux de preuve.** Le niveau descriptif restitue les prix enregistrés et les anomalies. Le niveau admissible exige en plus une continuité et une fraîcheur documentées. Publier les deux séries séparément. Aucune substitution automatique si la série admissible est vide.

F03-B reste au backlog pour les événements individuels, les quantités natives et les durées exactes. Le spread en ticks attend un pas daté par contrat. Exclure microprice, déséquilibres, liquidité, signaux, agents et ordres.

## 2. Entrées, temps et traçabilité

- Lire market-books/1 en lecture seule. Contrôler schéma, symbole, heure et intégrité des fichiers. Pour chaque ligne b, utiliser les indices à partir de zéro 1 (temps local du cycle), 2 (place), 3 (temps source), 4 (bid), 6 (ask). Le champ 9 compte des mises à jour, jamais des changements de meilleure cotation. Les lignes t ne servent pas au calcul.
- Grille de secondes UTC sur [début, fin), bornes entières. La clé est la série du manifeste et la seconde floor(temps_cycle_ms / 1000). Produire une ligne par clé attendue même sans fichier. Ne jamais choisir entre deux photos de la même clé, même identiques. Ne jamais combler, interpoler ou reporter le dernier prix.
- Conserver le temps du cycle et le temps source en millisecondes, l’écart signé, le fichier, son empreinte, le numéro de ligne et l’ordre physique. Conserver séparément la disponibilité réelle si prouvée, sinon null. Le cycle commence avant la lecture sous verrou. Le champ source peut représenter un maximum accumulé. Leur différence ne prouve ni la latence réseau ni l’âge du meilleur prix.
- Lire uniquement les marqueurs o et x concernant le carnet. Une fermeture invalide la continuité jusqu’à une ouverture attestée. Chaque réouverture crée une nouvelle époque. Une seconde contenant une coupure ou une réouverture reste exclue du niveau admissible, même avec une photo. Si l’ordre est ambigu, conserver le doute. Au changement d’heure, reprendre seulement un état antérieur vérifié de la même session. Sans preuve initiale, continuité inconnue jusqu’à ouverture attestée. Un changement de fichier seul ne crée pas une nouvelle époque.
- Compter les erreurs de lecture et lignes rejetées. Si une corruption empêche d’attribuer un événement, exclure du niveau admissible tout le périmètre potentiellement affecté et rétablir la continuité sur preuve indépendante. Un fichier manquant indique une lacune d’archive. Il ne démontre pas une panne de la place.
- Figer chaque exécution avec identifiant, version du calcul, manifeste, règles temporelles, intervalle, empreintes, date de calcul et référence à l’état initial. Toute correction tardive produit une nouvelle révision liée à la précédente. Sans preuve de disponibilité, limiter l’usage à la description rétrospective. Interdire toute affirmation de visibilité en temps réel.

## 3. Admissibilité et inconnues

Conserver tous les motifs applicables, dans l’ordre du tableau. Le premier est le motif principal pour compter les exclusions sans doublon. Ne pas ajouter de motifs dérivés de champs absents lorsqu’aucune photo n’existe.

| Contrôle | Motifs possibles | Conséquence |
|---|---|---|
| Archive ou identité | ARCHIVE_MISSING, ARCHIVE_CORRUPT, UNKNOWN_CONTRACT | Exclusion admissible. Diagnostic brut seulement si attribution sûre |
| Unicité | MISSING, DUPLICATE | Aucune mesure de prix |
| Prix | BAD_PRICE, LOCKED, CROSSED | Aucune mesure si non fini, non positif, bid = ask ou bid > ask |
| Continuité | GAP, CLOSED, UNKNOWN_SESSION | Diagnostic de prix isolé seulement |
| Horloge | NO_SOURCE_TIME, SOURCE_AHEAD, SOURCE_REGRESSION | Diagnostic isolé si temps absent, source après le cycle ou recul observé dans une époque |
| Fraîcheur | POLICY_UNSET, STALE | Diagnostic isolé si règle absente ou limite dépassée |

Un prix brut valide peut rester visible en diagnostic avec son motif. Une valeur inadmissible vaut null dans la série admissible. Une valeur nulle au sens numérique exige une observation valide. Un motif de rupture interrompt toutes les suites.

**Règle proposée pour les six places.** Écart apparent d = cycle_ms − source_ms. En version 1, tout d < 0 est suspect, sans correction automatique. Si d ≥ 0 et qu’une limite L documentée existe pour la place, le contrat et la période, accepter d ≤ L sous réserve des autres contrôles. Si d > L, marquer STALE. Un temps source répété ne rafraîchit rien. Contrôler la provenance du champ source et les éventuelles substitutions avant approbation de L.

**État initial des six limites — non définies.** Le seuil exploratoire de 2 000 ms de F03-00 reste un compteur descriptif. F03-02 pourra tester les bornes avec des limites fictives. Avant qualification, documenter chaque convention d’horloge, mesurer les écarts sur une période de calibration séparée, fixer et justifier L selon l’usage et la cadence, puis geler les règles et les seuils minimaux de couverture avant d’ouvrir la période de test. Sans ces éléments, verdict INDETERMINÉ. Ne pas importer les seuils de F01 ou F02 sans preuve de compatibilité.

## 4. Mesures et unités

Lire les prix décimaux tels qu’archivés, sans prétendre retrouver la précision native. Utiliser des rationnels exacts pour la référence de test. N’arrondir qu’à la sortie, au plus proche avec égalité vers le pair. Conserver les prix archivés et le milieu exact. Afficher les points de base à quatre décimales. Ne jamais comparer des valeurs arrondies pour détecter un changement.

| Mesure | Définition | Unité |
|---|---|---|
| B, A | Meilleurs prix acheteur et vendeur enregistrés | USDT par unité de l’actif selon contrat |
| m | (B + A) / 2 | Même unité |
| s | A − B | Même unité |
| Spread relatif | 10 000 × s / m | Points de base (pb) |
| Variation du milieu | m courant − m précédent | Unité de prix |
| Variation relative | 10 000 × (m courant − m précédent) / m précédent | pb signés |
| Changement visible | 1 si B ou A diffère, 0 si les deux sont identiques | Indicateur par paire |
| Persistance observée | Nombre de photos consécutives identiques du couple (B,A) | Photos, avec étendue de grille de n − 1 secondes |

Conserver séparément la convention historique rapportée au bid. Une variation de quantité seule ne change pas le couple de prix. Deux côtés peuvent changer sans variation du milieu.

**Paire comparable.** Deux secondes adjacentes admissibles, même série et même époque. Conserver aussi l’écart réel entre temps de cycle. Une variation sur la grille n’est pas une vitesse normalisée à exactement 1 000 ms. Sans paire, variation et indicateur valent null. Après une interruption, la première photo admissible démarre une suite de longueur 1. Signaler toute suite interrompue par une borne ou une lacune comme censurée du côté concerné. Aucune conclusion sur les mouvements entre deux photos.

## 5. Agrégation et sortie

Pour chaque minute UTC close et chaque série, publier les effectifs attendus, présents distincts, uniques, prix valides, admissibles, exclusions par motif principal, comparaisons possibles, comparaisons valides et changements visibles. Présence = secondes avec au moins une photo / secondes attendues. Couverture admissible = secondes admissibles / secondes attendues. Un doublon compte une fois en présence et zéro fois en admissibilité.

Par convention, affecter chaque paire à sa seconde finale. Charger la seconde précédente comme contexte si elle appartient au périmètre autorisé. Une minute complète possède 60 fins de paire potentielles, y compris la première. Sans contexte, la première comparaison est inconnue. Agréger les nombres de paires avant de calculer le taux de changement = changements / paires valides. Si le dénominateur est nul, rendre null.

Publier séparément la médiane descriptive des spreads calculables et celle des spreads admissibles, avec leurs effectifs. Pour un effectif pair, prendre la moyenne des deux valeurs centrales. Une série vide donne null. Marquer toute couverture incomplète. Ne pas assimiler la présence de 55 lignes à 55 secondes fraîches. Aucun score global ne doit masquer une place défaillante.

## 6. Tests d’acceptation à exécuter en environnement isolé

Sauf mention contraire, les cas supposent identité, session, horloge et fraîcheur attestées. Les valeurs attendues ci-dessous constituent des références de test.

| ID | Entrée | Résultat attendu |
|---|---|---|
| T01 | B = 99, A = 101 | m = 100, s = 2, spread = 200 pb |
| T02 | Puis B = 100, A = 102 | Δm = +1, +100 pb, changement = 1 |
| T03 | 99/101 puis 98/102 | Δm = 0, changement = 1, spread final = 400 pb |
| T04 | Trois photos identiques avec volumes variables | Deux comparaisons à 0, suite de 3 photos, étendue 2 s |
| T05 | Photo, trou, photo | MISSING au centre, aucune paire valide, aucun report |
| T06 | Deux photos identiques dans une seconde | DUPLICATE, aucun choix entre elles |
| T07 | Prix nul, négatif, non fini, égalité, croisement | Rejets selon le cas, aucun spread numérique |
| T08 | Fermeture et réouverture dans la seconde | Rupture, nouvelle époque, aucune paire traversante |
| T09 | Démarrage sans état antérieur | UNKNOWN_SESSION jusqu’à preuve de reprise |
| T10 | Limite fictive 500 ms, d = −1, 0, 500, 501 ms | SOURCE_AHEAD, accepté, accepté, STALE |
| T11 | Temps absent, recul source, règle absente | NO_SOURCE_TIME, SOURCE_REGRESSION, POLICY_UNSET respectivement |
| T12 | 60 photos admissibles identiques sans contexte | 60/60 admissibles, 59/60 paires, taux de changement 0 |
| T13 | Minute sans paire admissible | Taux null, jamais 0 par défaut |
| T14 | Passage horaire avec puis sans preuve de continuité | Comparaison autorisée puis exclue dans les deux scénarios respectifs |
| T15 | Fichier absent ou JSON tronqué | Lacune ou corruption tracée, aucune validation silencieuse |
| T16 | Même manifeste rejoué deux fois | Valeurs, états, motifs, effectifs et références identiques hors métadonnées d’exécution |
| T17 | Ajouter des événements strictement futurs | Aucun changement des mesures closes antérieures. Une correction tardive crée une révision |
| T18 | Spreads de 1 et 3 pb, puis ensemble vide | Médianes de 2 pb et null |
| T19 | Deux contrats distincts ou deux places au même instant | Aucun mélange et aucune transition entre séries |
| T20 | Seconde dupliquée et autre seconde absente sur 60, reste valide | 60 photos, 59 secondes présentes, 58 admissibles au maximum |

## 7. Décision de passage et journal

**F03-02 proposé.** Calculateur hors ligne, lecteur contrôlé, manifeste, tests T01 à T20 et comparaison à une référence indépendante. Vérifier la compatibilité des modules existants avant de les réutiliser. Aucun nouveau collecteur, déploiement, modification de HIST-08 ou usage décisionnel.

**F03-03 proposé.** Rejouer les trois fichiers identifiés par les empreintes de F03-00, heure UTC [13 h, 14 h[ du 27 décembre 2026. Retrouver 64 800 clés, 64 743 secondes présentes, 57 absences, zéro doublon, 519 écarts négatifs et 2 840 écarts supérieurs à 2 000 ms. Vérifier également les 18 effectifs par place et actif. Toute divergence impose une explication. Cette heure déjà examinée sert à la régression uniquement. Étendre ensuite à des données distinctes, avec critères gelés.

**Condition de passage.** Tous les tests obligatoires doivent réussir. Exiger une justification pour chaque clé absente ou exclue, aucune paire illicite, aucune confusion entre null et zéro et aucune différence inexpliquée avec la référence. La qualification réelle F03-04 restera séparée de la conformité logicielle. Toute règle modifiée après examen des résultats exige une nouvelle version et une période indépendante.
