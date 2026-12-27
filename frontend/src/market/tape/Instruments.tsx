/** EX-MKT-23 · sous le graphique, un instrument à la fois : DOM + Tape, profil de volume ou profil TPO. */
import React, { useEffect, useState } from "react";
import { VENUE_LABEL } from "./venues";
import { useSteady, useTape } from "./client";
import type { Execution, FootDoc, OrdersDoc, ProfileColumn, ProfileDoc } from "./contract";
import { Amount, clock, Gaps, num, px, Ready, Segments, stamp, usd, useSetting, useWidth, type Scope } from "./ui";

const HOUR = 3_600_000, WIDE = 640;
const VIEWS: [string, string][] = [["dom", "DOM + Tape"], ["volume", "Profil volume"], ["tpo", "Profil TPO"]];

/* ── DOM + Tape ─────────────────────────────────────────────────────────── */
const LEVELS = 7, STEPS = [1, 2, 5, 10, 20, 50, 100];
/** Baleine : au moins ce montant en une transaction. */
export const WHALE = 50_000;
const FLOORS: [string, string][] = [["0", "Tout"], ["10000", "10 k$ +"], ["50000", "50 k$ +"]];

const stepOf = (doc: OrdersDoc) => Math.round(doc.price_step / doc.unit);
const Ladder: React.FC<{ doc: OrdersDoc; onStep: (way: 1 | -1) => void; ends: [boolean, boolean] }> = ({ doc, onStep, ends }) => {
  const step = doc.price_step, rows = new Map(doc.rows.map(row => [row[0], row])), depth = new Map(doc.depth.map(row => [row[0], row]));
  if (doc.middle === null) return <p className="mk-state">Aucun carnet récent.</p>;
  const middle = Math.floor(doc.middle / step + 1e-9), side = (sell: boolean) => Array.from({ length: LEVELS }, (_, i) => sell ? middle + LEVELS - i : middle - i);
  const most = Math.max(1, ...side(true).map(y => rows.get(y)?.[2] ?? 0), ...side(false).map(y => rows.get(y)?.[1] ?? 0));
  const walls = new Set(doc.walls.map(wall => `${wall.side}|${Math.floor((wall.side === "sell" ? wall.price - doc.unit : wall.price) / step + 1e-9)}`));
  const lines = (sell: boolean) => <tbody data-side={sell ? "sell" : "buy"}>{side(sell).map(y => {
    const row = rows.get(y), sum = depth.get(y), index = sell ? 2 : 1, wall = walls.has(`${sell ? "sell" : "buy"}|${y}`);
    return <tr key={y} data-wall={wall || undefined} title={wall ? "Mur : ordre très au-dessus des tranches voisines" : undefined}><th scope="row">{px(y * step, step)}</th>
      <td>{row && <i style={{ width: `${100 * row[index] / most}%` }} />}<span>{row ? `${row[3] ? "≥ " : ""}${usd(row[index])}` : "—"}</span></td><td><span>{sum ? `${sum[3] ? "≥ " : ""}${usd(sum[index])}` : "—"}</span></td></tr>; })}</tbody>;
  const buying = doc.balance && Math.round(doc.balance.buy_pct);
  return <>{buying !== null && <div className="in-balance" title={`Ordres jusqu’à ${num(doc.balance!.pct, 2)} % du prix`}><p><b data-way="up">Achats {buying} %</b><b data-way="down">{100 - buying} % Ventes</b></p><div><span style={{ width: `${doc.balance!.buy_pct}%` }} /></div></div>}
    <table aria-label="Carnet DOM"><thead><tr><th scope="col">Prix</th><th scope="col">Taille $</th><th scope="col">Cumul $</th></tr></thead>{lines(true)}
      <tbody><tr className="in-gap"><th scope="row">Écart</th><td>{doc.spread ? `${px(doc.spread.price, doc.unit)} (${num(doc.spread.bps, 2)} pb)` : "—"}</td>
        <td><button type="button" className="fp-key" aria-label="Prix plus fins" disabled={ends[0]} onClick={() => onStep(-1)}>−</button><button type="button" className="fp-key" aria-label="Prix plus groupés" disabled={ends[1]} onClick={() => onStep(1)}>+</button></td></tr></tbody>{lines(false)}</table></>;
};

/** Transactions gardées de la dernière heure et dernières lues, réunies sans doublon, de la plus récente à la plus ancienne. */
export function whales(recent: Execution[], hour: Execution[], floor: number): Execution[] {
  const seen = new Set<string>();
  return [...recent, ...hour].filter(row => { const key = `${row[0]}|${row[1]}|${row[4]}|${row[2]}|${Math.round(row[3])}`; if (row[3] < floor || seen.has(key)) return false; seen.add(key); return true; }).sort((a, b) => b[0] - a[0]);
}

export const Dom: React.FC<{ scope: Scope }> = ({ scope }) => {
  const [chosen, setChosen] = useState<{ key: string; step: number } | null>(null), key = `${scope.symbol}|${scope.source}`, step = chosen?.key === key ? chosen.step : null;
  // Premier affichage : le serveur choisit un pas où le carnet n'est pas vide, puis il ne bouge plus tout seul.
  const orders = useSteady(useTape("orders", { symbol: scope.symbol, source: scope.source, ...(step ? { step } : { levels: LEVELS }) }), key);
  const first = !step && orders.kind === "ready" && orders.doc.source === scope.source && orders.doc.symbol === scope.symbol && orders.doc.middle !== null ? stepOf(orders.doc) : null;
  useEffect(() => { if (first) setChosen({ key, step: first }); }, [first, key]);
  return <div className="in-dom mk-invert" role="region" aria-label="Carnet DOM"><Ready state={orders}>{found => <Ladder doc={found} ends={[stepOf(found) <= STEPS[0], stepOf(found) >= STEPS[STEPS.length - 1]]} onStep={way => setChosen({ key, step: STEPS[STEPS.indexOf(stepOf(found)) + way] ?? stepOf(found) })} />}</Ready></div>;
};

export const Tape: React.FC<{ scope: Scope }> = ({ scope }) => {
  const [floor, setFloor] = useSetting("dom.montant", "0"), min = Number(floor);
  const base = { symbol: scope.symbol, source: scope.source }, live = useTape("live", base), doc = live.kind === "ready" ? live.doc : null;
  const end = doc ? Math.floor(doc.written_ms / 60_000) * 60_000 : 0;
  const hour = useSteady(useTape("executions", min && end ? { ...base, from: end - HOUR, to: end, min_usd: min } : null), `${scope.symbol}|${scope.source}|${floor}`);
  const rows = doc ? min ? whales(doc.recent, hour.kind === "ready" ? hour.doc.latest : [], min) : doc.recent : [];
  return <div className="in-dom mk-invert" role="region" aria-label="Ruban des baleines"><header><b>Ruban</b>{doc?.per_second != null && <small>{num(doc.per_second, doc.per_second < 1 ? 2 : 1)} /s</small>}<Segments label="Montant minimum" value={floor} options={FLOORS} onChange={setFloor} /></header>
    <Ready state={live}>{() => rows.length ? <div className="in-tape" tabIndex={0} role="region" aria-label="Transactions"><table><tbody>{rows.slice(0, 60).map((row, i) => <tr key={`${row[0]}|${row[1]}|${i}`} data-whale={row[3] >= WHALE || undefined} data-side={row[4] ? "buy" : "sell"}>
      <th scope="row">{px(row[2])}</th><td>{usd(row[3])}</td><td>{VENUE_LABEL[row[1]]}</td><td>{clock(row[0])}</td></tr>)}</tbody></table></div> : <p className="mk-state">{min ? hour.kind === "ready" ? `Aucune transaction de ${usd(min)} $ ou plus depuis une heure.` : hour.kind === "loading" ? "Lecture…" : "Dernière heure indisponible." : "Aucune transaction lue."}</p>}</Ready></div>;
};

const DomTape: React.FC<{ scope: Scope }> = ({ scope }) => {
  const { ref, width } = useWidth();
  return <div ref={ref} className="in-pair" data-wide={width >= WIDE || undefined}><Dom scope={scope} /><Tape scope={scope} /></div>;
};

/* ── Profils ────────────────────────────────────────────────────────────── */
const RANGES: [string, string][] = [["bars", "Composite"], ["sessions", "Séances"], ["fixed", "Plage fixe"]];
const SHAPE = { P: "P : activité en haut", D: "D : équilibre", b: "b : activité en bas" };
const nameOf = (column: ProfileColumn, now: number) => column.name ? `${column.name}${column.running ? " (en cours)" : Math.floor(now / (24 * HOUR)) === Math.floor(column.start_ms / (24 * HOUR)) ? "" : " (hier)"}` : `${new Date(column.start_ms).toISOString().slice(5, 10).split("-").reverse().join("/")} ${new Date(column.start_ms).getUTCHours()}${"\u00a0"}h`;

const ProfileChart: React.FC<{ doc: ProfileDoc; price: number | null }> = ({ doc, price }) => {
  const { columns, price_step: step, kind } = doc, all = columns.flatMap(column => column.rows.map(row => row[0]));
  const [picked, setPicked] = useState<number | null>(null);
  if (!all.length) return <p className="mk-state">Aucune transaction lue sur cette période.</p>;
  const high = Math.max(...all) + 1, low = Math.min(...all) - 1, now = price === null ? null : Math.floor(price / step + 1e-9), single = columns.length === 1;
  const byLevel = columns.map(column => new Map(column.rows.map(row => [row[0], row])));
  const weigh = (row: ProfileColumn["rows"][number]) => kind === "delta" ? Math.abs(row[2] - row[1]) : row[3];
  const widest = columns.map(column => Math.max(1, ...column.rows.map(weigh))), longest = Math.max(...widest);
  const held = columns.map((column, i) => column.area ? i : -1).filter(i => i >= 0), chosen = picked !== null && held.includes(picked) ? picked : held[held.length - 1], main = columns[chosen];
  const facts: [string, React.ReactNode, string?][] = !main?.area ? [] : [["VAH (70 %)", px((main.area.vah + 1) * step, step), "in"], ["POC", px(main.area.poc * step, step), "poc"], ["VAL (70 %)", px(main.area.val * step, step), "in"],
    ...(kind === "tpo" ? [["Première heure", main.first_hour ? `${px(main.first_hour[0], step)} – ${px(main.first_hour[1], step)}` : "pas lue"], ["POC jamais revus", columns.filter(column => column.poc_open).length], ["Forme", main.shape ? SHAPE[main.shape] : "—"]] as [string, React.ReactNode][]
      : [["Nœuds HVN", main.high_nodes], ["Vides LVN", main.low_nodes], ["Delta du profil", <Amount key="d" value={main.delta} />]] as [string, React.ReactNode][])];
  return <><div className="in-profile mk-invert" data-kind={kind}><table aria-label="Profil par prix">
    <tbody>{Array.from({ length: high - low + 1 }, (_, i) => high - i).map(y => <tr key={y} data-now={y === now || undefined}>{columns.map((column, i) => {
      const row = byLevel[i].get(y), area = column.area, part = !area ? undefined : y === area.poc ? "poc" : y >= area.val && y <= area.vah ? "in" : "out";
      const first = column.first_hour, open = columns.some((other, k) => k < i && other.poc_open && other.area!.poc === y), mark = single && area ? y === area.poc ? "POC" : y === area.vah ? "VAH" : y === area.val ? "VAL" : null : null;
      const size = row ? 92 * weigh(row) / (kind === "tpo" ? longest : widest[i]) : 0, delta = row ? row[2] - row[1] : 0;
      return <td key={i} data-part={part} data-open={open || undefined} data-first={first && (y + 1) * step > first[0] && y * step <= first[1] || undefined} onClick={() => setPicked(i)} title={row && kind !== "tpo" ? `Achats ${usd(row[2])} $, ventes ${usd(row[1])} $` : undefined}>
        {row && <i data-part={part} data-way={kind === "delta" ? delta >= 0 ? "up" : "down" : undefined} style={{ width: `${size}%`, "--n": row[3] } as React.CSSProperties}>{kind === "volume" && row[3] > 0 && <s style={{ width: `${100 * row[2] / row[3]}%` }} />}</i>}{mark && <b data-part={part}>{mark}</b>}</td>; })}
      <th scope="row">{px(y * step, step)}</th></tr>)}</tbody>
    <tfoot><tr>{columns.map((column, i) => <th scope="col" key={i} aria-current={!single && i === chosen || undefined}><button type="button" className="fp-key" onClick={() => setPicked(i)}>{single ? `${stamp(column.start_ms, doc.served_ms)} – ${stamp(column.end_ms, column.start_ms)}` : nameOf(column, doc.served_ms)}</button></th>)}<th /></tr></tfoot></table></div>
    {facts.length > 0 && <dl className="in-facts">{facts.map(([name, value, part]) => <div key={name}><dt>{name}</dt><dd data-part={part}>{value}</dd></div>)}</dl>}
    <Gaps venues={[...new Set(columns.flatMap(column => column.gaps))]} what="Profil" unit={kind === "tpo" ? "temps" : "montants"} /></>;
};

const Profile: React.FC<{ scope: Scope; tpo: boolean; price: number | null }> = ({ scope, tpo, price }) => {
  const [range, setRange] = useSetting("profil.plage", "bars"), [delta, setDelta] = useSetting("profil.delta", false), [hours, setHours] = useSetting<[number, number]>("profil.heures", [8, 12]);
  const fixed = !tpo && range === "fixed", valid = hours[1] > hours[0], kind = tpo ? "tpo" : delta ? "delta" : "volume";
  const params = { symbol: scope.symbol, source: scope.source, kind, range: tpo ? "sessions" : range, rows: 22, ...(!tpo && range === "bars" ? { interval: scope.interval } : {}), ...(fixed ? { from: hours[0], to: hours[1] } : {}) };
  const state = useSteady(useTape("profile", fixed && !valid ? null : params), `${scope.symbol}|${scope.source}|${tpo}|${range}`);
  const pick = (index: 0 | 1, label: string, from: number, to: number) => <label>{label}<select value={hours[index]} onChange={event => { const next: [number, number] = [...hours]; next[index] = Number(event.target.value); setHours(next); }}>
    {Array.from({ length: to - from + 1 }, (_, i) => from + i).map(hour => <option key={hour} value={hour}>{hour} h</option>)}</select></label>;
  return <>{!tpo && <div className="in-choices"><Segments label="Plage du profil" value={range} options={RANGES} onChange={setRange} /><Segments label="Mesure du profil" value={delta ? "delta" : "volume"} options={[["volume", "Volume"], ["delta", "Delta"]]} onChange={value => setDelta(value === "delta")} />
    {fixed && <span>{pick(0, "De", 0, 23)}{pick(1, "à", 1, 24)} UTC</span>}</div>}
    {fixed && !valid ? <p className="mk-state">Choisis une heure de fin après le début.</p> : <Ready state={state}>{doc => <ProfileChart doc={doc} price={price} />}</Ready>}</>;
};

export const Instruments: React.FC<{ scope: Scope; doc: FootDoc | null }> = ({ scope, doc }) => {
  const [view, setView] = useSetting("footprint.instrument", "dom"), price = doc ? [...doc.bars].reverse().find(bar => bar.c !== null)?.c ?? null : null;
  return <section className="mk-block in-block" aria-label="Instruments"><Segments label="Instrument" value={view} options={VIEWS} onChange={setView} />
    {view === "dom" ? <DomTape scope={scope} /> : <Profile key={view} scope={scope} tpo={view === "tpo"} price={price} />}</section>;
};
