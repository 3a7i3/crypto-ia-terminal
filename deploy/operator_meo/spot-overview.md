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
