import { useEffect, useState } from "react";

type Row = {
  pair: string;
  books: Record<string, [string, string] | null>;
  gap_bp?: number;
  direction?: string;
  streak?: number;
};
type Overview = {
  schema: string;
  comparable: number;
  receipt_skew_ms: number;
  received_ms: number;
  rows: Row[];
};

export function MeoSpotOverview() {
  const [data, setData] = useState<Overview>();
  const [unavailable, setUnavailable] = useState(false);
  const [query, setQuery] = useState("");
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
  const matches = (data?.rows ?? []).filter(row => row.pair.includes(query.trim().toUpperCase()));
  matches.sort((a, b) => (b.gap_bp ?? -Infinity) - (a.gap_bp ?? -Infinity) || a.pair.localeCompare(b.pair));
  return <section className="meo-card" aria-label="Comparaison des marchés spot">
    <h2>Marchés spot · Kraken et MEXC</h2>
    {!data ? <p>{unavailable ? "Cotations indisponibles ou périmées." : "Lecture des cotations…"}</p> : <>
      <p>{data.rows.length} paires recensées · {data.comparable} comparables · écart de réception {data.receipt_skew_ms} ms</p>
      <p>Reçu à {new Date(data.received_ms).toISOString().slice(11, 19)} UTC. Âge des prix à la source inconnu.</p>
      <label>Rechercher une paire <input type="search" value={query} onChange={e => setQuery(e.target.value)} /></label>
      <p>Écart brut entre vente et achat affichés, hors frais. Rapprochement par symbole. Identité des actifs à vérifier.</p>
      <ul>{matches.slice(0, 10).map(row => <li key={row.pair}>
        <strong>{row.pair}</strong> · {row.gap_bp === undefined ? "Comparaison indisponible" :
          row.direction + " · " + row.gap_bp.toFixed(2) + " pb · " + row.streak + " relevé(s) positif(s) consécutif(s)"}
        <small style={{display:"block"}}>{Object.entries(row.books).map(([venue, book]) =>
          venue + " achat/vente " + (book ? book.join(" / ") : "indisponibles")).join(" · ")}</small>
      </li>)}</ul>
      <small>{Math.min(matches.length, 10)} sur {matches.length} résultats</small>
    </>}
  </section>;
}
