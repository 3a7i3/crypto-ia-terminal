# CAT-CONSOL-01 · Reprise de la recherche Marché

**Décision de conservation, sans activation.** Ce dossier rassemble les travaux hors ligne au point de référence bb6c91a7. Aucun verdict de fiabilité, ordre, déploiement ou changement de configuration ne découle de sa fusion. Lire [le journal](DECISIONS.md) avant toute modification.

## Feuille de route

| Famille | Question | Situation au point de reprise |
|---|---|---|
| F01 · Qualité | Que pouvait-on réellement observer et quand ? | Surveillance existante, distinguer fraîcheur du fichier et activité de la place |
| F02 · Transactions | Quels flux ont été lus sans lacune ? | Campagne HIST-08 à préserver, verdict humain requis |
| F03 · Microstructure | Quels prix sont comparables entre deux secondes ? | F03-04A.1 intégré sur copies, surcoût et délais réseau à qualifier |
| F04 · Déséquilibres | Où se situe l’asymétrie ? | En attente |
| F05 · Liquidité | Quelle quantité peut être exécutée à quel coût ? | En attente |
| F06 · Dérivés | Quelles positions et contraintes sont observables ? | En attente |
| F07 · Relations entre marchés | Quelles séries peut-on synchroniser ? | En attente |
| F08 · Régime de marché | Dans quel contexte les mesures restent-elles valides ? | En attente |

Ne pas lancer F04 ni le système décisionnel pendant la qualification de la fraîcheur. Les composants déjà présents pour ces domaines ne constituent pas un verdict scientifique.

## Carte des sources

- [MICRO-01A/B et F01](../micro_01a/) · PR #733, #734 et #736. Le bloc qualité examine les transactions OKX. Les autres places peuvent avancer indépendamment.
- [HIST-01 à 07](history/) · sources et tests consolidés par version croissante, imports explicites. HIST-01 à 03 couvrent acquisition, conservation, audit et statistiques. HIST-04 ajoute les références et la vérification de restauration, HIST-05 les anomalies et leur contrôle nul, HIST-06 la disponibilité, HIST-07 l’observation prospective.
- [HIST-08](../hist08/) · PR #743 et #745 restent la référence. Ajout du rapport de lecture seule limité à la boucle locale. [Accueil Essais](../experiments/) provient de #744. L’affichage neuf places de #749 ne change pas le périmètre historique à six places.
- [Contrat F03](f03/CONTRAT.md) · calculateur dans f03/baseline, rejeu et calibration dans f03/studies, journal, témoin et raccords dans f03. Les versions des collecteurs sont épinglées dans validate.py. Elles sont lues depuis Git dans un dossier temporaire pour éviter une seconde copie permanente.
- Les unités systemd sont des références historiques inactives. Ne pas les installer depuis ce dossier. Les chemins des entrées HIST sont relatifs à history/fixtures. Les bases, catalogues privés, reçus et archives brutes restent hors du dépôt.

## Rejouer hors ligne

Depuis la racine d’un clone Linux complet avec Git et Python 3.12, sans option -O. Les trois commits épinglés doivent être disponibles localement. Aucun accès à une VM ni identifiant d’exchange nécessaire.

```sh
python3 -B research/cat_consol/validate.py
```

Le lanceur exécute les tests HIST, HIST-08 et F03-02, puis génère les données nécessaires aux tests du témoin. Ne pas exécuter directement les tests natifs sans la campagne préalable. Les processus du banc interdisent les sockets Python. Les temps du marché sont simulés. Les délais locaux sont mesurés à l’horloge monotone. Les 56 lignes publiques sont artificielles et ne permettent pas de reconstituer les requêtes d’origine.

Pour vérifier une sauvegarde privée HIST-04 dans un dossier isolé, déposer hist.db et refs.db côte à côte et fournir leurs empreintes attendues, conservées indépendamment, à recover04.py dans cet ordre après le chemin absolu de hist.db. Le contrôle des 56 références vise le point de restauration initial. Ne jamais diriger les programmes historiques vers une base active.

Pour les études privées F03-03, travailler depuis un répertoire séparé. replay03.py prend le répertoire des carnets, le début UTC en secondes et un fichier JSON des empreintes par seconde de début puis actif. Les contrôles indépendants lisent ./carnets. verify.py attend les deux synthèses horaires 13.txt et 14.txt, audit00.txt et reference.txt. Pour F03-03B, rediriger calibration.py vers observations.txt puis lancer verifier.py. Ces études exigent des archives externes et ne font pas partie des tests synthétiques.

## Prochaine mission pour Claude et les mainteneurs

1. Confirmer que les collecteurs et les campagnes réellement actifs correspondent encore aux versions étudiées. Lire les preuves sans modifier les services.
2. Rejouer les délais de réception et les échéances par actif sur des réponses publiques autorisées et horodatées. Séparer premier démarrage, reprise, attente de requête, publication et visibilité. Conserver les mêmes entrées pour six et neuf places.
3. Mutualiser les empreintes des publications communes. Tester rotation horaire, saturation, blocage du témoin et coupure entre deux écritures. Exiger une égalité des octets de marché avec et sans journal et un motif pour chaque exclusion.
4. Proposer un budget CPU, mémoire, stockage et délai incluant le témoin avant essai réel. Une revue séparée doit autoriser tout raccord de production. F02 et PAPER restent hors périmètre.
