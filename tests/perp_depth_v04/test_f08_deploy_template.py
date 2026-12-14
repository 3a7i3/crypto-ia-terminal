"""F08 — the versioned unit template keeps the limits observed on the host (kit INDEX.md) and invents nothing."""
import re
from pathlib import Path

UNIT = Path("deploy/meo_perp_depth/cat-meo-perp-depth.service.template").read_text(encoding="utf-8")
PROCEDURE = Path("deploy/meo_perp_depth/PROCEDURE.md").read_text(encoding="utf-8")


def directives():
    return dict(re.findall(r"^(\w+)=(.*)$", UNIT, flags=re.M))


def test_observed_limits_are_kept():
    d = directives()
    assert (d["CPUQuota"], d["MemoryMax"], d["RuntimeMaxSec"], d["Restart"], d["RestartSec"],
            d["KillSignal"], d["TimeoutStopSec"]) == ("75%", "1200M", "6h", "always", "20s", "SIGTERM", "90s")


def test_unknowns_stay_placeholders_and_output_path_matches_the_api_drop_in():
    d = directives()
    for key in ("User", "Group", "WorkingDirectory"):
        assert d[key].startswith("@@") and d[key].endswith("@@")
    assert d["ExecStart"].startswith("@@PYTHON_CCXT_PRO@@ ")
    assert d["ExecStart"].endswith("-m observability.perp_depth /var/lib/cat-meo-depth/books.json")
    install = Path("deploy/operator_meo/install.sh").read_text(encoding="utf-8")
    assert "DEPTH_FILE=/var/lib/cat-meo-depth/books.json" in install


def test_no_invented_hardening_or_state_directory():
    for key in ("StateDirectory", "NoNewPrivileges", "ProtectSystem", "PrivateTmp", "UMask"):
        assert not re.search(rf"^{key}=", UNIT, flags=re.M), key


def test_procedure_keeps_the_ordered_gates():
    assert PROCEDURE.index("**Vue d'abord.**") < PROCEDURE.index("**Lecteur strict.**") \
        < PROCEDURE.index("**Arrêter l'ancien producteur**") < PROCEDURE.index("**Basculer le collecteur**")
    assert PROCEDURE.index("**Masquer :**") < PROCEDURE.index("**Relancer uniquement l'ancien producteur :**") \
        < PROCEDURE.index("**Rétablir l'ancienne API, puis l'ancienne vue**")
    assert "Rien n'est installé" in PROCEDURE and "GO explicite" in PROCEDURE
