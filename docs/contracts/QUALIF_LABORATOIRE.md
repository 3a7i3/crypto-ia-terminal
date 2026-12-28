# Laboratoire de mesure (F01 à F08)

Outils hors ligne pour chercher ce qui rend une mesure fausse. Ils lisent des copies de l'historique ; ils n'écrivent rien en production,
ne contactent aucun service et ne qualifient rien. La qualification reste réservée à la contre-revue et à l'opérateur.

| Module (`research/qualification/labo/`) | Rôle |
| --- | --- |
| `graphe.py` | Dépendances bloquantes et partielles des 62 mesures ; mesures les plus critiques |
| `diagnostic.py` | Pour une minute : état de chaque mesure, cause première, ce qu'elle invalide. Aucun score global |
| `rejeu.py` | Ce que la machine savait à un instant, contrôle d'un historique, recherche de valeurs prises au futur |
| `mesures.py` | Valeurs par minute finie, famille par famille, pour le rejeu |
| `comparer.py` | Deux calculs ou deux versions sur les mêmes entrées : écarts, couverture, cas non comparables |
| `pannes.py` | 59 pannes : entrée minimale, résultat attendu, suites |
| `persistance.py` | Expériences F08-E02 et F08-E03 |
| `campagne.py` | Contrôle avant départ et rapport d'une période ; un point inconnu bloque le départ |
| `registre.py`, `experiences/` | Une fiche par expérience, échecs compris |

Commande unique : `python -m research.qualification.labo`, sans argument, donne la liste des usages.

## Règles

- **Horloge virtuelle.** L'historique est écrit dans l'ordre où la machine l'a appris. Le couper à un instant rend ce qu'elle savait alors.
  Une transaction de l'ancien format n'a pas d'heure de réception : elle suit la place qu'elle a dans le fichier.
- **Panne.** Le résultat attendu est écrit avec le cas. `NON COUVERT` veut dire que rien ne vérifie cette panne ; `limite` nomme ce qui la verrait.
- **Expérience.** Hypothèse, protocole et critère d'abord ; `avant_lecture` dit si c'était vraiment avant. Écrite après lecture, une hypothèse
  non réfutée reste exploratoire. Une donnée déjà lue ne peut plus être présentée comme jamais consultée (empreinte SHA-256).
- **Comparaison.** Deux versions d'un même calcul qui s'accordent ne prouvent rien : `calcul_independant` vaut faux par défaut.

## Limites connues

| Panne | Pourquoi l'historique ne la voit pas | Ce qui la verrait |
| --- | --- | --- |
| A06, transactions publiées 30 s trop tard | Une transaction de la minute suivante fait croire la minute finie | Attendre 60 s avant de s'en servir |
| B06, perte sans trace | Aucun numéro continu commun aux six exchanges | Bougie officielle |
| C08, somme de contrôle | Le collecteur ne la vérifie pas | Rien aujourd'hui |
| C09, taille de contrat fausse | Tous les montants sont faux ensemble | Bougie officielle |
| C11, vieux carnet renvoyé avec une heure neuve | Il paraît frais | Comparaison entre exchanges, sans dire lequel a tort |
| D05, comptant et perpétuel mélangés | Le comptant n'est pas collecté | Rien aujourd'hui |
| F06, positions HTX fausses au démarrage | La première valeur sert de référence | Dix minutes de lecture |

Sur 59 cas, 57 donnent le résultat attendu, limites comprises, et deux ne sont pas couverts (C08, D05). Des pannes inventées ne prouvent pas que toutes les pannes réelles sont couvertes.
