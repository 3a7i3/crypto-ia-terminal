# Ressources graphiques du domaine Marché

- `noto-sans-latin.woff2` : Noto Sans variable, sous-ensemble latin (`@fontsource-variable/noto-sans` 5.3.1), licence SIL OFL 1.1 (`NOTO-SANS-OFL.txt`).
- `logos/*.svg` : 196 logos de `@web3icons/core` 4.1.1 (0xa3k5), variante « background », licence MIT (`WEB3ICONS-MIT.txt`), sauf `ETH`.
- `SOL`, `BTC`, `SUI`, `DOGE` : même source, détourés en cercle, lettre « D » retirée du logo DOGE, fond ajusté à la maquette.
- `ETH` : tracé de `cryptocurrency-icons` 0.18.1, CC0 1.0 ; couleurs ajustées à la maquette.

Fichiers servis localement : aucune requête vers un site tiers. La licence couvre les fichiers ; les marques restent à leurs projets.

## Règle d'admission d'un logo

Le nom du fichier est la base du contrat MEXC (`FILECOIN`, `RENDER`, `MANTRA`…). Un même sigle peut désigner deux projets : le
sigle seul ne suffit donc jamais. Relevé du 2026-12-24 : le prix du perpétuel suit d'abord celui du marché au comptant MEXC du
même actif (écart sous 3 %), puis une de ces preuves relie le projet au dessin, dans cet ordre :

1. `adresse` : l'adresse du jeton chez MEXC figure dans la fiche de la ressource, sur le réseau indiqué ;
2. `prix du projet` : le prix CoinGecko du projet nommé par la ressource égale celui du contrat à 2 % près ;
3. `nom` : MEXC et la ressource nomment le même projet, aux mots « Network », « Protocol », « Coin »… près.

Le dessin est ensuite relu sur planche. Dans le doute, l'actif garde sa pastille à trois lettres.

`logos.json` garde la trace de chaque fichier : contrat, projet selon MEXC, bibliothèque, ressource exacte, nom de la ressource,
origine (`jeton` ou `réseau`), méthode, identifiant CoinGecko, adresse MEXC et son réseau quand ils sont connus, retouche, empreinte.
Il n'est pas chargé par l'application. Ajouter un logo demande d'y ajouter sa ligne ; un test compare les deux.

| Écarté | Motif |
| --- | --- |
| ACT, AIN, ATH, CAT, DATA, EDEN, EDGE, LA, LAYER, LIT, MET, MOVE, NOM, PI, SI, SOPH, SPACE, TREE, TUT, ZKP | autre projet sous le même sigle (LIT : Litentry contre Lighter ; EDEN : Eden contre OpenEden) |
| A, FRAX | lien non prouvé ; la ressource FRAX est l'ancien dollar Frax, pas le jeton coté |
| CAP, CHEEMS, FLUID, JUP | adresse ou projet non concordant |
| CYBER, RARE, SPX, TAO, TOSHI | dessin qui n'est pas reconnu comme celui du projet |
| AKT, AXL, CFG, CTSI, CVC, DIA, EGLD, GAS, GLM, LSK, MTL, POWR, SAFE, SPELL, THETA | pas de marché au comptant pour vérifier, ou prix trop écarté |
| ARKM, IOST, OKB, WOO | variante « background » absente |
