# F08 · Volatilité, tendance, compression et état du marché

Calcul de recherche, hors ligne. Ni `regime_detector.py` ni `advisor_loop` ne sont modifiés ou lus. Rien n'est qualifié ici.

| Mesure | Définition | Quand elle manque |
| --- | --- | --- |
| Volatilité | √Σr² sur bougies de cinq minutes, en points de base | bougie absente dans la fenêtre : `null` |
| Tendance | déplacement net / chemin parcouru, de −1 à 1 | idem ; prix immobile : 0 |
| Accélération | `z0` et `z1` de `ex_mkt_03.dynamique` | passé trop court : `null` |
| Compression | volatilité d'une heure sur celle de huit heures, puis rang | idem |
| Agitation | calme, ordinaire, agité : rang de la volatilité dans les sept jours d'avant (20 et 80 %) | moins de deux jours de passé : aucun état |
| Direction | hausse, baisse, aucune : rang de la tendance (80 %) | idem |

Chaque état est jugé sur cinq durées, de 2 à 8 heures. Il faut quatre durées sur cinq en accord ; sinon l'état est `INDÉTERMINÉ`. Le passé comparé
ne chevauche jamais la fenêtre jugée. Les limites de rang sont proposées, pas validées. La part des durées en accord n'est **pas** une probabilité.

**Hypothèses réfutables** : l'état d'agitation est encore le même huit heures plus tard plus souvent que le hasard ; l'état de direction aussi.
Chacune est réfutée si la part observée ne dépasse pas celle du hasard sur des données nouvelles.

`python -m research.qualification.f08_regimes BOUGIES.json BTC_USDT 0.1`

## Mesuré le 2026-12-28

60 jours de bougies officielles MEXC de cinq minutes, BTC, ETH et SOL, sans trou.

- **Bruit d'un pas de prix** : 0,03 à 3,3 % d'états changés, sous le critère de 5 %.
- **Agitation**, durées toutes d'accord : même état huit heures après dans 57 à 67 % des cas de la seconde moitié, contre 31 à 37 % au hasard. Environ
  50 cas par actif, et les trois actifs bougent ensemble : c'est encourageant, pas établi.
- **Direction** : 75 à 81 % contre 69 à 71 % au hasard dans la seconde moitié, et rien de net dans la première. **Aucune preuve qu'elle dure.**
- **Contrôle sur 60 jours jamais lus** (30/08 au 29/10, critère écrit avant lecture) : l'agitation dure encore dans 48 à 59 % des cas contre
  37 à 39 % au hasard, mais la probabilité corrigée vaut 0,0555 pour les trois cryptos. **Critère non atteint, hypothèse non confirmée.**
  Direction : 67 à 74 % contre 67 à 71 %, rien.
- L'agitation change 11 à 12 fois par jour, la direction environ 30 fois.

**Pour qualifier** : 14 jours nouveaux, plus de cas indépendants, incertitude calibrée. Aucun lien avec le moteur de décision.
