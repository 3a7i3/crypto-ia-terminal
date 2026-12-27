import { useChainHealth, type ChainHealth } from "../lib/chainHealth";
import { useHostCapacities, type HostRow } from "../lib/hostCapacity";
import { useKeyVault } from "../lib/keyVault";
import { KeyVaultCard } from "./KeyVaultCard";
import { useStorageInventory, type Inventory } from "./StorageInventory";

// 2026-12-09 (Mathieu) : Système = placard d'outils de la machine. L'essentiel en mini graphiques :
// chaîne, machine, données. Chaque bloc lit son GET existant ; une panne de lecture reste visible.
const go = (b: number) => b >= 1e9 ? `${(b / 1e9).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} Go`
  : b >= 1e6 ? `${(b / 1e6).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} Mo` : `${Math.round(b / 1e3).toLocaleString("fr-FR")} ko`;
const STATUS = { OK: "À l'heure", LATE: "En retard", DOWN: "Arrêté", UNKNOWN: "Inconnu" } as const;
const age = (s: number | null) => s == null ? "" : s < 60 ? "< 1 min" : s < 3600 ? `${Math.floor(s / 60)} min` : s < 172_800 ? `${Math.floor(s / 3600)} h` : `${Math.floor(s / 86_400)} j`;

function Unavailable({ what, code }: { what: string; code?: string }) {
  return <p className="pilote-warn" role="status">{what} indisponible{code ? ` (${code})` : ""} : la source n'a pas répondu, ce n'est pas un état vide.</p>;
}

function Bar({ label, used, total, alert, testId }: { label: string; used: number; total: number; alert?: boolean; testId?: string }) {
  const p = total ? Math.min(100, 100 * used / total) : 0;
  return <div className="sys-bar" data-testid={testId} data-alert={alert || p >= 85 ? "true" : "false"}>
    <div className="sys-bar-head"><span>{label}</span><b>{Math.round(p)} %</b></div>
    <div className="sys-bar-track" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(p)} aria-label={label}>
      <span style={{ inlineSize: `${p}%` }}/></div>
    <small>{go(used)} sur {go(total)}</small>
  </div>;
}

function Chain({ c }: { c: ChainHealth }) {
  const t = c.stability.ticks_24h;
  const ok = c.links.filter(l => l.status === "OK").length;
  return <section className="pilote-card sys-block" data-testid="sys-chain" aria-label="Chaîne MEO → Pilote">
    <header><h3>Chaîne MEO → Pilote</h3><b data-ok={ok === c.links.length ? "true" : "false"}>{ok}/{c.links.length}</b></header>
    <ol className="sys-pills">{c.links.map(l => <li key={l.key} data-status={l.status} data-testid={`chain-${l.key}`}
      title={`${STATUS[l.status]} · ${l.detail}`}><i aria-hidden="true"/>{l.label}<small>{age(l.age_s)}</small></li>)}</ol>
    <div className="sys-ticks" data-testid="sys-ticks">
      <span>Ticks 24 h</span>
      {t == null ? <small>inconnu</small> : <>
        <div className="sys-ticks-bar" role="img" aria-label={`${t.ok} réussis, ${t.failed} en échec`}>
          {Array.from({ length: t.ok + t.failed }, (_, i) => <i key={i} data-ok={i < t.ok ? "true" : "false"}/>)}</div>
        <small>{t.ok} réussis · {t.failed} en échec</small></>}
    </div>
  </section>;
}

function Machine({ rows }: { rows: HostRow[] }) {
  const live = rows.filter(r => r.snapshot && r.status === "FRESH");
  const other = rows.filter(r => !live.includes(r));
  return <section className="pilote-card sys-block" data-testid="sys-machine" aria-label="Machine">
    <header><h3>Machine</h3></header>
    {live.map(r => { const s = r.snapshot!; return <div key={r.host} className="sys-host" data-testid={`host-${r.host}`}>
      <p className="sys-host-name"><strong>{r.host}</strong> · {s.cpu_count} vCPU · mesuré il y a {age(r.age_s)}</p>
      <div className="sys-bars">
        <Bar label="Mémoire" used={s.memory.total_bytes - s.memory.available_bytes} total={s.memory.total_bytes}/>
        {s.filesystems.map(f => <Bar key={f.mount} testId={`fs-${r.host}-${f.mount}`} label={`Disque ${f.mount}`}
          used={f.used_bytes} total={f.total_bytes} alert={f.usage_alert}/>)}
      </div>
    </div>; })}
    {other.length > 0 && <p className="pilote-muted sys-off">{other.map(r => `${r.host} · ${r.status === "STALE" ? "plus de mesure récente" : "aucune mesure"}`).join(" — ")}</p>}
  </section>;
}

const PARTS: [string, string][] = [["raw", "Données brutes"], ["candles", "Bougies"], ["generations", "Générations"], ["root", "Racine"]];
function Data({ inv }: { inv: Inventory }) {
  const rows: { k: string; label: string; bytes: number; files: number }[] = [];
  if (inv.scanner) for (const [k, label] of PARTS) rows.push({ k, label, bytes: inv.scanner[k as keyof typeof inv.scanner].bytes, files: inv.scanner[k as keyof typeof inv.scanner].files });
  if (inv.agent_reports) rows.push({ k: "agents", label: "Rapports d'agents", bytes: inv.agent_reports.runs.bytes + inv.agent_reports.rehearsals.bytes,
    files: inv.agent_reports.runs.files + inv.agent_reports.rehearsals.files });
  const max = Math.max(1, ...rows.map(r => r.bytes));
  return <section className="pilote-card sys-block" data-testid="sys-data" aria-label="Données">
    <header><h3>Données</h3><small>relevé {new Date(inv.observed_at).toISOString().slice(11, 16)} UTC</small></header>
    <Bar label="Disque de données" used={inv.disk.used_bytes} total={inv.disk.total_bytes} testId="sys-data-disk"/>
    {rows.length ? <ul className="sys-sizes">{rows.map(r => <li key={r.k}>
      <span>{r.label}</span><i><b style={{ inlineSize: `${100 * r.bytes / max}%` }}/></i>
      <em>{go(r.bytes)} · {r.files.toLocaleString("fr-FR")} fichiers</em></li>)}</ul>
      : <p className="pilote-muted">Détail par ensemble non publié.</p>}
  </section>;
}

export function SystemOverview() {
  const chain = useChainHealth(), hosts = useHostCapacities(), inv = useStorageInventory(), keys = useKeyVault();
  return <div className="sys-grid">
    {chain.status === "success" ? <Chain c={chain.snapshot}/> : chain.status === "error" ? <Unavailable what="Chaîne" code={chain.code}/> : <p className="pilote-muted">Lecture de la chaîne…</p>}
    {hosts.status === "success" ? <Machine rows={hosts.snapshot.hosts}/> : hosts.status === "error" ? <Unavailable what="Machine" code={hosts.code}/> : <p className="pilote-muted">Lecture de la machine…</p>}
    {inv.status === "success" ? <Data inv={inv.snapshot}/> : inv.status === "error" ? <Unavailable what="Données" code={inv.code}/> : <p className="pilote-muted">Lecture des données…</p>}
    <KeyVaultCard state={keys}/>
  </div>;
}
