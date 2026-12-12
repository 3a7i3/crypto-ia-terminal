# Q03 v1 — MEXC spot, 1 h
Source Q02 figée par ZONE_HASH, historique par MANIFEST. Les données restent sur cat-operators.
Une ligne par zone dans registre.jsonl.gz. Ordre des événements par heure de clôture UTC en millisecondes.
Une intersection inclusive entre plage horaire et zone ouvre un contact. Une heure sans intersection est nécessaire avant tout nouveau contact. Le délai du premier contact est mesuré au début de son heure. Un passage par saut de prix sans recoupement est signalé séparément.
origin désigne le côté initial, beyond le côté opposé. La rupture et la reconquête exigent une clôture extérieure. Un retest est un nouveau contact depuis le côté opposé après rupture. rejection_close désigne un contact refermé côté initial dès sa première heure. both_sides indique un débordement des deux bornes, sans séquence intrahoraire connue.
approach_bp_per_h mesure le déplacement signé sur trois heures avant contact, divisé par trois. volume_ratio compare le volume de la première heure du contact aux 24 précédentes. La pénétration mesure la fraction de largeur couverte depuis le côté approché, plafonnée à 1.
Les réactions sont des variations signées en points de base depuis la clôture du premier contact. up_bp et down_bp incluent zéro. Une échéance incomplète vaut null. Ne jamais lire un résultat avant son propre known_ms. Le nombre final de touches et les états finaux sont rétrospectifs. Les zones restent observées jusqu’à la fin de l’archive, même après rupture. Plusieurs zones peuvent partager une bougie.
Lecture : python3 lire.py 5f2396170872
Vérification : sha256sum -c checksums puis python3 -B verify.py
Rejeu : python3 -B q03.py nouveau.gz puis cmp nouveau.gz registre.jsonl.gz
