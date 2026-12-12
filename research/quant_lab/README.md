# Q01–Q07 · Reprise du laboratoire, 12 décembre 2026

État de référence du dépôt e9f125889db8. Études exploratoires hors ligne. Aucun résultat ne justifie une entrée PAPER ou réelle. Le code regroupe les copies Q02 identiques et isole les sorties. Les rapports texte sont les références historiques à reproduire.

## Rejouer depuis la racine du dépôt

Sur la machine qui détient les données, utiliser Python 3.10.12 et Bash, sans sudo. Le chemin de sortie doit être neuf. Les archives de marché, les journaux opérateur et les identifiants privés restent hors Git. Les empreintes du manifeste et des fichiers sont vérifiées. Un environnement de compression différent peut modifier les octets gzip de Q03 et provoquer un arrêt. Examiner cet écart avant toute modification des empreintes.

```bash
lab=research/quant_lab
bash "$lab/replay.sh" "$HOME/mdl/datasets/history/history-20261212T032003Z" "$HOME/reproduction-q01-q06"
PYTHONPATH=. python3 -B "$lab/q07-v1/audit.py" "$HOME/rejeu-20261210T020324Z-book.d" "$HOME/rejeu-20261210T020324Z-trades.SekLOC" | cmp - "$lab/q07-v1/bilan.json"
```

Le premier lanceur définit Q_LAB_DATA et Q_LAB_OUTPUT pour ses sous-processus. Les notes DECISION.md de chaque étape datent des essais initiaux. Pour une nouvelle reproduction, suivre le lanceur ci-dessus. Sans les archives, seul le contrôle synthétique Q02 est directement accessible par import depuis q02-v1 avec python3 -c 'import q02; q02.test_edges()'.

## Journal des décisions

- Q01. Audit du moteur b1412b66e67e dans research/decision_lab. 32 paires MEXC spot, 4 319 bougies 1h, 1 079 en 4h et 179 en 1j par paire. Continuité et OHLCV contrôlés sur ce lot. Pilote alimenté par Kraken spot. Vérifier le partage du plafond de volume entre ordres, les sorties intrabougie et la sélection UNKNOWN avant toute extrapolation. walkforward.py rejoue sans états MEO.
- Q02. Réintégration après dépassement de l’extrême des 24 heures passées. 11 485 événements identifiés à la clôture, dont 394 sur USAT et USDC. Le temps réel de disponibilité peut être postérieur.
- Q03. 239 394 épisodes de contact, 11 263 zones revisitées, 221 sans retour observé, une sans recul. 136 402 contacts traversent les deux bornes. Les événements partagent parfois les mêmes bougies. Les résultats futurs et les champs finaux sont interdits comme variables d’entrée.
- Q04. 5 348 comparaisons. À 4h, +2,42 pb relatifs, intervalle descriptif [−4,55 ; +8,99] pb.
- Q05. À 4h l’écart Q04 devient −12,46 pb sur la réserve interne. Volume préalable élevé associé à moins de ruptures (21,44 % contre 26,10 %). Cette association inverse a été identifiée après consultation des résultats.
- Q06. Le ralentissement à volume croissant ne confirme pas l’hypothèse. Écart +1,72 point [−1,27 ; +4,75]. Les deux fenêtres sont désormais exploratoires.
- Q07. Voir le bilan et les limites ci-dessous. Aucune modification du moteur, des permissions des archives ou du Wallet.

## Q07 · Pression directionnelle

Le rejeu épingle deux manifestes de la tranche du 10 décembre 2026 vers 02 h 03 UTC. Il vérifie les journaux, exclut les snapshots de trades, déduplique par identifiant, utilise le côté taker Kraken, et reconstruit le carnet agrégé à dix niveaux avec le moteur CRC32 existant. Il échantillonne au dernier état reçu au plus tard à chaque réception de transaction sur la fenêtre commune des journaux.

43 transactions BTC/USDT spot, 43 états VALID, 80 676 contrôles de somme réussis, zéro doublon rencontré. Achats 0,17080386 BTC, ventes 0,51567323 BTC, delta observé −0,34486937 BTC. Un cumul local peut démarrer à zéro au début du segment. La continuité de tous les trades et la synchronisation des deux flux au moteur de confrontation restent à démontrer. Le décompte VALID concerne le carnet à réception. Plusieurs transactions peuvent partager un même message. Aucune attribution à un propriétaire, retrait ou absorption.

Les bougies MEXC Q02–Q06 contiennent OHLCV. Le collecteur observability/perp_depth.py fournit la profondeur agrégée autour du milieu sur les perpétuels, sans bande de transactions signées. Ces sources diffèrent de Kraken spot. Depuis le VPS, les sondes publiques MEXC BTCUSDT trades et depth ont répondu. La transaction récente portait isBuyerMaker et un id nul. aggTrades a répondu [] pour la fenêtre 1796868205702–1796869105966 ms. La couverture historique reste inconnue. Le compte courant ne peut pas lister /srv/cat-meo/captures ni lire son ledger. L’audit porte sur les copies accessibles. La campagne de qualification 24h est distincte.

Références Kraken [transactions](https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/trade) et [carnet](https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/book).

## Mandat de contre-revue pour Claude

1. Rejouer et consigner les écarts avec les références, le SHA de code, les empreintes des entrées et les versions Python et zlib. Préserver les résultats v1.
2. Auditer la chronologie des variables, les contacts multiples, la sensibilité au choix des témoins, la définition des stablecoins et les dépendances entre actifs. Distinguer conditionnel au contact et prédiction en amont.
3. Sur les copies Kraken, quantifier trous de séquence, événements simultanés, décalage des horloges et fraîcheur par niveau. Vérifier si le carnet est exploitable juste avant le trade. Distinguer un volume exécuté d’une simple variation de taille affichée.
4. Proposer un protocole prospectif sur un seul instrument avec transactions et carnet synchronisés. Définir les critères de refus avant collecte et soumettre les modifications à revue. Aucun raccordement automatique au pilote.
