# Marché par actif — validation isolée

La vue lit le dernier instantané de perp-depth. Le producteur courant fournit seulement ±0,05 %. Les autres plages et les transactions nécessitent une source enrichie. Les rapports spot restent séparés. La fraîcheur des carnets repose sur la réception locale (horloges synchronisées nécessaires), sans preuve de continuité côté plateforme.

## Essai public isolé

Depuis la racine avec ccxt installé, utiliser un nouveau dossier de laboratoire hors production.

    python -m observability.meo_market_lab ./doge-test --asset DOGE --seconds 60

Un actif par essai. Après préparation des catalogues, chaque tâche lit les transactions puis le carnet et attend quatre secondes. Les instantanés publiés chaque seconde peuvent répéter une même observation. Ne jamais additionner les fenêtres. Chaque ligne de samples.jsonl contient le SHA-256 hexadécimal du JSON, une espace et le JSON sans le saut de ligne final. Vérifier avant rejeu et figer l’heure du navigateur sur published_ms. Les empreintes locales ne garantissent pas l’authenticité.

La profondeur mesure les quantités affichées dans chaque bande autour du milieu local, sous hypothèse de tailles exprimées en contrats. La conversion reste à qualifier par plateforme. Le flux REST est un échantillon de 100 transactions au plus sur 60 secondes. Il ne mesure ni la totalité du flux ni les annulations. Le navigateur conserve 300 instantanés en mémoire. Aucune installation ni substitution de service.

## Essai DOGE du 13 décembre 2026

60 empreintes conformes. Nombre de carnets de moins de deux secondes à publication (seuil inclus), de zéro à six respectivement, sur 12, 6, 11, 8, 12, 3 et 8 publications. Aucun verdict de capacité continue. Prochaine preuve requise sur les unités et la continuité des sources avant toute utilisation quantitative.
