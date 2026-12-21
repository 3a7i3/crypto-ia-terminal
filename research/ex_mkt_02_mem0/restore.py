"""MEM-0 restoration drill (M5): copy the vault elsewhere, verify it, recompute in a fresh interpreter, compare.

The recompute runs in a child ``python3 -I`` (no environment, no user site, cwd = the scratch directory) from a
code tree given explicitly (a ``git archive`` of the pinned commit in the procedure). The outcome is one of:
IDENTICAL, CODE_CHANGED_SAME_RESULT, CODE_CHANGED_RESULT_DIFFERS, RESULT_DIFFERS, HEAD_MISMATCH (the chain head
recorded in the reference report is not the head found at the same as-of), REFUSED:<category>.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def drill(vault_root, reference, workdir, *, code_root=ROOT, as_of_ms="REFERENCE", python=sys.executable):
    ref = json.loads(Path(reference).read_text())
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=False)
    copy = work / "vault"
    shutil.copytree(vault_root, copy, symlinks=True)
    if as_of_ms == "REFERENCE":
        as_of_ms = ref["result"]["params"]["as_of_ms"]
    args = ["recompute", "--vault", str(copy), "--out", str(work / "out")]
    if as_of_ms is not None:
        args += ["--as-of-ms", str(as_of_ms)]
    runner = ("import sys; sys.path.insert(0, sys.argv[1]); "
              "from research.ex_mkt_02_mem0.__main__ import main; sys.exit(main(sys.argv[2:]))")
    for step in (["verify", "--vault", str(copy)], args):
        p = subprocess.run([python, "-I", "-B", "-c", runner, str(code_root), *step], cwd=work,
                           capture_output=True, text=True, env={}, timeout=600)
        if p.returncode != 0:
            last = (p.stdout.strip().splitlines() or [""])[-1]
            try:
                cat, detail = json.loads(last).get("refusal", "UNKNOWN"), json.loads(last).get("detail")
            except ValueError:
                cat, detail = "CRASH", None
            return {"status": f"REFUSED:{cat}", "detail": detail, "step": step[0], "stdout": p.stdout[-2000:],
                    "stderr": p.stderr[-2000:]}
    got = json.loads((work / "out" / "report.json").read_text())
    if got["envelope"]["vault"]["head_sha256"] != ref["envelope"]["vault"]["head_sha256"]:
        # the reference anchors the chain: a removed or replaced last accession cannot pass unnoticed
        return {"status": "HEAD_MISMATCH", "head_sha256": got["envelope"]["vault"]["head_sha256"],
                "reference_head_sha256": ref["envelope"]["vault"]["head_sha256"]}
    same_result = got["result_sha256"] == ref["result_sha256"]
    same_code = got["envelope"]["code"]["sha256"] == ref["envelope"]["code"]["sha256"]
    if same_code:
        status = "IDENTICAL" if same_result else "RESULT_DIFFERS"
    else:
        status = "CODE_CHANGED_SAME_RESULT" if same_result else "CODE_CHANGED_RESULT_DIFFERS"
    changed = sorted(f for f, h in got["envelope"]["code"]["files"].items()
                     if ref["envelope"]["code"]["files"].get(f) != h)
    return {"status": status, "result_sha256": got["result_sha256"], "reference_result_sha256": ref["result_sha256"],
            "code_files_changed": changed, "python": got["envelope"]["python"],
            "reference_python": ref["envelope"]["python"]}
