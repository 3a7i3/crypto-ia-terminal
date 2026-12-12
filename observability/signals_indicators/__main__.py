"""CLI hors ligne : python -m observability.signals_indicators --input IN --output OUT.

Lit une enveloppe déjà collectée et écrit la publication correspondante :
cat.signals.input.v1 -> cat.signals.indicators.v1 (4 marchés figés),
cat.signals.input.v2 -> cat.signals.indicators.v2 (N plateformes, catégories). Aucun accès réseau, aucune écriture hors OUT.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from observability.signals_indicators.build import InputError, build_publication
from observability.signals_indicators.multi import INPUT_SCHEMA_V2, build_publication_v2
from observability.signals_indicators.multi import InputError as InputErrorV2
from observability.signals_indicators.publish import dumps, write_atomic


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="signals_indicators")
    ap.add_argument("--input", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--code-sha", default="UNKNOWN")
    args = ap.parse_args(argv)
    try:
        doc = json.loads(args.input.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and doc.get("schema") == INPUT_SCHEMA_V2:
            pub = build_publication_v2(doc, code_sha=args.code_sha)
        else:
            pub = build_publication(doc, code_sha=args.code_sha)
    except (OSError, json.JSONDecodeError, InputError, InputErrorV2) as exc:
        print(f"signals_indicators: entrée refusée : {exc}", file=sys.stderr)
        return 2
    write_atomic(args.output, dumps(pub))
    print(f"signals_indicators: {pub['status']} -> {args.output}")
    return 0 if pub["status"] != "FAILED" else 1


if __name__ == "__main__":
    sys.exit(main())
