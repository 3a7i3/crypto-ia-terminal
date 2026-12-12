import { useEffect, useState } from "react";

type Book = {status: string; bid: number; ask: number; buy: number | null; sell: number | null; spread_bp: number; received_ms: number};
type Snapshot = { assets: Record<string, Record<string, Book>> };
const number = (v: number) => v.toLocaleString("fr-FR",{maximumFractionDigits:6});
const names: Record<string,string> = {binanceusdm:"Binance", bitfinex:"Bitfinex", bitget:"Bitget", gate:"Gate", htx:"HTX", kucoinfutures:"KuCoin", mexc:"MEXC", okx:"OKX"};

export function PerpDepth({now}: {now:number}) {
  const [asset,setAsset] = useState("BTC");
  const [snapshot,setSnapshot] = useState<Snapshot>();
  const [opened,setOpened] = useState(false);
  useEffect(() => {
    if (!opened) return;
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const res = await fetch("/api/operator/v1/meo/perp-depth",{cache:"no-store",signal:controller.signal});
        if (!res.ok) throw Error();
        const data = await res.json();
        if (!data?.assets) throw Error();
        if (!controller.signal.aborted) setSnapshot(data);
      } catch { if (!controller.signal.aborted) setSnapshot(undefined); }
      if (!controller.signal.aborted) timer=window.setTimeout(refresh,1000);
    }
    void refresh();
    return () => {controller.abort(); window.clearTimeout(timer);};
  },[opened]);
  return <details className="meo-mx-section" onToggle={e=>setOpened(e.currentTarget.open)}>
    <summary>Profondeur multi-exchange · perpétuels USDT</summary>
    <label>Actif <select value={asset} onChange={e=>setAsset(e.target.value)}>
      {["BTC","ETH","SOL","DOGE","SUI"].map(a=><option key={a}>{a}</option>)}</select></label>
    {!snapshot ? <p role="status">En attente de la capture.</p> :
      <div style={{overflowX:"auto"}}><table><caption>Profondeur à ±5 pb du milieu · quantités en {asset}</caption>
        <thead><tr>{["Plateforme","Bid / Ask","Spread (pb)","Achats","Ventes","Âge réception"].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{Object.entries(names).map(([id,name])=>{
          const b=snapshot.assets[asset]?.[id];
          if (b?.status!=="ok") return <tr key={id}><th>{name}</th><td colSpan={5}>Indisponible</td></tr>;
          const age=Math.max(0,now-b.received_ms);
          return <tr key={id}><th>{name}</th><td>{number(b.bid)} / {number(b.ask)}</td><td>{number(b.spread_bp)}</td>
            {[b.buy,b.sell].map((v,i)=><td key={i}>{age>2000?"Périmé":v===null?"Couverture partielle":number(v)}</td>)}
            <td>{number(age/1000)} s</td></tr>;
        })}</tbody></table></div>}
  </details>;
}
