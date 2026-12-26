# MICRO-01B · Observation prospective de disponibilité

Branche dépendante de MICRO-01A. Linux, Python 3.10 ou ultérieur. Aucun minuteur installé. Les seuls accès en écriture du module concernent le répertoire de sortie dédié, à fournir séparément des données PAPER. Aucun appel réseau.

## Contrat d'exécution proposé

Un lancement par heure, idéalement à H+90 secondes UTC, au plus tard à H+110 secondes. L'appel dure jusqu'après H+240 secondes. Le lecteur prend en entrée les répertoires du ruban actif et des univers Kraken. Invocation pour une heure après autorisation de la mise en service uniquement.

```sh
python3 -m research.micro_01a.observe --tape "$TAPE" --universe "$UNIVERSE" --out "$ARCHIVE"
```

Le compte devra lire les sources sans pouvoir les modifier. Vérifier la synchronisation UTC de l'hôte avant activation. Un écart de plus de 500 ms entre horloge civile et monotone pendant la mesure interrompt le passage. Ce contrôle ne prouve pas à lui seul l'exactitude absolue de l'heure.

- Deux seuils inclusifs, H+120 et H+240 secondes. Même quart d'heure clos OKX et même bougie de référence Kraken. Le pilote reste indépendant. L'horizon jusqu'à la clôture suivante est respectivement de 58 et 56 minutes.
- Pause de trois secondes entre les balayages. Le premier instant validé est celui de la lecture vérifiée par cet observateur. Il peut être postérieur à la publication réelle. Les entrées Kraken exigent une empreinte conforme et un seul fichier par paire et heure de lancement. Une erreur sur la dernière lecture rend la source indisponible au seuil concerné. Chaque source doit avoir été interrogée dans les dix secondes précédant chaque seuil.
- Le fichier publié contient les deux lignes par paire et les versions compactes nécessaires à leur rejeu. Les versions intermédiaires ne sont pas toutes conservées. Les compteurs de défauts portent sur les tentatives de lecture. Les métadonnées du second seuil ne doivent jamais entrer dans le modèle du premier.
- Publication par lien atomique sans remplacement, verrou, plafond logique de 1 Gio et réserve libre de 2 Gio. Aucun effacement automatique. En cas de panne avant la fin du passage, l'heure entière est manquante. Le premier lot devra mesurer les tailles réelles sur disque avant toute projection sur 70 jours.

## Vérification

```sh
python3 -m unittest discover -s tests -p 'test_micro_01*.py'
```

Pour un intervalle fixe, appeler coverage(Path(dossier), premiere_fin_ms, derniere_fin_ms) dans research.micro_01a.observe. Les deux bornes sont incluses. Le rejeu contrôle la cohérence des empreintes et des deux séries. Une modification coordonnée de toutes les preuves reste hors de ce contrôle interne.

Les catégories both, only2, only4, neither comptent les couples disponibles aux deux seuils, uniquement au premier, uniquement au second ou à aucun. Ajouter sept couples par heure manquante pour retrouver le nombre attendu. Publier les heures manquantes séparément et comparer le gain net (only4 moins only2) sur les passages réalisés. Ne choisir aucun seuil à partir de résultats financiers. Une éventuelle adoption de H+4 s'applique à la recherche uniquement.

## Journal

Développement isolé et vérification sur scénarios contrôlés. La qualification en temps réel, les droits de lecture, les limites de capacité sur les données réelles et l'activation restent à valider séparément. Aucun changement des horaires du pilote ni de la version H+2 par défaut.
