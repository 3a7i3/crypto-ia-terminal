# Recherches de décembre 2026 : Système, Marché, V04-R5 et B-01

**Statut : historique.** Ces documents décrivent l'état du 14 au 16 décembre 2026, sur l'ancienne machine
`cat-operators`, arrêtée depuis. Ils ne donnent aucune autorisation de développer, fusionner, installer ou calibrer.
Les textes sont gardés mot pour mot ; seule cette page est nouvelle.

Ils étaient répartis dans quatre PR restées ouvertes. Les commentaires de ces PR restent lisibles sur GitHub, même
après leur fermeture.

## Ce qui a changé depuis

| Écrit en décembre | Aujourd'hui |
|---|---|
| Machine `cat-operators`, deux processeurs | `cat-workers01`, mêmes services, autre compte |
| Cinq cryptos, six exchanges, aucun nouveau registre | collecteur des transactions sur neuf exchanges, huit jours gardés (`observability/market_tape/`) |
| Marché à construire | page Marché en service ; contrats dans `docs/contracts/EX_MKT_*` |
| Fraîcheur des carnets proposée par B-01 (#693) | reprise et durcie par la PR #694 ; le contrat en service fait foi |
| Accueil et Système proposés par SYS-04 (#695) | accueil refait par les PR #727 et suivantes |
| SYS-06 à SYS-08, ressources par service | toujours à faire ; la conception reste utile pour l'accueil V3 |

## Système (PR #696)

| Document | Sujet |
|---|---|
| [Passation SYS-04 à SYS-08](SYS-04-08_RESEARCH_HANDOFF_2026-12-15.md) | vue d'ensemble, à lire en premier |
| [SYS-06](SYS-06_RUNTIME_OBSERVATION_2026-12-15.md) | surveillance réelle des services et minuteries |
| [SYS-07](SYS-07_INCIDENT_MEMORY_2026-12-15.md) | mémoire des incidents |
| [SYS-08](SYS-08_RESOURCE_PRESSURE_2026-12-15.md) | processeur, pression, mémoire, redémarrages |
| [Vision de l'interface](SYSTEM_DOMAIN_INTERFACE_VISION_2026-12-15.md) | domaine Système |
| [Canaux et navigation](SYSTEM_CHANNELS_AND_SHELL_MANDATE_2026-12-15.md) | décisions d'affichage de Mathieu, ce jour-là |

## Marché (PR #697)

| Document | Sujet |
|---|---|
| [01 Passation](MARKET_LIVE_RESEARCH_HANDOFF_2026-12-15.md) | cadrage, à lire en premier |
| [Inventaire](MARKET_DATA_INVENTORY_2026-12-15.md) | données, producteurs, consommateurs |
| [Temps et indicateurs](MARKET_TEMPORAL_QUALITY_AND_INDICATORS_2026-12-15.md) | âge réel des carnets |
| [Collecte directe](MARKET_DIRECT_EXCHANGE_APIS_2026-12-15.md) | protocoles des exchanges |
| [Qualification](MARKET_SCIENTIFIC_QUALIFICATION_2026-12-15.md) | unités et sens des transactions |
| [MEO Indicators](MEO_INDICATORS_RECOVERY_QUALIFICATION_2026-12-15.md) | remise en service |
| [Distribution](MARKET_LIVE_DISTRIBUTION_2026-12-15.md) | du serveur à l'application |
| [Vision](MARKET_DOMAIN_INTERFACE_VISION_2026-12-15.md) | architecture et interface |
| [Mandat final](MARKET_FINAL_IMPLEMENTATION_MANDATE_2026-12-15.md) | lots prévus alors |
| [Autonomie et enquêtes](MARKET_AUTONOMY_AND_INVESTIGATION_POLICY_2026-12-15.md) | décision de Mathieu |
| [Contre-expertise](MARKET_INDEPENDENT_REVIEW_AND_SUPERVISION_MANDATE_2026-12-15.md) | rôles de GPT et de Claude |

Le journal de supervision (EX-MKT-00, EX-MKT-OSS-01A, B-05) est dans les
[30 commentaires de la PR #697](https://github.com/3a7i3/crypto-ia-terminal/pull/697).

## Audit V04-R5 (PR #691)

Trois rapports : [audit](v04_r5/AUDIT_A_20261214.md), remplacé par [R1](v04_r5/AUDIT_A_R1_20261214.md), complété et
clos par [R2](v04_r5/AUDIT_A_R2_20261214.md). Les sept outils et leurs tests n'ont pas été repris : ils décrivent
l'ancien collecteur de carnets, et quatre tests échouent sur le code actuel. Ils restent consultables :
`git fetch origin pull/691/head`, commit `27ed013c981ce6ff2fdfec9d5fe209f1f540b868`, dossier `research/v04_r5/`.

## B-01 (PR #693)

[Fraîcheur des carnets perpétuels](B01_DEPTH.md), commit d'origine `5f5422f72e7e19c77aa038fd83bffd8a67c5789b`.
Le code a été repris par la PR #694.
