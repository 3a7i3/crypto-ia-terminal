# MEM-0 · procédure opérateur (rien n'est installé)

Contrat : `docs/contracts/MEM_0_VAULT.md`. Tout se lance à la main. Aucun timer, aucun service, aucun bucket.

## A. Sur le VPS (Mathieu, compte opérateur, lecture seule)

1. Copier `research/ex_mkt_02_mem0/vps/extract_readonly.py` dans `~/mem0/` et contrôler : `sha256sum ~/mem0/extract_readonly.py` = empreinte de la PR.
2. I1 : `python3 -I -B ~/mem0/extract_readonly.py i1 --out ~/mem0/i1-$(date -u +%Y%m%dT%H%M%SZ).tar.gz`
   - sortie : une ligne JSON (`sha256`, `bytes`, `sealed_days`, `open_days`, octets de ligne partielle écartés) ;
   - code 2 = refus (root, sortie existante, lien, budget 512 Mio), rien n'est écrit ; code 3 = lecture refusée au compte opérateur.
3. Kraken (après décision d'accès en lecture, voir contrat §6) : `python3 -I -B ~/mem0/extract_readonly.py kraken --day AAAAMMJJ --out ~/mem0/kraken-AAAAMMJJ.tar.gz`, le lendemain du jour D (le carnet brut est purgé après 2 jours).
4. Télécharger le `.tar.gz` par « Télécharger un fichier » de la console SSH GCP ; noter le `sha256` affiché ; supprimer ensuite `~/mem0/*.tar.gz` (le VPS ne garde rien).

## B. Sur le poste (hors VPS)

```
R=/chemin/vers/crypto-ia-terminal   # extrait au commit de la PR (git archive), jamais modifié
run() { python3 -I -B -c "import sys;sys.path.insert(0,'$R');from research.ex_mkt_02_mem0.__main__ import main;sys.exit(main(sys.argv[1:]))" "$@"; }
run init --vault ~/cat-vault/observation --nature OBSERVATION          # une fois
run commitment --day AAAAMMJJ --nature OBSERVATION --out com-AAAAMMJJ.tar.gz && run ingest --vault ~/cat-vault/observation --bundle com-AAAAMMJJ.tar.gz   # avant le témoin
run ingest --vault ~/cat-vault/observation --bundle i1-….tar.gz        # ACCEPTED / NO_OP / refus typé
run verify --vault ~/cat-vault/observation
run recompute --vault ~/cat-vault/observation --out rapports/AAAAMMJJTHHMMZ   # report.json + report.md, jamais écrasés
run witness --vault ~/cat-vault/observation --slice AAAAMMJJTHHMMSSZ
run drill --vault ~/cat-vault/observation --reference rapports/…/report.json --work /tmp/drill-$(date +%s)
```

Corrections : seulement par `ingest --correct "I1_DAY/AAAAMMJJ=motif"`, après examen ; la révision précédente reste.

## C. Contrôles réguliers

- Après chaque ingestion : `verify` (empreintes de tous les objets).
- Chaque mois : `drill` sur une copie (autre disque) ; attendu `IDENTICAL`.
- Copie du répertoire du coffre sur un second support (règle 3-2-1). Un bucket à rétention verrouillée reste une décision séparée.

## D. Retour arrière

Supprimer le répertoire du coffre et les archives téléchargées. Rien n'est à désinstaller sur le VPS.
