# RADAR-OPT-01 : capture L5, précision de la règle S6

Écrit le 2027-01-01, avant toute ligne de code. Mandat : contre-revue GPT et Mathieu du 01/01/2027 07:14Z. Base : R3.1.1,
8c3fc024e456647a616eb223aaf9cf667210bdd4, inchangée. **Aucun seuil du protocole V2 ne change** : S6 reste à 120 s. Ce texte dit seulement comment il se mesure.

## Défaut

Six lectures manquées, 140 s entre deux observations valides : OK. Le délai n'était mesuré que pendant les lectures manquées, sur l'horloge murale seule.
La lecture valide suivante remplaçait la dernière heure sans regarder le délai.

## Cinq durées, jamais mélangées

| Durée | Mesure | Rôle |
|---|---|---|
| Intervalle entre deux tours | `longest_gap_s` | S4, inchangé |
| Intervalle entre deux observations valides d'un même actif | `longest_asset_observation_gap_s` | **S6 : violation au-delà de 120 s** |
| Temps cumulé des intervalles contenant une lecture manquée | `asset_unobserved_total_s` | descriptif |
| Absence du classement d'un actif qui a encore son fichier | `longest_out_of_ranking_s` | descriptif |
| Âge du contenu : heure du tour moins `read_ms` | `oldest_content_age_s` | descriptif |

## Observation valide

Un tour a vu le fichier sur le disque et l'a lu, ou a vu qu'il n'a pas changé. Un fichier inchangé mais lisible est donc observé. Ne sont pas des observations :
une lecture manquée, même pour une copie de contrôle d'un fichier inchangé ; une version impossible à reconstruire.

## Calcul

1. À chaque observation valide, le délai depuis la précédente est mesuré **avant** de la remplacer.
2. Le délai est le plus long des deux horloges, arrondi à la milliseconde, précision de la capture. 120,000 s est admis, 120,001 s ne l'est pas.
3. Une violation de S6 suffit pour NON_CONCLUANT, même si S4 tient.

## Intervalles sans début ou sans fin observés

| Cas | Traitement |
|---|---|
| Actif présent au premier tour | l'intervalle commence au premier tour ; un premier tour non lu viole déjà S7 |
| Actif entré ensuite et non lu | l'intervalle commence au tour **précédent**, dernier moment où l'on sait que le fichier n'existait pas : durée majorée |
| Actif disparu pendant une interruption | l'intervalle se ferme au tour qui constate la disparition |
| Actif revenu après une disparition constatée | nouvel intervalle ; l'absence du disque a été vue, elle n'est pas un trou |
| Interruption encore ouverte au dernier tour | la durée réelle est inconnue : l'intervalle est listé dans `unresolved_gaps_at_end` et donne **toujours NON_CONCLUANT**, même sous 120 s |

Le dernier point n'est pas un nouveau seuil : S6 exige 120 s au plus, et rien ne le prouve quand la fin manque.
