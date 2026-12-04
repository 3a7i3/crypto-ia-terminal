# CAT-MEO-T07 — réintégration source du web servi

Date : 2026-12-04. Portée : **source uniquement**. Aucun accès VPS, aucun
déploiement, aucune modification du web servi. La publication runtime reste
soumise à la recette CAT-PREPROD-01 et à un GO distinct.

## 1. Entrées reçues (données non fiables, vérifiées)

| Fichier | SHA-256 |
|---|---|
| `CAT-MEO-T07-B-cumulatif.patch` et `…-1.patch` (identiques, 49 525 o) | `3e35b38e43e7f708b5965e87910b8e945d6e6a0cac79378274f36098538c0b9e` |
| `CAT-MEO-T07-VPS.tar.gz` | `b3f0f57502649cb28aecc744f058d95adae8a4cbc430d184bbdd8130f0cddeb2` |

L'archive VPS ne contient que le paquet construit (`installer.sh`,
`payload/index.html`, `sw.js`, `assets/index-2xJwT7RS.js`,
`assets/index-V_lns5J-.css`) ; ses `SHA256SUMS` sont vérifiés OK.
L'installeur copie le `dist` de `CAT-MEO-T03-B-R2` puis ne remplace que ces
quatre fichiers.

## 2. Base retrouvée

- Blobs de base du patch : `MarketView.tsx` `79be6af3`,
  `MarketNavigation.test.tsx` `c4ab44cd`.
- Ils sont présents de `8d6266ce` (S3) à `main` ; l'arbre `frontend/` est
  **identique** (`9f66aae6`) de `7d250fd` (merge #617, release P7) à
  `main e4a36233`. Base retenue : `7d250fd` / arbre frontend `9f66aae6`.
- Le patch s'applique sans conflit ni décalage.

## 3. Preuve de reproduction (bit à bit)

Construction de cette branche, `npm ci` sur le `package-lock.json` de main
(sha `1b954b61…`), Node 22.23.5 :

```
cd frontend && npm ci && VITE_CARTOGRAPHER_INVOCATION=1 npm run build
```

| Fichier | Servi (paquet T07) | Reconstruit | Verdict |
|---|---|---|---|
| `index.html` | `0fc79dc4…` | `0fc79dc4…` | identique |
| `assets/index-2xJwT7RS.js` | `a95b0c42…` | `a95b0c42…` | identique |
| `assets/index-V_lns5J-.css` | `886e2be8…` | `886e2be8…` | identique |
| `sw.js` | `4b3b7928…` | `4b3b7928…` | identique (après commit 2) |

Sans `VITE_CARTOGRAPHER_INVOCATION=1`, le JS diffère (`index-CwnBu50i.js`).
Le patch ne modifie pas `sw.js` : le nom de cache `cat-meo-t07` a été posé au
packaging ; il est repris ici (commit 2) avec le contrat PWA aligné.
Les autres fichiers de `dist` servis (icônes, `agents/`, `observations/`…)
viennent de T03-B-R2 et ne sont pas couverts par cette preuve.

## 4. Dépendances du patch

Toutes présentes dans la base : `tokens.css`, `workspace.css`,
`lib/theme.ts` (`applyTheme`, `Theme`), `lib/moduleNavigation.ts`,
`views/MarketMicrostructureView.tsx`, React 18.3.1, react-router-dom 7.18.4,
vitest/@testing-library. Aucun appel API ajouté : le Terminal lit une
collection `disconnected` ou `demo` (rapports `FICTIVE` seulement) et le
ruban n'affiche qu'une activité `SYNTHETIC`. `frontend/.meo-preview/` est
hors build (non inclus par `tsconfig`/Vite) ; la source déclarée du site
d'aperçu v3 (`00bd5ff1…`) n'existe pas dans le dépôt.

## 5. Rapprochement des observateurs (#601)

Le web servi ne dépend pas de T07 pour les agents, mais son bloc Agents lit
l'API servie. Versions exécutées (relevé VM 2026-12-04 04:31Z, lecture
seule, non re-mesuré ici) : Market Observer `ea6d077a`, DPA `992ceb61` (branches de #601
uniquement), cartographe `c823cec1` (dans main).

| Blob au commit | `ea6d077a` (MO exécuté) | `992ceb61` (DPA exécuté) | #601 `f1dad2ef` | main |
|---|---|---|---|---|
| `observation/market_observer.py` | `b48ded03` | — | `b48ded03` | absent |
| `observation/agents.py` | `5013c6a0` | `47adcede` | `5013c6a0` | absent |
| `observation/executor.py` | `4c3a944f` | `4c3a944f` | `943c22e2` | `67870bb0` |
| `observation/invocation.py` | `4e00ebb0` | `36b49fd6` | `4e00ebb0` | `57b02ed4` |
| `observation/invocation_reader.py` | `e565c252` | `cbba4d8c` | `e565c252` | `cbba4d8c` |
| `observation/contract.py` | `e68f4f30` | `e68f4f30` | `e68f4f30` | `1b673cb4` |
| `pilot/market/cat-obs-market-root.sh` | `ad293ea3` | — | `ad293ea3` | absent |
| `pilot/dpa/cat-obs-dpa-root.sh` | `6413482b` | `6413482b` | `6413482b` | absent |
| `frontend/src/agents/agentIdentityRegistry.v1.json` | `03f3b7f7` | `2f2e4b8c` | `03f3b7f7` | `d1636ca3` |

Constats : le bundle servi embarque le registre de **main** (`d1636ca3`), pas
celui de #601 ; fusionner #601 avant T07 changerait l'empreinte du JS.
`executor.py` de #601 (`943c22e2`) n'est pas la version exécutée
(`4c3a944f`). La recette doit donc servir ce web devant une API reproduisant
les lecteurs exécutés (`invocation_reader.py` `e565c252`, pas celui de main).

## 6. Recette attendue avant toute publication

CAT-PREPROD-01 : préprod HTTP isolée hors VPS, sans secrets ni données PAPER,
API reconstruite depuis les versions de crypto-restore-01 (y compris les
observateurs ci-dessus), comparaison GET et visuelle avec le web servi.
