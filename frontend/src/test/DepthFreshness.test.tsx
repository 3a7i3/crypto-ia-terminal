import {act, cleanup, renderHook} from "@testing-library/react";
import {afterEach,expect,it,vi} from "vitest";
import {reason,useDepth,type Book} from "../views/useDepth";

const book:Book={status:"ok",bid:1,ask:2,buy:null,sell:1,spread_bp:1,
  received_ms:10000,freshness:"FRESH",remaining_ms:2000};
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
  vi.stubGlobal("fetch",vi.fn(async()=>{
    await new Promise(resolve=>setTimeout(resolve,100));
    return {ok:true,json:async()=>({published_ms:10000,assessed_ms:10000,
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
