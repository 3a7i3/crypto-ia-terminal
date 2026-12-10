# Reçus d'exécution PAPER (recherche, non autoritaire)

Question unique : *si la machine avait envoyé cet ordre au marché, qu'aurait-il réellement pris ?*

Pour chaque ordre simulé, un reçu donne : les niveaux du carnet visibles à l'arrivée estimée
(décision + latence), la quantité prise à chaque niveau, ce que d'autres ordres simulés avaient déjà
pris, le prix moyen, les frais, le coût en points de base (glissement vs milieu, vs meilleur prix,
dérive pendant la latence) et le **reste inconnu** au-delà du carnet visible.

Règles :

- Carnet = capture scellée Kraken Spot BTC/USDT profondeur 10, reconstruite par
  `observability/radar_composite/kraken_book_replay.py` (sceau, sha256, CRC32), sans modification.
- Carnet non reconstruit à l'instant d'arrivée → reçu `INDETERMINATE` avec sa raison ; aucun chiffre
  inventé. Capture refusée → verdict de tranche `INDÉTERMINÉE`.
- **Enveloppe partagée** : une quantité prise à un prix n'est plus disponible pour l'ordre suivant ;
  elle n'est libérée que si ce prix disparaît à l'intérieur de la fenêtre visible (règle prudente).
  C'est la correction du défaut constaté dans `research/decision_lab/capital.py::fill_pending`, où le
  plafond de 5 % du volume de la bougie est recalculé pour chaque ordre (deux ordres peuvent
  consommer deux fois la même liquidité).
- Frais : paramètre obligatoire `--fee-rate`, à vérifier sur le barème public de la plateforme.

Hors ligne, lecture seule sur la capture. Aucun lien avec le Wallet, MDL PAPER ou le runtime.

```
python -m research.execution_receipts replay --capture DOSSIER \
  --grid-every-s 60 --qty 0.05 --twins --latency-ms 250 --fee-rate 0.004 --out recus.json
```
