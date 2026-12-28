# Journal des décisions · Marché

## Point de reprise des 27 et 28 décembre 2026

- HIST-01 à 04. Conserver les versions et leur date de connaissance. Une sauvegarde privée vérifiée a permis de reproduire 56 documents de référence. Les empreintes des deux bases sont désormais des paramètres locaux.
- HIST-05. Les seuils de rang et score robuste sont exploratoires. La distribution stationnaire de contrôle peut produire des candidats. HIST-06 distingue clôture, calcul et première lecture. Sur 70 fenêtres candidates du premier rapport, 30 mesurées, 12 avec lacune et 28 en attente. Elles se chevauchent.
- HIST-07 et 08. Aucune reconstitution silencieuse d’alertes manquées. Le suivi multi-place doit conserver séparément les fenêtres avant et après un changement de collecteur. Deux clôtures de transition ont laissé 61 observations absentes sur 84 attendues. Ceci ne démontre pas une perte définitive des transactions. Verdict de campagne à confirmer sur les preuves finales.
- F03-00 à 03. L’archive échantillonne une fois par seconde. Utiliser le milieu comme dénominateur du spread et arrondir après agrégation. Deux heures déjà examinées représentent 129 532 photos sur 129 600 clés. Les 68 absences coïncident avec des intervalles de fermeture, sans preuve de leur cause. Ni durée exacte des cotations ni microprix natif avec ces seules archives.
- F03-03B. Six heures de calibration et deux heures distinctes de contrôle le même jour. 15 séries sur 18 franchissent le filtre temporel. Cette observation ne certifie pas l’identité historique des contrats ni la disponibilité décisionnelle.

| Place | BTC, ms | ETH, ms | SOL, ms |
|---|---:|---:|---:|
| Bitget | 200 | 300 | 700 |
| Gate | 200 | 250 | 750 |
| HTX | 400 | 500 | 850 |
| KuCoin | 650 | 900 | 900 |
| OKX | 350 | 350 | 450 |

Pour la campagne proposée, un écart cycle moins source négatif est suspect. Les limites ci-dessus sont candidates, par actif. Conserver MEXC en diagnostic avec plafond exploratoire de 1 000 ms. Exiger séparément par série et par heure 3 420 secondes et 3 240 paires admissibles sur 3 600. Ne pas appliquer ces seuils à une autre horloge. La campagne de 24 heures reste à autoriser.

## F03-04A.1 · Incident de fraîcheur

Le temps d’un fichier commun ne renseigne pas sur la dernière transaction OKX. Une observation vieille de 125 s dans un fichier de 1,8 s avait déjà 123,2 s au début du cycle. Le rejeu suspendant les interrogations de six actifs sur sept reproduit ce profil avec les deux architectures. Il ne démontre pas la cause de l’incident. Une reprise peut également filtrer des transactions déjà comptées, sans les republier dans l’extrait récent.

Le témoin relie les octets natifs et les preuves par chemin, offset, longueur et empreinte. Chaque reconstruction crée une frontière même sans nouvelle connexion. Les scénarios publics utilisent des catalogues, séquences et réponses synthétiques. Les témoins de production et les données privées ne sont pas livrés.

## CAT-CONSOL-01 · Contrôles avant publication

- 67 tests historiques, 11 tests du cœur HIST-08 existant, 29 tests F03-02 et 41 tests du laboratoire. Total de 148 tests locaux.
- 15 comparaisons sur copies isolées et 7 914 preuves des bras instrumentés. Les fichiers de marché comparés ont les mêmes empreintes dans les deux options. Les performances locales ne permettent pas d’établir un budget de production.
- La fusion de cette archive de recherche est distincte de l’activation du journal. Aucun service ou ordre ne doit être lancé par cette consolidation. Un échec d’intégrité ou une identité non prouvée interdit la qualification.
