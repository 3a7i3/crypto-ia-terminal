import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ageLabel, baseOf, comparable, fetchSealedStates, formatSignedBp, quoteOf, type MarketState, type SealedState, type SealedStates, coverageOf, DETAILED_OBSERVATION, fetchSpotHistory, fetchSpotOverview, formatBp,
  formatPct, formatQuantity, MEO_SPOT_REFRESH_MS, MISSING_LABEL, quoteCurrencies, selectRows, shortlist, utcTime,
  VENUES, venuesOf, type Filters, type SortKey, type SpotHistory, type SpotOverview, type SpotRow, type Venue,
} from "../lib/meoSpot";

const PAGE = 25;
const COVERAGE_LABEL = { COMPLETE: "complète", PARTIAL: "partielle", ABSENT: "absente" } as const;
const SORTS: [SortKey, string][] = [["pair", "Paire"], ["gap", "Écart (pb)"], ["streak", "Série"], ["spread", "Spread (pb)"], ["range", "Amplitude 24 h"]];

type State = { kind: "loading" } | { kind: "ready"; data: SpotOverview } | { kind: "unavailable" };

/** MEO multi-exchange. N1 univers, N2 à approfondir, N3 détail d'un marché. Lecture seule, GET uniquement :
 * aucune action, aucun ordre, aucun verdict. Les écarts sont ceux du producteur, bruts et hors frais. */
export function MeoSpotOverview({ load = fetchSpotOverview, loadHistory = fetchSpotHistory, refreshMs = MEO_SPOT_REFRESH_MS,
  onOpenDetailed, loadSealed = fetchSealedStates }: {
  load?: (signal?: AbortSignal) => Promise<SpotOverview>;
  loadSealed?: (signal?: AbortSignal) => Promise<SealedStates>;
  loadHistory?: (pair: string, signal?: AbortSignal) => Promise<SpotHistory>;
  refreshMs?: number;
  onOpenDetailed?: () => void;
}) {
  const [state, setState] = useState<State>({ kind: "loading" });
  const [now, setNow] = useState(() => Date.now());
  const [selected, setSelected] = useState<string>();
  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    const tick = async () => {
      try {
        const data = await load(controller.signal);
        if (!controller.signal.aborted) setState({ kind: "ready", data });
      } catch {
        if (!controller.signal.aborted) setState({ kind: "unavailable" });
      }
      if (!controller.signal.aborted) { setNow(Date.now()); timer = window.setTimeout(() => void tick(), refreshMs); }
    };
    void tick();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [load, refreshMs]);
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);

  const data = state.kind === "ready" ? state.data : undefined;
  const row = data?.rows.find(r => r.pair === selected);
  return <section className="meo-card meo-mx" aria-labelledby="meo-mx-title" data-testid="meo-spot">
    <header className="meo-mx-head">
      <h2 id="meo-mx-title">Marchés spot · Kraken et MEXC</h2>
      <span className="meo-mx-tag">OBSERVATION · AUCUNE ACTION</span>
    </header>
    {state.kind === "loading" && <p className="meo-secondary">Lecture des cotations…</p>}
    {state.kind === "unavailable" && <p role="alert" className="meo-mx-alert">Cotations indisponibles ou périmées (plus de 90 s). Ce n’est pas un univers vide.</p>}
    {data && <>
      <GapTicker rows={data.rows} open={setSelected} />
      {data.state && <MarketStatePanel state={data.state} loadSealed={loadSealed} refreshMs={refreshMs} />}
      <StatusBand data={data} now={now} />
      {selected && row ? <MarketDetail row={row} data={data} loadHistory={loadHistory}
        back={() => { setSelected(undefined); window.requestAnimationFrame(() => document.getElementById("meo-mx-n1")?.focus()); }} onOpenDetailed={onOpenDetailed} />
        : <>
          <PairHeatmap rows={data.rows} open={setSelected} />
          <Shortlist rows={shortlist(data.rows)} open={setSelected} aligned={data.aligned !== false} />
          <Universe rows={data.rows} open={setSelected} />
        </>}
    </>}
  </section>;
}

type SealedView = { kind: "loading" } | { kind: "ready"; sealed: SealedStates } | { kind: "unavailable" };

/** Synthèse « état du marché entre plateformes » : valeurs et phrase du producteur, jamais recalculées ici. */
function MarketStatePanel({ state, loadSealed, refreshMs }: { state: MarketState; loadSealed: (signal?: AbortSignal) => Promise<SealedStates>; refreshMs: number }) {
  const [sealed, setSealed] = useState<SealedView>({ kind: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    const tick = async () => {
      try { const next = await loadSealed(controller.signal); if (!controller.signal.aborted) setSealed({ kind: "ready", sealed: next }); }
      catch { if (!controller.signal.aborted) setSealed({ kind: "unavailable" }); }
      if (!controller.signal.aborted) timer = window.setTimeout(() => void tick(), Math.max(refreshMs * 4, 60_000));
    };
    void tick();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [loadSealed, refreshMs]);
  const o = state.overall;
  const quotes = Object.entries(state.by_quote).slice(0, 4);
  const last = sealed.kind === "ready" ? sealed.sealed.states[0] : undefined;
  return <section className="meo-mx-state" aria-labelledby="meo-mx-state-title">
    <h3 id="meo-mx-state-title" className="meo-visually-hidden">État du marché entre plateformes</h3>
    {sealed.kind === "ready" && <SealedTrend states={sealed.sealed.states} />}
    <details className="meo-backstage"><summary>Chiffres de l’état du marché</summary>
    <p className="meo-mx-sentence">{state.sentence}</p>
    <dl className="meo-mx-kpis">
      <div><dt>Paires comparables</dt><dd>{o.comparable}</dd></div>
      <div><dt>MEXC au-dessus de Kraken</dt><dd>{o.mexc_above_pct === undefined ? "—" : `${String(o.mexc_above_pct).replace(".", ",")} %`}</dd></div>
      <div><dt>Écart médian (milieux)</dt><dd>{o.median_mid_diff_bp === undefined ? "—" : `${formatSignedBp(o.median_mid_diff_bp)} pb`}</dd></div>
      <div><dt>90 % des écarts sous</dt><dd>{o.p90_abs_mid_diff_bp === undefined ? "—" : `${formatBp(o.p90_abs_mid_diff_bp)} pb`}</dd></div>
      <div><dt>Écarts positifs persistants</dt><dd>{o.persistent_gaps ?? "—"}<small> / {o.positive_gaps ?? "—"} positifs · ≥ {state.persistent_streak} relevés</small></dd></div>
      <div data-warn={(o.identity_checks ?? 0) > 0 || undefined}><dt>Identité à vérifier</dt><dd>{o.identity_checks ?? "—"}<small> écart ≥ 1 %</small></dd></div>
    </dl></details>
    {!!quotes.length && <details className="meo-backstage"><summary>Par devise de cotation</summary><table className="meo-mx-quotes">
      <caption>Par devise de cotation (jamais fusionnées)</caption>
      <thead><tr><th scope="col">Cotation</th><th scope="col">Paires</th><th scope="col">MEXC au-dessus</th><th scope="col">Écart médian</th><th scope="col">p90</th></tr></thead>
      <tbody>{quotes.map(([quote, q]) => <tr key={quote}>
        <th scope="row">{quote}</th><td>{q.comparable}</td>
        <td>{q.mexc_above_pct === undefined ? "—" : `${String(q.mexc_above_pct).replace(".", ",")} %`}</td>
        <td>{q.median_mid_diff_bp === undefined ? "—" : `${formatSignedBp(q.median_mid_diff_bp)} pb`}</td>
        <td>{q.p90_abs_mid_diff_bp === undefined ? "—" : `${formatBp(q.p90_abs_mid_diff_bp)} pb`}</td>
      </tr>)}</tbody>
    </table></details>}
    <p className="meo-mx-sealed" role="status">{sealed.kind === "loading" ? "Lecture des états scellés…"
      : sealed.kind === "unavailable" ? "États scellés indisponibles. Ce n’est pas une absence d’état."
      : !last ? "Aucun état scellé pour l’instant."
      : <>Dernier état scellé {utcTime(last.bucket_start_ms)} · {last.verified ? "empreinte vérifiée" : "EMPREINTE NON VÉRIFIÉE"} · sha {last.sha256.slice(0, 12)} · {sealed.sealed.states.length} état(s) lus</>}</p>
  </section>;
}

/** 2026-12-09 (lot 4) : bandeau défilant des écarts entre plateformes, façon notifications d'exchange.
 *  Ne montre que les paires où il se passe quelque chose : écart brut positif (opportunité apparente) ou
 *  milieux de fourchette décalés d'au moins TICKER_MIN_BP. Valeurs du producteur, jamais recalculées. */
export const TICKER_MIN_BP = 10;
export function tickerRows(rows: SpotRow[], size = 16): SpotRow[] {
  return rows.filter(r => (r.gap_bp ?? 0) > 0 || Math.abs(r.mid_diff_bp ?? 0) >= TICKER_MIN_BP)
    .sort((a, b) => Math.abs(b.mid_diff_bp ?? b.gap_bp ?? 0) - Math.abs(a.mid_diff_bp ?? a.gap_bp ?? 0) || a.pair.localeCompare(b.pair))
    .slice(0, size);
}
function GapTicker({ rows, open }: { rows: SpotRow[]; open: (pair: string) => void }) {
  const items = tickerRows(rows);
  if (!items.length) return <p className="meo-mx-ticker is-calm" data-testid="meo-ticker">Prix alignés entre Kraken et MEXC : aucun écart notable sur ce relevé.</p>;
  const chip = (r: SpotRow, k: string, hidden?: boolean) => {
    const d = r.mid_diff_bp;
    const up = (d ?? 0) >= 0;
    return <button key={k} type="button" className="meo-mx-chip" data-tone={(r.gap_bp ?? 0) > 0 ? "gap" : up ? "up" : "down"}
      tabIndex={hidden ? -1 : undefined} aria-hidden={hidden || undefined} onClick={() => open(r.pair)}
      title={`${r.pair} · milieu MEXC vs Kraken ${d === undefined ? "inconnu" : formatSignedBp(d) + " pb"}${(r.gap_bp ?? 0) > 0 ? ` · écart brut +${formatBp(r.gap_bp ?? 0)} pb (${r.direction ?? ""})` : ""}`}>
      <strong>{r.pair}</strong>
      <span className="meo-mx-chip-val">{d === undefined ? "—" : `${up ? "▲" : "▼"} ${formatSignedBp(d)} pb`}</span>
      <small>{up ? "MEXC plus cher" : "Kraken plus cher"}{(r.gap_bp ?? 0) > 0 ? ` · écart +${formatBp(r.gap_bp ?? 0)} pb` : ""}</small>
    </button>;
  };
  return <div className="meo-mx-ticker" data-testid="meo-ticker" role="region" aria-label="Écarts de prix Kraken / MEXC">
    <span className="meo-mx-ticker-label">ÉCARTS</span>
    <div className="meo-mx-ticker-window"><div className="meo-mx-ticker-track" style={{ "--ticker-s": `${Math.max(20, items.length * 5)}s` } as React.CSSProperties}>
      {items.map(r => chip(r, r.pair))}{items.map(r => chip(r, `dup-${r.pair}`, true))}
    </div></div>
  </div>;
}

/** 2026-12-09 (lot 3) : écart médian entre plateformes dans le temps, un point par état scellé de 5 min.
 *  Valeurs du producteur, jamais recalculées ; un état non vérifié ou sans mesure n'est pas tracé (trou visible). */
function SealedTrend({ states }: { states: SealedState[] }) {
  const pts = states.filter(st => st.verified && typeof st.state?.overall.median_mid_diff_bp === "number")
    .map(st => [st.bucket_start_ms, st.state!.overall.median_mid_diff_bp as number] as const)
    .sort((a, b) => a[0] - b[0]);
  if (pts.length < 2) return <p className="meo-secondary">Moins de deux états scellés mesurés : pas encore de tendance.</p>;
  const W = 640, H = 120, P = 8;
  const t0 = pts[0][0], t1 = pts[pts.length - 1][0];
  const vals = pts.map(p => p[1]);
  const lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
  const x = (t: number) => P + (t1 === t0 ? 0 : (t - t0) / (t1 - t0)) * (W - 2 * P);
  const y = (v: number) => H - P - (hi === lo ? 0.5 : (v - lo) / (hi - lo)) * (H - 2 * P);
  const segs: (readonly [number, number])[][] = [];
  for (const p of pts) {
    const seg = segs[segs.length - 1];
    if (!seg || p[0] - seg[seg.length - 1][0] > 11 * 60_000) segs.push([p]); else seg.push(p);
  }
  return <figure className="meo-mx-history" data-testid="meo-sealed-trend">
    <figcaption>Écart médian Kraken / MEXC dans le temps (pb, un point par état scellé de 5 min)</figcaption>
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img"
      aria-label={`${pts.length} états scellés, écart médian de ${formatSignedBp(Math.min(...vals))} à ${formatSignedBp(Math.max(...vals))} pb`}>
      <line x1={P} x2={W - P} y1={y(0)} y2={y(0)} className="meo-mx-zero" />
      {segs.map(seg => seg.length === 1
        ? <circle key={seg[0][0]} cx={x(seg[0][0])} cy={y(seg[0][1])} r="3" className="meo-mx-dot" />
        : <path key={seg[0][0]} className="meo-mx-line" d={seg.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("")} />)}
      {pts.map(p => <circle key={`h${p[0]}`} cx={x(p[0])} cy={y(p[1])} r="6" className="meo-mx-hit">
        <title>{utcTime(p[0])} · {formatSignedBp(p[1])} pb</title></circle>)}
    </svg>
    <p className="meo-mx-axis"><span>{utcTime(t0)}</span><span>min {formatSignedBp(Math.min(...vals))} · max {formatSignedBp(Math.max(...vals))} pb · pointillé 0 = prix alignés · au-dessus : MEXC plus cher</span><span>{utcTime(t1)}</span></p>
  </figure>;
}

/** 2026-12-09 (lot 3) : carte des paires. Une tuile par paire, teinte = amplitude sur 24 h publiée par la plateforme
 *  (une seule teinte, plus foncée = plus d'amplitude). Clic = détail de la paire. Amplitude absente = tuile grise. */
function PairHeatmap({ rows, open }: { rows: SpotRow[]; open: (pair: string) => void }) {
  const amp = (row: SpotRow): number | null => {
    for (const venue of VENUES) { const v = row.observations?.[venue]?.range_pct_24h; if (typeof v === "number") return v; }
    return null;
  };
  const tiles = rows.map(row => ({ row, a: amp(row) })).sort((p, q) => (q.a ?? -1) - (p.a ?? -1)).slice(0, 60);
  const max = Math.max(0, ...tiles.map(t => t.a ?? 0));
  if (!tiles.length) return null;
  return <section className="meo-mx-section" aria-labelledby="meo-mx-heat">
    <h3 id="meo-mx-heat">Carte des paires <small>amplitude sur 24 h · plus foncé = plus agité · {tiles.length} paire(s)</small></h3>
    <ul className="meo-mx-heatmap" data-testid="meo-heatmap">{tiles.map(({ row, a }) => <li key={row.pair}>
      <button type="button" className="meo-mx-tile" onClick={() => open(row.pair)}
        data-missing={a === null ? "true" : undefined}
        style={{ "--heat": a === null || max === 0 ? "0%" : `${Math.round(10 + 50 * (a / max))}%` } as React.CSSProperties}
        title={`${row.pair} · amplitude ${a === null ? "inconnue" : formatPct(a)}${row.gap_bp !== undefined ? ` · écart ${formatBp(row.gap_bp)} pb` : ""}`}>
        <strong>{baseOf(row.pair)}</strong><small>{a === null ? "—" : formatPct(a)}</small>
      </button>
    </li>)}</ul>
  </section>;
}

function StatusBand({ data, now }: { data: SpotOverview; now: number }) {
  const errors = Object.entries(data.source_errors ?? {});
  return <>
    <dl className="meo-mx-band" aria-label="État du relevé">
      <div><dt>RELEVÉ</dt><dd>{utcTime(data.received_ms)} · il y a {ageLabel(data.received_ms, now)}</dd></div>
      {VENUES.map(venue => { const c = data.coverage?.[venue]; return <div key={venue}>
        <dt>{venue.toUpperCase()}</dt>
        <dd>{c ? <><b>{c.valid_bbo}</b>/{c.listed} cotées</> : "inconnu"}</dd>
      </div>; })}
      <div><dt>COMPARABLES</dt><dd><b>{data.comparable}</b> paires</dd></div>
      <div><dt>ÉCART DE RÉCEPTION</dt><dd>{data.receipt_skew_ms === null ? "indisponible" : `${data.receipt_skew_ms} ms`}</dd></div>
      <div><dt>SOURCES</dt><dd data-state={errors.length ? "warn" : "ok"}>{errors.length ? errors.map(([n, r]) => `${n} ${r}`).join(" · ") : "2/2 répondent"}</dd></div>
    </dl>
    <details className="meo-backstage"><summary>Limites de la mesure</summary><p className="meo-mx-limits">Écarts bruts entre meilleur vendeur et meilleur acheteur affichés, hors frais ; la quantité indiquée est celle affichée au meilleur prix, pas une quantité exécutable. Rapprochement par symbole : l’identité des actifs reste à vérifier. Âge des prix à la source inconnu.</p></details>
  </>;
}

function Shortlist({ rows, open, aligned }: { rows: SpotRow[]; open: (pair: string) => void; aligned: boolean }) {
  return <section className="meo-mx-section" aria-labelledby="meo-mx-n2">
    <h3 id="meo-mx-n2">À approfondir <small>écart brut positif, le plus persistant d’abord · {rows.length} marché(s)</small></h3>
    {!aligned ? <p className="meo-secondary">Réponses trop éloignées dans le temps : aucune comparaison sur ce relevé.</p>
      : !rows.length ? <p className="meo-secondary">Aucun écart positif sur ce relevé. C’est un résultat.</p>
      : <ol className="meo-mx-shortlist">{rows.map(row => <li key={row.pair}>
        <button className="meo-button meo-mx-pick" type="button" onClick={() => open(row.pair)}>
          <span className="meo-mx-pair">{row.pair}</span>
          <span className="meo-mx-gap">+{formatBp(row.gap_bp ?? 0)} pb</span>
          <span className="meo-mx-dir">{row.direction}</span>
          <span className="meo-mx-reason">ÉCART_POSITIF · {row.streak} relevé(s) consécutif(s)</span>
          <span className="meo-mx-qty">{row.top_qty_base ? <>sur {formatQuantity(row.top_qty_base)} {baseOf(row.pair)} affichés{row.top_notional_quote ? <> ≈ {formatQuantity(row.top_notional_quote)} {quoteOf(row.pair)}</> : null}</> : "quantité affichée inconnue"}</span>
          <span className="meo-mx-caveat">{(row.gap_bp ?? 0) >= 100 ? "Écart ≥ 1 % : vérifier d’abord l’identité de l’actif" : "Caractère inhabituel non établi"}</span>
        </button>
      </li>)}</ol>}
  </section>;
}

function Universe({ rows, open }: { rows: SpotRow[]; open: (pair: string) => void }) {
  const [filters, setFilters] = useState<Filters>({ query: "", venue: "Toutes", quote: "", comparableOnly: false });
  const [sort, setSort] = useState<SortKey>("gap");
  const [descending, setDescending] = useState(true);
  const [limit, setLimit] = useState(PAGE);
  const quotes = useMemo(() => quoteCurrencies(rows), [rows]);
  const selected = useMemo(() => selectRows([...rows], filters, sort, descending), [rows, filters, sort, descending]);
  const update = (patch: Partial<Filters>) => { setFilters(f => ({ ...f, ...patch })); setLimit(PAGE); };
  const sortBy = (key: SortKey) => { if (key === sort) setDescending(d => !d); else { setSort(key); setDescending(key !== "pair" && key !== "spread"); } };
  const venue = filters.venue;
  // 2026-12-09 (simplification) : la carte des paires donne la vue d'ensemble ; le tableau complet est replié.
  return <section className="meo-mx-section" aria-labelledby="meo-mx-n1"><details className="meo-mx-universe">
    <summary><h3 id="meo-mx-n1" tabIndex={-1}>Univers <small>{rows.length} paires recensées · tableau complet, filtres et tri</small></h3></summary>
    <div className="meo-mx-filters">
      <label>Rechercher<input type="search" value={filters.query} placeholder="BTC, KAS/USDT…" onChange={e => update({ query: e.target.value })} /></label>
      <label>Plateforme<select value={venue} onChange={e => update({ venue: e.target.value as Filters["venue"] })}>
        {["Toutes", ...VENUES].map(v => <option key={v}>{v}</option>)}</select></label>
      <label>Cotation<select value={filters.quote} onChange={e => update({ quote: e.target.value })}>
        <option value="">Toutes</option>{quotes.map(q => <option key={q}>{q}</option>)}</select></label>
      <label className="meo-mx-check"><input type="checkbox" checked={filters.comparableOnly} onChange={e => update({ comparableOnly: e.target.checked })} />Comparables seulement</label>
      <label className="meo-mx-sort">Classer par<select value={sort} onChange={e => sortBy(e.target.value as SortKey)}>
        {SORTS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
    </div>
    <p className="meo-secondary" role="status">{selected.length} résultat(s){selected.length > limit ? ` · ${limit} affichés` : ""}</p>
    <div className="meo-mx-scroll"><table className="meo-mx-table">
      <thead><tr>
        {SORTS.slice(0, 3).map(([key, label]) => <SortHeader key={key} id={key} label={label} sort={sort} descending={descending} sortBy={sortBy} />)}
        <th scope="col">Sens</th>
        {VENUES.map(v => <th key={v} scope="col">{v} achat / vente</th>)}
        <SortHeader id="spread" label="Spread (pb)" sort={sort} descending={descending} sortBy={sortBy} />
        <SortHeader id="range" label="Amplitude 24 h" sort={sort} descending={descending} sortBy={sortBy} />
        <th scope="col">Couverture</th>
      </tr></thead>
      <tbody>{selected.slice(0, limit).map(row => {
        const cov = coverageOf(row);
        return <tr key={row.pair}>
          <th scope="row" data-label="Paire"><button className="meo-button meo-mx-link" type="button" onClick={() => open(row.pair)}>{row.pair}</button></th>
          <td data-label="Écart" className="meo-mx-num" data-sign={row.gap_bp === undefined ? undefined : row.gap_bp > 0 ? "pos" : "neg"}>
            {row.gap_bp === undefined ? <span className="meo-mx-unknown">non comparable</span> : formatBp(row.gap_bp)}</td>
          <td data-label="Série" className="meo-mx-num">{comparable(row) ? row.streak : "—"}</td>
          <td data-label="Sens" className="meo-mx-num" title={row.direction}>{row.direction ? shortDirection(row.direction) : "—"}</td>
          {VENUES.map(v => <td key={v} data-label={v} className="meo-mx-num">{book(row, v)}</td>)}
          <td data-label="Spread" className="meo-mx-num">{VENUES.filter(v => v in row.books).map(v => {
            const s = row.observations?.[v]?.spread_bp; return <span key={v} title={v}>{v[0]} {s === null || s === undefined ? "inconnu" : formatBp(s)}</span>; })}</td>
          <td data-label="Amplitude" className="meo-mx-num">{VENUES.filter(v => v in row.books).map(v => {
            const r = row.observations?.[v]?.range_pct_24h; return <span key={v} title={v}>{v[0]} {r === null || r === undefined ? "inconnue" : formatPct(r)}</span>; })}</td>
          <td data-label="Couverture"><span className="meo-mx-cov" data-coverage={cov}>{COVERAGE_LABEL[cov]}</span></td>
        </tr>;
      })}</tbody>
    </table></div>
    {selected.length > limit && <button className="meo-button meo-mx-more" type="button" onClick={() => setLimit(l => l + PAGE)}>Afficher {Math.min(PAGE, selected.length - limit)} de plus</button>}
  </details></section>;
}

const shortDirection = (direction: string) => direction.replace("Kraken", "K").replace("MEXC", "M");

function SortHeader({ id, label, sort, descending, sortBy }: { id: SortKey; label: string; sort: SortKey; descending: boolean; sortBy: (k: SortKey) => void }) {
  const active = sort === id;
  return <th scope="col" aria-sort={active ? (descending ? "descending" : "ascending") : "none"}>
    <button className="meo-button meo-mx-sorter" type="button" onClick={() => sortBy(id)}>{label}{active ? (descending ? " ↓" : " ↑") : ""}</button>
  </th>;
}

function book(row: SpotRow, venue: Venue) {
  if (!(venue in row.books)) return <span className="meo-mx-unknown">non listée</span>;
  const b = row.books[venue];
  return b ? <span title={`${venue} achat ${b[0]} / vente ${b[1]}`}>{b[0]} / {b[1]}</span> : <span className="meo-mx-unknown">indisponible</span>;
}

function MarketDetail({ row, data, loadHistory, back, onOpenDetailed }: {
  row: SpotRow; data: SpotOverview; loadHistory: (pair: string, signal?: AbortSignal) => Promise<SpotHistory>;
  back: () => void; onOpenDetailed?: () => void;
}) {
  const detailed = DETAILED_OBSERVATION[row.pair];
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => { title.current?.focus(); }, [row.pair]);
  return <section className="meo-mx-section meo-mx-detail" aria-labelledby="meo-mx-n3">
    <button className="meo-button meo-back" type="button" onClick={back}>← Univers</button>
    <h3 id="meo-mx-n3" tabIndex={-1} ref={title}>{row.pair} <small>{venuesOf(row).join(" · ")} · spot</small></h3>
    {comparable(row) ? <p className="meo-mx-headline">
      <b>{row.gap_bp! > 0 ? "+" : ""}{formatBp(row.gap_bp!)} pb</b> {row.direction} · {row.streak} relevé(s) positif(s) consécutif(s) · relevé {utcTime(data.received_ms)}
    </p> : <p className="meo-mx-headline">Comparaison indisponible sur ce relevé{venuesOf(row).length < 2 ? " : marché présent sur une seule plateforme." : "."}</p>}
    <div className="meo-mx-venues">{venuesOf(row).map(venue => {
      const obs = row.observations?.[venue];
      const b = row.books[venue];
      return <article key={venue} className="meo-mx-venue">
        <h4>{venue} spot</h4>
        <dl>
          <dt>Meilleur acheteur</dt><dd>{b ? b[0] : "indisponible"}</dd>
          <dt>Meilleur vendeur</dt><dd>{b ? b[1] : "indisponible"}</dd>
          <dt>A01 · Dernier prix</dt><dd>{obs?.last ?? "inconnu"}</dd>
          <dt>A02 · Flux agresseur</dt><dd>transactions détaillées requises</dd>
          <dt>A03 · Spread</dt><dd>{obs?.spread_bp == null ? "inconnu" : `${formatBp(obs.spread_bp)} pb`}</dd>
          <dt>A04 · Volume 24 h</dt><dd title={obs?.volume_base_24h ?? undefined}>{obs?.volume_base_24h == null ? "inconnu" : `${formatQuantity(obs.volume_base_24h)} ${baseOf(row.pair)}`}</dd>
          <dt>Quantité au meilleur prix</dt><dd>{obs?.bbo_qty ? `${obs.bbo_qty[0] ?? "inconnue"} / ${obs.bbo_qty[1] ?? "inconnue"} ${baseOf(row.pair)}` : "inconnue"}</dd>
          <dt>Volume 24 h en {quoteOf(row.pair)}</dt><dd title={obs?.volume_quote_method ?? undefined}>{obs?.volume_quote_24h == null ? "inconnu" : `${formatQuantity(obs.volume_quote_24h)} ${quoteOf(row.pair)}`}</dd>
          <dt>A05 · Amplitude 24 h</dt><dd>{obs?.range_pct_24h == null ? "inconnue" : formatPct(obs.range_pct_24h)}</dd>
          <dt>A06 · Couverture</dt><dd>{!obs ? "observation absente" : obs.missing.length ? obs.missing.map(m => MISSING_LABEL[m] ?? m).join(", ") : "champs présents"} · heure du prix à la source inconnue</dd>
        </dl>
      </article>;
    })}</div>
    <GapHistory pair={row.pair} load={loadHistory} />
    <div className="meo-mx-deep">
      <h4>Observation détaillée</h4>
      {detailed ? <p>Disponible pour {detailed} spot {row.pair} : transactions, bande live et rapports A01–A06.
        {onOpenDetailed && <> <button className="meo-button" type="button" onClick={onOpenDetailed}>Ouvrir l’observation détaillée</button></>}</p>
        : <p>Observation détaillée encore indisponible pour {row.pair}. Le marché reste observé ici au niveau des meilleurs prix.</p>}
    </div>
    <details className="meo-backstage"><summary>Limites de la mesure</summary><p className="meo-mx-limits">Aucune action possible depuis MEO. Identité de l’actif, frais, quantités et transférabilité non vérifiés.</p></details>
  </section>;
}

type HistoryState = { kind: "loading" } | { kind: "ready"; history: SpotHistory } | { kind: "unavailable" };

function GapHistory({ pair, load }: { pair: string; load: (pair: string, signal?: AbortSignal) => Promise<SpotHistory> }) {
  const [state, setState] = useState<HistoryState>({ kind: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    setState({ kind: "loading" });
    load(pair, controller.signal).then(history => { if (!controller.signal.aborted) setState({ kind: "ready", history }); },
      () => { if (!controller.signal.aborted) setState({ kind: "unavailable" }); });
    return () => controller.abort();
  }, [pair, load]);
  return <figure className="meo-mx-history">
    <figcaption>Écart brut sur 24 h (pb, un point par relevé comparable)</figcaption>
    {state.kind === "loading" && <p className="meo-secondary">Lecture de l’historique…</p>}
    {state.kind === "unavailable" && <p className="meo-secondary" role="status">Historique indisponible. Ce n’est pas un historique vide.</p>}
    {state.kind === "ready" && (state.history.points.length < 2
      ? <p className="meo-secondary">{state.history.points.length} relevé comparable sur 24 h : historique insuffisant pour qualifier l’écart.</p>
      : <Sparkline points={state.history.points} />)}
  </figure>;
}

function Sparkline({ points }: { points: SpotHistory["points"] }) {
  const W = 640, H = 140, P = 8;
  const t0 = points[0][0], t1 = points[points.length - 1][0];
  const values = points.map(p => p[1]);
  const lo = Math.min(0, ...values), hi = Math.max(0, ...values);
  const x = (t: number) => P + (t1 === t0 ? 0 : (t - t0) / (t1 - t0)) * (W - 2 * P);
  const y = (v: number) => H - P - (hi === lo ? 0.5 : (v - lo) / (hi - lo)) * (H - 2 * P);
  const path = points.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
  return <>
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={`${points.length} relevés, de ${formatBp(Math.min(...values))} à ${formatBp(Math.max(...values))} pb`}>
      <line x1={P} x2={W - P} y1={y(0)} y2={y(0)} className="meo-mx-zero" />
      <path d={path} className="meo-mx-line" />

    </svg>
    <p className="meo-mx-axis"><span>{utcTime(t0)}</span><span>min {formatBp(Math.min(...values))} · max {formatBp(Math.max(...values))} · {points.length} relevés</span><span>{utcTime(t1)}</span></p>
  </>;
}
