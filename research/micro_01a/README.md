# MICRO-01A · Rejeu à heure de coupure fixe

Module de recherche hors ligne, en bibliothèque standard Python 3.10+. Il ne démarre aucun service et ne modifie ni PAPER, ni la collecte, ni les stratégies. Les fichiers de test sont synthétiques.

## Reproduire depuis la racine du dépôt

```sh
python3 -m unittest discover -s tests -p 'test_micro_01a.py'
python3 -m research.micro_01a < requete.json > panel.json
python3 -m research.micro_01a.archive 1798261200000 1798300800000 < heures.json > diagnostic.json
```

Le diagnostic accepte un tableau de documents `market-tape-hour/1` des sept actifs sur la plage demandée. La paire et l'heure identifient un document unique. Les bornes sont les fins d'heure UTC en millisecondes, incluses. On peut limiter le document aux intervalles de couverture OKX et aux minutes 45 à 59. Une archive finale ne donne **jamais** de ligne admissible. Les valeurs en sortie servent au contrôle des calculs.

Pour essayer le second appel sans fichier de marché, produire une requête synthétique à l'aide des mêmes objets que les tests.

```sh
PYTHONPATH=tests python3 - <<'PY' | python3 -m research.micro_01a
from test_micro_01a import T, DELAY, encode, version
print(encode(dict(first_ms=T, last_ms=T, calculated_ms=T+DELAY,
                  versions=[version(), version("kraken")])))
PY
```

Une heure, sept lignes attendues, une ligne BTC admissible et six exclusions pour sources absentes. En cas d'erreur de structure globale, le processus rend un code de sortie non nul. Un défaut dans un document identifiable est localisé sur la ligne.

## Contrat d'observation

Le rejeu lit une requête JSON avec `first_ms`, `last_ms`, `calculated_ms` et `versions`. Les deux bornes sont des fins d'heure UTC incluses, sur 70 jours au maximum par appel. Le calcul doit être daté au plus tôt à la dernière coupure. Conserver sa date initiale pour reproduire la même ligne. Fractionner par jour pour limiter la mémoire. La grille fixe contient ADA, BTC, DOGE, ETH, LINK, SOL et XRP, indépendamment des ordres et de l'interface.

Chaque élément de `versions` déclare une version complète de source, jamais un incrément.

| Champ | Ruban | Référence |
|---|---|---|
| asset / t_ms | BTC / fin T de l'heure UTC | même actif et T |
| feed | okx | kraken |
| instrument / unit | BTC-USDT-SWAP / USDT | BTC/USDT:spot / BTC |
| doc | market-tape-hour/1 | decision-lab-candles/1, KRAKEN_PUBLIC_OHLC |
| evidence | observed | observed |
| observed_ms | première observation complète de cette version | même définition |

Les alias du collecteur Kraken pour BTC et DOGE sont XBT et XDG. La série 1 h doit comprendre les 25 dernières clôtures consécutives. La version compacte peut écarter les bougies antérieures et les autres unités de temps en conservant la provenance.

**Frontière de confiance.** L'observateur externe doit attester les métadonnées, la place, l'unité et la première lecture complète, authentifier les octets et garder la trace de l'horloge. Ce module ne peut pas prouver la sincérité d'une déclaration `observed`. La date de lancement commune `fetched_at_s`, la date de modification et le temps de marché ne prouvent pas cette première lecture. Une archive historique ou une heure inconnue reste hors étude. La somme SHA-256 de chaque enveloppe JSON canonique sert à comparer les versions. Elle ne remplace pas la preuve du fichier source.

Pour T, ne retenir que les versions observées au plus tard à **T + 120 000 ms**. Sélectionner la dernière par flux. Une collision au même instant est rejetée. Une correction après ce seuil ne change aucune variable ni empreinte de la ligne. Les compteurs de versions tardives ou non attestées sont conservés hors des lignes. Ne jamais utiliser les métadonnées d'audit comme variables prédictives.

## Calculs et contrôles

- Intervalle OKX de T moins 15 minutes à T exclu. Une seule plage de couverture doit l'englober. Les 15 prix minute sont exigés pour la comparaison commune. En cas de silence intégral couvert, le volume et le compteur valent zéro, les ratios restent inconnus.
- Base prix-volume uniquement. Rendements Kraken à 1 h, 4 h et 24 h, amplitude de la dernière heure divisée par l'ouverture et volume de base. Pour OKX, rendement sur 15 minutes, amplitude divisée par l'ouverture et volume en USDT. Le contexte complet MEO et les règles du pilote ne sont pas reproduits.
- A = (achats − ventes) / volume. B = logarithme naturel de 1 + compteur avant regroupement. C = montant maximal regroupé / volume. Une exécution regroupée n'identifie ni un acteur ni un ordre parent. Les niveaux sont déjà arrondis au centime. Si un groupe manque pour une minute active, le test commun est exclu.
- `panel.outcome(row, version, evaluated_ms)` fournit séparément une étiquette à T + 1 h sur la même référence après observation. Hausse stricte = 1, égalité ou baisse = 0. Une cible absente ou invalide interdit la notation. `eligible` qualifie les entrées uniquement. Réserver les lignes sans étiquette et appliquer exactement les mêmes exclusions aux modèles comparés.
- `expected` compte les couples actif–heure. `both_seen` compte les couples ayant deux versions sélectionnées, avant validation des contenus. `usable` exige toutes les variables communes. Les motifs d'exclusion peuvent se cumuler sur une ligne.

## Passage éventuel à MICRO-01B

Les requêtes du pilote démarrent à la minute 02. Fixer la coupure à cette même seconde peut exclure le lot entier. Mesurer la disponibilité avant tout changement de délai. Une autre coupure impose une version distincte, décidée avant l'évaluation, sans remplacer les résultats de cette version.

Sur 70 jours, prévoir 11 760 couples actif–heure. Un budget indicatif de 32 Kio par couple pour les deux extraits compacts, les preuves et les lignes représente 367,5 Mio par copie. Les révisions, sauvegardes, index et la rétention des données brutes exigent un budget séparé. Mesurer le volume et définir la politique de saturation avant installation. Aucune purge, collecte prospective ou activation dans ce lot.
