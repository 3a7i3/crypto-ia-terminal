#!/usr/bin/env bash
# MEO-INST-01 I2 — essai borné : UNE passe REST publique des bougies par plateforme, puis arrêt.
# Sans sudo, sans service, sans clé, sans écriture exchange. Ne touche ni au Pilote, ni au Wallet,
# ni à cat-meo-perp-depth (on lit seulement son ExecStart pour retrouver le Python ccxt du laboratoire).
# Usage (sur cat-operators) : bash ~/meo-candles-essai.sh [ACTIFS]   (défaut DOGE,BTC,ETH,SOL,SUI)
set -euo pipefail
SHA=bb40a665c8ce1b6909c18507b6a889ae1dd626d2
RAW=https://raw.githubusercontent.com/3a7i3/crypto-ia-terminal/$SHA
ASSETS=${1:-DOGE,BTC,ETH,SOL,SUI}
CODE=$HOME/meo-candles/code-${SHA:0:12}
OUT=$HOME/meo-candles/run-$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$CODE" "$OUT"
while read -r sum path; do
  mkdir -p "$CODE/$(dirname "$path")"
  curl -fsSL "$RAW/$path" -o "$CODE/$path"
  echo "$sum  $CODE/$path" | sha256sum -c --quiet -
done <<'LIST'
950348d73ffd5796ffbdef123cd8cf32a392c9e604dfa712b2f44b8ccb356ac5 observability/__init__.py
eddd219bfbe09bba85ccac316e5737b22bda75092f057f2477ae3bb68da638cd observability/perp_depth.py
5aab7fb72ba3717fabe5a92a662182bbd8b605a003b1803e178269dca7acca4e observability/meo_candles.py
329f86758db077581c11a307147350b26a81a5a89a8e8d8eb6ab38c3addbe99d observability/signals_indicators/__init__.py
89a5868ec86950b5161b8e79edd0aa16a27184627a6cadf2ba3edf1c6d229513 observability/signals_indicators/contract.py
c1a2fe5ea17d3c12652e748a4bbdf7ede8524486f04290314c838b5a573b345f observability/signals_indicators/indicators.py
f6a6067d671c72867234c9a810e629b5214cb107095e519a45cfe34378c8acd8 observability/signals_indicators/verify.py
a986fe13fd3213481d9be9b1fb71763c00ee78edf01cc61ea5099e54f232825f observability/signals_indicators/build.py
bb179131aecc4af687692b0e18e435ad6eed27854a338a800b7e907986909a80 observability/signals_indicators/multi.py
789d0fab4f407052bf56709981d0039224e94b77786184b688501c831b911f68 observability/signals_indicators/publish.py
LIST
PY=$(systemctl show -p ExecStart --value cat-meo-perp-depth.service | tr ' ;' '\n\n' | sed -n 's/^path=//p' | head -1)
[[ "$PY" == *python* ]] || PY=$(systemctl show -p ExecStart --value cat-meo-perp-depth.service | tr ' ;' '\n\n' | grep -m1 python || true)
[[ -x "$PY" ]] || { echo "Python du laboratoire introuvable (ExecStart de cat-meo-perp-depth)"; exit 1; }
"$PY" -c 'import ccxt; print("ccxt", ccxt.__version__)'
cd "$CODE"
timeout 300 "$PY" -I -c 'import sys; sys.path.insert(0, "."); from observability.meo_candles import main; sys.exit(main(sys.argv[1:]))' \
  --out "$OUT" --assets "$ASSETS" --code-sha "$SHA"
ls -la "$OUT"
