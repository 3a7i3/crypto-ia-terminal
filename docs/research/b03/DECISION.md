# B-03 · Convergence C · 15 décembre 2026 UTC

Statut proposé pour contre-revue. Aucune autorisation de fusion ou d'installation. Base d5049bd210c4deccfd39f0885bbb31de25bb2a59. Le collecteur est identique à celui de #692 à 63bb212, avec le correctif 261e418. Le client reprend le hook de #693 à 5f5422f. Les deux PR restent indépendantes. Un seul lecteur Python qualifie les 40 couples.

## Contrat et risques de transition

GET /api/operator/v1/meo/perp-depth?contract=3 est le seul accès v3. Sans version, réponse 503 UPGRADE_REQUIRED. Le client exige le schéma perp-depth/3 et refuse les réponses historiques. L'ancienne combinaison conserve A-11. Un ancien client hors ligne peut encore montrer des données déjà chargées. Le serveur ne peut pas les effacer. Avant toute transition ou restauration, démontrer le masquage en amont et le renouvellement des clients. Ne pas rétablir le service historique comme source qualifiée.

Seuil inclusif 2 000 ms. Seules les lignes FRESH exposent un prix et status ok. RECEIPT_ONLY reste identifiable sans entrer dans les calculs. UNVERIFIED indique une référence absente ou invalide. La référence est structurelle. Le verrou est vérifié à la lecture. Ni l'un ni l'autre ne prouve l'origine cryptographique ou la continuité de session. La couverture temporelle ne qualifie aucune décision.

Le client impute le trajet entier et retient le plus grand temps écoulé des deux horloges. Une réponse identique ne recharge pas le délai. Après recul serveur, une nouvelle lecture en progression est exigée. La cadence de l'Accueil passe de cinq secondes à une seconde après réponse. Le rendu reste soumis à la planification du navigateur. Le coût sur hôte reste inconnu.

## Journal des essais isolés

- Python 3.12, ccxt 4.5.97, kit V04-FINAL hors Git vérifié. 330 tests ciblés réussis, avertissements de dépendances. Commande avec V04_KIT pointant vers le kit extrait
  `python -m pytest -q tests/perp_depth_v04 tests/test_operator_api*.py tests/test_operator_market_api.py tests/test_meo*deploy.py`
- Rejeu OKX sur 81 entrées, deux passages identiques. Tests de fin de processus, dont annulation absorbée. Aucun essai Python 3.11 local.
- `python -m research.v04_final.replay_b02 /chemin/03_MATRICE_DIFFERENTIELLE.json` utilise les entrées synthétiques du rapport. Les cas de documents et les groupes C42 et C43 sont reconstruits. 47 attendus déterminés respectés. C37 UNKNOWN donne QUALIFIED sur ancienne référence structurellement valide. Voir matrice.txt. Aucune conclusion sur la session active.
- Le test Python confronte la réponse FastAPI au fichier synthétique depth-v3.json consommé par les tests Accueil et Marché. C43 donne 100 005 et 2/8, trois réceptions seules. Un décalage du contrat casse la comparaison.
- Depuis frontend, tsc --noEmit, vite build et vitest run --maxWorkers=3. 1 162 succès, 147 ignorés. Cas dynamiques réécrits sur le hook avec décalages de ±1 s et ±1 h, transport 0/300 ms, veille, retour, perte réseau, réponse répétée et recul serveur. Les scripts originaux B-02 et leurs 128 traces par état ne sont pas rejoués à l'identique.
- Chromium tactile émulé à 360, 384 et 412 px, les deux vues compilées alimentées par la réponse synthétique C43. Réponse suivante retenue. Retrait du prix et compteur à zéro observés à environ deux secondes. Aucun débordement horizontal du document. Voir mobile.txt.
- `python research/v04_final/sandbox_rehearsal.py --out /chemin/neuf --cycles 2` avec faux exchanges et processus locaux. 119 sondes et quatre refus UNLOCKED contrôlés. Les sondes ne constituent pas une surveillance continue.

## Prochaine décision

Contre-revue du candidat. Restent ouverts C37, vérification du relais et du verrou sous la sandbox réelle, test sur S24+, charge, endurance et reprise. Aucune admission R6. Aucun changement de PAPER.

## B-05 · Correctif de restauration après B-04

C37 reste indéterminé. QUALIFIED dans matrice.txt décrit le résultat du lecteur, pas la preuve d’une session active. book_ref ne valide que la structure et les identifiants attendus. Le rejeu B-03 est un contrôle ciblé du lecteur et de l’API. Les 414 observations de B-04 relèvent du banc indépendant.

La répétition B-05 remplace celle de B-03 pour la restauration. Deux cycles locaux, 256 sondes au total. Phase protégée de la sortie confirmée du collecteur v3 au prochain lancement v3 ou à la fin des sondes. Sur chaque URL, 44 réponses 503, zéro 200 et neuf erreurs de connexion. Les erreurs ne valent pas refus. Quatre contrôles UNLOCKED comptés dans la chronologie. Les deux API restaurées démarrent avec MEO_PERP_DEPTH_PATH=/dev/null/books.json et laissent le producteur historique écrire ailleurs. Sans cette surcharge, le test négatif échoue sur 200 raw/1.

Les deux tests de vue simulent offline avec un onglet ouvert avant expiration. Retirer la condition failed de l’Accueil ou du calcul des sources du Marché fait échouer le test correspondant. Mutations retirées. Vitest 1 164 réussis et 147 ignorés, TypeScript valide, quatre tests de procédure réussis. Aucun changement du code applicatif. Ces observations ne qualifient ni les clients hors ligne déjà chargés, ni la configuration systemd, ni le relais réel, ni l’endurance.
