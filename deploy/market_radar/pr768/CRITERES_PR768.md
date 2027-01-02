# PR 768, calcul allégé du Radar : installation et critères des 24 heures

Écrit le 2 janvier 2027, **avant toute installation**. Les critères ne changeront pas après observation.
Fusion : `48f0b10a93b2835691fe689a86aa70134893f521`, accord de Mathieu à 06:06 UTC. Rien n'est installé.

## Ce qui change

Deux fichiers du Radar, `bars.py` et `bars_collect.py`. Mêmes appels aux exchanges, même classement, mêmes fichiers.
Le code installé, `0924a1bed318`, est aussi plus ancien pour `venues.py` : deux lignes y ajoutent des durées de bougies
que le Radar ne demande pas.

Seule la minuterie `cat-market-radar` est mise à jour. L'API, l'écran, PAPER et les collecteurs ne redémarrent pas.
Le Radar ne publie pas pendant une à quatre minutes.

## Quand

Après le bilan A1, l'installation de la 769 et ses 24 heures complètes, avec un accord distinct de Mathieu.
Le prévol refuse si la 769 n'est pas en place ou tourne depuis moins de 24 heures.

| Commande | Effet |
| --- | --- |
| `bash installer-768.sh prevol SHA` | lecture seule |
| `sudo bash installer-768.sh installer SHA` | prévol, fin normale de la passe en cours, installation, contrôles ; tout échec remet `0924a1bed318` |
| `sudo bash /root/radar-768/installer-768.sh retour` | remet `0924a1bed318`, sans conversion de données |

`SHA` est le commit de fusion ci-dessus. Lancer de 4 à 9 minutes après un quart d'heure, hors de 02:30 à 05:30 UTC
(20:30 à 23:30 à Mexico). Le paquet réunit ce dossier, `install.sh` et les deux unités de `deploy/market_radar/`.

## Mesure

Aucun témoin à lancer : le système note déjà le temps de calcul, la durée et le résultat de chaque passe.

- **Avant** : les 24 heures qui précèdent l'installation, avec la 769 en place.
- **Après** : 24 heures, à partir de dix minutes après l'installation.

`bilan_768.py` compare les deux périodes. Une passe de quart d'heure est la première qui publie un nouveau quart
d'heure. Elle relit les volumes et coûte environ le double : elle se juge toujours à part.

## Critères de GPT et façon de les compter

| Critère | Compté ainsi | Sinon |
| --- | --- | --- |
| Équivalence totale | mêmes réponses des exchanges rejouées, zéro fichier différent | non tenu |
| Gain de calcul médian de 15 % | médiane du temps de calcul des passes ordinaires | non tenu |
| P95 dégradé de 5 % au plus | P95 du temps de calcul, ordinaires et quarts d'heure séparés | non tenu |
| P95 de la durée | même seuil de 5 % | non concluant, à expliquer |
| Quarts d'heure à part | 90 mesurés au moins dans chaque période, aucun absent après | non concluant ; non tenu s'il en manque un |
| Aucune perte attribuable | aucune passe en échec dans les deux fichiers changés ; contrats non lus et bougies en échec : 0,1 point de plus au maximum | non tenu |
| Cause d'un échec inconnue, ou plus de 1 % de passes en échec | chaque message est listé | non concluant |
| Aucun redémarrage imprévu | services permanents et machine, comparés avant et après | non tenu |
| Univers et volumes comparables | contrats, cryptos classées, contrats par exchange et bougies écrites : 5 % d'écart au plus entre médianes | non concluant |

**Retour arrière sans attendre la fin** : trois passes de suite en échec dans les fichiers changés, un quart d'heure
absent pour cette cause, ou un fichier publié refusé par l'API.

Le résultat du bilan est une proposition. Le verdict appartient à Mathieu.

## Pourquoi la durée ne décide pas seule

Essai du bilan sur le journal réel, **avec le même code des deux côtés** :

| Comparaison | Calcul médian | P95 du calcul | P95 de la durée |
| --- | --- | --- | --- |
| 31 décembre au 1er janvier, contre la veille | −3,4 % | −3,3 % | −8,7 % |
| Nuit du 1er au 2 janvier (11 h), contre les 24 h précédentes | +1,1 % | +2,3 % | +10,2 % |

Ces chiffres concernent les passes ordinaires. À code égal, la durée varie donc déjà de près de 10 % avec la charge de
la machine. Le temps de calcul varie de 1 à 4 % : il permet de juger un gain de 15 %.

Trois à cinq passes échouent aussi chaque jour avec l'ancien code, sur environ 1 300. Les deux causes vues sont une
réponse coupée par un exchange et des prix de MEXC non lus. Exiger zéro échec condamnerait n'importe quelle version :
seules comptent les pannes du code changé et les causes inconnues.

Un Radar plus rapide fait aussi plus de passes par heure, au plus 60 (53 à 55 aujourd'hui). Le gain total par heure sera
donc plus petit que le gain par passe. Le bilan affiche les deux.

## Déjà vérifié

- **Équivalence**, rejouée le 2 janvier sur le code fusionné : 32 vraies passes, 6 826 fichiers, aucun différent.
  Six passes rejouées aussi avec Python 3.10, la version du serveur : 1 274 fichiers, aucun différent.
- Calcul hors du serveur, passes ordinaires : médiane de 8,1 s puis 5,8 s. Le gain sur le serveur reste à mesurer.
- 317 tests du Radar et des bougies sur l'arbre exact de la fusion.
- Installation répétée hors du serveur : 31 contrôles réussis, dont trois pannes suivies de la remise de l'ancienne
  version. systemd y est simulé ; l'installation réelle n'a jamais tourné.
- Bilan : 13 cas fabriqués (`essai_bilan.py`), dont chaque type d'échec ci-dessus.
