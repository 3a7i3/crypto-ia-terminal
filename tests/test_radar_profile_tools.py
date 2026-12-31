"""Outils de mesure du Radar : plan équilibré, tableaux refaits à l'identique, absence dite et jamais remplacée."""

import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def tool(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_overhead_plan_is_balanced_and_repeatable():
    plan = tool("radar_profile_overhead").plan
    found = plan([4, 18], ["off", "x10", "x20"], 12, 5)
    assert set(Counter((number, order) for _, number, order in found).values()) == {2}
    assert found == plan([4, 18], ["off", "x10", "x20"], 12, 5) != plan([4, 18], ["off", "x10", "x20"], 12, 6)
    with pytest.raises(SystemExit):
        plan([4], ["off", "on"], 3, 1)


def trial(cpu):
    return {"cpu_s": cpu, "same": True}


def test_report_reads_only_its_folder_and_repeats_itself(tmp_path):
    report, folder = tool("radar_profile_report"), tmp_path / "surcout"
    folder.mkdir()
    done = [
        {"passe": p, "order": o, "off": trial(10.0), "on": trial(10.1 + i / 100)}
        for p in (4, 18)
        for i, o in enumerate((["off", "on"], ["on", "off"]))
    ]
    (folder / "directe.jsonl").write_text("".join(json.dumps(row) + "\n" for row in done))
    first = report.overhead(folder, tmp_path)
    table = (tmp_path / "RADAR_PROFILE_SURCOUT.tsv").read_bytes()
    assert report.overhead(folder, tmp_path) == first
    assert (tmp_path / "RADAR_PROFILE_SURCOUT.tsv").read_bytes() == table
    line = dict(zip(*(row.split("\t") for row in (table.decode().splitlines()[0], table.decode().splitlines()[-1]))))
    assert (line["passe"], line["blocs"], line["statut"]) == ("moyenne", "4", "retenue")
    assert 0.99 < float(line["ecart_moyen_pct"]) < 1.1
    assert "NON DISPONIBLE" in "\n".join(report.phases("vide", [])) and "NON DISPONIBLE" in "\n".join(
        report.variants(tmp_path / "absent", tmp_path)
    )


def test_percentile_is_a_measured_value():
    rank = tool("radar_profile_report").rank
    assert [rank(list(range(1, 101)), s) for s in (0.5, 0.95, 0.99)] == [50, 95, 99] and rank([3.0], 0.99) == 3.0
