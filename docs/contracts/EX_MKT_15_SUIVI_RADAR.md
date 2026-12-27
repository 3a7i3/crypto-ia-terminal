# EX-MKT-15 · La Microstructure suit le Radar

Choix de Mathieu le 2026-12-26 (09:20Z). Constat du même jour : aucune des vingt premières cryptos du Radar n'était
lue par la collecte des transactions, limitée à dix cryptos fixes. Observation seulement : ni signal, ni ordre, ni lien
avec PAPER, P1, P2 ou P3. **Une fusion n'installe rien.**

## Règle

- Les dix cryptos fixes sont toujours lues.
- Une crypto **entre** quand un quart d'heure clos la classe dans les 10 premières du Radar, à ×2 ou plus.
- Elle **sort** une heure après son dernier quart d'heure en tête.
- Au plus 30 cryptos suivies ; au-delà, celle sortie de la tête depuis le plus longtemps laisse sa place.
- Radar arrêté, illisible ou vieux de plus de 45 minutes : la liste ne change pas.

Rejouée sur 24 h de volumes (cryptos encore classées à la fin, donc approchée) : 20 cryptos suivies en moyenne, 28 au
plus, 12 entrées par heure, plafond jamais atteint.

## Ce que l'on sait d'une crypto qui entre

- À la première lecture, le collecteur remonte jusqu'à une heure, dix appels au plus par exchange. MEXC et KuCoin ne
  rendent que leurs 100 dernières transactions.
- Avant, rien n'est connu : les bougies de transactions sont vides, jamais à zéro. `cover` dit quand chaque exchange a
  été lu.
- À la sortie, les heures lues partent sur disque et y restent 8 jours. Au retour, le même pas de prix est repris et
  rien n'est compté deux fois.
- **Biais.** Ces cryptos sont choisies parce qu'elles bougent. Leurs données ne représentent pas le marché et ne
  peuvent pas servir seules à juger une stratégie. `since_ms`, `seen_ms` et `rank` gardent la raison de chaque entrée en cours.

## Fichiers et lecture

`collect --radar /var/lib/cat-market-radar/radar.json`. Sans cette option, le comportement est celui d'avant.
`/var/lib/cat-market-tape/suivies.json` (`market-tape-followed/1`) reprend la liste après un redémarrage.
`etat.json` publie `followed` et `radar_error`.

`GET /api/operator/v1/market/tape/assets`, sans paramètre : `fixed`, `followed` (`symbol`, `since_ms`, `seen_ms`, `rank`),
règle appliquée, `radar_read`, `late`. Une crypto absente de ces listes répond 404 `TAPE_ASSET_NOT_COLLECTED`.
