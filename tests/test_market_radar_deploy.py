"""EX-MKT-05 : le collecteur du Marché est seul, borné, sans clé, et son installation ne touche aucun autre service."""

import re
import subprocess
from pathlib import Path

from observability.scanner_radar.collect import HARD_STOP_S

KIT = Path("deploy/market_radar")
INSTALL = (KIT / "install.sh").read_text(encoding="utf-8")
UNIT = (KIT / "cat-market-radar.service").read_text(encoding="utf-8")
TIMER = (KIT / "cat-market-radar.timer").read_text(encoding="utf-8")
CODE = re.sub(r"(?m)^\s*#.*$", "", INSTALL)


def test_no_other_service_is_touched():
    for verb in re.findall(r"systemctl (?:start|stop|restart|enable --now|disable --now) ([^ ;|]+)", CODE):
        assert verb.strip('"').startswith("$N.")
    assert "systemctl restart" not in CODE
    assert [line for line in CODE.splitlines() if "crypto-" in line and "systemctl" in line] == [
        "READER=$(systemctl show -p User --value crypto-operator-api.service)"
    ]


def test_unit_paths_are_the_ones_the_installer_checks():
    start = re.search(r"^ExecStart=(.*)$", UNIT, re.M).group(1)
    assert "--output /var/lib/cat-market-radar/radar.json" in start
    assert "--candles /run/cat-market-radar/bougies" in start
    assert "--context /var/lib/cat-market-radar/contexte" in start
    assert "OUT=/var/lib/$N/radar.json; BARS=/run/$N/bougies; CONTEXT=/var/lib/$N/contexte\n" in INSTALL
    # Les relevés ne se rattrapent pas : dossier durable, jamais sous /run.
    assert "StateDirectory=cat-market-radar cat-market-radar/contexte" in UNIT
    # Le dossier des bougies doit exister avant la commande et survivre à chaque passe.
    assert "RuntimeDirectory=cat-market-radar cat-market-radar/bougies" in UNIT
    assert "RuntimeDirectoryPreserve=yes" in UNIT


def test_unit_is_bounded_and_unprivileged():
    for line in ("Type=oneshot", "User=cat-market", "NoNewPrivileges=yes", "ProtectSystem=strict", "MemoryMax=512M"):
        assert f"\n{line}\n" in UNIT
    assert int(re.search(r"^TimeoutStartSec=(\d+)$", UNIT, re.M).group(1)) > HARD_STOP_S
    assert "169.254.0.0/16" in re.search(r"^IPAddressDeny=(.*)$", UNIT, re.M).group(1)
    assert "EnvironmentFile" not in UNIT


def test_one_pass_per_minute_at_second_twenty():
    assert "OnCalendar=*-*-* *:*:20\nAccuracySec=1s\n" in TIMER


def test_only_code_from_main_is_installed():
    assert 'merge-base --is-ancestor "$sha" origin/main' in CODE


SWITCH = (KIT / "bascule.sh").read_text(encoding="utf-8")


def test_switch_restarts_only_the_api_and_the_web():
    assert set(re.findall(r"systemctl (?:start|stop|restart|enable|disable) (\S+)", SWITCH)) == {'"$API"', '"$API";', '"$WEB"', '"$WEB";'}


def test_switch_configures_what_the_routes_read():
    from observability.operator_api import market_candles_reader, market_context_reader, scanner_radar_reader

    assert f"Environment={scanner_radar_reader.PATH_ENV}=$RADAR" in SWITCH
    assert f"Environment={market_candles_reader.PATH_ENV}=$BARS" in SWITCH
    assert f"Environment={market_context_reader.PATH_ENV}=$CONTEXT" in SWITCH
    assert "CONTEXT=/var/lib/cat-market-radar/contexte/contexte.json\n" in SWITCH
    assert "RADAR=/var/lib/cat-market-radar/radar.json; BARS=/run/cat-market-radar/bougies" in SWITCH


def test_switch_undoes_any_failure_after_the_first_write():
    first_write = SWITCH.index('put "$ENV_CONF"')
    assert SWITCH.index("trap recover ERR INT TERM") < first_write < SWITCH.index("trap - ERR INT TERM\n\n")


DEPTH = (KIT / "profondeur.sh").read_text(encoding="utf-8")


def test_depth_switch_keeps_the_units_and_moves_the_observatory_with_the_format():
    from observability.meo_observatory.source import B03, HISTORICAL

    assert f"/--input-format {HISTORICAL}/--input-format {B03}" in DEPTH
    assert set(re.findall(r"> \"\$(D_\w)\"", DEPTH)) == {"D_U", "D_O"}
    assert set(re.findall(r"systemctl (?:start|stop|restart) \"\$(\w+)\"", DEPTH)) == {"U", "O"}


def test_depth_switch_arms_the_way_back_before_stopping_the_old_collector():
    assert DEPTH.index("trap recover ERR INT TERM") < DEPTH.index('\nsystemctl stop "$U"\n')


def test_switch_keeps_live_links_and_checks_everything_else(tmp_path):
    """f01/quality.json est relié à /run et change sans cesse : ni écrasé, ni comparé à une empreinte."""
    start = SWITCH.index("mapfile -t linked")
    block = SWITCH[start : SWITCH.index("# Toute route sans paramètre", start)]
    kit, prev, work = tmp_path / "kit", tmp_path / "prev", tmp_path / "work"
    for folder in (kit / "dist/f01", prev / "f01", work, tmp_path / "api/frontend/scripts"):
        folder.mkdir(parents=True)
    (tmp_path / "api/frontend/scripts/web01_local_frontend_server.mjs").write_text("")
    (kit / "dist/index.html").write_text("nouveau")
    (kit / "dist/f01/quality.json").write_text("absent")
    (prev / "index.html").write_text("ancien")
    (prev / "ancien.js").write_text("ancien")
    (prev / "f01/quality.json").symlink_to("/run/cat-f01-essai/quality.json")
    sums = "cd dist && find . -type f -exec sha256sum {} + > ../DIST_SHA256SUMS"
    subprocess.run(["bash", "-c", sums], cwd=kit, check=True)
    head = (
        'set -Eeuo pipefail; fail() { echo "$*" >&2; exit 1; }; chown() { :; }\n'
        f"here={kit} prev_dist={prev} work={work} web_rel={tmp_path / 'web'} api_dir={tmp_path / 'api'}\n"
    )
    run = lambda: subprocess.run(["bash", "-c", head + block], capture_output=True, text=True)  # noqa: E731
    done = run()
    assert done.returncode == 0, done.stderr
    web = tmp_path / "web/dist"
    assert (web / "index.html").read_text() == "nouveau" and (web / "ancien.js").exists()
    assert (web / "f01/quality.json").readlink() == Path("/run/cat-f01-essai/quality.json")
    listed = (work / "sums").read_text()
    assert "index.html" in listed and "quality.json" not in listed
    (web / "index.html").write_text("abîmé")
    (work / "dist").rename(work / "vu")
    assert run().returncode == 1
