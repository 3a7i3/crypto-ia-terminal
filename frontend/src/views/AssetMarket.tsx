import {useEffect,useState} from "react";
import {MeoIndicators} from "./MeoIndicators";
import "./asset-market.css";
import {MAX_AGE_MS,currentAge,reasonLabel,requestStart,sinceLabel,type Served} from "../lib/depthAge";

const names:Record<string,string>={okx:"OKX",bitget:"Bitget",gate:"Gate",kucoinfutures:"KuCoin",htx:"HTX",bitfinex:"Bitfinex",mexc:"MEXC",binanceusdm:"Binance"};
const tabs=["Vue globale","Profondeur","Flux","Historique"];
type Band=[number,number,number]|null;
type Book={status:string;bid:number;ask:number;received_ms:number;buy:number|null;sell:number|null;
  age_ms?:number;since_ms?:number;attempt?:number;exhausted?:boolean;
  bands?:Record<string,[Band,Band]>;flow?:{buy:number;sell:number;count:number;end:number}};
type Frame={published_ms:number;assets:Record<string,Record<string,Book>>;served?:Served};
const fmt=(x:number,d=6)=>Number.isFinite(x)?x.toLocaleString("fr-FR",{maximumFractionDigits:d}):"—";
const qty=(x:number)=>new Intl.NumberFormat("fr-FR",{notation:"compact",maximumFractionDigits:2}).format(x);
const utc=(t:number)=>new Date(t).toISOString().slice(11,19);
const median=(xs:number[])=>{
 const v=[...xs].sort((a,b)=>a-b),m=Math.floor(v.length/2);
 return (v[m]+v[Math.floor((v.length-1)/2)])/2;
};
// age : âge prudent (contrat perp-depth/2) ou écart d'horloges historique (ancien contrat).
function status(b:Book|undefined,age:number|null){
 if(!b||b.status!=="ok")return reasonLabel(b);
 if(!Number.isFinite(b.received_ms)||!(b.bid>0 && b.ask>b.bid && Number.isFinite(b.ask))||age===null)return "Invalide";
 if(age<0)return "Horloge";
 return age>MAX_AGE_MS?"Périmé":"";
}
const servedAge=(b:Book|undefined,f:Frame)=>b&&typeof b.age_ms==="number"?b.age_ms:b?f.published_ms-b.received_ms:null;
function side(b:Book,bp:number,i:0|1):Band{
 const x=b.bands?.[String(bp)]?.[i];
 if(x!==undefined)return x;
 const v=i===0?b.buy:b.sell;
 return bp===5 && v!=null && Number.isFinite(v)?[v,0,0]:null;
}
export function AssetMarket(){
 const [asset,select]=useState("BTC"),[tab,show]=useState(0),[bp,range]=useState(5);
 const [frames,set]=useState<Frame[]>([]);
 const [now,tick]=useState(Date.now);
 const [failed,fail]=useState(false);
 useEffect(()=>{
  const ctl=new AbortController();
  let timer:number;
  const beat=window.setInterval(()=>tick(Date.now()),500);
  async function refresh(){
   const served=requestStart();
   try{
    const r=await fetch("/api/operator/v1/meo/perp-depth",{cache:"no-store",signal:AbortSignal.any([ctl.signal,AbortSignal.timeout(4000)])});
    if(!r.ok)throw Error();
    const f:Frame=await r.json();
    // perp-depth/2 : le serveur a déjà refusé le futur et le périmé ; ne pas juger sa date avec l'horloge du téléphone.
    const v2=(f as {schema?:unknown}).schema==="perp-depth/2";
    if(!f.assets||!Number.isSafeInteger(f.published_ms)||f.published_ms<=0||(!v2&&f.published_ms>Date.now()+2000))throw Error();
    if(ctl.signal.aborted)return;
    set(prev=>prev.length && prev[0].published_ms>=f.published_ms?prev:[{...f,served},...prev.slice(0,299)]);
    tick(Date.now());fail(false);
   }catch{if(!ctl.signal.aborted)fail(true);}
   if(!ctl.signal.aborted)timer=window.setTimeout(refresh,1000);
  }
  // Retour au premier plan : réévaluer tout de suite l'âge et relire sans attendre le minuteur.
  const wake=()=>{if(document.visibilityState==="visible"&&!ctl.signal.aborted){tick(Date.now());clearTimeout(timer);void refresh();}};
  document.addEventListener("visibilitychange",wake);
  void refresh();
  return ()=>{ctl.abort();clearTimeout(timer);clearInterval(beat);document.removeEventListener("visibilitychange",wake);};
 },[]);
 const books=frames[0]?.assets[asset]??{};
 const ids=Object.keys(names);
 const ageOf=(k:string)=>books[k]?currentAge(books[k],frames[0]?.served,now):null;
 const good=ids.filter(k=>!failed&&!status(books[k],ageOf(k)));
 const mids=good.map(k=>(books[k].ask+books[k].bid)/2);
 const history=frames.flatMap(f=>{
  const all=f.assets[asset]??{};
  const keys=ids.filter(k=>!status(all[k],servedAge(all[k],f)));
  return keys.length?[{t:f.published_ms,n:keys.length,mid:median(keys.map(k=>(all[k].bid+all[k].ask)/2)),all,keys}]:[];
 });
 const latest=history[0];
 const start=history[history.length-1];
 const comparable=history.length>1 && history.every((h,i)=>h.keys.join()===latest.keys.join() &&
    (!i || history[i-1].t-h.t<=3000));
 const variation=comparable?(latest.mid/start.mid-1)*100:null;
 const ranges=<div className="am-bands">{[5,25,100,250,500,1000].map(x=><button key={x} aria-pressed={x===bp} onClick={()=>range(x)}>±{fmt(x/100)} %</button>)}</div>;
 const label=["Milieu","Achats","Achats",""][tab];
 const low=Math.min(...history.map(h=>h.mid)),high=Math.max(...history.map(h=>h.mid));
 return <section className="am" aria-label="Marché par actif">
  <div className="am-assets">{["BTC","ETH","SOL","DOGE","SUI"].map(a=><button key={a} aria-pressed={asset===a} onClick={()=>select(a)}>{a}</button>)}</div>
  <div className="am-hero">
   <small>{asset}/USDT · PERPÉTUELS</small>
   <strong>{mids.length?fmt(median(mids)):"—"} <small>USDT</small></strong>
   {variation!==null&&mids.length>0&&<div><span className={variation<0?"am-down":"am-up"}>{variation>0?"+":""}{fmt(variation,3)} %</span> depuis {utc(start.t)} UTC</div>}
   <div>{failed?"Lecture interrompue":!frames.length?"Lecture…":good.length+" / 8 sources fraîches"} · seuil 2 s</div>
   {mids.length>1&&<div>Dispersion {fmt((Math.max(...mids)-Math.min(...mids))/median(mids)*10000,1)} pb · médiane des milieux</div>}
  </div>
  <div className="am-tabs">{tabs.map((t,i)=><button key={t} aria-pressed={tab===i} onClick={()=>show(i)}>{t}</button>)}</div>
  {tab===0&&history.length>1&&<figure><figcaption>Médiane observée · UTC</figcaption>
   <svg viewBox="0 0 300 65" role="img" aria-label="Prix médian des carnets disponibles">
    {history.map((h,i)=>{
     const next=history[i+1],x=300*(h.t-history[history.length-1].t)/(latest.t-history[history.length-1].t);
     const y=(v:number)=>high===low?32:60-55*(v-low)/(high-low);
     return next && h.t-next.t<3000 && h.keys.join()===next.keys.join()?<line key={h.t} x1={x} x2={x-300*(h.t-next.t)/(latest.t-history[history.length-1].t)} y1={y(h.mid)} y2={y(next.mid)} stroke="#55dbc3" strokeWidth="2"/>:<circle key={h.t} cx={x} cy={y(h.mid)} r={2} fill="#55dbc3"/>;
    })}
   </svg><small>{utc(history[history.length-1].t)} — {utc(latest.t)} · ruptures si sources différentes</small></figure>}
  {tab===1&&<>{ranges}
   <p>{good.filter(k=>side(books[k],bp,0)&&side(books[k],bp,1)).length} / 8 carnets couverts des deux côtés · {asset}</p>
   <small>Quantités cumulées depuis le milieu local. Touchez une source pour les niveaux les plus chargés.</small></>}
  {tab===2&&<p>Transactions observées · {asset} sur 60 s · échantillon de 100 transactions maximum par source. Delta selon le côté publié.</p>}
  {tab!==3?<div className="am-list">
   <div className="am-line"><small>Source</small><small>{label}</small><small>{tab===0?"Écart pb":"Ventes"}</small><small>{tab===2?"Delta":"Âge"}</small></div>
   {ids.map(k=>{
    const b=books[k],reason=failed?"Interrompu":status(b,ageOf(k));
    const flow=b?.flow,age=flow?now-flow.end:Infinity;
    const err=tab===2?failed?"Interrompu":!flow?"Flux non reçu":!Number.isFinite(age)||age>10000||age<0?"Flux hors délai":"":reason;
    if(err)return <div className="am-line" key={k}><b>{names[k]}</b><span className="am-off">{err}{!failed&&tab!==2&&b&&b.status!=="ok"?sinceLabel(b.since_ms):""}</span></div>;
    const buy=side(b,bp,0),sell=side(b,bp,1);
    const amount=(v:Band)=>v?qty(v[0]):b.bands?.[bp]||bp===5?"Partiel":"—";
    return <details key={asset+tab+k}><summary className="am-line"><b>{names[k]}</b>
     {tab===0?<><span>{fmt((b.bid+b.ask)/2)}</span><span>{fmt((b.ask-b.bid)*20000/(b.ask+b.bid),2)}</span></>:<>
      <span className="am-up">{tab===2?qty(flow!.buy):amount(buy)}</span>
      <span className="am-down">{tab===2?qty(flow!.sell):amount(sell)}</span></>}
     <span>{tab===2?qty(flow!.buy-flow!.sell):fmt((ageOf(k)??0)/1000,1)+" s"}</span></summary>
     {tab===2?<p>{flow!.count} transactions · fin {utc(flow!.end)} UTC · couverture non certifiée</p>:<>
      <p>Bid {fmt(b.bid)} · Ask {fmt(b.ask)} · {utc(b.received_ms)} UTC{b.since_ms?" · utilisable"+sinceLabel(b.since_ms):""}</p>
      {tab===1&&[buy,sell].map((x,i)=><p key={i}>{i?"Vente":"Achat"} · {x?.[1]?fmt(x[2])+" "+asset+" à "+fmt(x[1])+" USDT":"niveau non disponible"}</p>)}</>}
    </details>;
   })}
  </div>:<><p>Session de consultation · 300 derniers relevés maximum, effacés au rechargement. Heures UTC.</p>
   {ranges}
   <p>Plus gros niveaux visibles par côté · {asset}. Une baisse de quantité ne prouve pas une exécution.</p>
   {!history.length&&<p>Aucun relevé valide pour {asset}.</p>}
   <div className="am-log">{history.map((h,i)=><details key={h.t}><summary>{utc(h.t)} · {fmt(h.mid)} USDT · {h.n}/8</summary>
    {h.keys.map(k=>{
      const b=h.all[k],prev=history[i+1];
      return <div key={k}><p>{names[k]} · {fmt(b.bid)} / {fmt(b.ask)} · {utc(b.received_ms)}</p>
       {([0,1] as const).map(j=>{
        const x=side(b,bp,j);
        if(!x?.[1])return null;
        const last=prev && prev.keys.includes(k) && h.t-prev.t<=10000 &&
         b.received_ms>prev.all[k].received_ms?side(prev.all[k],bp,j):null;
        return <small key={j} className={j?"am-down":"am-up"}>{j?"Vente":"Achat"} · {qty(x[2])} à {fmt(x[1])}
         {last?.[1]===x[1]?" · Δ "+fmt(x[2]-last[2]):" · comparaison indisponible"}<br/></small>;
       })}
      </div>;
    })}</details>)}</div></>}
  {tab===1&&<p>— Plage non publiée · Partiel = limite du carnet atteinte.</p>}
  {tab===0&&<p>Prix indicatif · médiane des milieux des carnets frais.</p>}
  {tab===0&&<MeoIndicators key={asset} initialAsset={asset} locked/>}
 </section>;
}
