import {reason,useDepth} from "./useDepth";
import {useState} from "react";
const number = (v: number) => v.toLocaleString("fr-FR",{maximumFractionDigits:6});
const names: Record<string,string> = {binanceusdm:"Binance", bitfinex:"Bitfinex", bitget:"Bitget", gate:"Gate", htx:"HTX", kucoinfutures:"KuCoin", mexc:"MEXC", okx:"OKX"};

export function PerpDepth(_props: {now:number}) {
  const [asset,setAsset] = useState("BTC");
  const [opened,setOpened] = useState(false);
  const {frame,elapsed,failed}=useDepth(opened);
  const snapshot=failed?undefined:frame;
  return <details className="meo-mx-section" onToggle={e=>setOpened(e.currentTarget.open)}>
    <summary>Profondeur multi-exchange · perpétuels USDT</summary>
    <label>Actif <select value={asset} onChange={e=>setAsset(e.target.value)}>
      {["BTC","ETH","SOL","DOGE","SUI"].map(a=><option key={a}>{a}</option>)}</select></label>
    {!snapshot ? <p role="status">En attente de la capture.</p> :
      <div style={{overflowX:"auto"}}><table><caption>Profondeur à ±5 pb du milieu · quantités en {asset}</caption>
        <thead><tr>{["Plateforme","Bid / Ask","Spread (pb)","Achats","Ventes","Âge réception"].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{Object.entries(names).map(([id,name])=>{
          const b=snapshot.assets[asset]?.[id];
          const issue=reason(b,elapsed);
          if (issue) return <tr key={id}><th>{name}</th><td colSpan={5}>{issue}</td></tr>;
          const age=snapshot.assessed_ms+elapsed-b.received_ms;
          return <tr key={id}><th>{name}</th><td>{number(b.bid)} / {number(b.ask)}</td><td>{number(b.spread_bp)}</td>
            {[b.buy,b.sell].map((v,i)=><td key={i}>{v===null?"Couverture partielle":number(v)}</td>)}
            <td>{number(age/1000)} s</td></tr>;
        })}</tbody></table></div>}
  </details>;
}
