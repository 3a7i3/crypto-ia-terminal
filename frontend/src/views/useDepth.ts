import {elapsedSince,requestStart,reasonLabel,MAX_AGE_MS,type Served} from "../lib/depthAge";
import {useEffect, useRef, useState} from "react";

type Band = [number,number,number] | null;
export type Book = {
  status:string; bid:number; ask:number; spread_bp:number; received_ms:number;
  buy:number|null; sell:number|null; freshness:string; remaining_ms:number;
  time_basis?:string; book_ref?:string; since_ms?:number; age_ms?:number;
  bands?:Record<string,[Band,Band]>; flow?:{buy:number;sell:number;count:number;end:number};
};
type Frame = {
  published_ms:number; served_ms:number; assets:Record<string,Record<string,Book>>;
  started:Served; transit:number;
};

export function reason(b:Book|undefined, elapsed:number) {
  if (!b) return "Indisponible";
  if (b.freshness==="UNAVAILABLE") return reasonLabel(b);
  if (b.freshness==="UNVERIFIED") return "Non vérifié";
  if (b.freshness==="STALE") return "Périmé";
  if (b.freshness==="FUTURE") return "Horloge";
  if (!Number.isFinite(b.remaining_ms) || b.remaining_ms<0 || b.remaining_ms>MAX_AGE_MS ||
      !Number.isFinite(elapsed) || elapsed<0) return "Invalide";
  if (b.freshness==="RECEIPT_ONLY") return elapsed>b.remaining_ms?"Périmé":"Réception seule";
  if (b.status!=="ok" || b.freshness!=="FRESH" || b.time_basis!=="exchange" ||
      typeof b.book_ref!=="string" || !b.book_ref || !Number.isSafeInteger(b.received_ms) ||
      !Number.isFinite(b.ask) || !(b.bid>0 && b.ask>b.bid)) return "Invalide";
  return elapsed>b.remaining_ms?"Périmé":"";
}

// Charge the entire round trip against server TTL.
export function useDepth(enabled=true, limit=1) {
  const [frames,set]=useState<Frame[]>([]);
  const [failed,fail]=useState(false);
  const [,tick]=useState(0);
  const lastRead=useRef<number|null>(null);
  const [generation,restart]=useState(0);
  useEffect(()=>{
    if (!enabled) { set([]); return; }
    const controller=new AbortController();
    const signal=controller.signal;
    let timer:number;
    async function read() {
      if (document.hidden || signal.aborted) return;
      const started=requestStart();
      try {
        const res=await fetch("/api/operator/v1/meo/perp-depth?contract=3",{
          cache:"no-store",signal:AbortSignal.any([signal,AbortSignal.timeout(4000)])
        });
        if (!res.ok) throw Error();
        const data=await res.json();
        if (data?.schema!=="perp-depth/3" || !data.assets || typeof data.assets!=="object" ||
            Object.values(data.assets).some(group=>!group || typeof group!=="object") || !Number.isSafeInteger(data.served_ms) ||
            !Number.isSafeInteger(data.published_ms) || data.published_ms<=0 ||
            data.published_ms>data.served_ms) throw Error();
        if (signal.aborted) return;
        // A cached HTTP response must never renew its original TTL. On a
        // server clock rollback require a second, progressing reading.
        const previous=lastRead.current;
        lastRead.current=data.served_ms;
        if(previous!==null && data.served_ms<=previous) {
          if (data.served_ms<previous) set([]);
          throw Error();
        }
        const f:Frame={...data,started,transit:elapsedSince(started)};
        set(prev=>[f,...prev.filter(x=>x.published_ms<f.published_ms).slice(0,limit-1)]);
        fail(false);
      } catch { if (!signal.aborted) fail(true); }
      if (!signal.aborted) timer=window.setTimeout(read,1000);
    }
    // Abort pending responses on backgrounding; refresh before showing prices again.
    const suspend=()=>{fail(true);controller.abort();clearTimeout(timer);};
    const hide=()=>{if(document.hidden) suspend();};
    window.addEventListener("pagehide",suspend);
    window.addEventListener("offline",suspend);
    const resume=()=>{if(!document.hidden && signal.aborted) restart(n=>n+1);};
    window.addEventListener("pageshow",resume);
    window.addEventListener("online",resume);
    document.addEventListener("visibilitychange",hide);
    document.addEventListener("visibilitychange",resume);
    if(document.hidden) hide(); else void read();
    return ()=>{
      controller.abort();clearTimeout(timer);
      window.removeEventListener("pagehide",suspend);
      window.removeEventListener("offline",suspend);
      window.removeEventListener("pageshow",resume);
      window.removeEventListener("online",resume);
      document.removeEventListener("visibilitychange",hide);
      document.removeEventListener("visibilitychange",resume);
    };
  },[enabled,limit,generation]);
  const frame=frames[0];
  // A forward clock step may expire a frame. Correcting it must not revive that frame.
  const high=useRef({frame,age:0});
  const elapsed=frame?Math.max(frame===high.current.frame?high.current.age:0,elapsedSince(frame.started)):0;
  useEffect(()=>{ high.current={frame,age:elapsed}; },[frame,elapsed]);
  useEffect(()=>{
    if (!frame || failed) return;
    const age=Math.max(elapsed,elapsedSince(frame.started));
    let delay=500;
    for(const rows of Object.values(frame.assets)) for(const b of Object.values(rows)){
      if (b?.remaining_ms>=elapsed) delay=Math.min(delay,Math.max(0,Math.floor(b.remaining_ms-age)+1));
    }
    const id=window.setTimeout(()=>tick(n=>n+1),delay);
    return ()=>clearTimeout(id);
  });
  return {frames,frame,elapsed,failed};
}
