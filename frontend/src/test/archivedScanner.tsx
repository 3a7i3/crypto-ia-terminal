// The Scanner left the Market navigation on 2026-12-08 and was replaced by the Scanner Radar on 2026-12-24 (EX-MKT-04). Its code is
// kept (ARCHIVE) and its tests still run on the component itself, at its former address.
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { RadarPanel } from "../views/MarketView";

export const ArchivedScanner = () => <BrowserRouter>
  <Routes><Route path="/paper-live/market/radar" element={<RadarPanel />} /></Routes>
</BrowserRouter>;
