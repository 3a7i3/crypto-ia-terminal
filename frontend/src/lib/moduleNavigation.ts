import type { IconName } from "../components/AppIcon";

// M1-C1 (EO-022): Market deep routes. Kept in this style-free module so that the
// shell can link to them without changing the stylesheet order of the bundle.
export const MARKET_BASE = "/paper-live/market";
export const MARKET_RADAR_PATH = MARKET_BASE + "/radar"; // ancien lien : redirige vers MARKET_BASE
// EX-MKT-04 (2026-12-24) : Marché s'ouvre sur le Scanner Radar ; le Terminal MEO devient un diagnostic secondaire.
export const MARKET_MEO_PATH = MARKET_BASE + "/meo";
export const MARKET_HOME_PATH = MARKET_BASE;
// 2026-12-09 (simplification) : l'Accueil est la vue « la machine en un coup d'œil ».
export const HOME_PATH = "/paper-live/overview";

export const MODULES: {
  to: string;
  label: string;
  description: string;
  icon: IconName;
  testId: string;
}[] = [
  {
    // M1-C1 (EO-022, D-C5): Market is the home during M1; the Accueil shortcut opens
    // the canonical Radar route directly. Market keeps the active state.
    to: HOME_PATH,
    label: "Accueil",
    description: "La machine en un coup d'œil",
    icon: "home",
    testId: "tab-overview",
  },
  {
    to: "/paper-live/market",
    label: "Marché",
    description: "Scanner Radar, Microstructure et Historique · perpétuels MEXC",
    icon: "market",
    testId: "tab-market",
  },
  {
    // 2026-12-08 (décision Mathieu, PILOTE-01 D4) : le Pilote remplace Décisions et Wallet.
    to: "/paper-live/pilote",
    label: "Pilote",
    description: "Capital et stratégies · PAPER",
    icon: "pilot",
    testId: "tab-pilote",
  },
  {
    to: "/paper-live/portfolio",
    label: "Positions",
    description: "Positions observées et cycle de vie",
    icon: "positions",
    testId: "tab-paper",
  },
  {
    // 2026-12-09 (Mathieu) : domaine Wallet = capital et santé de rendement de la machine.
    to: "/paper-live/wallet",
    label: "Wallet",
    description: "Capital PAPER et santé de rendement",
    icon: "finance",
    testId: "tab-wallet",
  },
  // 2026-12-09 (simplification) : Laboratoire retiré du menu (évaluations figées de l'ancien Advisor) ;
  // la route /research reste joignable par lien direct.
  {
    to: "/paper-live/system",
    label: "Système",
    description: "Services et ressources observés",
    icon: "system",
    testId: "tab-system",
  },
];

/** Archive (2026-12-08) : propriétaires de l'ancienne grille ModuleHome (non routée).
 *  Le Pilote a remplacé Décisions et Wallet dans la navigation ; ModuleHome garde sa liste figée. */
export const LEGACY_MODULE_OWNERS: {
  to: string;
  label: string;
  description: string;
  icon: IconName;
  testId: string;
}[] = [
  {
    // M1-C1 (EO-022, D-C5): Market is the home during M1; the Accueil shortcut opens
    // the canonical Radar route directly. Market keeps the active state.
    to: MARKET_HOME_PATH,
    label: "Accueil",
    description: "Les sources de ton infrastructure",
    icon: "home",
    testId: "tab-overview",
  },
  {
    to: "/paper-live/market",
    label: "Marché",
    description: "Terminal MEO · BTC/USDT Kraken",
    icon: "market",
    testId: "tab-market",
  },
  {
    to: "/paper-live/decisions",
    label: "Décisions",
    description: "Signaux, refus et explications",
    icon: "decisions",
    testId: "tab-decisions",
  },
  {
    to: "/paper-live/portfolio",
    label: "Positions",
    description: "Positions observées et cycle de vie",
    icon: "positions",
    testId: "tab-paper",
  },
  {
    to: "/paper-live/finance",
    label: "Wallet",
    description: "Montants, frais et réconciliation",
    icon: "finance",
    testId: "tab-finance",
  },
  {
    to: "/research",
    label: "Laboratoire",
    description: "Évaluations, preuves et stratégies",
    icon: "research",
    testId: "tab-research",
  },
  {
    to: "/paper-live/system",
    label: "Système",
    description: "Services et ressources observés",
    icon: "system",
    testId: "tab-system",
  },
];
