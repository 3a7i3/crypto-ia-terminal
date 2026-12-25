/** EX-MKT-04 · contrat de lecture du Scanner Radar.
 *  Le producteur calcule, classe et motive ; l'interface formate et garde l'ordre publié. */
export type Observation =
  | { kind: "price_range"; pct: number }
  | { kind: "large_trades"; side: "buy" | "sell"; count: number }
  | { kind: "aggressor_share"; side: "buy" | "sell"; pct: number };

export interface RadarRow {
  /** Identité stable de la carte : la sélection la suit, jamais le rang. */
  symbol: string;
  base: string;
  quote: string;
  rank: number | null;
  multiple: number | null;
  /** Volume de la fenêtre et volume habituel à cette heure, en USDT, chaînes exactes : le rang en découle.
   *  La médiane des 7 jours décide seulement de l’entrée au classement. */
  volume_usdt: string | null;
  usual_usdt: string | null;
  median_7d_usdt: string | null;
  /** Chaîne native de la source : aucune décimale n'est ajoutée ni retirée. */
  price: { value: string; observed_ms: number } | null;
  change_pct: number | null;
  /** Ouverture de la fenêtre : premier point de la mini-courbe, comme pour la variation. */
  open: number | null;
  /** Clôtures 1 min de la fenêtre ; `null` = minute absente, jamais zéro. */
  closes: (number | null)[];
  observation: Observation | null;
  status: "RANKED" | "EXCLUDED";
  reason: string | null;
}

export interface RadarDoc {
  schema: "market-radar/3";
  venue: "MEXC";
  product: "PERP";
  window: { start_ms: number; end_ms: number; minutes: 15 };
  reference_windows: 672;
  same_hour_windows: 63;
  generated_ms: number;
  /** `read` < `contracts` : lecture partielle, donc classement partiel. */
  coverage: { contracts: number; read: number; ranked: number; unclassified: number };
  rows: RadarRow[];
}

export type RadarState =
  | { kind: "loading" }
  | { kind: "unavailable"; title: string; detail: string }
  /** `asOf` : heure du serveur, seule référence pour l'âge des prix.
   *  `late` : le serveur attend encore le quart d'heure suivant, 20 min après la fin de celui-ci.
   *  `interrupted` : dernière lecture valide gardée à l'écran, avec le motif de la coupure. */
  | { kind: "ready"; doc: RadarDoc; asOf: number; late?: boolean; interrupted?: string };

const REASONS: Record<string, string> = {
  FEED_INTERRUPTED: "Flux interrompu",
  HISTORY_SHORT: "Historique incomplet",
  WINDOW_INCOMPLETE: "Fenêtre incomplète",
  MEDIAN_ZERO: "Médiane nulle",
  UNIT_UNKNOWN: "Unité de volume inconnue",
  BELOW_FLOOR: "Volume habituel trop faible",
};
export const reasonLabel = (code: string | null) => (code && REASONS[code]) || "Donnée indisponible";
