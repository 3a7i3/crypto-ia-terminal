"""EX-MKT-10 : le collecteur de transactions est seul, borné, et son installation ne touche aucun autre service."""

import re
from pathlib import Path

KIT = Path("deploy/market_tape")
INSTALL = (KIT / "install.sh").read_text(encoding="utf-8")
UNIT = (KIT / "cat-market-tape.service").read_text(encoding="utf-8")
SWITCH = Path("deploy/market_radar/bascule.sh").read_text(encoding="utf-8")
CODE = re.sub(r"(?m)^\s*#.*$", "", INSTALL)


def test_no_other_service_is_touched():
    verbs = re.findall(r"systemctl (?:start|stop|restart|enable --now|disable --now) ([^\s;|]+)", CODE)
    assert verbs and all(name.strip('"') == "$N.service" for name in verbs)
    assert [line for line in CODE.splitlines() if "crypto-" in line and "systemctl" in line] == [
        "READER=$(systemctl show -p User --value crypto-operator-api.service)"
    ]


def test_same_folders_everywhere():
    start = re.search(r"^ExecStart=(.*)$", UNIT, re.MULTILINE).group(1)
    assert start.endswith("--state /var/lib/cat-market-tape --live /run/cat-market-tape --radar /var/lib/cat-market-radar/radar.json")
    assert "STATE=/var/lib/$N; LIVE=/run/$N\n" in INSTALL
    assert "TAPE=/var/lib/cat-market-tape; TAPE_LIVE=/run/cat-market-tape\n" in SWITCH
    assert "OPERATOR_MARKET_TAPE_DIR=$TAPE" in SWITCH and "OPERATOR_MARKET_TAPE_LIVE_DIR=$TAPE_LIVE" in SWITCH


def test_unit_is_bounded_and_unprivileged():
    for line in ("User=cat-market", "NoNewPrivileges=yes", "ProtectSystem=strict", "MemoryMax=512M", "CPUQuota=80%", "TasksMax=64",
                 "Restart=always", "RuntimeDirectoryPreserve=yes"):  # fmt: skip
        assert f"\n{line}\n" in UNIT
    assert "169.254.0.0/16" in re.search(r"^IPAddressDeny=(.*)$", UNIT, re.MULTILINE).group(1)
    assert "EnvironmentFile" not in UNIT


def test_the_only_key_is_optional_and_never_shown():
    assert "\nLoadCredential=coinalyze:/etc/cat-market-tape/coinalyze.key\nSetCredential=coinalyze:aucune\n" in UNIT
    script = (KIT / "cle-coinalyze.sh").read_text(encoding="utf-8")
    assert "read -rsp" in script and "umask 077" in script and "-K -" in script and "set -x" not in script
    # Écrite deux fois, jamais à l'écran : vers curl par l'entrée standard, puis dans son fichier.
    used = [line for line in script.splitlines() if re.search(r"\$\{?key\b", line) and not line.startswith(("key=", "[["))]
    assert len(used) == 2 and "| curl " in used[0] and '>"$FILE.tmp"' in used[1]


def test_only_code_from_main_is_installed():
    assert 'merge-base --is-ancestor "$sha" origin/main' in CODE


def test_collector_uses_the_standard_library_only():
    for path in Path("observability/market_tape").glob("*.py"):
        for name in re.findall(r"(?m)^(?:from|import) ([a-z_0-9]+)", path.read_text(encoding="utf-8")):
            assert name in {"__future__", "argparse", "array", "base64", "bisect", "calendar", "collections", "decimal", "email", "fcntl", "gzip", "hashlib", "http", "itertools", "json", "math", "observability",
                            "os", "pathlib", "re", "signal", "socket", "ssl", "statistics", "struct", "sys", "tempfile", "threading", "time", "typing",
                            "urllib"}, name  # fmt: skip
