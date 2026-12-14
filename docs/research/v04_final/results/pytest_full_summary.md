# Suite pytest complète · révision 9e03735

Commande (celle de la CI, Python 3.11.18, conteneur Linux root à 4 cœurs) :

    BINANCE_TESTNET=true MARKET_SCANNER_SYNTHETIC=true CAT_REQUIRE_PILOT_COMMIT=1 V04_KIT=<kit> \
    pytest -q -m "not performance and not slow" tests/ --deselect tests/agent_bench/test_schedule_gov02_installer.py

Résultat : **4 échecs, 14 163 réussis**, 30 ignorés, 71 désélectionnés, 2 xfail, en 703,8 s.

Le fichier `test_schedule_gov02_installer.py` est désélectionné ici seulement. Exécuté en root, il lance
réellement des installeurs shell et prend plus de 10 minutes. Il ne concerne pas la PR. La CI l'exécute.

## Les quatre échecs restants ne viennent pas de la PR

| Test | Preuve | Cause |
|---|---|---|
| `colony_lab/test_supervisor.py::test_process_count_is_bounded` | Échoue aussi sur `main@d5049bd` (worktree propre) | Environnement : processus du conteneur |
| `governance_tower/test_gt_host_provider.py::test_snapshot_permission_denial_is_not_a_missing_source` | Échoue aussi sur `main@d5049bd` | Root ignore les permissions refusées |
| `meo_01/test_t09_architecture.py::test_t09_b03_…unchanged_against_the_base` | Échoue aussi sur `main@d5049bd` : `git diff f033b1d d5049bd -- app.py` est déjà non vide | Base `f033b1d` présente dans ce clone complet. En CI, le clone superficiel la rend absente et le test sort sans assertion |
| `test_architecture.py::test_no_new_runtime_modules` | Passe (8 réussis) quand `frontend/node_modules` est mis de côté | `npm ci` local : `frontend/node_modules/@babel/runtime` est compté. Le job Python de la CI n'installe pas `node_modules` |

## Échecs trouvés au premier passage (révision 615042c), corrigés en 9e03735

1. `test_f06_lifecycle.py::test_sigterm_with_slow_close…` : délai dépassé. Le masque de signaux hérité bloquait SIGTERM. Correction dans `perp_depth._main`. Le test qui le démontre échoue sans la correction.
2. `test_f06_lifecycle.py::test_read_racing…` : le module avait été rechargé par un autre test. Correction du test seul.
