"""MEO-INST-01 I3 : lecture de la publication cat.signals.indicators.v2 d'un actif, projetée pour l'écran.

GET seul, aucun calcul : on sélectionne une unité de temps et, pour chaque catégorie et chaque
indicateur, on recopie le consensus du producteur (médiane des plateformes vérifiées) et la valeur
de chaque plateforme. Une panne de lecture reste une erreur, jamais une liste vide.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

SCHEMA = "meo-indicators-view/1"
SOURCE_SCHEMA = "cat.signals.indicators.v2"
DEFAULT_DIR = "/var/lib/cat-meo-indicators"
MAX_BYTES = 4_000_000
ASSET_RE = re.compile(r"[A-Z0-9]{2,12}")
TIMEFRAMES = ("5m", "15m", "1h", "4h", "1d")


class IndicatorsUnavailable(Exception):
    def __init__(self, code: str, status: int = 503):
        super().__init__(code)
        self.code, self.status = code, status


def _cell(cell):
    if not isinstance(cell, dict):
        return {"state": "NOT_AVAILABLE", "reason": "INPUT_MISSING"}
    return {k: cell[k] for k in ("state", "value", "reason") if k in cell}


def _consensus(c):
    if not isinstance(c, dict):
        return {"state": "NOT_AVAILABLE", "reason": "NOT_COMPARED"}
    return {k: c[k] for k in ("state", "value", "method", "venues_used", "dispersion", "reason") if k in c}


def project(pub: dict, timeframe: str, group: str = "all") -> dict:
    if pub.get("schema") != SOURCE_SCHEMA:
        raise IndicatorsUnavailable("INDICATORS_INVALID_SCHEMA")
    tf = pub["timeframes"][timeframe]
    venues = []
    for vid in sorted(pub["venues"]):
        v = pub["venues"][vid]
        if group != "all" and v["kind"] != group:
            continue
        series = tf["venues"].get(vid, {})
        venues.append({"id": vid, "exchange": v["exchange"], "kind": v["kind"], "check": v["check"],
                       "series_check": series.get("check"), "series_reason": series.get("reason"),
                       "book_check": v.get("book", {}).get("check"), "book_reason": v.get("book", {}).get("reason")})
    ids = [v["id"] for v in venues]
    categories = []
    for cat in pub["categories"]:
        if group not in ("all", *cat["kinds"]) and group != "all":
            continue
        snap = cat["scope"] == "snapshot"
        cons = (pub["snapshot_consensus"] if snap else tf["consensus"]).get(group, {})
        rows = []
        for name in cat["indicators"]:
            by_venue = {}
            for vid in ids:
                if snap:
                    vals = pub["venues"][vid].get("values")
                    cell = vals.get(name, {}).get("snapshot") if vals else None
                else:
                    s = tf["venues"].get(vid, {})
                    cell = s.get("values", {}).get(name, {}).get("closed") if s.get("check") == "VERIFIED" else (
                        {"state": "NOT_AVAILABLE", "reason": s.get("reason") or pub["venues"][vid]["check"]})
                by_venue[vid] = _cell(cell)
            rows.append({"name": name, "compared": name not in pub["not_compared"],
                         "consensus": _consensus(cons.get(name)), "by_venue": by_venue})
        categories.append({"id": cat["id"], "label": cat["label"], "scope": cat["scope"], "rows": rows})
    return {"schema": SCHEMA, "nature": "DESCRIPTIVE", "execution_authority": False,
            "base": pub["base"], "as_of": pub["as_of"], "status": pub["status"], "timeframe": timeframe,
            "group": group, "code_sha": pub["provenance"]["code_sha"], "fixture": pub["provenance"].get("fixture"),
            "venues": venues, "categories": categories, "failures": len(pub["failures"])}


def available_assets(root: Path) -> list[str]:
    return sorted(p.name[len("indicators-"):-len(".json")] for p in root.glob("indicators-*.json")
                  if ASSET_RE.fullmatch(p.name[len("indicators-"):-len(".json")]))


def read(asset: str, timeframe: str, group: str = "all", root: Path | None = None) -> dict:
    root = Path(root or os.environ.get("MEO_INDICATORS_DIR", DEFAULT_DIR))
    if not ASSET_RE.fullmatch(asset or "") or timeframe not in TIMEFRAMES or group not in ("all", "spot", "perp"):
        raise IndicatorsUnavailable("INDICATORS_BAD_REQUEST", 400)
    try:
        with (root / f"indicators-{asset}.json").open("rb") as fh:
            data = fh.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise IndicatorsUnavailable("INDICATORS_OVERSIZE")
        pub = json.loads(data)
        view = project(pub, timeframe, group)
    except FileNotFoundError:
        raise IndicatorsUnavailable("INDICATORS_MISSING")
    except (OSError, ValueError, KeyError, TypeError):
        raise IndicatorsUnavailable("INDICATORS_INVALID")
    view["assets"] = available_assets(root)
    return view
