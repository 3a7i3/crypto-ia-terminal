import { useEffect, useState } from "react";

const assets = ["BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "LINK"];
type Observation = { w?: number; e?: number; n?: number; repeats?: number };
type Result = { ok: boolean; issues: string[] };
type Hour = { t: number; status: string; rows?: Record<string, Record<"2" | "4", Result>> };
type Snapshot = { schema: string; asof: number; live: Record<string, Observation>; hours: Hour[] | null };
const seconds = (n: number) => (n / 1000).toFixed(1).replace(".", ",") + " s";
const utc = (n: number) => new Date(n).toISOString().slice(11, 19);
const status = (x: Result) => x.ok ? "Admis" : "Rejeté";
const row = { display: "grid", gridTemplateColumns: "19% 21% 29% 31%", width: "100%", alignItems: "center",
  textAlign: "right", fontSize: 12, borderTop: "1px solid var(--mk-line)" } as const;

export function validQuality(d: Snapshot, clock: number) {
  if (d?.schema !== "cat.quality/1" || !Number.isSafeInteger(d.asof) || clock < d.asof - 5000 || clock - d.asof > 30000) return false;
  if (!assets.every(a => {
    const v = d.live?.[a];
    if (!v) return false;
    if (v.w == null) return v.e == null && v.n == null && v.repeats == null;
    return Number.isSafeInteger(v.w) && v.w > 0 && v.w <= d.asof &&
      Number.isSafeInteger(v.n) && Number.isSafeInteger(v.repeats) && v.repeats! >= 0 && v.repeats! <= v.n! &&
      (v.e == null ? v.n === 0 : Number.isSafeInteger(v.e) && v.e > 0 && v.e <= v.w && v.n! > 0);
  })) return false;
  return d.hours === null || (Array.isArray(d.hours) && d.hours.length === 24 && d.hours.every((h, i) =>
    h.t === Date.UTC(2026, 11, 27, i) && (h.status === "verified" ? h.t + 240000 <= d.asof &&
      assets.every(a => (["2","4"] as const).every(k => {
        const r = h.rows?.[a]?.[k];
        return r && Array.isArray(r.issues) && r.issues.every(x => typeof x === "string") && r.ok === !r.issues.length;
      })) : ["missing","pending","invalid"].includes(h.status))));
}

export function Quality({ symbol }: { symbol: string }) {
  const [asset, select] = useState(assets.includes(symbol.split("_")[0]) ? symbol.split("_")[0] : "BTC");
  const [data, set] = useState<Snapshot | null>(null);
  const [hour, choose] = useState<number | null>(null);
  useEffect(() => {
    let stopped = false;
    let request: AbortController | undefined;
    async function refresh() {
      if (request || document.hidden) return;
      request = new AbortController();
      const timer = window.setTimeout(() => request?.abort(), 6000);
      try {
        const res = await fetch("/f01/quality.json", { cache: "no-store", signal: request.signal });
        if (!res.ok) throw Error();
        const d: Snapshot = await res.json();
        if (!stopped) set(validQuality(d, Date.now()) ? d : null);
      } catch { if (!stopped) set(null); }
      finally { clearTimeout(timer); request = undefined; }
    }
    function resume() { set(null); void refresh(); }
    void refresh();
    const tick = window.setInterval(refresh, 10000);
    const expiry = window.setInterval(() => set(d => d && Date.now() - d.asof <= 30000 && d.asof <= Date.now() + 5000 ? d : null), 1000);
    document.addEventListener("visibilitychange", resume);
    return () => { stopped = true; request?.abort(); clearInterval(tick); clearInterval(expiry); document.removeEventListener("visibilitychange", resume); };
  }, []);
  const age = (t?: number) => t && data ? seconds(data.asof - t) : "—";
  const verified = data?.hours?.filter(h => h.status === "verified") ?? [];
  const h = verified.find(x => x.t === hour) ?? verified.at(-1);
  const pair = h?.rows?.[asset];
  const v = data?.live[asset];
  const heading = <header><h3>Qualité des données</h3><small>F01 · OKX</small></header>;
  return <section className="mk-block" aria-label="Qualité des données">
    {heading}
    {!data || !v ? <p className="mk-missing">Relevé indisponible ou expiré · contrôle automatique</p> : <>
      <small>Relevé à {utc(data.asof)} UTC · seuil indicatif de 60 s</small>
      <p><b>{assets.filter(a => data.live[a].e && data.asof - data.live[a].e! <= 60000).length} / 7</b> actifs avec transaction récente</p>
      <div style={{ ...row, minHeight: 32, color: "var(--mk-soft)" }}><span style={{textAlign:"left"}}>Actif</span><span>Fichier</span><span>Transaction</span><span>Activité</span></div>
      {assets.map(a => {
        const x = data.live[a], old = x.e && data.asof - x.e > 60000;
        return <button key={a} type="button" aria-pressed={asset === a} onClick={() => select(a)}
          style={{ ...row, minHeight: 44, background: asset === a ? "var(--mk-accent-bg)" : "transparent" }}>
          <b style={{textAlign:"left"}}>{a}</b><span>{age(x.w)}</span><span>{age(x.e)}</span>
          <span style={{color: !x.e ? "var(--mk-soft)" : old ? "var(--mk-amber)" : "var(--mk-up)"}}>
            {!x.e ? "Inconnue" : old ? "Ancienne" : "Récente"}
            <span style={{display:"block",height:3,marginLeft:"auto",background:"currentColor",width:x.e ? Math.min(100,(data.asof-x.e)/600)+"%" : 0}} />
          </span></button>;
      })}
      <dl><div><dt><b>{asset}-USDT-SWAP</b></dt><dd>OKX</dd></div>
        <div><dt>Dernière transaction</dt><dd>{v.e ? utc(v.e)+" UTC" : "Inconnue"}</dd></div>
        <div><dt>Écriture du fichier</dt><dd>{v.w ? utc(v.w)+" UTC" : "Inconnue"}</dd></div>
        <div><dt>Transactions visibles</dt><dd>{v.n ?? "—"}</dd></div>
        <div><dt>Répétitions possibles</dt><dd>{v.repeats ?? "—"}</dd></div></dl>
      <small>Extrait récent. Les répétitions ne prouvent pas un doublon. La fraîcheur ne garantit pas la continuité.</small>
      <dl><div><dt>OKX et Kraken · 27 déc. 2026</dt><dd>{data.hours ? verified.length+" / 24" : "—"}</dd></div>
        {data.hours && <div><dt>Absentes ou invalides</dt><dd>{data.hours.filter(x => ["missing","invalid"].includes(x.status)).length}</dd></div>}
      </dl>
      {pair && h ? <>
        <label>Clôture UTC <select style={{color:"var(--mk-text)",background:"var(--mk-card)",minHeight:44}} value={h.t} onChange={e => choose(Number(e.target.value))}>
          {verified.map(x => <option key={x.t} value={x.t}>{utc(x.t)}</option>)}</select></label>
        {(["2","4"] as const).map(k => <p key={k} style={{overflowWrap:"anywhere"}}>H+{k} min · {status(pair[k])} <small>{pair[k].issues.join(" · ")}</small></p>)}
      </> : <small>Aucune clôture vérifiée disponible.</small>}
    </>}
  </section>;
}
