"""F03 — replay of the public OKX capture against the R5 reference. The capture and the reference stay in
the V04-FINAL kit (never in Git): the test runs only when V04_KIT points to the extracted kit."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

KIT = os.environ.get("V04_KIT")


@pytest.mark.skipif(not KIT, reason="V04_KIT absent : capture OKX hors dépôt")
def test_okx_capture_replays_identically_twice(tmp_path):
    script = Path("research/v04_final/replay_okx.py").resolve()
    runs = [subprocess.run([sys.executable, "-I", str(script), "--kit", KIT, "--out", str(tmp_path / str(i))],
                           capture_output=True, text=True, timeout=120) for i in (1, 2)]
    assert [r.returncode for r in runs] == [0, 0], runs[0].stderr
    assert runs[0].stdout == runs[1].stdout
    assert (tmp_path / "1/f03_canonical.json").read_bytes() == (tmp_path / "2/f03_canonical.json").read_bytes()
    assert '"equal_rows": 81' in runs[0].stdout and '"entries": 81' in runs[0].stdout
