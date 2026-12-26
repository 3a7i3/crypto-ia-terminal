import React, { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { AppIcon } from "../components/AppIcon";
import { MarketClocks } from "../components/MarketClocks";
import { MarketMovesBar } from "../components/MarketMovesBar";
import { AppearanceSettings } from "../components/AppearanceSettings";
import { useDisplayLayout } from "../lib/useDisplayLayout";
import { HOME_PATH, MODULES } from "../lib/moduleNavigation";
import { MarketFrame } from "../market/MarketFrame";
import { isMarketScreen } from "../market/paths";

export const AppFrame: React.FC = () => {
  useDisplayLayout();
  const { pathname } = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    setMenuOpen(false);
    document.getElementById("app-content")?.focus({ preventScroll: true });
  }, [pathname]);
  // 2026-12-09 : l'Accueil est une page à part entière (vue machine) et prend l'état actif comme les autres.
  const active = MODULES.find(
    (m) =>
      m.to === pathname ||
      (m.testId === "tab-market" && pathname.startsWith("/paper-live/market/")) ||
      (m.to === "/research" && pathname.startsWith("/research/")) ||
      (m.testId === "tab-system" && pathname.startsWith("/paper-live/system/")) ||
      (m.to.endsWith("/portfolio") && (pathname.endsWith("/lifecycle") || pathname.endsWith("/order-history") ||
        pathname.endsWith("/decisions") || pathname.endsWith("/finance") || pathname.endsWith("/advisor-archive"))),
  );
  // Scanner Radar et Microstructure : même cadre que les autres pages, avec leurs onglets. Le classement y est
  // déjà affiché : la bande des mouvements, qui en est tirée, n'y est pas montée.
  const market = isMarketScreen(pathname);
  return (
    <div
      className="app-frame operator-shell"
      onKeyDown={(e) => {
        if (e.key === "Escape" && menuOpen) {
          setMenuOpen(false);
          toggle.current?.focus();
        }
      }}
    >
      <a className="app-skip" href="#app-content">
        Aller au contenu
      </a>
      <header className="app-topbar">
        <button
          className="icon-button mobile-menu-toggle"
          ref={toggle}
          aria-label={menuOpen ? "Fermer les modules" : "Ouvrir les modules"}
          aria-expanded={menuOpen}
          aria-controls="module-sidebar"
          onClick={() => setMenuOpen(!menuOpen)}
        >
          <AppIcon name={menuOpen ? "close" : "menu"} />
        </button>
        <span className="app-current">
          {active?.label ?? "Exploration"}
        </span>
        <MarketClocks />
        <AppearanceSettings />
      </header>
      <aside
        id="module-sidebar"
        className={`app-sidebar ${menuOpen ? "is-open" : ""}`}
      >
        <nav aria-label="Modules de la machine">
          {MODULES.map((m) => (
            <NavLink
              key={m.to}
              to={m.to}
              data-testid={m.testId}
              data-domain={m.icon}
              aria-current="page"
              className={({ isActive }) =>
                `module-link ${isActive || (m.to.endsWith("/portfolio") && (pathname.endsWith("/lifecycle") || pathname.endsWith("/order-history") ||
        pathname.endsWith("/decisions") || pathname.endsWith("/finance") || pathname.endsWith("/advisor-archive"))) ? "is-active" : ""}`
              }
            >
              <AppIcon name={m.icon} />
              <span>{m.label}</span>
            </NavLink>
          ))}
        </nav>
      </aside>
      <main className="app-content" id="app-content" tabIndex={-1}>
        {market ? <MarketFrame><Outlet /></MarketFrame> : <Outlet />}
      </main>
      {import.meta.env.MODE !== "test" && pathname !== HOME_PATH && !market && <MarketMovesBar />}
    </div>
  );
};
