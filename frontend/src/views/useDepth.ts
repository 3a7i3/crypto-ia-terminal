import {useEffect, useState} from "react";

type Band = [number,number,number] | null;
export type Book = {
  status:string; bid:number; ask:number; spread_bp:number; received_ms:number;
  buy:number|null; sell:number|null; freshness:string; remaining_ms:number;
  bands?:Record<string,[Band,Band]>; flow?:{buy:number;sell:number;count:number;end:number};
};
type Frame = {
  published_ms:number; assessed_ms:number; assets:Record<string,Record<string,Book>>;
  started:number; arrived:number;
};

export function reason(b:Book|undefined, elapsed:number) {
  if (!b || b.freshness==="UNAVAILABLE") return b?.status==="pending"?"En attente":"Indisponible";
  if (b.freshness==="STALE") return "Périmé";
  if (b.freshness==="FUTURE") return "Horloge";
  if (b.status!=="ok" || !["FRESH","RECEIPT_ONLY"].includes(b.freshness) ||
      !Number.isFinite(b.remaining_ms) || b.remaining_ms<0 || b.remaining_ms>2000 ||
      !Number.isFinite(elapsed) || elapsed<0) return "Invalide";
  if (elapsed>b.remaining_ms) return "Périmé";
  return b.freshness==="RECEIPT_ONLY"?"Réception seule":"";
}

// Charge the entire round trip against server TTL. Never use the device wall clock.
export function useDepth(enabled=true, limit=1) {
  const [frames,set]=useState<Frame[]>([]);
  const [failed,fail]=useState(false);
  const [,tick]=useState(0);
  const [generation,restart]=useState(0);
  useEffect(()=>{
    if (!enabled) { set([]); return; }
    const controller=new AbortController();
    const signal=controller.signal;
    let timer:number;
    async function read() {
      if (document.hidden || signal.aborted) return;
      const started=performance.now();
      try {
        const res=await fetch("/api/operator/v1/meo/perp-depth",{
          cache:"no-store",signal:AbortSignal.any([signal,AbortSignal.timeout(4000)])
        });
        if (!res.ok) throw Error();
        const data=await res.json();
        if (!data?.assets || !Number.isSafeInteger(data.assessed_ms) ||
            !Number.isSafeInteger(data.published_ms) || data.published_ms<=0 ||
            data.published_ms>data.assessed_ms) throw Error();
        if (signal.aborted) return;
        const f:Frame={...data,started,arrived:performance.now()};
        set(prev=>[f,...prev.filter(x=>x.published_ms<f.published_ms).slice(0,limit-1)]);
        fail(false);
      } catch { if (!signal.aborted) fail(true); }
      if (!signal.aborted) timer=window.setTimeout(read,1000);
    }
    // Abort pending responses on backgrounding; refresh before showing prices again.
    const hide=()=>{if(document.hidden){fail(true);controller.abort();clearTimeout(timer);}};
    const resume=()=>{if(!document.hidden && signal.aborted) restart(n=>n+1);};
    document.addEventListener("visibilitychange",hide);
    document.addEventListener("visibilitychange",resume);
    if(document.hidden) hide(); else void read();
    return ()=>{
      controller.abort();clearTimeout(timer);
      document.removeEventListener("visibilitychange",hide);
      document.removeEventListener("visibilitychange",resume);
    };
  },[enabled,limit,generation]);
  const frame=frames[0];
  const elapsed=frame?performance.now()-frame.started:0;
  useEffect(()=>{
    if (!frame || failed) return;
    let delay=500;
    for(const rows of Object.values(frame.assets)) for(const b of Object.values(rows)){
      if (b?.remaining_ms>=elapsed) delay=Math.min(delay,Math.floor(b.remaining_ms-elapsed)+1);
    }
    const id=window.setTimeout(()=>tick(n=>n+1),delay);
    return ()=>clearTimeout(id);
  });
  return {frames,frame,elapsed,failed};
}
