import {render,screen,cleanup,fireEvent} from "@testing-library/react";
import {it, expect, vi,afterEach} from "vitest";
import {Trials,TrialList,valid} from "../views/Trials";
vi.mock("../lib/burnInStatusClient",()=>({useBurnInStatus:()=>({status:"loading"})}));
const now=Date.now();
const item={id:"HIST-08",title:"Transactions",phase:"review" as const,start:now-60000,stop:now,proof:now,goal:"Concordance",evidence:["Deux lacunes"],next:"Lire le rapport"};
afterEach(()=>{cleanup();vi.unstubAllGlobals()});
it("separates elapsed time from verdict",()=>{
  render(<TrialList rows={[item]} at={now}/>);
  expect(screen.getByText("100 %")).toBeInTheDocument();
  expect(screen.getByText("À examiner")).toBeInTheDocument();
  expect(screen.queryByText("Réussi")).toBeNull();
  // Un seul choix des essais : une liste déroulante, plus quatre boutons.
  expect(screen.queryByRole("button",{name:"En cours"})).toBeNull();
  fireEvent.change(screen.getByRole("combobox",{name:"Essais affichés"}),{target:{value:"1"}});
  expect(screen.queryByText("Transactions")).toBeNull();
  expect(screen.getByRole("option",{name:"À vérifier (1)"})).toBeInTheDocument();
});
it("freezes stopped tests at the last proof",()=>{
  render(<TrialList rows={[{...item,phase:"stale",proof:now-30000}]} at={now}/>);
  expect(screen.getByText("50 %")).toBeInTheDocument();
});
it("rejects duplicated trials",()=>expect(valid({schema:"cat.trials/1",at:now,rows:[item,item]})).toBe(false));
it("reports stale publication",async()=>{
  vi.stubGlobal("fetch",vi.fn(async()=>({ok:true,json:async()=>({schema:"cat.trials/1",at:now-150000,rows:[{...item,proof:now-150000}]})})));
  render(<Trials/>);
  expect(await screen.findByText(/Progression suspendue/)).toBeInTheDocument();
});
