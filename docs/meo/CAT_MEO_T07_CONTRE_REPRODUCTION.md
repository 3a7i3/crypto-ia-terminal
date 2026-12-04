# T07 — contre-reproduction indépendante et inventaire hérité

4 décembre 2026. Complément documentaire de #626, préparé sur une branche
distincte pour ne pas concurrencer les travaux de Claude. Aucun code produit,
workflow, dépendance ou état de service modifié. Aucune fusion ni installation.

## Verdict et portée

Reconstruction indépendante des quatre fichiers du paquet T07 : **4/4 identiques
octet pour octet**, puis égalité de leurs SHA-256 avec les fichiers de la release
montée par le processus web. Le build propre couvre **15/19 fichiers** de cette
release. Les quatre autres sont des assets historiques hérités ; ils ne sont pas
des sources manquantes du Terminal T07.

Ce verdict ne certifie ni la reconstruction intégrale du répertoire historique,
ni la recette visuelle/mobile, ni l'API, ni une autorisation de déploiement.

## Reproduction locale

- Commit construit : `50ef0acfaed10d4231496443cf926d64928628a2`.
- Node `v24.22.3`, npm `11.19.1` (différents de l'environnement rapporté par Claude).
- Installation : `npm ci --ignore-scripts --no-audit --no-fund`.
- Build : `VITE_CARTOGRAPHER_INVOCATION=1 npm run build` (tsc puis Vite).
- Aucun changement du package-lock ou des sources nécessaire.
- Archive récupérée : `CAT-MEO-T07-VPS.tar.gz`, SHA-256
  `b3f0f57502649cb28aecc744f058d95adae8a4cbc430d184bbdd8130f0cddeb2`.
- Les cinq entrées du SHA256SUMS embarqué sont vérifiées. L'installeur est lu,
  jamais exécuté. Ses quatre payloads ont été comparés aux bytes du build.
- Tests runtime existants : **32/32**, aucun ignoré.
- Tests ciblés MarketNavigation, MeoTerminalView, MeoActivityRibbon : **34/34**,
  trois fichiers, aucun ignoré. La suite complète n'a pas été relancée.
- L'audit npm n'est pas exécuté par cette reproduction. Les problèmes CI et
  dépendances connus restent ouverts dans leur chantier séparé.

Les empreintes complètes, tailles et verdicts figurent dans
[T07_REBUILD_COMPARISON_20261204.json](T07_REBUILD_COMPARISON_20261204.json).

## Relevé runtime ciblé

Lecture le 4 décembre à **18:30:35 UTC**, soit **12:30:35 à Mexico**, via Desktop
Commander sur cat-operators, sans sudo. Aucune écriture de fichier commandée,
aucun redémarrage ; les effets normaux de journalisation/atime ne sont pas exclus.
Seuls chemins, tailles, SHA-256 et une ligne de mountinfo ont été retournés.

Le PID web 845 monte `CAT-MEO-T07/dist` sur le chemin `V6-RC1/frontend/dist`.
L'inventaire porte sur cette release et sur `CAT-MEO-T03-B-R2/dist`, pas sur le
répertoire sous-jacent V6-RC1. Aucune nouvelle comparaison HTTP n'a été faite.
La lecture a été bornée à 500 fichiers et 32 Mio par racine, liens refusés et
mtime contrôlé par fichier. Ce n'est pas un snapshot atomique de tout l'hôte.

Voir [T07_RUNTIME_INVENTORY_20261204.json](T07_RUNTIME_INVENTORY_20261204.json).

## Fichiers hérités : lacune clarifiée

Onze fichiers statiques hérités (images des agents, icônes, manifeste PWA,
politique de cache et deux observations de démonstration) sont identiques au
build propre de #626. Leur source est donc déjà présente dans cette branche.

Quatre anciens assets sont présents dans T03-B-R2 et recopiés à l'identique
dans T07 par l'installeur historique :

| Asset hérité | SHA-256 |
|---|---|
| `assets/index-BeEBFGFH.js` | `8bcc850df927ca1ccd205d26ae5c00ce9cdd7109b3bbd03f8dbd5a49f336a888` |
| `assets/index-Dh6H_Kgj.css` | `0af2852b502c3eba806f0c342d6f8783aee56046b6dd81cebc56d54d0d1f081f` |
| `assets/index-Dujc0z5S.js` | `ac34538317244fe7a2626d6aecc0ed3e5e68f63d69bbd6710112ef4767f1e465` |
| `assets/index-j94007Rf.css` | `28bbe2a53f1e0a86c525ea07fac619a9a6cc0843685eb2a0322778b0af8d4add` |

Ils ne sont pas référencés par les fichiers reconstruits index.html, sw.js,
pwa-policy.js et manifest.webmanifest examinés. Ce contrôle ne prouve pas
l'absence de consommateurs anciens : **KEEP pour rollback/anciens clients**.
Aucune suppression proposée dans #626. Leurs bytes n'ont pas été exportés ni
reconstruits dans cette contre-revue ; une future archive de restauration
intégrale doit les préserver, ou démontrer séparément leur reconstruction.

## Conditions restantes avant nouvelle livraison

1. Recevoir les correctifs CI/dépendances séparés au commit candidat exact.
2. Préparer CAT-PREPROD-01 avec les lecteurs API réellement déployés : cette
   contre-reproduction ne vérifie pas leurs imports.
3. Vérifier les parcours Agents, Terminal, Scanner, Microstructure et PWA sur
   une cible isolée, notamment mise à jour depuis l'ancien cache et retour arrière.
4. Décrire explicitement le sort des assets hérités dans le packaging futur.

L'identité de la source T07 est établie pour le build testé. Un changement
ultérieur du registre d'agents ou des dépendances peut légitimement produire un
autre hash ; conserver cette baseline et qualifier la nouvelle version comme telle.
