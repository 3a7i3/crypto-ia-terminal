"""Coffre des clés : l'état est publié, la clé jamais."""

import json
import os
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from observability import key_vault as vault
from observability.operator_api import app as api_app
from observability.operator_api import key_vault_reader

ROUTE = "/api/operator/v1/keys"
NOW = 1_798_400_000.0
FAKE = "fausse-valeur-qui-ne-doit-sortir-nulle-part"
ME = os.getuid()


def clock(monkeypatch, now):
    monkeypatch.setattr(key_vault_reader.read_keys, "__kwdefaults__", {"now_fn": lambda: now})


@pytest.fixture
def key(tmp_path):
    folder = tmp_path / "etc"
    folder.mkdir(mode=0o700)
    (folder / "x.key").write_text(FAKE)
    (folder / "x.key").chmod(0o600)
    live = tmp_path / "etat.json"
    live.write_text(json.dumps({"shared": {"binance": {"read_ms": 2_000, "error": None}, "bybit": {"read_ms": 1_000, "error": [500, FAKE]}}}))
    return vault.KEYS[0]._replace(file=str(folder / "x.key"), live=str(live))


def test_state_without_the_key_nor_its_path(key, tmp_path, monkeypatch):
    # L'état sort sans que le fichier de la clé soit ouvert.
    real = open
    monkeypatch.setattr("builtins.open", lambda path, *a, **k: pytest.fail("clé ouverte") if str(path) == key.file else real(path, *a, **k))
    doc = vault.collect((key,), now=NOW, owner=ME)
    out = tmp_path / "publie.json"
    vault.publish(doc, out)
    row = doc["keys"][0]
    assert (row["state"], row["read_ms"], row["error_ms"]) == ("PRESENT", 1_000, 500)
    text = out.read_text()
    assert FAKE not in text and str(tmp_path) not in text and out.stat().st_mode & 0o777 == 0o644
    monkeypatch.setenv("OPERATOR_KEY_VAULT_PATH", str(out))
    clock(monkeypatch, NOW)
    client = TestClient(api_app.app)
    body = client.get(ROUTE)
    assert body.status_code == 200 and body.headers["cache-control"] == "no-store"
    assert FAKE not in body.text and str(tmp_path) not in body.text
    for verb in ("post", "put", "delete", "patch"):
        assert getattr(client, verb)(ROUTE).status_code == 405


def test_missing_key(key):
    Path(key.file).unlink()
    row = vault.collect((key,), now=NOW, owner=ME)["keys"][0]
    assert (row["state"], row["added_s"], row["read_ms"]) == ("ABSENT", None, None)


def test_loose_rights_are_never_shown_as_safe(key):
    path = Path(key.file)
    path.chmod(0o640)
    assert vault.file_state(path, ME)[0] == "UNSAFE"
    path.chmod(0o600)
    path.parent.chmod(0o755)
    assert vault.file_state(path, ME)[0] == "UNSAFE"
    path.parent.chmod(0o700)
    assert vault.file_state(path, ME)[0] == "PRESENT"
    assert vault.file_state(path, ME + 1)[0] == "UNSAFE"
    path.rename(path.parent / "ailleurs")
    path.symlink_to(path.parent / "ailleurs")
    assert vault.file_state(path, ME)[0] == "UNSAFE"


@pytest.mark.parametrize("text", ["", "[]", '{"shared": {}}', '{"shared": {"a": {"read_ms": null, "error": null}}}', '{"shared": {"a": 1}}'])
def test_unknown_use_stays_unknown(key, text):
    Path(key.live).write_text(text)
    assert vault.last_use(Path(key.live)) == (None, None)


def test_api_says_why_it_does_not_know(key, tmp_path, monkeypatch):
    out = tmp_path / "publie.json"
    monkeypatch.setenv("OPERATOR_KEY_VAULT_PATH", str(out))
    client = TestClient(api_app.app)
    assert client.get(ROUTE).json() == {"error_code": "KEY_VAULT_NOT_INSTALLED"}
    doc = vault.collect((key,), now=NOW, owner=ME)
    out.write_text(json.dumps({**doc, "cle": FAKE}))
    answer = client.get(ROUTE)
    assert answer.status_code == 503 and answer.json() == {"error_code": "KEY_VAULT_INVALID"}
    vault.publish(doc, out)
    for now, status in ((NOW, "FRESH"), (NOW + 901, "STALE")):
        clock(monkeypatch, now)
        assert client.get(ROUTE).json()["status"] == status
    clock(monkeypatch, NOW - 61)
    assert client.get(ROUTE).status_code == 503


def test_only_public_data_keys_are_registered():
    """Une clé de démo ou de compte demande une décision écrite de l'opérateur (CLAUDE.md, section 3)."""
    assert {(key.environment, key.rights) for key in vault.KEYS} == {("data", "public_data")}


def test_scripts_match_the_registry():
    script = Path("deploy/coffre/cat-cles.sh").read_text(encoding="utf-8")
    assert set(re.findall(r'"ajouter ([a-z0-9-]+)"\|', script)) == {key.id for key in vault.KEYS}
    # La clé n'est lue que par le script de son service ; ici, elle n'a ni variable ni argument.
    assert "read -" not in script and "set -x" not in script
    unit = Path("deploy/market_tape/cat-market-tape.service").read_text(encoding="utf-8")
    assert f"LoadCredential=coinalyze:{vault.KEYS[0].file}\n" in unit


def test_key_script_does_not_trust_systemctl_show():
    """Sous Ubuntu 22.04, « systemctl show -p LoadCredential » répond « [unprintable] » : la clé était toujours refusée."""
    assert "show -p LoadCredential" not in Path("deploy/market_tape/cle-coinalyze.sh").read_text(encoding="utf-8")


def test_publisher_is_closed():
    unit = Path("deploy/coffre/cat-coffre.service").read_text(encoding="utf-8")
    for line in ("CapabilityBoundingSet=", "PrivateNetwork=yes", "ProtectSystem=strict", "ProtectHome=yes", "NoNewPrivileges=yes"):
        assert f"\n{line}\n" in unit


def test_remote_access_has_no_administrator_rights():
    unit = Path("deploy/acces/cat-acces.service").read_text(encoding="utf-8")
    for line in ("User=cat-acces", "SupplementaryGroups=systemd-journal", "NoNewPrivileges=yes", "CapabilityBoundingSet=", "ProtectSystem=strict",
                 "ProtectHome=yes", "IPAddressDeny=169.254.0.0/16"):  # fmt: skip
        assert f"\n{line}\n" in unit
    script = Path("deploy/acces/install.sh").read_text(encoding="utf-8")
    assert "usermod" not in script and "NOPASSWD" not in script and "trap recover EXIT" in script
