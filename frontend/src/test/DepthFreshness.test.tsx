import {act, cleanup, renderHook} from "@testing-library/react";
import {afterEach,expect,it,vi} from "vitest";
import {reason,useDepth,type Book} from "../views/useDepth";

const book:Book={status:"ok",bid:1,ask:2,buy:null,sell:1,spread_bp:1,
  received_ms:10000,freshness:"FRESH",book_ref:"synthetic",time_basis:"exchange",remaining_ms:2000};
afterEach(()=>{cleanup();vi.restoreAllMocks();vi.unstubAllGlobals();vi.useRealTimers();});

it("expires inclusively and fails closed on unknown verdicts",()=>{
  expect([1999,2000,2001].map(t=>reason(book,t))).toEqual(["","","Périmé"]);
  for (const freshness of ["INVALID","STALE","FUTURE","RECEIPT_ONLY","UNAVAILABLE","other"])
    expect(reason({...book,freshness},0)).toBeTruthy();
  expect(reason({...book,remaining_ms:NaN},1)).toBe("Invalide");
});

it("charges the round trip despite wall clock skew and expires without a new response",async()=>{
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2040-01-01"));
  let clock=10000;
  vi.stubGlobal("fetch",vi.fn(async()=>{
    await new Promise(resolve=>setTimeout(resolve,100));
    return {ok:true,json:async()=>({published_ms:10000,schema:"perp-depth/3",served_ms:++clock,
      assets:{BTC:{okx:{...book,remaining_ms:200}}}})};
  }));
  const {result}=renderHook(()=>useDepth());
  await act(()=>vi.advanceTimersByTimeAsync(100));
  const status=()=>reason(result.current.frame.assets.BTC.okx,result.current.elapsed);
  expect(status()).toBe("");
  await act(()=>vi.advanceTimersByTimeAsync(102));
  expect(status()).toBe("Périmé");
  const hidden=vi.spyOn(document,"hidden","get").mockReturnValue(true);
  act(()=>{document.dispatchEvent(new Event("visibilitychange"));});
  expect(result.current.failed).toBe(true);
  hidden.mockReturnValue(false);
  act(()=>{document.dispatchEvent(new Event("visibilitychange"));});
  expect(result.current.failed).toBe(true);
  await act(()=>vi.advanceTimersByTimeAsync(100));
  expect(result.current.failed).toBe(false);
});

import contract from "./fixtures/depth-v3.json";

it("rejects a raw v1, v2 or B01 response even when it contains prices",async()=>{
  vi.useFakeTimers();
  for(const schema of [undefined,"perp-depth/2"]){
    vi.stubGlobal("fetch",vi.fn(async()=>new Response(JSON.stringify({...contract,schema}))));
    const hook=renderHook(()=>useDepth());
    await act(()=>vi.advanceTimersByTimeAsync(1));
    expect(hook.result.current.failed).toBe(true);
    expect(hook.result.current.frame).toBeUndefined();
    hook.unmount();
  }
});

it("expires on a wall clock jump without a visibility event and never revives the old quote",async()=>{
  vi.useFakeTimers();
  vi.stubGlobal("fetch",vi.fn(async()=>new Response(JSON.stringify(contract))));
  const {result,rerender}=renderHook(()=>useDepth());
  await act(()=>vi.advanceTimersByTimeAsync(1));
  const status=()=>reason(result.current.frame.assets.BTC.okx,result.current.elapsed);
  expect(status()).toBe("");
  const start=Date.now();
  vi.setSystemTime(start+300000);
  rerender();
  expect(status()).toBe("Périmé");
  vi.setSystemTime(start);
  rerender();
  expect(status()).toBe("Périmé");
});

it("does not refresh a replay and requires progression after a server clock rollback",async()=>{
  vi.useFakeTimers();
  const times=[10000,10000,8000,9000];
  vi.stubGlobal("fetch",vi.fn(async()=>{
    const t=times.shift()!;
    return new Response(JSON.stringify({...contract,served_ms:t,published_ms:t}));
  }));
  const {result}=renderHook(()=>useDepth());
  for (const [delay,failed] of [[1,false],[1000,true],[1000,true],[1000,false]] as const){
    await act(()=>vi.advanceTimersByTimeAsync(delay));
    expect(result.current.failed).toBe(failed);
  }
});

it("drops prices on offline and requires a new reading after reconnect",async()=>{
  vi.useFakeTimers();
  let served=contract.served_ms;
  vi.stubGlobal("fetch",vi.fn(async()=>new Response(JSON.stringify({...contract,served_ms:served++}))));
  const {result}=renderHook(()=>useDepth());
  await act(()=>vi.advanceTimersByTimeAsync(1));
  act(()=>{window.dispatchEvent(new Event("offline"));});
  expect(result.current.failed).toBe(true);
  act(()=>{window.dispatchEvent(new Event("online"));});
  await act(()=>vi.advanceTimersByTimeAsync(1));
  expect(result.current.failed).toBe(false);
});

for(const limit of [1,300]){
  const cases=[0,-1000,1000,-3600000,3600000].flatMap(skew=>
    [[1900,300],[1500,300],[1500,0]].map(([age,delay])=>({skew,age,delay})));
  for(const age of [1510,1620,1730,1840,1950,1990])
    for(const delay of [0,300])cases.push({age,delay,skew:0});
  it.each(cases)("limit "+limit+" expires at age $age with delay $delay and skew $skew",async({age,delay,skew})=>{
    vi.useFakeTimers();
    vi.setSystemTime(contract.served_ms+skew);
    const b={...contract.assets.BTC.okx,age_ms:age,remaining_ms:2000-age};
    const body={...contract,assets:{BTC:{okx:b}}};
    vi.stubGlobal("fetch",vi.fn(async()=>{
      await new Promise(resolve=>setTimeout(resolve,delay));
      return new Response(JSON.stringify(body));
    }));
    const {result}=renderHook(()=>useDepth(true,limit));
    await act(()=>vi.advanceTimersByTimeAsync(delay));
    const current=()=>reason(result.current.frame.assets.BTC.okx,result.current.elapsed);
    expect(current()).toBe(age+delay>2000?"Périmé":"");
    await act(()=>vi.advanceTimersByTimeAsync(Math.max(1,2001-age-delay)));
    expect(current()).toBe("Périmé");
  });
}
