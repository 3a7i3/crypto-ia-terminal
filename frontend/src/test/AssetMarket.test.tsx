import {cleanup,fireEvent,render,screen} from "@testing-library/react";
import {afterEach,expect,it,vi} from "vitest";
import {AssetMarket} from "../views/AssetMarket";
vi.mock("../views/MeoIndicators",()=>({MeoIndicators:()=>null}));
afterEach(()=>{cleanup();vi.unstubAllGlobals()});
const click=(t:string)=>fireEvent.click(screen.getByText(t));
async function mount(){
 const t=Date.now();
 const b={bid:2,ask:3,status:"ok",freshness:"FRESH",book_ref:"synthetic",time_basis:"exchange",remaining_ms:2000,received_ms:t};
 const assets={BTC:{okx:b},DOGE:{mexc:{...b,bid:4,ask:5,bands:{1000:[null,[20,5,20]]},flow:{buy:20,sell:5,end:t,count:2}},gate:{...b,freshness:"STALE",received_ms:t-3000},htx:{...b,freshness:"INVALID",ask:1}}};
 vi.stubGlobal("fetch",async()=>({ok:true,json:async()=>({schema:"perp-depth/3",served_ms:t,published_ms:t,assets})}));
 render(<AssetMarket/>);
 await screen.findByText(/1 \/ 8 sources/);
}
it("preserves tab and range across asset changes, excludes invalid and stale books",async()=>{
 await mount();click("Profondeur");click("±10 %");click("DOGE");
 for(const t of ["Périmé","Invalide","Partiel","20"])expect(screen.getByText(t)).toBeTruthy();
 click("Flux");expect(screen.getByText("15")).toBeTruthy();
 click("BTC");expect(screen.queryByText("15")).toBeNull();
 expect(screen.getAllByText("Flux non reçu")).toHaveLength(8);
});
it("isolates historical frames by asset",async()=>{
 await mount();click("Historique");click("DOGE");
 expect(screen.getByText(/4,5 USDT/)).toBeTruthy();
 click("SOL");expect(screen.getByText(/Aucun relevé valide/)).toBeTruthy();
});

import contract from "./fixtures/depth-v3.json";

it("C43 keeps three undated venues out of live and historical prices",async()=>{
  vi.stubGlobal("fetch",vi.fn(async()=>new Response(JSON.stringify(contract))));
  render(<AssetMarket/>);
  expect(await screen.findByText(/2 \/ 8 sources/)).toBeTruthy();
  expect(screen.getAllByText("Réception seule")).toHaveLength(3);
  expect(document.querySelector(".am-hero strong")?.textContent?.replace(/\s/g,"")).toBe("100005USDT");
  click("Historique");
  expect(screen.getByText(/2\/8/).textContent?.replace(/\s/g,"")).toContain("100005USDT");
});

it("B05 removes the live median immediately on interruption before TTL expiry", async () => {
  vi.stubGlobal("fetch",vi.fn(async()=>new Response(JSON.stringify(contract))));
  render(<AssetMarket/>);
  await screen.findByText(/2 \/ 8 sources/);
  const price=()=>document.querySelector(".am-hero strong")?.textContent?.replace(/\s/g,"");
  expect(price()).toBe("100005USDT");
  fireEvent(window, new Event("offline"));
  expect(screen.getByText(/Lecture interrompue/)).toBeTruthy();
  expect(price()).toBe("—USDT");
});
