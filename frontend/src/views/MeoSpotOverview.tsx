import { useEffect, useMemo, useRef, useState } from "react";
import {
  ageLabel, baseOf, comparable, coverageOf, DETAILED_OBSERVATION, fetchSpotHistory, fetchSpotOverview, formatBp,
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
  onOpenDetailed }: {
  load?: (signal?: AbortSignal) => Promise<SpotOverview>;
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
      <StatusBand data={data} now={now} />
      {selected && row ? <MarketDetail row={row} data={data} loadHistory={loadHistory}
        back={() => { setSelected(undefined); window.requestAnimationFrame(() => document.getElementById("meo-mx-n1")?.focus()); }} onOpenDetailed={onOpenDetailed} />
        : <>
          <Shortlist rows={shortlist(data.rows)} open={setSelected} aligned={data.aligned !== false} />
          <Universe rows={data.rows} open={setSelected} />
        </>}
    </>}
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
    <p className="meo-mx-limits">Écarts bruts entre meilleur vendeur et meilleur acheteur affichés, hors frais et sans quantité. Rapprochement par symbole : l’identité des actifs reste à vérifier. Âge des prix à la source inconnu.</p>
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
  return <section className="meo-mx-section" aria-labelledby="meo-mx-n1">
    <h3 id="meo-mx-n1" tabIndex={-1}>Univers <small>{rows.length} paires recensées</small></h3>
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
  </section>;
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
    <p className="meo-mx-limits">Aucune action possible depuis MEO. Identité de l’actif, frais, quantités et transférabilité non vérifiés.</p>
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
