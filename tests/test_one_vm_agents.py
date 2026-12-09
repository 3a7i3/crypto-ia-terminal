"""Une seule VM (2026-12-09) : les unités des agents rendues pour cat-operators écrivent là où l'API lit."""
import re
import subprocess
from pathlib import Path

import pytest

from observability.operator_api import agent_invocation_reader as air
from observability.operator_api import expert_review_reader as err

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "deploy/agents_vm"
SCRIPT = (D / "install-one-vm.sh").read_text()
SERVICES = re.search(r'^SERVICES="([^"]+)"', SCRIPT, re.MULTILINE).group(1).split()
TIMERS = re.search(r'^TIMERS="([^"]+)"', SCRIPT, re.MULTILINE).group(1).split()
SHA = "a" * 40


def render(name):
    fn = next(line for line in SCRIPT.splitlines() if line.startswith("render() {"))
    cont = SCRIPT.splitlines()[SCRIPT.splitlines().index(fn) + 1:]
    body = fn + "\n" + "\n".join(cont[:2])
    script = f'R=/srv/cat-obs; SHA={SHA}\n{body}\nrender "$1"'
    out = subprocess.run(["bash", "-c", script, "_", str(D / name)], capture_output=True, text=True, check=True)
    return out.stdout


@pytest.mark.parametrize("name", [*SERVICES, *TIMERS, "cat-obs-follow", "cat-agents-on-commit", "cat-obs-prune"])
def test_rendered_files_have_no_second_vm(name):
    txt = render(name)
    assert "/srv/cat-agents" not in txt and "cat-agents-proxy" not in txt and "@CODE_SHA@" not in txt
    assert "10.128.0." not in txt and "VM agents" not in txt


@pytest.mark.parametrize("name", [s for s in SERVICES if s != "cat-agents-on-commit.service"])
def test_agents_write_with_the_group_the_api_reads(name):
    txt = render(name)
    assert "Group=cat-obs-read" in txt and "Group=cat-obs-ro" not in txt
    assert "User=cat-obs-ro" in txt


def test_reports_land_where_the_api_reads_them():
    paths = " ".join(render(s) for s in SERVICES)
    for p in (air.DEFAULT_REPORTS_PATH, air.FOLLOW_PATH, air.DPA_REPORTS_PATH, air.MARKET_REPORTS_PATH,
              err.EXPERT_REPORTS_PATH):
        assert str(p) in paths, p
    assert f"/srv/cat-obs/checkout/{SHA}" in render("cat-obs-market.service")


def test_market_observer_reads_the_api_directly():
    txt = render("cat-obs-market.service")
    assert "IPAddressAllow=localhost" in txt and "Wants=" not in txt


def test_installer_stops_the_multi_vm_plumbing_and_can_roll_back():
    assert "systemctl disable --now cat-agents-pull.timer $RELAYS" in SCRIPT
    assert "--rollback" in SCRIPT and "systemctl enable --now $RELAYS cat-agents-pull.timer" in SCRIPT
    subprocess.run(["bash", "-n", str(D / "install-one-vm.sh")], check=True)
