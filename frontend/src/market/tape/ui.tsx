import React, { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Choice } from "../Choice";
import { baseOf, nativeDecimal, shortAmount, signedAmount, signedPct } from "../format";
import { INTERVAL_PARAM, VENUE_PARAM, VIEW_PARAM } from "../paths";
import { isVenue, VENUE_LABEL, type Venue } from "../radarContract";
import { useTape, useTapeAssets, type TapeState } from "./client";
import { TAPE_INTERVAL_LABEL, TAPE_INTERVALS, type Source, type TapeInterval } from "./contract";

export const NBSP = "\u00a0";
/** Prix arrondi pour l'écran selon sa taille ; `step` impose les décimales du pas. */
export function px(value: number | null | undefined, step?: number): string {
  if (value === null || value === undefined) return "—";
  const digits = step ? Math.max(0, Math.ceil(-Math.log10(step) - 1e-9)) : value >= 1000 ? 1 : value >= 100 ? 2 : value >= 1 ? 3 : value >= 0.1 ? 5 : 6;
  return nativeDecimal(value.toFixed(digits));
}
export const usd = (value: number | null) => value === null ? "—" : Math.abs(value) >= 1e9 ? `${nativeDecimal((value / 1e9).toFixed(2))}${NBSP}Md` : shortAmount(value);
export const num = (value: number, digits = 1) => nativeDecimal(value.toFixed(digits));
const stampOf = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)} ${iso.slice(11, 16)}`;
export const clock = (ms: number) => new Date(ms).toISOString().slice(11, 19);
/** Heure UTC, avec la date quand ce n'est pas le jour de `now`. */
export const stamp = (ms: number, now: number) => {
  const iso = new Date(ms).toISOString();
  return iso.slice(0, 10) === new Date(now).toISOString().slice(0, 10) ? iso.slice(11, 16) : stampOf(iso);
};
export const span = (ms: number) => ms >= 86_400_000 ? `${num(ms / 86_400_000)}${NBSP}j` : ms >= 3_600_000 ? `${num(ms / 3_600_000).replace(",0", "")}${NBSP}h` : `${Math.round(ms / 60_000)}${NBSP}min`;
export const names = (venues: Venue[]) => venues.map(venue => VENUE_LABEL[venue]).join(", ");
export const toneOf = (value: number) => value > 0 ? "up" : value < 0 ? "down" : "flat";

export const Amount: React.FC<{ value: number | null; unit?: string }> = ({ value, unit = "" }) =>
  value === null ? <span>—</span> : <b className="mk-change" data-dir={toneOf(value)}>{signedAmount(value)}{unit}</b>;
export const Pct: React.FC<{ value: number | null; digits?: number }> = ({ value, digits = 2 }) => {
  if (value === null) return <span>—</span>;
  const text = signedPct(value, digits);
  return <b className="mk-change" data-dir={text.startsWith("+") ? "up" : text.startsWith("\u2212") ? "down" : "flat"}>{text}</b>;
};

export const Block: React.FC<{ title: string; note?: React.ReactNode; children?: React.ReactNode; className?: string; id?: string }> = ({ title, note, children, className = "", id }) =>
  <section className={`mk-block ${className}`} aria-label={title} id={id}><h3>{title}</h3>{note && <p className="mk-note">{note}</p>}{children}</section>;

export const Segments: React.FC<{ label: string; value: string; options: [string, string][]; onChange: (value: string) => void }> = ({ label, value, options, onChange }) =>
  <div className="mk-seg" role="group" aria-label={label}>{options.map(([key, text]) =>
    <button type="button" className="mk-seg-item" key={key} aria-pressed={key === value} onClick={() => onChange(key)}>{text}</button>)}</div>;

export const Table: React.FC<{ label: string; head: string[]; rows: React.ReactNode[][]; empty?: string }> = ({ label, head, rows, empty = "Aucune ligne." }) =>
  rows.length ? <div className="mk-scroll" tabIndex={0} role="region" aria-label={label}><table className="mk-table"><thead><tr>{head.map(name => <th scope="col" key={name}>{name}</th>)}</tr></thead>
    <tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, k) => <td key={k}>{cell}</td>)}</tr>)}</tbody></table></div> : <p className="mk-state">{empty}</p>;

export const Split: React.FC<{ buy: number; sell: number; left?: string; right?: string }> = ({ buy, sell, left = "Achats", right = "Ventes" }) => {
  const total = buy + sell, part = total ? 100 * buy / total : 0;
  if (!total) return <p className="mk-state">Aucun montant.</p>;
  return <><div className="mk-flow" aria-hidden="true">
    <span data-side="buy" style={{ width: `${part}%` }}>{part >= 12 && `${Math.round(part)}${NBSP}%`}</span>
    <span data-side="sell" style={{ width: `${100 - part}%` }}>{part <= 88 && `${100 - Math.round(part)}${NBSP}%`}</span></div>
    <ul className="mk-legend"><li data-side="buy">{left} {usd(buy)}{NBSP}$</li><li data-side="sell">{right} {usd(sell)}{NBSP}$</li></ul></>;
};

/** Outils à cocher d'un bouton déroulant. */
export const Chips: React.FC<{ title: string; items: readonly (readonly [string, string, ...string[]])[]; on: Record<string, boolean>; toggle: (key: string) => void }> = ({ title, items, on, toggle }) =>
  <div role="group" aria-label={title}><p className="mk-note">{title}</p><div className="mk-chips">{items.map(([key, name]) => <button type="button" className="mk-chip" key={key} aria-pressed={on[key]} onClick={() => toggle(key)}>{name}</button>)}</div></div>;

/** Un trou de lecture reste dit : les montants affichés sont alors des minimums. */
export const Gaps: React.FC<{ venues: Venue[]; what: string; unit?: string }> = ({ venues, what, unit = "montants" }) =>
  venues.length ? <p className="mk-gap" role="note">{what} incomplet : {names(venues)} pas lu{venues.length > 1 ? "s" : ""} en entier. Les {unit} sont des minimums.</p> : null;

export const useWidth = (start = 360) => {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(start);
  useEffect(() => {
    const node = ref.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => { if (node.clientWidth > 0) setWidth(node.clientWidth); });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
};

/** Petits réglages d'affichage gardés dans le navigateur ; un stockage refusé ne casse rien. */
export function useSetting<T>(name: string, start: T): [T, (value: T) => void] {
  const key = `cat.market.${name}`;
  const [value, setValue] = useState<T>(() => { try { const saved = localStorage.getItem(key); return saved === null ? start : JSON.parse(saved) as T; } catch { return start; } });
  return [value, next => { setValue(next); try { localStorage.setItem(key, JSON.stringify(next)); } catch { /* navigation privée */ } }];
}

export interface Scope { symbol: string; source: Source; interval: TapeInterval; view: string }
export function useScope(symbol: string, views: readonly string[]): Scope & { set: (name: string, value: string | null) => void } {
  const [params, setParams] = useSearchParams();
  const venue = params.get(VENUE_PARAM), interval = params.get(INTERVAL_PARAM), view = params.get(VIEW_PARAM);
  return {
    symbol, source: isVenue(venue) ? venue : "ALL", view: view && views.includes(view) ? view : views[0],
    interval: TAPE_INTERVALS.includes(interval as TapeInterval) ? interval as TapeInterval : "5m",
    set: (name, value) => setParams(previous => { const next = new URLSearchParams(previous); if (value === null) next.delete(name); else next.set(name, value); return next; }, { replace: true }),
  };
}

/** Sous-onglets d'un domaine : de vrais liens, le bouton Retour revient à la vue précédente. */
export const SubTabs: React.FC<{ label: string; views: [string, string][]; current: string }> = ({ label, views, current }) => {
  const [params] = useSearchParams();
  const nav = useRef<HTMLElement>(null);
  useEffect(() => {
    const active = nav.current?.querySelector<HTMLElement>("[aria-current]");
    if (nav.current && active) nav.current.scrollLeft = active.offsetLeft - nav.current.offsetLeft - 12;
  }, [current]);
  return <nav className="mk-subtabs" aria-label={label} ref={nav}>{views.map(([key, text], i) => {
    const query = new URLSearchParams(params);
    if (i) query.set(VIEW_PARAM, key); else query.delete(VIEW_PARAM);
    return <Link key={key} to={{ search: query.toString() }} aria-current={key === current ? "page" : undefined}>{text}</Link>;
  })}</nav>;
};

export const NOT_READ = "Une crypto est lue dès qu’elle entre dans les dix premières du Radar, et jusqu’à une heure après sa sortie.";

/** Un exchange ou tous : le choix suit d'une vue à l'autre. `listed` : ceux qui cotent la crypto, quand la réponse est connue. */
export const VenueChoice: React.FC<{ scope: ReturnType<typeof useScope>; listed?: Venue[] }> = ({ scope, listed = [] }) =>
  <Choice name="Exchange" value={scope.source} options={[{ value: "ALL", label: "Tous les exchanges" },
    ...(["MEXC", "OKX", "BITGET", "GATE", "KUCOIN", "HTX"] as Venue[]).map(venue => ({ value: venue, label: VENUE_LABEL[venue], unavailable: listed.length && !listed.includes(venue) ? "ne cote pas cette crypto" : undefined }))]}
    onChange={venue => scope.set(VENUE_PARAM, venue === "ALL" ? null : venue)} />;

/** Actif, exchange et durée, puis prix en direct et état des sources. */
export const ScopeBar: React.FC<{ scope: ReturnType<typeof useScope>; path: (symbol: string) => string; interval?: boolean; venues?: boolean; assets?: string[]; pick?: (symbol: string) => void }> = ({ scope, path, pick, interval = true, venues = true, assets }) => {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [open, setOpen] = useState(false);
  const read = useTapeAssets(!assets), symbols = assets ?? read.symbols;
  const rank = new Map(read.followed.map(item => [item.symbol, item.rank]));
  const live = useTape("live", { symbol: scope.symbol, source: venues ? scope.source : "ALL" });
  const doc = live.kind === "ready" ? live.doc : null;
  const listed = doc?.venues.filter(item => item.listed) ?? [];
  const recent = listed.filter(item => item.read_ms !== null && doc!.written_ms - item.read_ms < 60_000);
  const warn = live.kind === "ready" && (live.interrupted || doc!.late || recent.length < listed.length);
  return <section className="mk-scope" aria-label="Actif, exchange et période">
    <div className="mk-scope-row">
      <Choice name="Crypto" value={scope.symbol} options={(symbols.includes(scope.symbol) ? symbols : [scope.symbol, ...symbols]).map(symbol => ({ value: symbol, label: baseOf(symbol), note: rank.has(symbol) ? `Radar n° ${rank.get(symbol)}` : undefined }))}
        onChange={symbol => pick ? pick(symbol) : navigate({ pathname: path(symbol), search: params.toString() }, { replace: true })} />
      {venues && <VenueChoice scope={scope} listed={listed.map(item => item.venue)} />}
      {interval && <Choice name="Période" value={scope.interval} className="mk-duration" options={TAPE_INTERVALS.map(value => ({ value, label: TAPE_INTERVAL_LABEL[value] }))} onChange={value => scope.set(INTERVAL_PARAM, value)} />}
    </div>
    <div className="mk-scope-row mk-scope-live">
      <strong>{doc?.price ? `${px(doc.price.value)}${NBSP}$` : "—"}</strong>
      <small>{doc?.price ? `${VENUE_LABEL[doc.price.venue]} · ${clock(doc.price.at_ms)} UTC` : live.kind === "loading" ? "Lecture…" : "Prix indisponible"}</small>
      {doc && <button type="button" className="mk-sources" data-warn={warn || undefined} aria-expanded={open} onClick={() => setOpen(!open)}>
        {live.kind === "ready" && live.interrupted ? "Coupure" : doc.late ? "Arrêté" : `${recent.length}/${listed.length} sources`}</button>}
    </div>
    {open && doc && <Table label="État des exchanges" head={["Exchange", "Dernière lecture", "Dernière transaction"]} rows={doc.venues.map(item => [VENUE_LABEL[item.venue],
      item.listed ? item.read_ms === null ? "jamais lu" : `${clock(item.read_ms)} UTC` : "ne cote pas cette crypto", item.trades_ms === null ? "—" : `${clock(item.trades_ms)} UTC`])} />}
  </section>;
};

/** Attente, panne ou contenu ; une panne n'est jamais montrée comme un marché vide. */
export function Ready<T extends { late: boolean }>({ state, children }: { state: TapeState<T>; children: (doc: T) => React.ReactNode }) {
  if (state.kind === "loading") return <p className="mk-state" role="status">Lecture…</p>;
  if (state.kind === "unavailable") return <div className="mk-block" role="status"><h3>Vue indisponible</h3><p className="mk-missing">{state.detail}</p>
    {state.code === "TAPE_ASSET_NOT_COLLECTED" && <p className="mk-note">{NOT_READ}</p>}</div>;
  return <>{(state.interrupted || state.doc.late) && <p className="mk-gap" role="status">{state.interrupted ? "Connexion interrompue : dernières valeurs reçues." : "La lecture du marché est arrêtée sur le serveur : dernières valeurs lues."}</p>}{children(state.doc)}</>;
}

/** Repères horaires sous un graphique. */
export const Axis: React.FC<{ width: number; from: number; to: number; now: number }> = ({ width, from, to, now }) =>
  <div className="mk-axis-row" style={{ width }}><small>{stamp(from, now)}</small><small>{stamp((from + to) / 2, now)}</small><small>{stamp(to, now)}{NBSP}UTC</small></div>;
