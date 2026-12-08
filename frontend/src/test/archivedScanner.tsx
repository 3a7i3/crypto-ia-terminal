// The Scanner left the Market navigation on 2026-12-08 (Market = Terminal MEO only). Its code is
// kept (ARCHIVE) and its tests still run on the component itself, at its former address.
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { RadarPanel } from "../views/MarketView";

export const ArchivedScanner = () => <BrowserRouter>
  <Routes><Route path="/paper-live/market/radar" element={<RadarPanel />} /></Routes>
</BrowserRouter>;
