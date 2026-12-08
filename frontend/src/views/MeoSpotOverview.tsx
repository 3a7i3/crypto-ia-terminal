import { useEffect, useState } from "react";

type Row = {
  pair: string;
  books: Record<string, [string, string] | null>;
  observations?: Record<string, {
    last: string | null; spread_bp: number | null; volume_base_24h: string | null;
    range_pct_24h: number | null; missing: string[];
  }>;
  gap_bp?: number;
  direction?: string;
  streak?: number;
};
type Overview = {
  schema: string;
  comparable: number;
  receipt_skew_ms: number | null;
  coverage?: Record<string, {listed: number; valid_bbo: number}>;
  source_errors?: Record<string, string>;
  received_ms: number;
  rows: Row[];
};

export function MeoSpotOverview() {
  const [data, setData] = useState<Overview>();
  const [unavailable, setUnavailable] = useState(false);
  const [query, setQuery] = useState("");
  const [ranking, setRanking] = useState("gap");
  const [venue, setVenue] = useState("Toutes");
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function read() {
      try {
        const response = await fetch("/api/operator/v1/meo/spot-overview", {
          signal: controller.signal, cache: "no-store",
        });
        if (!response.ok) throw new Error("unavailable");
        const next: Overview = await response.json();
        if (next.schema !== "meo-spot-overview/1" || !Array.isArray(next.rows)) throw new Error("schema");
        if (!controller.signal.aborted) { setData(next); setUnavailable(false); }
      } catch {
        if (!controller.signal.aborted) { setData(undefined); setUnavailable(true); }
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(read, 15000);
      }
    }
    void read();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, []);
  const matches = (data?.rows ?? []).filter(row => row.pair.includes(query.trim().toUpperCase()) && (venue === "Toutes" || venue in row.books));
  function score(row: Row) {
    if (ranking === "gap") return row.gap_bp ?? -Infinity;
    const entries = Object.entries(row.observations ?? {}).filter(([name]) => venue === "Toutes" || name === venue);
    return Math.max(-Infinity, ...entries.map(([, obs]) => obs.range_pct_24h ?? -Infinity));
  }
  matches.sort((a, b) => score(b) - score(a) || a.pair.localeCompare(b.pair));
  return <section className="meo-card" aria-label="Comparaison des marchés spot">
    <h2>Marchés spot · Kraken et MEXC</h2>
    {!data ? <p>{unavailable ? "Cotations indisponibles ou périmées." : "Lecture des cotations…"}</p> : <>
      <p>{data.rows.length} paires recensées · {data.comparable} comparables · écart de réception {data.receipt_skew_ms === null ? "indisponible" : data.receipt_skew_ms + " ms"}</p>
      <p>Reçu à {new Date(data.received_ms).toISOString().slice(11, 19)} UTC. Âge des prix à la source inconnu.</p>
      {data.coverage && <p>{Object.entries(data.coverage).map(([name, c]) =>
        name + " " + c.valid_bbo + "/" + c.listed + " cotations valides").join(" · ")}</p>}
      {Object.entries(data.source_errors ?? {}).map(([name, reason]) =>
        <p key={name} role="status">{name} indisponible · {reason}</p>)}
      <label>Plateforme <select value={venue} onChange={e => setVenue(e.target.value)}>
        {["Toutes", "Kraken", "MEXC"].map(name => <option key={name}>{name}</option>)}
      </select></label>
      <label>Classer par <select value={ranking} onChange={e => setRanking(e.target.value)}>
        <option value="gap">Écart entre plateformes</option><option value="range">Amplitude 24 h</option>
      </select></label>
      <label>Rechercher une paire <input type="search" value={query} onChange={e => setQuery(e.target.value)} /></label>
      <p>Écart brut entre vente et achat affichés, hors frais. Rapprochement par symbole. Identité des actifs à vérifier.</p>
      <ul>{matches.slice(0, 10).map(row => <li key={row.pair}>
        <strong>{row.pair}</strong> · {row.gap_bp === undefined ? "Comparaison indisponible" :
          row.direction + " · " + row.gap_bp.toFixed(2) + " pb · " + row.streak + " relevé(s) positif(s) consécutif(s)"}
        <small style={{display:"block"}}>{Object.entries(row.books).map(([venue, book]) =>
          venue + " achat/vente " + (book ? book.join(" / ") : "indisponibles")).join(" · ")}</small>
        {row.observations && <details><summary>Observations par marché</summary>
          {Object.entries(row.observations).map(([name, obs]) => <div key={name}>
            <strong>{name} spot</strong>
            <dl>
              <dt>A01 · Dernier prix</dt><dd>{obs.last ?? "Inconnu"}</dd>
              <dt>A02 · Flux agresseur</dt><dd>Transactions détaillées requises</dd>
              <dt>A03 · Spread au meilleur prix</dt><dd>{obs.spread_bp === null ? "Inconnu" : obs.spread_bp + " pb"}</dd>
              <dt>A04 · Volume 24 h</dt><dd>{obs.volume_base_24h === null ? "Inconnu" : obs.volume_base_24h + " " + row.pair.split("/")[0]}</dd>
              <dt>A05 · Amplitude haut/bas 24 h</dt><dd>{obs.range_pct_24h === null ? "Inconnue" : obs.range_pct_24h + " %"}</dd>
              <dt>A06 · Couverture</dt><dd>{obs.missing.length ? obs.missing.join(", ") : "Champs du relevé présents"} · heure du prix inconnue</dd>
            </dl>
          </div>)}
        </details>}
      </li>)}</ul>
      <small>{Math.min(matches.length, 10)} sur {matches.length} résultats</small>
    </>}
  </section>;
}
