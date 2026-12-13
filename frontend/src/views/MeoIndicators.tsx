import { useEffect, useState } from "react";
import { fetchIndicators, GROUPS, LABELS, reasonLabel, short, TIMEFRAMES, venueLabel,
  type Cell, type IndicatorsView } from "../lib/meoIndicators";

type State = { kind: "loading" } | { kind: "ready"; data: IndicatorsView } | { kind: "unavailable"; code: string };

function Value({ cell }: { cell: Cell }) {
  if (cell.state === "OK") return <span title={cell.value}>{short(cell.value)}</span>;
  return <span className="meo-secondary" title={cell.reason}>{reasonLabel(cell.reason)}</span>;
}

/** MEO-INST-01 : un tableau par catégorie. Chaque indicateur est calculé sur chaque plateforme ;
 * la colonne Consensus est la médiane des plateformes vérifiées (producteur). Lecture seule. */
export function MeoIndicators({ load = fetchIndicators, initialAsset = "BTC", locked = false }: {
  load?: typeof fetchIndicators; initialAsset?: string; locked?: boolean;
}) {
  const [opened, setOpened] = useState(false);
  const [asset, setAsset] = useState(initialAsset);
  const [tf, setTf] = useState<string>("1h");
  const [group, setGroup] = useState<string>("all");
  const [detail, setDetail] = useState(false);
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    if (!opened) return;
    const ctl = new AbortController();
    setState({ kind: "loading" });
    load(asset, tf, group, ctl.signal)
      .then(data => { if (locked && (data.base !== asset || data.timeframe !== tf || data.group !== group)) throw new Error("Source incompatible"); if (!ctl.signal.aborted) setState({ kind: "ready", data }); })
      .catch((e: Error) => { if (!ctl.signal.aborted) setState({ kind: "unavailable", code: e.message }); });
    return () => ctl.abort();
  }, [opened, asset, tf, group, load, locked]);

  const data = state.kind === "ready" ? state.data : undefined;
  return <details className="meo-mx-section" data-testid="meo-indicators" onToggle={e => setOpened(e.currentTarget.open)}>
    <summary>Indicateurs par catégorie · toutes plateformes</summary>
    <div className="meo-ind-controls">
      {!locked && <label>Actif <select value={asset} onChange={e => setAsset(e.target.value)}>
        {(data?.assets.length ? data.assets : [asset]).map(a => <option key={a}>{a}</option>)}</select></label>}
      <label>Unité <select value={tf} onChange={e => setTf(e.target.value)}>
        {TIMEFRAMES.map(t => <option key={t}>{t}</option>)}</select></label>
      <label>Marchés <select value={group} onChange={e => setGroup(e.target.value)}>
        {GROUPS.map(([g, l]) => <option key={g} value={g}>{l}</option>)}</select></label>
      <label><input type="checkbox" checked={detail} onChange={e => setDetail(e.target.checked)} /> Détail par plateforme</label>
    </div>
    {state.kind === "loading" && <p className="meo-secondary">Lecture des indicateurs…</p>}
    {state.kind === "unavailable" && <p role="alert" className="meo-mx-alert">
      Indicateurs indisponibles ({state.code}). Ce n’est pas une absence de signal.</p>}
    {data && <>
      <p className="meo-secondary">
        {data.base} · {data.timeframe} · calcul du {data.as_of.replace("T", " ").slice(0, 19)} UTC · {data.status === "COMPLETE" ? "complet" : `partiel (${data.failures} refus)`}
        {data.fixture ? ` · données ${data.fixture}` : ""} · consensus = médiane des plateformes vérifiées
      </p>
      {data.categories.map(cat => <div key={cat.id} className="meo-ind-cat" style={{ overflowX: "auto" }}>
        <table aria-label={cat.label}>
          <caption>{cat.label}{cat.scope === "snapshot" ? " · instantané" : ""}</caption>
          <thead><tr><th scope="col">Indicateur</th><th scope="col">Consensus</th><th scope="col">Plateformes</th>
            <th scope="col">Dispersion</th>
            {detail && data.venues.map(v => <th key={v.id} scope="col">{venueLabel(v)}</th>)}</tr></thead>
          <tbody>{cat.rows.map(row => <tr key={row.name}>
            <th scope="row">{LABELS[row.name] ?? row.name}</th>
            <td>{row.compared ? <Value cell={row.consensus} /> : <span className="meo-secondary">non comparé</span>}</td>
            <td>{row.consensus.venues_used ?? 0}</td>
            <td>{row.consensus.dispersion ? <span title={row.consensus.dispersion}>{short(row.consensus.dispersion)}</span> : "—"}</td>
            {detail && data.venues.map(v => <td key={v.id}><Value cell={row.by_venue[v.id] ?? { state: "NOT_AVAILABLE" }} /></td>)}
          </tr>)}</tbody>
        </table>
      </div>)}
    </>}
  </details>;
}
