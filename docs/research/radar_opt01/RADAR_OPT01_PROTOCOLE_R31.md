# RADAR-OPT-01 R3.1 : protocole, écrit avant le code

Écrit le 2027-01-01, avant toute ligne de code de R3.1. Mandat : décision GPT et Mathieu du 01/01/2027 00:19Z. Base : R3, 1f443e58e9693b9d1587ad1def8b83464cb9c6f6,
qui reste inchangée. Le protocole V2 et ses seuils C1 à C9 s'appliquent sans modification.

## 1. Portée

Trois corrections seulement : contrôle tournant, intégrité des preuves, traçabilité. Aucun changement du calcul des bougies, des demandes, du résumé, du
code de sortie, de Bitget ni de KuCoin. Option éteinte par défaut.

## 2. Contrôle tournant

- L'index de chaque actif porte `unproven` : publications par raccourci depuis la dernière preuve.
- Quatre actifs par passe : les `unproven` les plus élevés, puis l'ordre alphabétique. Plus de curseur.
- Remis à zéro seulement par une comparaison égale, ou par un calcul complet accepté et publié.
- À 64, pas de raccourci : calcul complet. Aucun actif n'a donc plus de 64 publications incrémentales de suite sans preuve.
- Index absent, illisible, faux, d'un autre code, ou fichier lu il y a plus de 30 minutes (retour après absence) : calcul complet.
- Un échec ne change ni le fichier, ni l'index, ni le compteur.

## 3. Traçabilité, par passe

| Mot | Sens |
|---|---|
| `selected` | désigné au début de la passe |
| `compared` | raccourci et calcul complet faits tous deux, octets comparés ; contient `divergent` |
| `full_rebuild` | calcul complet publié, sans raccourci |
| `skipped` | désigné, ni comparé ni refait |
| `divergent` | comparé, et différent ou refusé par le calcul complet |

## 4. Preuves

- Ligne de début écrite et forcée sur disque **avant** tout raccourci. Impossible : toute la passe en calcul complet.
- Ligne de divergence, avec les empreintes, écrite et forcée **avant** la publication. Impossible : marque `.preuve-perdue` dans le dossier des
  bougies ; tant qu'elle existe, aucun raccourci.
- Ligne de fin avec les cinq listes.
- Chaque ligne commence par un retour à la ligne, porte un numéro de passe et l'empreinte de la ligne d'avant. Un journal par jour.
- Journal trop gros : plus de raccourci ; une divergence est écrite quand même.
- Aucune panne de diagnostic n'arrête la collecte.

## 5. Verdict d'une période

**FAIL** si une divergence est connue par une ligne, un fichier de preuve ou une marque ; il l'emporte toujours.
Sinon **NON_CONCLUANT** si : journal absent ou vide, ligne illisible, chaîne ou numérotation rompue, début sans fin, fin sans début, passe avec
raccourcis mais sans comparaison, plus de 64 publications sans preuve, code inattendu ou changé, journal perdu, nombre de passes différent de celui attendu.
Sinon **OK**, pour la période écrite dans le journal seulement.

## 6. Essais exigés

Les neuf pannes de preuve déjà vues sur R3, jamais OK ; interruption réelle à chaque étape ; ligne coupée, effacée, répétée, modifiée ; index absent ;
curseur perdu ; actif en échec permanent, quatre actifs en échec permanent ; classement changeant ; mort avant la fin à chaque passe. Borne de 64
recomptée par un témoin indépendant.

Puis, sur le SHA final : toute la campagne d'équivalence (production, R0, R3, R3.1), l'ordre des demandes, et les 1 776 essais de performance refaits avec
R3.1 à la place de R3, mêmes entrées, mêmes blocs, mêmes graines. En plus, à titre descriptif : R3.1 face à R3.

Une différence trouvée en développement est corrigée et déclarée. Une différence en campagne finale donne FAIL.
