"""MEO-INST-01 : le timer des indicateurs ne modifie jamais cat-meo-perp-depth et écrit là où l'API lit."""
import re
from pathlib import Path

INSTALL = Path("deploy/meo_indicators/install.sh").read_text(encoding="utf-8")
UNIT = Path("deploy/meo_indicators/cat-meo-indicators.service").read_text(encoding="utf-8")


def test_perp_depth_unit_is_only_read():
    code = re.sub(r"#.*", "", INSTALL)
    uses = [line for line in code.splitlines() if "cat-meo-perp-depth" in line]
    assert uses and all("systemctl show" in line or "fail \"" in line for line in uses)
    assert not re.search(r"systemctl (restart|stop|start|enable|disable|edit)[^\n]*perp-depth", code)


def test_writes_where_the_api_reads():
    from observability.operator_api.meo_indicators_reader import DEFAULT_DIR
    assert DEFAULT_DIR == "/var/lib/cat-meo-indicators"
    assert "--out /var/lib/cat-meo-indicators" in INSTALL
    assert "StateDirectory=cat-meo-indicators" in UNIT


def test_unit_is_bounded_oneshot():
    for line in ("Type=oneshot", "NoNewPrivileges=true", "ProtectSystem=strict", "TimeoutStartSec=55"):
        assert line in UNIT
