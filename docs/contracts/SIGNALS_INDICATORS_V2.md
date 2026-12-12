# CAT-SIGNALS-01 — Contrat `cat.signals.indicators.v2` (jeu d'indicateurs v2)

Statut : **calculateur hors ligne seulement** (étape I1 du plan MEO-INST-01).
Il n'y a ni collecteur, ni route API, ni installation VPS dans ce lot. Le jeu v1
(`SIGNALS_INDICATORS_V1.md`, `build.py`) reste inchangé : son golden test passe
toujours, octet pour octet.
Décision : Mathieu, 2026-12-12 22:25Z (« CAT-SIGNALS-01 du dépôt, élargi »).
**Règle (Mathieu, 2026-12-12 22:35Z)** : tout instrument est calculé sur chaque
plateforme observée ; l'opérateur voit une seule valeur par instrument (par
exemple un seul MACD) qui consolide toutes les plateformes. Le détail par
plateforme reste consultable.

Le besoin : chaque indicateur (« instrument ») est défini une fois, rangé dans une
catégorie, puis calculé sur les bougies de chaque exchange observé, en plusieurs
unités de temps, pour montrer les différences entre exchanges côte à côte.

## 1. Frontières (inchangées)

Le module est passif (ADR-0007). Il n'importe que la bibliothèque standard et le
paquet lui-même, et aucun module du runtime ne l'importe (`test_import_guard`).
Il ne produit ni score, ni seuil de décision, ni verdict, ni classement. Le flux
publication → Pilote/Wallet est interdit.

## 2. Entrée `cat.signals.input.v2`

| Champ | Règle |
|---|---|
| `schema` | `cat.signals.input.v2` |
| `base` | actif de base alphanumérique (`DOGE`) |
| `as_of_ms` | instant de référence ; l'horloge n'est jamais lue |
| `venues` | 1 à 16 plateformes ; clé `[a-z][a-z0-9_]{1,31}` (ex. `okx_perp`, `mexc_spot`) |
| `fixture` | optionnel ; vaut `SYNTHETIC` pour une donnée de test |

Par plateforme : `exchange`, `kind` (`spot` ou `perp`), `instrument`, `quote`
(gardée telle quelle), `listed` (`false` → `NOT_LISTED`), `timeframes`
(`{5m|15m|1h|4h|1d: {bars, forming}}`), `book`, et pour un perp `oi` et
`funding`. Les barres, le carnet et les séries ont **le même format que la v1**
et passent par **les mêmes vérifications** (`verify.py` : trous, alignement UTC,
barre non close, barres périmées, carnet de plus de 10 s, carnet croisé, etc.).

## 3. Catalogue : catégories et indicateurs

| Catégorie | Indicateurs | Portée |
|---|---|---|
| Force | `rsi_14`, `adx_14`, `di_plus_14`, `di_minus_14` | par unité de temps |
| Momentum | `macd_pct`, `macd_signal_pct`, `macd_hist_pct` (nouveaux), `roc_10_pct` (nouveau), `ema20_slope_pct`, `ema50_slope_pct` | par unité de temps |
| Tendance | `ema20_dist_pct`, `ema50_dist_pct`, `vwap_session_dist_pct` (5m/15m/1h seulement) | par unité de temps |
| Volatilité | `atr14_pct` | par unité de temps |
| Volume et flux | `volume_rel_20`, `delta_pct_volume`, `cvd_session` (jamais comparé) | par unité de temps |
| Fibonacci (nouveau, v0) | `fib_position_pct`, `fib_nearest_level`, `fib_level_dist_pct`, `fib_range_pct`, `fib_swing_high` et `fib_swing_low` (jamais comparés) | par unité de temps |
| Carnet | `spread_bps`, `imb_top10` | instantané |
| Dérivés | `funding_rate`, `oi_change_pct` | instantané, perp seulement |

Les formules v1 ne changent pas. Nouveautés :

- **MACD** (12, 26, 9) : MACD = EMA 12 − EMA 26 (EMA amorcées par SMA), signal =
  EMA 9 du MACD, histogramme = MACD − signal. Les trois sont publiés en % de la
  dernière clôture, pour rester comparables d'une plateforme à l'autre. Il faut
  au moins 34 barres. (Le MACD avait été retiré du jeu v1 ; le v2 le réintroduit
  à la demande de l'opérateur.)
- `roc_10_pct` = (clôture − clôture d'il y a 10 barres) / celle-ci × 100.
- **Fibonacci v0** (définition à valider par l'opérateur) : le swing va du plus
  haut des `h` au plus bas des `l` des 50 dernières barres closes.
  `fib_position_pct` = (clôture − bas) / (haut − bas) × 100 : 0 au plus bas,
  100 au plus haut, quelle que soit la direction du dernier mouvement.
  `fib_nearest_level` est le niveau le plus proche parmi
  0 / 23,6 / 38,2 / 50 / 61,8 / 78,6 / 100, mesuré depuis le bas ; en cas
  d'égalité, le niveau le plus bas est retenu. `fib_level_dist_pct` est la
  distance de la clôture au prix de ce niveau, en % de la clôture.
  `fib_range_pct` = (haut − bas) / bas × 100. Un swing plat publie
  `FLAT_SERIES`, jamais 0.
- `vwap_session_dist_pct` vaut `NOT_DEFINED_FOR_TIMEFRAME` en 4h et en 1d : une
  session de 00:00 UTC n'y contient que 1 à 6 barres. Dérivés sur un spot :
  `NOT_DEFINED_FOR_KIND`.

## 4. Sortie `cat.signals.indicators.v2`

```text
{schema, indicator_set: "v2", as_of, status, provenance{code_sha, input_sha256, fixture}, base,
 categories[{id, label, indicators[], scope: timeframe|snapshot, kinds[]}], not_compared[],
 venues{<id>{exchange, kind, instrument, quote, inputs_sha256, check, book{check, at|reason}, values{<instantané>}}},
 venues_listed,
 timeframes{<tf>{coherence{spot, perp}, venues{<id>{check, reason?, bars{…}, last_close, values{<ind>{closed, provisional}}}},
                 consensus{all|spot|perp{<ind>{state, value, method, venues_used, dispersion, vs_median{<id>: cellule}}}}}},
 snapshot_consensus{all|spot|perp{<ind>{…}}}, failures[{venue, timeframe, component, check, reason}]}
```

- **Consensus** : c'est la valeur unique montrée à l'opérateur. Elle est calculée
  par le producteur, jamais par l'écran, sur les seules séries `VERIFIED` :
  `value` est la médiane (`MEDIAN_OF_VERIFIED_VENUES`). Il y a un consensus pour
  toutes les plateformes (`all`), un pour les spots et un pour les perps. Funding
  et OI n'apparaissent jamais dans `all`. Avec chaque consensus on publie
  `venues_used`, l'écart de chaque plateforme (`vs_median`) et la dispersion
  (max − min). Il faut au moins 2 plateformes ; sinon `FEWER_THAN_TWO_VENUES`. Une plateforme sans valeur reçoit `SIDE_MISSING`.
- **Cohérence** : il faut au moins 3 plateformes du même type. Une plateforme dont
  la dernière clôture s'écarte de plus de 200 pb de la médiane est `REJECTED`
  (`PRICE_INCOHERENT`), pour cette unité de temps seulement.
- `status` : `COMPLETE`, `PARTIAL` (au moins une série ou un carnet refusé), ou
  `FAILED` (aucune série vérifiée). UNKNOWN ≠ 0 : une cellule non OK ne porte
  jamais de valeur.
- Déterminisme : la même entrée donne les mêmes octets. Le golden test porte sur
  l'empreinte sha256 de la publication de la fixture SYNTHÉTIQUE
  (`synthetic_v2.py`, DOGE, 9 plateformes, dont une non listée, une avec des
  barres 5m périmées et une avec un carnet périmé).

## 5. Suite (hors de ce lot, GO séparé pour chaque étape)

I2 : collecter les bougies réelles (REST public, timer existant). I3 : route GET
et écran MEO avec un tableau par catégorie.

## 6. Premier essai réel (I2, cat-operators, 2026-12-12 22:40Z)

L'essai a porté sur 5 actifs, 8 perps et 5 spots. Résultat : 12 plateformes sur 13 ont fourni les 5 unités de temps.
- Binance USDM : `ExchangeNotAvailable` sur tout. Blocage géographique probable de la région de la VM, non prouvé.
- Kraken spot : SUI n'y est pas listé.
- HTX 1d : `BAR_MISALIGNED`. HTX ouvre sa bougie quotidienne à 00:00 UTC+8, pas à 00:00 UTC. Elle reste refusée et visible ; aucune conversion n'est faite.
- Les carnets ont été refusés en `STALE_BOOK`, parce qu'ils avaient été lus au début d'une passe de 40 s. Correctif : ils sont désormais lus en dernière phase. Bitfinex refusait la profondeur 20 (`BadRequest`) ; il est maintenant interrogé en 25. Le funding est daté de l'heure de lecture, parce que certaines plateformes publient l'heure de la prochaine échéance.
