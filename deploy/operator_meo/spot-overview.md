# MEO spot overview

The producer reads the two spot catalogues from the latest completed Scanner V1 run
and fetches the two public bulk tickers. Start with a private output on the operator host:

    python3 -B -m observability.meo_spot_overview --output /tmp/meo-spot-preview/overview.json

For continuous operation install a checkout of the reviewed revision at
/opt/cat-meo-overview/current, install the adjacent cat-meo-overview service and timer
in /etc/systemd/system, reload systemd and enable --now cat-meo-overview.timer.
The service uses the existing cat-scanner-universe account. Deploy API and frontend
from the same revision using the normal operator release. Check
/api/operator/v1/meo/spot-overview for HTTP 200 and the receipt times, then open
/paper-live/market. Disable --now the timer to stop collection.

Rows identify matching listed spot symbols only. Kraken legacy XBT and XDG base
aliases are mapped to BTC and DOGE. No USD/stablecoin equivalence. Receipt skew
does not measure quote age at the exchange. A five-second request window limits
comparison, the reader expires the file after 90 seconds, and catalogues expire
after 35 minutes. Ranking uses the larger of the two directional gross bid/ask
differences. A positive streak counts observations in the same direction within
90 seconds. There is no evidence of price continuity between samples, asset
identity equivalence, fillable quantity or net profitability.

Per-venue drilldown uses Kraken Ticker rolling-24h values (array index 1) and
MEXC ticker/24hr. A01 last, A03 quoted spread, A04 base volume, A05 high/low
range in percent, and A06 field coverage describe the snapshot. A02 aggressor
flow requires trade evidence. These spot overview fields are a separate product
from the historical BTC observers. One failed venue leaves the other visible
and suppresses cross-venue comparisons.

After each successful collection the service runs an independent read-only
MEO_SPOT_COVERAGE_REVIEW against the published file and logs its JSON verdict.
Use journalctl -u cat-meo-overview to inspect it. To repeat the same review
manually on an available snapshot:

    python3 -B -m agent_bench.observation.expert_spot_overview /var/lib/cat-meo-overview/overview.json

The VM agents' existing BTC publication-review mission remains scoped to
certified envelope identities for BTC, distinct from the broad coverage review.

## 24 h gap history (MEO-MX-01 L2)

Each collection also rewrites /var/lib/cat-meo-overview/history.json
(schema meo-spot-history/1): for every comparable pair, the points
[received_ms, gap_bp, "K>M"|"M>K"] of the last 24 h. Points older than 24 h are
dropped at each write; a missing minute stays missing. The API serves one pair at a
time, GET only: /api/operator/v1/meo/spot-history?pair=BTC/USDT (503 when the file
is older than 90 s). The history describes gross gaps; it does not qualify one as
unusual (thresholds belong to L3 and need an operator decision).

## Market state and sealed states (MEO-MX-02)

Each collection adds to overview.json: per comparable row `mid_diff_bp` (MEXC mid vs Kraken mid),
`top_qty_base` / `top_notional_quote` (smaller of the quantities shown on the two legs of the
direction — shown, not executable), per venue `bbo_qty`, `volume_quote_24h` (MEXC quoteVolume;
Kraken base volume × 24 h VWAP) and MEXC `source_time_ms` (closeTime). `state` describes the
cross-venue picture overall and by quote currency (never merged) with a deterministic sentence.

The first collection of each 5-minute bucket writes a write-once sealed file
/var/lib/cat-meo-overview/states/<YYYYMMDD>/meo-market-state-<stamp>.json (schema
meo-market-state/1, nature HISTORICAL, execution_authority false) and appends its sha256 to
states/ledger.jsonl (audit) and states/index.json (last 24 h, the file the API reads). Day folders
older than 7 days are deleted with their ledger lines.
GET /api/operator/v1/meo/market-states returns the last 12 entries, each re-checked against its
recorded sha256. These sealed states are the only MEO input meant for a future decision domain (B02).
