import React from "react";
import { useTape } from "./client";
import type { ProfileColumn, ProfileDoc } from "./contract";
import { Amount, Block, Gaps, px, Ready, Segments, stamp, usd, useSetting, type Scope } from "./ui";

const KINDS: [string, string][] = [["volume", "Volume"], ["tpo", "TPO 30 min"], ["delta", "Delta"]];
const RANGES: [string, string][] = [["sessions", "Séances"], ["bars", "Bougies"], ["fixed", "Plage fixe"]];
const HOUR = 3_600_000;

const title = (column: ProfileColumn, now: number) => {
  const today = Math.floor(now / (24 * HOUR)) === Math.floor(column.start_ms / (24 * HOUR));
  return column.name ? `${column.name}${column.running ? " (en cours)" : today ? "" : " (hier)"}` : `${stamp(column.start_ms, now)} – ${stamp(column.end_ms, column.start_ms)}`;
};

const ProfileTable: React.FC<{ doc: ProfileDoc }> = ({ doc }) => {
  const { columns, price_step: step, kind } = doc, all = columns.flatMap(column => column.rows.map(row => row[0]));
  if (!all.length) return <p className="mk-state">Aucune transaction lue sur cette période.</p>;
  const high = Math.max(...all), low = Math.min(...all), single = columns.length === 1;
  const byLevel = columns.map(column => new Map(column.rows.map(row => [row[0], row])));
  const widest = Math.max(1, ...columns.flatMap(column => column.rows.map(row => kind === "delta" ? Math.abs(row[2] - row[1]) : row[3])));
  const line = (name: string, value: (column: ProfileColumn) => React.ReactNode) => <tr key={name}><th scope="row">{name}</th>{columns.map((column, i) => <td key={i}>{column.area ? value(column) : "—"}</td>)}</tr>;
  return <div className="mk-invert mk-profile"><table><thead><tr><th scope="col">Prix $</th>{columns.map((column, i) => <th scope="col" key={i}>{title(column, doc.served_ms)}</th>)}</tr></thead>
    <tbody>{Array.from({ length: high - low + 1 }, (_, i) => high - i).map(y => <tr key={y}><th scope="row">{px(y * step, step)}</th>{columns.map((column, i) => {
      const row = byLevel[i].get(y), area = column.area!, within = column.area && y >= area.val && y <= area.vah;
      const part = !column.area ? undefined : y === area.poc ? "poc" : within ? "in" : "out", own = Math.max(1, ...column.rows.map(item => item[3]));
      if (!row) return <td key={i} data-in={within || undefined} />;
      if (kind === "delta") { const delta = row[2] - row[1]; return <td key={i} className="pf-mid"><i className={delta >= 0 ? "pf-buy" : "pf-sell"} style={{ width: `${48 * Math.abs(delta) / widest}%` }} />{single && <em><Amount value={delta} /></em>}</td>; }
      return <td key={i} data-in={within || undefined}><i className={kind === "tpo" ? "pf-tpo" : "pf-volume"} data-part={part} style={{ width: `${(single ? 74 : 94) * row[3] / (kind === "tpo" ? widest : own)}%`, "--n": row[3] } as React.CSSProperties}>
        {kind === "volume" && row[3] > 0 && <s style={{ width: `${100 * row[1] / row[3]}%` }} />}</i>{single && kind === "volume" && <em>{usd(row[3])}</em>}</td>; })}</tr>)}</tbody>
    <tfoot>{line("VAH", c => px((c.area!.vah + 1) * step, step))}{line("POC", c => <b className="mk-change" data-dir="down">{px(c.area!.poc * step, step)}</b>)}{line("VAL", c => px(c.area!.val * step, step))}
      {kind === "tpo" ? line("1re heure", c => c.first_hour ? <>{px(c.first_hour[0], step)}<br />{px(c.first_hour[1], step)}</> : "pas lue")
        : <>{line("Volume", c => usd(c.total))}{line("Delta", c => <Amount value={c.delta} />)}{line("Forts / vides", c => `${c.high_nodes} / ${c.low_nodes}`)}</>}</tfoot></table></div>;
};

/** Profil associé au footprint : volume, temps passé (TPO) ou delta, par séance, par bougies affichées ou heures choisies. */
export const ProfilePanel: React.FC<{ scope: Scope }> = ({ scope }) => {
  const [kind, setKind] = useSetting("profil.type", "volume");
  const [range, setRange] = useSetting("profil.plage", "sessions");
  const [hours, setHours] = useSetting<[number, number]>("profil.heures", [8, 12]);
  const valid = hours[1] > hours[0], fixed = kind !== "tpo" && range === "fixed";
  const state = useTape("profile", fixed && !valid ? null : { symbol: scope.symbol, source: scope.source, kind, range: kind === "tpo" ? "sessions" : range,
    ...(kind !== "tpo" && range === "bars" ? { interval: scope.interval } : {}), ...(fixed ? { from: hours[0], to: hours[1] } : {}) });
  const pick = (index: 0 | 1, label: string, from: number, to: number) => <label>{label}<select value={hours[index]} onChange={event => { const next: [number, number] = [...hours]; next[index] = Number(event.target.value); setHours(next); }}>
    {Array.from({ length: to - from + 1 }, (_, i) => from + i).map(hour => <option key={hour} value={hour}>{hour} h</option>)}</select></label>;
  return <Block title="Profil" id="profil"><div className="mk-filters"><Segments label="Type de profil" value={kind} options={KINDS} onChange={setKind} />
    {kind !== "tpo" && <Segments label="Plage du profil" value={range} options={RANGES} onChange={setRange} />}{fixed && <>{pick(0, "De", 0, 23)}{pick(1, "À", 1, 24)}</>}</div>
    {fixed && !valid ? <p className="mk-state">Choisis une heure de fin après le début.</p> : <Ready state={state}>{doc => <><ProfileTable doc={doc} />
      <p className="mk-note">{doc.kind === "tpo" ? "Une case par demi-heure passée à ce prix, blocs de 12 h UTC. Rouge : prix le plus fréquenté. Bleu : 70 % du temps."
        : doc.kind === "delta" ? "À droite, achats dominants ; à gauche, ventes dominantes." : "Rouge : prix le plus échangé. Bleu : 70 % du volume. Partie foncée : ventes. Forts : au moins 1,5 fois la moyenne ; vides : au plus la moitié."}</p>
      <Gaps venues={[...new Set(doc.columns.flatMap(column => column.gaps))]} what="Profil" /></>}</Ready>}</Block>;
};
