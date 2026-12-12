"""#681 perp depth: the API path setting lives in its own drop-in, never in the CAT-MAIN « -main.conf »
that every web/API switch rewrites (setting lost that way on 2026-12-12)."""

import re
from pathlib import Path

INSTALL = Path("deploy/operator_meo/install.sh").read_text(encoding="utf-8")


def test_install_writes_the_perp_depth_path_in_its_own_drop_in():
    assert "DEPTH_DROP=/etc/systemd/system/crypto-operator-api.service.d/41-meo-perp-depth.conf" in INSTALL
    assert "DEPTH_FILE=/var/lib/cat-meo-depth/books.json" in INSTALL
    assert re.search(r"Environment=MEO_PERP_DEPTH_PATH=%s\\n' \"\$DEPTH_FILE\" > \"\$DEPTH_DROP\"", INSTALL)
    assert "-main.conf" not in INSTALL.split("DEPTH_DROP=")[1].split("\n")[0]


def test_install_never_touches_the_perp_depth_collector():
    assert "cat-meo-perp-depth" not in re.sub(r"#.*", "", INSTALL)
    assert '"$DEPTH_DROP"' not in INSTALL.split("--uninstall ]]")[1].split("fi\n")[0]


def test_api_reads_the_same_variable():
    app = Path("observability/operator_api/app.py").read_text(encoding="utf-8")
    assert 'os.environ.get("MEO_PERP_DEPTH_PATH"' in app
