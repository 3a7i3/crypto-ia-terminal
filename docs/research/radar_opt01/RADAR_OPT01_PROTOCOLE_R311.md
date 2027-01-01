# RADAR-OPT-01 R3.1.1 : verdict des preuves, écrit avant le code

Écrit le 2027-01-01, avant toute ligne de code. Mandat : contre-revue GPT et Mathieu du 01/01/2027 05:11Z. Base : R3.1,
ed754dbfaca8ec0682ae8e1d2a818ed5eab93738, qui reste inchangée. Le protocole R3.1 et tous ses seuils s'appliquent sans modification.

## Défaut

`judge()` lit tous les journaux sous un seul `try`. Une lecture en échec efface aussi les fichiers de preuve et les journaux déjà lus : une divergence
connue devient NON_CONCLUANT.

## Règle

FAIL l'emporte sur NON_CONCLUANT, qui l'emporte sur OK. Cinq étapes séparées ; l'échec de l'une ajoute un doute et n'enlève rien aux autres :

1. inventaire du dossier : les noms `divergence-*` suffisent, sans les ouvrir ;
2. lecture de chaque journal, un par un ;
3. analyse de chaque ligne ; ce qu'elle dit d'une divergence est retenu **avant** le contrôle de sa forme ;
4. marque `.preuve-perdue` à côté des bougies ;
5. complétude : chaîne, numéros, nombre de passes, code, taille.

- Divergence démontrée : fichier de preuve, marque, ligne `divergence`, ligne de fin avec une liste `divergent` non vide ou un verdict FAIL.
- Une ligne coupée mais qui porte encore `"kind":"divergence"`, ou une liste `divergent` commencée, est aussi une divergence : le programme
  n'écrit ces mots dans aucun autre cas.
- Erreur d'accès sans divergence démontrée : NON_CONCLUANT, avec le nom et la cause.

## Portée

`judge()` seulement. Ni l'écriture du journal, ni l'index, ni les bougies. Seul effet attendu ailleurs : l'empreinte des règles change, car elle
couvre `bars_proofs.py` ; un index de R3.1 serait donc refait une fois. Le reste de l'index et tous les fichiers publiés doivent être identiques.
