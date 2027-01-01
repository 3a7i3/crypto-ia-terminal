// Graphique commun de Market Pulse et Dérivés. Dessin et gestes seulement : ni réseau, ni stockage, ni ordre.
import { VENUE_LABEL, VENUES } from "../tape/venues";
import { DAY, fullDate, panned, pinchAxis, placeTags, settle, spanText, spreadRatio, squeezed, timeTicks, widened } from "./view";

/** Les 49 indicateurs : nom, titre, règle. */
export const CATALOGUE = [
  [
    "alpha",
    "Alpha · confluence CAT",
    "Variante CAT. Croisement EMA 9/20 confirmé par RSI et MACD. Entrée théorique à la clôture, stop à 1,5 ATR et objectifs 1R / 2R. Simulation.",
  ],
  ["fvg", "FVG · déséquilibres", "Écart entre les mèches de trois bougies, prolongé jusqu’au comblement."],
  [
    "ob",
    "Order Blocks · offre et demande",
    "Variante CAT. Dernière bougie opposée avant la cassure d’un extrême à 10 périodes.",
  ],
  [
    "bos",
    "Structure · BOS et CHoCH",
    "Cassure en clôture du canal précédent à 10 périodes. CHoCH si le sens bascule.",
  ],
  [
    "sweep",
    "Balayages de liquidité",
    "Mèche au-delà du haut ou du bas précédent sur 10 bougies, puis clôture à l’intérieur.",
  ],
  [
    "daily",
    "Haut et bas de la veille · ouverture",
    "Niveaux UTC de la source de prix si la journée précédente est complète.",
  ],
  [
    "sessions",
    "ICT Killzones · sessions",
    "Repères UTC fixes de recherche. Asie 00–03 h, Londres 07–10 h, New York 13–16 h.",
  ],
  ["sr", "Supports et résistances", "Extrêmes des bougies visibles et marges de 3 % de leur amplitude."],
  [
    "vp",
    "Profil visible · VPVR, POC, VAH, VAL",
    "Estimation sur 28 niveaux. Répartition uniforme entre haut et bas, zone de valeur 70 %.",
  ],
  ["delta", "Delta achat / vente", "Achats agressifs moins ventes agressives en USDT par bougie."],
  ["cvd", "CVD · delta cumulé", "Depuis le début des flux disponibles. Reprise à zéro après chaque trou."],
  [
    "vwap",
    "VWAP et bandes ±1σ, ±2σ",
    "Estimation sur prix typique et quantités approchées par volume USDT / prix. Reprise après interruption.",
  ],
  ["vol", "Volume + MA 20", "Volume agressif en USDT et moyenne des 20 dernières bougies complètes."],
  ["obv", "OBV · volume en équilibre", "Cumul du volume signé par la variation de clôture, en USDT."],
  ["cmf", "Chaikin Money Flow · 20", "Position de clôture dans la bougie pondérée par le volume USDT."],
  ...[9, 20, 50, 200].map((n) => ["ema" + n, "EMA " + n, "Moyenne exponentielle sur " + n + " clôtures."]),
  ["sma", "SMA 20", "Moyenne simple des 20 dernières clôtures."],
  ["ribbon", "Ruban EMA", "Six moyennes exponentielles de 8, 13, 21, 34, 55 et 89 périodes."],
  ["hma", "Hull MA · 21", "Moyenne de Hull. Couleur selon la pente."],
  [
    "reg",
    "Canal de régression · 100",
    "Droite ajustée aux 100 dernières clôtures à droite de l’écran et couloir à ±2σ des résidus.",
  ],
  ["bb", "Bandes de Bollinger · 20", "Moyenne 20 et enveloppes à deux écarts types."],
  ["kc", "Canaux de Keltner", "EMA 20 et enveloppes à deux ATR 20."],
  [
    "ichi",
    "Nuage Ichimoku · 9/26/52",
    "Tenkan, Kijun et nuage décalé de 26 bougies vers la droite, limité aux dates du graphique.",
  ],
  ["st", "Supertrend · 10, 3", "Bandes de tendance à trois ATR de Wilder."],
  ["rsi", "RSI · 14", "Force relative lissée par Wilder, repères 30 et 70."],
  ["macd", "MACD · 12/26/9", "Différence des EMA, signal à 9 périodes et histogramme."],
  ["mfi", "Money Flow Index · 14", "Flux monétaire positif et négatif en USDT, selon le prix typique."],
  [
    "ttm",
    "TTM Squeeze · variante CAT",
    "Compression Bollinger dans Keltner et momentum de régression sur 20 périodes.",
  ],
  ["adx", "ADX et DI · 14", "Force de tendance et directions positive et négative."],
  ["atr", "ATR · 14", "Amplitude vraie lissée en unités de prix."],
  ["stoch", "Stochastique · 14/3/3", "Position de la clôture dans la plage récente, puis deux lissages."],
  ["srsi", "Stoch RSI · 14/3/3", "Stochastique appliquée au RSI 14."],
  ["cci", "CCI · 20", "Écart au prix typique moyen, normalisé par l’écart absolu moyen."],
  ["roc", "ROC · 12", "Variation du prix en pourcentage sur 12 périodes."],
  ["will", "Williams %R · 14", "Position relative entre −100 et 0."],
  ["mom", "Momentum · 10", "Différence de clôture sur 10 bougies."],
  ["don", "Canal de Donchian · 20", "Bornes haute, basse et médiane sur 20 périodes."],
  ["psar", "SAR parabolique", "Variante à accélération de 0,02 jusqu’à 0,2."],
  ["trades", "Transactions", "Nombre enregistré avant regroupement du ruban."],
  ["norm", "Delta normalisé", "Delta divisé par le volume, en pourcentage."],
  ["speed", "Intensité · transactions/s", "Débit moyen par seconde pendant la bougie."],
  ["div", "Divergences prix / delta", "Marque une opposition de signe lorsque le delta atteint 10 % du volume."],
  [
    "big",
    "Grosses exécutions",
    "Plus grand groupe conservé par bougie. Bulles au prix enregistré, au-dessus du P90 visible.",
  ],
  ["rel", "Volume relatif", "Volume divisé par la moyenne des 20 bougies précédentes, bougie étudiée exclue."],
  ["zones", "Zones de fort volume", "Deux concentrations du profil visible estimé, hors niveaux voisins."],
  [
    "impact",
    "Réaction du prix",
    "Variation signée en points de base orientée selon le delta. Une barre négative indique une opposition.",
  ],
];
const catalog = CATALOGUE;
/** Un format par nombre de décimales : en créer un à chaque nombre était la première dépense d'un geste. */
const formats = new Map();
const formatOf = (n) => {
  if (!formats.has(n)) formats.set(n, new Intl.NumberFormat("fr-FR", { maximumFractionDigits: n, minimumFractionDigits: n }));
  return formats.get(n);
};
/** Nom, intervalle demandé. */
const STEP_KEY = { 1: "1m", 5: "5m", 15: "15m", 30: "30m", 60: "1h", 240: "4h" };
export const STYLES = [["candles", "Bougies"], ["line", "Ligne"], ["footprint", "Footprint"], ["imbalance", "Déséquilibres"]];
/** Calculs qui dépendent de la fenêtre visible ; les autres ne sont refaits que si les données changent. */
const BY_VIEW = ["sr", "vp", "zones", "reg", "sessions", "big", "alpha", "daily", "ichi"];
/** Rectangles de même couleur réunis en un seul tracé : mêmes pixels, trois fois moins d'éléments à refaire par image. */
const solids = (name) => {
  const held = new Map(),
    n = (v) => Math.round(v * 100) / 100;
  return {
    add(x, y, w, h, c, o = 1) {
      const key = '" fill="' + c + '" opacity="' + o;
      held.set(key, (held.get(key) ?? "") + "M" + n(x) + " " + n(y) + "h" + n(w) + "v" + n(h) + "h" + n(-w) + "z");
    },
    out: () => [...held].map(([key, d]) => '<path data-bars="' + name + '" d="' + d + key + '"/>').join(""),
  };
};
/** Position, zoom et bougie choisie de chaque graphique, le temps de la visite. */
const kept = new Map();
export const forgetViews = (name) => (name ? kept.delete(name) : kept.clear());

const layout = `<style>
:host{display:block;color-scheme:light;--bg:#edf1f5;--ink:#090b13;--mut:#535e70;--card:#fff;--soft:#f2f4f8;--line:#dce1ea;--up:#007654;--down:#bd2044;--blue:#1557ce;--gold:#865100;--sel:#e3efff;--plot:#090b13}
:host(.dark){color-scheme:dark;--bg:#000;--ink:#f5f6fb;--mut:#a6aab6;--card:#121214;--soft:#202024;--line:#303036;--up:#32d59c;--down:#ff647f;--blue:#76abff;--gold:#ffc263;--sel:#17294a;--plot:#fff}
*{box-sizing:border-box}main{margin:0;background:var(--bg);color:var(--ink);font:14px/1.38 system-ui,sans-serif;font-variant-numeric:tabular-nums}main{max-width:none;margin:0;padding:12px 10px 24px}header,.row,.bar,.tools,.tags{display:flex;align-items:center;gap:6px}header,.row{justify-content:space-between}header{margin:0 4px 12px}h1,h2,p{margin:0}h1{font-size:23px;letter-spacing:-.75px}h2{font-size:19px}small,.note,footer{color:var(--mut);font-size:12px}header small{font-size:10px;font-weight:700;letter-spacing:1.45px}section{background:var(--card);border:1px solid var(--line);border-radius:19px;padding:13px}button,select,input{color:inherit;background:var(--soft);font:600 13px system-ui;border:none;border-radius:9px;padding:8px 10px;min-height:36px;cursor:pointer;touch-action:manipulation}button:hover{box-shadow:inset 0 0 0 1px var(--blue)}button:focus-visible,select:focus-visible,input:focus-visible,#chart:focus-visible{outline:2px solid var(--blue)}button[aria-pressed=true],.chosen{background:var(--sel);color:var(--blue)}.primary{background:#1557ce;color:white}.up{color:var(--up)}.down{color:var(--down)}.gold{color:var(--gold)}select{max-width:50%}#pair{font-size:15px;font-weight:720}#price{font-size:24px;font-weight:700;letter-spacing:-.75px}#q{margin:10px 0 7px}#diff{font-weight:650}#ref{text-align:right}.bar{gap:3px;flex-wrap:wrap}.bar button{font-size:12px;min-height:34px;padding:6px 8px}#open{margin-left:auto}#ohlc{font-size:11px;margin:9px 0 5px;color:var(--mut);display:flex;gap:4px 10px;flex-wrap:wrap}#ohlc b{color:var(--ink);font-weight:600}
#chart{background:var(--plot);border-radius:10px;overflow:hidden;position:relative;outline-offset:1px;touch-action:none;user-select:none;-webkit-user-select:none;cursor:crosshair}svg{display:block;width:100%;height:auto}#overlay{position:absolute;inset:0;pointer-events:none}#nav{margin:7px 0;gap:3px}#nav button{font-size:16px;min-width:32px;padding:4px 8px}#nav small{margin-right:auto;font-size:11px}#nav{flex-wrap:wrap}#nav .tools{margin-left:auto}#chart.scroll{touch-action:pan-y;cursor:default}#touch{font-size:18px}.foot{padding-bottom:max(12px,env(safe-area-inset-bottom))}.tools{gap:3px}#legend{display:flex;gap:4px 10px;overflow:auto;margin:4px 0 7px;scrollbar-width:thin}#legend:empty{display:none}#legend button{padding:0;font-size:11px;white-space:nowrap;background:transparent;min-height:24px;color:var(--mut);font-weight:500}i.dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:4px}
#sum{border-top:1px solid var(--line);padding-top:10px}#when{font-size:12px}.metrics{display:grid;grid-template-columns:repeat(3,1fr);margin:10px 0;gap:7px}.metrics div+div{border-left:1px solid var(--line);padding-left:9px}.metrics b{display:block;font-size:16px}.metrics small{font-size:11px}.pct{height:7px;overflow:hidden;background:var(--down);border-radius:10px;margin-top:6px}.pct span{height:100%;background:var(--up);display:block}#bias{font-size:12px;font-weight:600}#tip{font-size:11px;color:var(--mut);margin:6px 0 0}footer{margin:10px 2px;font-size:11px}dialog{color:var(--ink);background:var(--card);border:1px solid var(--line);width:min(800px,96vw);height:min(890px,94dvh);max-width:96vw;max-height:94dvh;padding:0;border-radius:18px}dialog[open]{display:flex;flex-direction:column}dialog::backdrop{background:#050916ad;backdrop-filter:blur(3px)}.head,.foot{padding:12px 14px}.head{border-bottom:1px solid var(--line)}.foot{border-top:1px solid var(--line)}.tags{overflow:auto;scrollbar-width:none;margin-top:9px}.tags button{font-size:12px;white-space:nowrap;min-height:32px}input{width:100%;cursor:text;font-weight:450;margin-top:10px;min-height:40px;font-size:14px}#cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-content:start;overflow-y:auto;overscroll-behavior:contain;flex:1;padding:11px;gap:7px}.item{display:flex;gap:8px;align-items:flex-start;background:var(--card);border:1px solid var(--line);border-radius:11px;text-align:left;cursor:pointer;padding:10px}.item b{font-size:13px}.item span{flex:1}.item small{display:block;font-weight:400;margin-top:3px;line-height:1.38}.item em{border:1px solid var(--line);width:18px;height:18px;border-radius:5px;text-align:center;font-style:normal;flex:none}.item[aria-pressed=true]{border-color:var(--blue)}.item[aria-pressed=true] em{background:#1557ce;color:#fff;border-color:#1557ce}.clear{color:var(--down)}#presets button{font-size:11px}#count{font-size:12px}:host(.wide) main{max-width:none;padding:0}:host(.wide) header,:host(.wide) footer,:host(.wide) #sum{display:none}:host(.wide) section{border:0;border-radius:0;padding:6px}:host(.wide) #q{margin:2px 0}:host(.wide) #price{font-size:18px}
@media(max-width:570px){#cards{grid-template-columns:1fr}.head{padding:10px}.foot{padding:9px}#ref{font-size:11px}.bar button{padding:6px 7px}}@media(max-width:390px){main{padding:9px 6px}section{padding:10px}#price{font-size:21px}.bar button{font-size:11px;padding:6px}.metrics b{font-size:14px}#venue{font-size:12px}}@media(min-width:800px){main{padding:21px}section{padding:20px}.bar button{font-size:14px;padding:8px 13px}#ohlc{font-size:13px}.tags{flex-wrap:wrap}}
.item:disabled{opacity:.62;cursor:not-allowed;background:var(--soft)}.item:disabled em{visibility:hidden}.item .why{color:var(--gold)}#cards{grid-auto-rows:max-content}#cards h3{grid-column:1/-1;margin:4px 2px 0;font-size:13px}#base,#overlay{position:relative}#overlay{position:absolute;inset:0;pointer-events:none}::slotted([slot=under]),::slotted([slot=over]){position:absolute;inset:0;pointer-events:none;overflow:hidden}.bar{flex-wrap:wrap}#kind{min-height:36px;max-width:none}#open{margin-left:auto}#legend button{min-height:30px}:host(.stage) #chart,:host(.stage) #nav small,:host(.stage) #touch,:host(.stage) #legend,:host(.stage) #sum,:host(.stage) #inspectTrades,:host(.stage) #ohlc,:host(.stage) #ref{display:none}:host(.nosum) #sum,:host(.noq) #q,:host(.noohlc:not(.wide)) #ohlc,:host(.novenue) #venue{display:none}:host(.nosum) #tip{display:none}#tf button,#tf select{min-height:40px}#nav button{min-width:44px!important;min-height:40px}
main{padding:0;background:none}section{padding:0;border:0;border-radius:0;background:none}#tf{margin:4px 0 8px}#nav{flex-wrap:wrap}#q{margin-top:0}#venue{max-width:54%} :host(.wide){position:fixed;inset:0;z-index:9999;overflow:auto;background:var(--card)} :host(.wide) #legend,:host(.wide) #inspectTrades{display:none} :host(.wide) #nav{margin:4px 0 0} :host(.wide) #q{padding-right:4px} :host(.wide) #wide{background:var(--sel);color:var(--blue)} @media(max-height:500px){:host(.wide) #ref,:host(.wide) #ohlc,:host(.wide) #range{display:none} :host(.wide) #nav{position:absolute;top:0;right:6px} :host(.wide) #tf{padding-right:112px}}
</style><main><section><div class="row" id="q"><div><b id="price"></b>　<span id="diff"></span></div><select id="venue" aria-label="Source du flux"></select></div>
<div class="bar" id="tf"></div>
<small id="ref"></small><div id="ohlc"></div>
<div id="chart" tabindex="0" role="group" aria-label="Graphique. Un doigt fait glisser le temps, deux doigts zooment, un appui lit une bougie, un double appui recentre. Au clavier : flèches, plus et moins, Majuscule avec haut ou bas pour les prix, Fin pour recentrer."><slot name="under"></slot><div id="base"></div><slot name="over"></slot><div id="overlay"></div></div><slot name="stage"></slot>
<div class="row" id="nav"><small id="range"></small><div class="tools"><button id="touch" aria-label="Activer la croix ou faire défiler" aria-pressed="true">⌖</button><button id="wide" aria-label="Plein écran" aria-pressed="false">⛶</button></div></div>
<div id="legend"></div>
<div id="sum"><div class="row"><b id="when"></b><small id="status"></small></div><div class="metrics" id="metrics"></div><div id="bias"></div><p id="tip"></p></div>
<button id="inspectTrades" type="button">Transactions de la bougie</button></section></main><dialog id="library" aria-labelledby="libtitle"><div class="head"><div class="row"><h2 id="libtitle">Indicateurs</h2><button id="close" aria-label="Fermer">✕</button></div>
<small>Modèles · fais glisser pour voir la suite</small><div class="tags" id="presets"></div>
<input id="search" type="search" placeholder="Rechercher EMA, FVG, Delta, RSI…" aria-label="Rechercher un indicateur"><div id="categories" class="tags"></div></div>
<div id="cards"></div><div class="row foot"><button class="clear" id="clear">Effacer tout</button><span id="count"></span><button class="primary" id="done">Terminé</button></div></dialog>
`;
export function mountStudies(host) {
  const root = host.shadowRoot || host.attachShadow({ mode: "open" });
  root.innerHTML = layout;
  let callbacks, previous;
  const written = new Map();
  const $ = (id) => root.getElementById(id),
    fmt = (x, n = 2) =>
      Number.isFinite(x) ? formatOf(n).format(x) : "—",
    /** N'écrit que ce qui a changé : pendant un geste, presque aucun texte ne change. */
    put = (id, html) => {
      if (written.get(id) === html) return;
      written.set(id, html);
      $(id).innerHTML = html;
    },
    /** Le dessin en parties : seule une partie qui change est refaite. */
    draw = (w, h, parts) => {
      const size = w + "|" + h + "|" + Object.keys(parts).join();
      if (written.get("base") !== size) {
        written.set("base", size);
        for (const name of Object.keys(parts)) written.delete("part-" + name);
        $("base").innerHTML = svg(w, h, Object.keys(parts).map((name) => '<g id="part-' + name + '"></g>').join(""));
      }
      for (const [name, html] of Object.entries(parts)) put("part-" + name, html);
    },
    say = (id, text) => {
      if ($(id).textContent !== text) $(id).textContent = text;
    },
    sign = (x, n = 2) => (x == null ? "—" : (x > 0 ? "+" : "") + fmt(x, n)),
    tone = (x) => (x > 0 ? "up" : x < 0 ? "down" : ""),
    abbr = (x) =>
      x == null
        ? "—"
        : Math.abs(x) >= 1e9
          ? fmt(x / 1e9, 1) + " G"
          : Math.abs(x) >= 1e6
            ? fmt(x / 1e6, 2) + " M"
            : Math.abs(x) >= 1000
              ? fmt(x / 1000, 1) + " k"
              : fmt(x, Math.abs(x) < 100 ? 2 : 0),
    clock = (t) => new Date(t).toISOString().slice(11, 16),
    usable = (id) => active.has(id) && !blocked(id),
    edge = (t) => bars.findIndex((r) => r.t <= t && t < r.t + step * 60000),
    ok = Number.isFinite,
    clamp = (x, a, b) => Math.min(Math.max(x, a), b);
  let cross = true;
  let src = "ALL",
    step = 1,
    ref = "OKX",
    bars = [],
    dec = 2,
    active = new Set(["ema20", "ema50", "vol", "delta"]),
    dark = false,
    wide = false,
    settings = {},
    style = "candles",
    steps = [1, 5, 15, 60],
    blocked = () => null,
    extras = [],
    view = { span: 48, right: null },
    scale = null,
    auto = null,
    studied = "",
    version = 0,
    sel = null,
    cursorY = null,
    cat = 0,
    geom = {},
    panels = [],
    over = [],
    marks = [],
    zones = [],
    summary = {};
  const titles = Object.fromEntries(catalog.map((r) => [r[0], r[1]])),
    groups = ["Tous", "SMC / ICT", "Flux", "Superpositions", "Oscillateurs", "Recherche CAT", "Actifs"];
  const templates = [
    ["Alpha", "alpha ema20 ema50 vol"],
    ["Balayages ICT", "sweep daily sessions fvg vol"],
    ["SMC institutionnel", "ob bos fvg sweep sr vol"],
    ["Flux Exo", "vp delta cvd vol vwap"],
    ["Scalp + Squeeze", "ema9 ema20 bb kc ttm"],
    ["Ruban EMA", "ribbon vol"],
    ["Swing + Div", "ema50 ema200 div rsi macd"],
    ["TTM Breakout", "bb kc ttm vol"],
    ["Ichimoku + ST", "ichi st vol"],
    ["Étude des flux", "big div delta norm impact"],
    ["Standard", "ema20 ema50 vol delta"],
  ];
  const sum = (a) => a.reduce((x, y) => x + y, 0),
    avg = (a) => sum(a) / a.length,
    max = (a) => Math.max(...a),
    min = (a) => Math.min(...a),
    sd = (a) => {
      let m = avg(a);
      return Math.sqrt(avg(a.map((x) => (x - m) ** 2)));
    };
  function rolling(a, n, fn = avg) {
    return a.map((_, i) => {
      if (i < n - 1) return null;
      let q = a.slice(i - n + 1, i + 1);
      return q.every(ok) ? fn(q) : null;
    });
  }
  function exponential(a, n, k = 2 / (n + 1)) {
    let prev = null,
      s = 0,
      j = 0;
    return a.map((x) => {
      if (!ok(x)) {
        prev = null;
        s = 0;
        j = 0;
        return null;
      }
      if (prev === null) {
        s += x;
        if (++j < n) return null;
        return (prev = s / n);
      }
      return (prev = prev + k * (x - prev));
    });
  }
  function regression(a) {
    let n = a.length,
      x = (n - 1) / 2,
      b = sum(a.map((p, i) => p * (i - x))) / ((n * (n * n - 1)) / 12),
      m = avg(a) - b * x;
    return [m, b, sd(a.map((p, i) => p - m - b * i))];
  }
  /** Calcule les indicateurs. Une nouvelle base d'indice les fait repartir : rien ne traverse le changement. */
  function study(from, to) {
    const needs = BY_VIEW.some(usable),
      key = version + "|" + [...active].filter(usable).join() + (needs ? "|" + from + "|" + to : "");
    if (key === studied) return;
    studied = key;
    const whole = bars,
      last = bars.findLastIndex((r) => r.cut);
    if (last > 0) bars = bars.map((r, i) => (i < last ? { ...r, o: null, h: null, l: null, c: null, v: null, d: null, n: null, big: null, pv: null, partial: null } : r));
    try {
      compute(needs ? from : 0, needs ? to : whole.length);
    } finally {
      bars = whole;
    }
  }
  function compute(from, to) {
    const m = (fn) => bars.map((r, i) => fn(i, r)),
      zip = (fn, ...aa) => m((i) => (aa.every((a) => ok(a[i])) ? fn(...aa.map((a) => a[i])) : null)),
      sub = (a, b) => zip((x, y) => x - y, a, b),
      lag = (a, n = 1) => m((i) => a[i - n] ?? null),
      mid = (a, b) => zip((x, y) => (x + y) / 2, a, b),
      acc = (a) => {
        let t = 0;
        return a.map((v) => {
          if (!ok(v)) {
            t = 0;
            return null;
          }
          return (t += v);
        });
      };
    const C = bars.map((r) => r.c),
      O = bars.map((r) => r.o),
      H = bars.map((r) => r.h),
      L = bars.map((r) => r.l),
      D = bars.map((r) => r.d),
      V = bars.map((r) => r.v),
      N = bars.map((r) => r.n),
      T = zip((h, l, c) => (h + l + c) / 3, H, L, C),
      R = sub(C, lag(C)),
      tr = m((i, r) =>
        r.c ? Math.max(r.h - r.l, Math.abs(r.h - (C[i - 1] ?? r.o)), Math.abs(r.l - (C[i - 1] ?? r.o))) : null,
      );
    let ema = (n) => exponential(C, n),
      wild = (a, n = 14) => exponential(a, n, 1 / n),
      atr = wild(tr),
      A = ema(9),
      B = ema(20),
      S = rolling(C, 20),
      bb = rolling(C, 20, sd),
      kc = wild(tr, 20),
      hi = (n) => rolling(H, n, max),
      lo = (n) => rolling(L, n, min),
      balance = (a, b) => zip((x, y) => (x + y ? (100 * x) / (x + y) : 50), a, b),
      ratio = (a, b, k = 1) => zip((x, y) => (y ? (k * x) / y : null), a, b),
      pos = (a) => a.map((x) => (ok(x) ? Math.max(0, x) : null)),
      neg = (a) => a.map((x) => (ok(x) ? Math.max(0, -x) : null)),
      rsi = balance(wild(pos(R)), wild(neg(R))),
      mac = sub(ema(12), ema(26)),
      signal = exponential(mac, 9),
      stoch = (a, h, l) => ratio(sub(a, h ? l : lo(14)), sub(h, l), 100);
    const blue = "#5795ff",
      gold = "#e8aa3b",
      violet = "#ac7eff",
      cyan = "#17b9c0",
      rose = "#ef5287",
      green = "#14b98e",
      grey = "#889bb8";
    let last = to - 1,
      vis = bars.slice(from, to),
      good = vis.filter((r) => r.c),
      floor = good.length ? min(good.map((r) => r.l)) : 0,
      ceiling = good.length ? max(good.map((r) => r.h)) : 1,
      span = ceiling - floor || 1;
    const line = (id, a, col, style = "", label = "") => over.push({ id, a, col, style, label }),
      panel = (id, lines, base = [], kind = "line", hist = null, part = null, single = null) =>
        panels.push({ id, lines, base, kind, hist, part, single }),
      mark = (id, i, y, label, col, extra) => marks.push({ id, i, y, label, col, extra }),
      zone = (id, i, j, y, z, col) => zones.push({ id, i, j, y, z, col }),
      band = (id, a, b, k, col) => {
        line(id, a, col);
        for (let sign of [-1, 1])
          line(
            id,
            zip((x, y) => x + sign * k * y, a, b),
            col,
            "thin",
          );
      },
      on = usable;
    panels = [];
    over = [];
    zones = [];
    marks = [];
    summary = {};
    for (let [n, col] of [
      [9, cyan],
      [20, gold],
      [50, violet],
      [200, rose],
    ])
      if (on("ema" + n)) line("ema" + n, ema(n), col);
    if (on("sma")) line("sma", S, blue);
    if (on("ribbon"))
      [8, 13, 21, 34, 55, 89].forEach((n, i) => line("ribbon", ema(n), [cyan, green, blue, violet, rose, gold][i]));
    if (on("bb")) band("bb", S, bb, 2, blue);
    if (on("kc")) band("kc", B, kc, 2, gold);
    if (on("don")) {
      line("don", hi(20), cyan);
      line("don", lo(20), cyan);
      line("don", mid(hi(20), lo(20)), cyan, "dash");
    }
    if (on("hma")) {
      let wma = (a, n) => rolling(a, n, (l) => (sum(l.map((v, i) => v * (i + 1))) * 2) / n / (n + 1));
      line(
        "hma",
        wma(
          zip((x, y) => 2 * x - y, wma(C, 10), wma(C, 21)),
          5,
        ),
        cyan,
        "slope",
      );
    }
    if (on("reg")) {
      let q = C.slice(Math.max(0, to - 100), to);
      if (q.length === 100 && q.every(ok)) {
        let [a, b, s] = regression(q);
        for (let k of [0, -2, 2])
          line(
            "reg",
            m((i) => (i >= to - 100 && i < to ? a + b * (i - to + 100) + k * s : null)),
            cyan,
            k ? "dash" : "",
          );
      }
    }
    if (on("ichi")) {
      let basis = (n) => mid(hi(n), lo(n)),
        x = basis(9),
        y = basis(26),
        p = lag(mid(x, y), 26),
        q = lag(basis(52), 26);
      line("ichi", x, blue);
      line("ichi", y, rose);
      line("ichi", p, green, "thin");
      line("ichi", q, rose, "thin");
      for (let i = from; i < to; i++)
        if (ok(p[i]) && ok(q[i])) zone("ichi", i, i, p[i], q[i], p[i] > q[i] ? green : rose);
    }
    if (on("st")) {
      let upper,
        lower,
        bull = true,
        x = wild(tr, 10);
      let z = m((i, r) => {
        if (!ok(x[i])) {
          upper = lower = undefined;
          return null;
        }
        let h = (r.h + r.l) / 2 + 3 * x[i],
          l = (r.h + r.l) / 2 - 3 * x[i];
        upper = upper == null || C[i - 1] > upper ? h : Math.min(upper, h);
        lower = lower == null || C[i - 1] < lower ? l : Math.max(lower, l);
        if (r.c > upper) bull = true;
        else if (r.c < lower) bull = false;
        return bull ? lower : upper;
      });
      line("st", z, green, "trend");
    }
    if (on("psar")) {
      let bull = true,
        p = null,
        e,
        k = 0.02;
      line(
        "psar",
        m((i, r) => {
          if (!r.c) {
            p = null;
            return null;
          }
          if (p == null) {
            e = r.h;
            return (p = r.l);
          }
          p += k * (e - p);
          p = bull ? Math.min(p, L[i - 1], L[i - 2] ?? L[i - 1]) : Math.max(p, H[i - 1], H[i - 2] ?? H[i - 1]);
          if (bull ? r.l < p : r.h > p) {
            bull = !bull;
            p = e;
            e = bull ? r.h : r.l;
            k = 0.02;
          } else if (bull ? r.h > e : r.l < e) {
            e = bull ? r.h : r.l;
            k = Math.min(0.2, k + 0.02);
          }
          return p;
        }),
        gold,
        "dots",
      );
    }
    if (on("vwap")) {
      let v = 0,
        a = 0,
        b = 0,
        s = [];
      let mean = m((i, r) => {
        if (!ok(r.v) || !r.c) {
          v = a = b = 0;
          s.push(null);
          return null;
        }
        let q = r.v / T[i];
        v += q;
        a += q * T[i];
        b += q * T[i] * T[i];
        s.push(v ? Math.sqrt(Math.max(0, b / v - (a / v) ** 2)) : null);
        return v ? a / v : null;
      });
      line("vwap", mean, cyan);
      for (let k of [-2, -1, 1, 2])
        line(
          "vwap",
          zip((x, y) => x + k * y, mean, s),
          cyan,
          "dash",
        );
    }
    if (on("daily")) {
      const today = Math.floor(bars[last].t / DAY) * DAY;
      const yesterday = bars.filter((r) => r.t >= today - DAY && r.t < today && r.c && !r.approx);
      const opening = bars.find((r) => r.t === today);
      if (yesterday.length === 1440 / step && opening?.o) {
        for (const [y, label] of [
          [max(yesterday.map((r) => r.h)), "H−1"],
          [min(yesterday.map((r) => r.l)), "B−1"],
          [opening.o, "O UTC"],
        ])
          line(
            "daily",
            m((i, r) => (r.t >= today ? y : null)),
            gold,
            "dash",
            label,
          );
      }
    }
    if (on("sr"))
      for (let y of [floor, ceiling])
        zone("sr", from, last, y, y + (y === floor ? 1 : -1) * span * 0.03, y === floor ? green : rose);
    if (on("vp") || on("zones")) {
      let hist = Array(28).fill(0),
        inc = span / 28,
        slot = (p) => clamp(Math.floor((p - floor) / inc), 0, 27);
      for (let r of good)
        if (r.v) {
          let a = slot(r.l),
            b = slot(r.h);
          for (let i = a; i <= b; i++) hist[i] += r.v / (b - a + 1);
        }
      if (sum(hist) > 0) {
        let p = hist.indexOf(max(hist)),
          a = p,
          b = p,
          t = hist[p];
        while (t < sum(hist) * 0.7 && (a > 0 || b < 27)) {
          if ((hist[a - 1] ?? -1) > (hist[b + 1] ?? -1)) t += hist[--a];
          else t += hist[++b];
        }
        if (on("vp")) {
          summary.profile = { hist, inc, floor, p };
          for (let [label, y] of [
            ["POC", p + 0.5],
            ["VAH", b + 1],
            ["VAL", a],
          ])
            line(
              "vp",
              m(() => floor + inc * y),
              label === "POC" ? gold : cyan,
              "dash",
              label,
            );
        }
        if (on("zones")) {
          let z = hist.map((v, i) => (Math.abs(p - i) > 1 ? v : 0));
          for (let j of [p, ...(max(z) ? [z.indexOf(max(z))] : [])])
            zone("zones", from, last, floor + j * inc, floor + (j + 1) * inc, gold);
        }
      }
    }
    let high = hi(10),
      low = lo(10),
      trend = 0,
      large = vis
        .filter((r) => r.big)
        .map((r) => r.big[1])
        .sort((x, y) => x - y);
    for (let i = 1; i < to; i++) {
      let r = bars[i],
        prior = bars[i - 1],
        a = high[i - 1],
        b = low[i - 1];
      if (!r.c) continue;
      if (on("sessions") && i >= from) {
        let hr = new Date(r.t).getUTCHours();
        if (hr < 3 || (hr >= 7 && hr < 10) || (hr >= 13 && hr < 16))
          zone("sessions", i, i, floor, ceiling, hr < 3 ? violet : hr < 10 ? blue : gold);
      }
      if (on("big") && r.big && r.big[1] >= large[Math.ceil(large.length * 0.9) - 1])
        mark("big", i, r.big[0], "", r.big[2] ? green : rose, 4 + 8 * Math.sqrt(r.big[1] / max(large)));
      if (on("div") && r.d * (r.c - r.o) < 0 && Math.abs(r.d) >= r.v * 0.1)
        mark("div", i, r.d > 0 ? r.l : r.h, "Δ", gold);
      if (on("fvg") && i >= 2 && bars[i - 2].c && prior.c) {
        let up = r.l > H[i - 2],
          dn = r.h < L[i - 2];
        if (up || dn) {
          let y = up ? H[i - 2] : L[i - 2],
            j = i + 1;
          while (j < to && (!C[j] || (up ? L[j] > y : H[j] < y))) j++;
          zone("fvg", i, Math.min(last, j), y, up ? r.l : r.h, up ? green : rose);
        }
      }
      if (ok(a) && ok(b)) {
        if (on("sweep")) {
          if (r.h > a && r.c < a) mark("sweep", i, r.h, "BSL", rose);
          if (r.l < b && r.c > b) mark("sweep", i, r.l, "SSL", green);
        }
        let d = r.c > a ? 1 : r.c < b ? -1 : 0;
        if (d) {
          if (on("bos"))
            mark("bos", i, d > 0 ? r.h : r.l, trend && trend !== d ? "CHoCH" : "BOS", d > 0 ? green : rose);
          if (on("ob")) {
            let j = i - 1;
            while (j >= i - 10 && d * (C[j] - O[j]) >= 0) j--;
            if (j >= i - 10) {
              let end = i + 1;
              while (end < to && (!C[end] || (d > 0 ? C[end] >= L[j] : C[end] <= H[j]))) end++;
              zone("ob", i, Math.min(last, end), L[j], H[j], d > 0 ? blue : rose);
            }
          }
          trend = d;
        }
      }
      if (on("alpha") && [A[i], B[i], A[i - 1], B[i - 1], rsi[i], signal[i], mac[i], atr[i]].every(ok)) {
        let d = A[i] > B[i] ? 1 : -1;
        if (d * (A[i - 1] - B[i - 1]) <= 0 && d * (rsi[i] - 50) > 0 && d * (mac[i] - signal[i]) > 0) {
          mark("alpha", i, d > 0 ? r.l : r.h, d > 0 ? "Achat" : "Vente", d > 0 ? green : rose);
          if (i >= from) summary.alpha = { i, d, p: r.c, risk: 1.5 * atr[i] };
        }
      }
    }
    if (summary.alpha) {
      let { i, d, p, risk } = summary.alpha;
      for (let [k, label] of [
        [0, "E"],
        [-1, "SL"],
        [1, "TP1"],
        [2, "TP2"],
      ])
        line(
          "alpha",
          m((j) => (j >= i ? p + k * d * risk : null)),
          k < 0 ? rose : k ? green : blue,
          "dash",
          label,
        );
    }
    // Avant les transactions lues : le volume de l'exchange des bougies seul, en gris, hors de la MA20.
    if (settings.fixed?.includes("vol")) panel("vol", on("vol") ? [[rolling(V, 20), gold]] : [], [0], "vol", V, bars.map((r) => r.partial?.v), bars.map((r) => r.pv));
    if (settings.fixed?.includes("part")) panels.push({ id: "part", lines: [], base: [0, 1], kind: "stack" });
    if (on("vol") && !settings.fixed?.includes("vol")) panel("vol", [[rolling(V, 20), gold]], [0], "vol", V, bars.map((r) => r.partial?.v), bars.map((r) => r.pv));
    if (on("delta")) panel("delta", [], [0], "bar", D, bars.map((r) => r.partial?.d));
    if (on("cvd")) panel("cvd", [[acc(D), cyan]], [0]);
    if (on("obv")) panel("obv", [[acc(zip((x, y) => Math.sign(x) * y, R, V)), blue]], [0]);
    if (on("cmf"))
      panel(
        "cmf",
        [
          [
            ratio(
              rolling(
                m((i, r) => (ok(r.v) && r.c ? (r.h === r.l ? 0 : (r.v * (2 * r.c - r.h - r.l)) / (r.h - r.l)) : null)),
                20,
                sum,
              ),
              rolling(V, 20, sum),
            ),
            green,
          ],
        ],
        [0],
      );
    if (on("rsi")) panel("rsi", [[rsi, violet]], [30, 70]);
    if (on("macd"))
      panel(
        "macd",
        [
          [mac, blue],
          [signal, gold],
        ],
        [0],
        "bar",
        sub(mac, signal),
      );
    if (on("mfi")) {
      let t = zip((x, v) => Math.sign(x) * v, sub(T, lag(T)), V);
      panel("mfi", [[balance(rolling(pos(t), 14, sum), rolling(neg(t), 14, sum)), cyan]], [20, 80]);
    }
    if (on("ttm")) {
      summary.squeeze = zip((x, y, z, t) => Math.abs(x - y) + 2 * z < 2 * t, S, B, bb, kc);
      panel(
        "ttm",
        [],
        [0],
        "bar",
        rolling(sub(C, mid(mid(hi(20), lo(20)), S)), 20, (q) => {
          let [a, b] = regression(q);
          return a + 19 * b;
        }),
      );
    }
    if (on("adx")) {
      let u = sub(H, lag(H)),
        d = sub(lag(L), L),
        di = (a, b) => ratio(wild(zip((x, y) => (x > y && x > 0 ? x : 0), a, b)), atr, 100),
        p = di(u, d),
        q = di(d, u);
      panel(
        "adx",
        [
          [wild(zip((x, y) => (x + y ? (100 * Math.abs(x - y)) / (x + y) : 0), p, q)), gold],
          [p, green],
          [q, rose],
        ],
        [25],
      );
    }
    if (on("atr")) panel("atr", [[atr, gold]]);
    for (let id of ["stoch", "srsi"])
      if (on(id)) {
        let k = rolling(
          id === "stoch" ? stoch(C, hi(14), lo(14)) : stoch(rsi, rolling(rsi, 14, max), rolling(rsi, 14, min)),
          3,
        );
        panel(
          id,
          [
            [k, blue],
            [rolling(k, 3), gold],
          ],
          [20, 80],
        );
      }
    if (on("cci"))
      panel(
        "cci",
        [
          [
            rolling(T, 20, (q) => {
              let a = avg(q),
                d = avg(q.map((x) => Math.abs(x - a)));
              return d ? (q.at(-1) - a) / (0.015 * d) : 0;
            }),
            blue,
          ],
        ],
        [-100, 100],
      );
    if (on("roc")) panel("roc", [[ratio(sub(C, lag(C, 12)), lag(C, 12), 100), cyan]], [0]);
    if (on("will")) panel("will", [[ratio(sub(C, hi(14)), sub(hi(14), lo(14)), 100), violet]], [-80, -20]);
    if (on("mom")) panel("mom", [[sub(C, lag(C, 10)), blue]], [0]);
    if (on("trades")) panel("trades", [], [0], "count", N);
    if (on("speed")) panel("speed", [[N.map((n) => (ok(n) ? n / step / 60 : null)), blue]], [0]);
    if (on("rel")) panel("rel", [[ratio(V, lag(rolling(V, 20))), gold]], [1]);
    if (on("norm")) panel("norm", [], [0], "bar", ratio(D, V, 100));
    if (on("impact"))
      panel(
        "impact",
        [],
        [0],
        "bar",
        zip((x, y, z) => (z ? 1e4 * (x / y - 1) * Math.sign(z) : null), C, O, D),
      );
  }

  const shortNames = {
    part: "Participation",
    ob: "Order Blocks",
    bos: "BOS / CHoCH",
    alpha: "Alpha CAT",
    fvg: "FVG",
    sweep: "Liquidité",
    sessions: "Sessions",
    daily: "J−1",
    sr: "S / R",
    vwap: "VWAP ±σ",
    vp: "VPVR",
    vol: "Vol · MA20",
    cmf: "CMF 20",
    obv: "OBV",
    delta: "Delta",
    cvd: "CVD",
    srsi: "Stoch RSI",
    ttm: "TTM Squeeze",
    impact: "Réaction · pb",
    rel: "Volume relatif",
    trades: "Transactions",
    norm: "Delta %",
    speed: "Transactions/s",
    big: "Grosses exéc.",
    div: "Divergences",
    zones: "Volumes forts",
    ribbon: "Ruban EMA",
    reg: "Régression",
    psar: "SAR",
  };
  const nameOf = (id) => (id === "vol" && !usable("vol") ? "Volume" : shortNames[id] || titles[id].split(" · ")[0]);
  const PANE_TINT = { part: "#32b488", vol: "#e8aa3b", delta: "#ac7eff", norm: "#ac7eff", trades: "#5795ff", cvd: "#17b9c0" };
  const paneTint = (p) => PANE_TINT[p.id] || p.lines[0]?.[1] || "#5795ff";
  function palette() {
    return dark
      ? ["#535e70", "#dce1ea", "#007654", "#bd2044", "#090b13", "#edf1f5", "#865100"]
      : ["#a6acbd", "#212733", "#32d59c", "#ff647f", "#f5f6fb", "#1a2130", "#ffc263"];
  }
  const rect = (x, y, w, h, c, o = 1) =>
      '<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" fill="' + c + '" opacity="' + o + '"/>',
    dot = (x, y, r, c, o = 1) =>
      '<circle cx="' + x + '" cy="' + y + '" r="' + r + '" fill="' + c + '" opacity="' + o + '"/>',
    line = (x, y, u, v, c, d = "", w = 1) =>
      '<line x1="' +
      x +
      '" y1="' +
      y +
      '" x2="' +
      u +
      '" y2="' +
      v +
      '" stroke="' +
      c +
      '" stroke-width="' +
      w +
      '" ' +
      (d ? 'stroke-dasharray="' + d + '"' : "") +
      "/>",
    txt = (x, y, t, c, a = "start", sz = 10) =>
      '<text font-family="system-ui,sans-serif" font-size="' +
      sz +
      '" x="' +
      x +
      '" y="' +
      y +
      '" fill="' +
      c +
      '" text-anchor="' +
      a +
      '">' +
      t +
      "</text>",
    svg = (w, h, s) =>
      '<svg xmlns="http://www.w3.org/2000/svg" width="' +
      w +
      '" height="' +
      h +
      '" viewBox="0 0 ' +
      w +
      " " +
      h +
      '">' +
      s +
      "</svg>";
  function trace(values, mapY, col, style = "") {
    let { from, to, X } = geom,
      res = "",
      path = "",
      connected = false;
    for (let i = from; i < to; i++) {
      let v = values[i];
      if (!ok(v)) {
        connected = false;
        continue;
      }
      let x = X(i),
        y = mapY(v);
      if (style === "dots") {
        res += dot(x, y, 1.7, col);
        continue;
      }
      if (style === "slope" || style === "trend") {
        let c = (style === "trend" ? v < bars[i].c : v > values[i - 1]) ? "#12bc91" : "#ef526d";
        if (connected) res += line(X(i - 1), mapY(values[i - 1]), x, y, c, "", 1.6);
      } else {
        path += (connected ? "L" : "M") + x.toFixed(2) + " " + y.toFixed(2);
        if (!connected && (i === to - 1 || !ok(values[i + 1]))) res += dot(x, y, 1.7, col);
      }
      connected = true;
    }
    if (path)
      res +=
        '<path d="' +
        path +
        '" fill="none" stroke="' +
        col +
        '" stroke-width="' +
        (style ? 1 : 1.55) +
        '" ' +
        (style === "dash" ? 'stroke-dasharray="4 3"' : "") +
        "/>";
    return res;
  }
  function render() {
    // Footprint et déséquilibres : la page dessine à cette place, avec les mêmes boutons autour.
    if (host.classList.contains("stage")) return;
    if (!bars.some((r) => r.c != null)) {
      geom = {};
      $("ref").textContent = "Prix indisponibles · " + ref;
      put("base", "");
      put("overlay", "");
      $("sum").hidden = true;
      $("inspectTrades").hidden = true;
      for (const id of ["price", "diff", "range", "legend"]) $(id).replaceChildren();
      put("ohlc", "");
      return;
    }
    $("sum").hidden = false;

    let w = Math.max(246, $("chart").clientWidth),
      mobile = w < 580,
      axis = mobile ? 62 : 78,
      R = w - axis;
    let [mut, grid, up, down, ink, soft, amber] = palette();
    const seen = settle(view, bars.length),
      from = Math.max(0, Math.floor(seen.left + 1e-6)),
      to = Math.min(bars.length, Math.ceil(seen.right - 1e-6)),
      visible = bars.slice(from, to),
      dx = (R - 7) / seen.span,
      X = (i) => 6 + (i - seen.left + 0.5) * dx;
    study(from, to);
    // 2026-12-28 (Mathieu) : en plein écran, prix et indicateurs se partagent toute la hauteur de l'écran ;
    // ailleurs, le graphique grandit avec l'écran au lieu de rester à 410 px.
    const screenH = window.innerHeight || 800,
      // Place réelle entre les boutons du haut et ceux du bas : rien ne dépasse de l'écran, l'échelle des heures non plus.
      short = screenH <= 500,
      above = wide ? chart.getBoundingClientRect().top + host.scrollTop : 0,
      room = Math.max(200, screenH - (above || (mobile ? 128 : 112)) - (short ? 4 : ($("nav").offsetHeight || 0) + 8) - 23);
    let sub = mobile ? 86 : 102,
      ph;
    if (wide) {
      sub = panels.length ? clamp(Math.floor((room * 0.42) / panels.length), short ? 40 : 56, mobile ? 92 : 120) : 0;
      ph = Math.max(150, room - panels.length * sub);
    } else ph = Math.round(mobile ? Math.min(460, Math.max(300, w * 1.05)) : clamp(screenH * 0.52, 380, 620));
    // Petit graphique de la page (positions, coût…) : sa place est réservée ici, la page le dessine.
    const paneH = settings.pane ? (wide ? clamp(Math.floor(ph * 0.24), 50, 110) : mobile ? 80 : 98) : 0;
    if (wide) ph = Math.max(110, ph - paneH);
    const height = ph + panels.length * sub + paneH + 23;
    let prices = visible.flatMap((r) => [r.h, r.l]).filter(ok),
      lo = prices.length ? min(prices) : 0,
      hi = prices.length ? max(prices) : 1,
      span = hi - lo || hi * 0.002;
    for (let l of over)
      for (let x of l.a.slice(from, to)) if (ok(x) && x > lo - span * 1.45 && x < hi + span * 1.45) prices.push(x);
    for (const x of settings.levels ?? []) if (seen.following && x > lo - span && x < hi + span) prices.push(x);
    const top = settings.tags ? 0.16 : 0.08;
    lo = prices.length ? min(prices) - span * top : 0;
    hi = prices.length ? max(prices) + span * top : 1;
    if (scale) ({ lo, hi } = scale);
    // Deux doigts sur le temps : l'échelle des prix ne bouge pas, sauf pour ne jamais couper une bougie visible.
    else if (gesture?.keep) ({ lo, hi } = { lo: Math.min(lo, gesture.keep.lo), hi: Math.max(hi, gesture.keep.hi) });
    else if (held && auto && held.view === view) ({ lo, hi } = { lo: Math.min(auto.lo, lo), hi: Math.max(auto.hi, hi) });
    auto = { lo, hi };
    let Y = (v) => 5 + ((hi - v) / (hi - lo)) * (ph - 15),
      back = (y) => hi - ((y - 5) * (hi - lo)) / (ph - 15);
    geom = { from, to, w, R, dx, ph, sub, height, X, Y, back, axis, left: seen.left, lo, hi, scales: [], pane: paneH ? { top: height - 23 - paneH, height: paneH } : null };
    const parts = {};
    let s = '<defs><clipPath id="clip"><rect width="' + R + '" height="' + ph + '"/></clipPath></defs>';
    const last = visible.findLast((r) => r.c) ?? visible.at(-1),
      tagged = last.c ? clamp(Y(last.c), 10, ph - 10) : -99;
    for (let n = 0; n <= 5; n++) {
      let y = 15 + ((ph - 33) * n) / 5;
      const label = txt(w - 5, y + 3, fmt(back(y), dec), mut, "end");
      // Illisible sous l'étiquette du dernier prix : caché.
      s += Math.abs(y - tagged) < 14 ? label.replace("<text ", '<text visibility="hidden" ') : label;
    }
    parts.scale = s;
    s = "";
    // Repères UTC : un trait discret et la date à chaque minuit ; sans minuit, la date est au début.
    const first = bars[0].t + (seen.left * step) * 60000,
      end = bars[0].t + seen.right * step * 60000,
      xAt = (t) => 6 + ((t - bars[0].t) / (step * 60000) - seen.left) * dx;
    for (const tick of timeTicks(Math.max(first, bars[from].t), end, dx / (step * 60000), step * 60000)) {
      const x = xAt(tick.at);
      if (tick.midnight) s += '<g data-midnight="' + tick.at + '">' + line(x, 0, x, height - 20, mut, "1 4", 0.8) + "</g>";
      if (tick.label && x < R - 12) s += txt(clamp(x, tick.midnight ? 16 : 4, R - 16), height - 6, tick.label, tick.midnight ? ink : mut, tick.midnight || x > 20 ? "middle" : "start", tick.midnight ? 11 : 10);
    }
    parts.time = s;
    s = '<g clip-path="url(#clip)">';
    for (let z of zones) {
      if (z.j < from || z.i >= to) continue;
      let a = X(Math.max(from, z.i)) - dx / 2,
        b = X(Math.min(to - 1, z.j)) + dx / 2;
      let y = Math.min(Y(z.y), Y(z.z)),
        h = Math.max(1, Math.abs(Y(z.y) - Y(z.z)));
      s += rect(a, y, b - a, h, z.col, z.id === "sessions" ? 0.075 : 0.15);
      if (["ob", "fvg", "zones"].includes(z.id)) s += line(a, y, b, y, z.col, "", 0.55);
    }
    if (summary.profile) {
      let { hist, inc, floor, p } = summary.profile;
      hist.forEach((v, i) => {
        let q = (v / max(hist)) * R * 0.24;
        s += rect(
          R - q,
          Y(floor + (i + 1) * inc),
          q,
          Math.max(1, Y(floor) - Y(floor + inc) - 1),
          i === p ? amber : "#5589f0",
          0.37,
        );
      });
    }
    for (let l of over) {
      s += trace(l.a, Y, l.col, l.style);
      if (l.label && ok(l.a[to - 1])) s += txt(R - 3, Y(l.a[to - 1]) - 3, l.label, l.col, "end");
    }
    let bw = clamp(dx * 0.66, 1, 20);
    if (style === "line") {
      // La ligne s'interrompt sur un trou, et ne relie jamais deux bases différentes.
      let d = "",
        pen = false;
      for (let i = from; i < to; i++) {
        const c = bars[i].c;
        if (!c || bars[i].cut) pen = false;
        if (!c) continue;
        d += (pen ? "L" : "M") + X(i).toFixed(2) + " " + Y(c).toFixed(2);
        if (!pen && !bars[i + 1]?.c) s += dot(X(i), Y(c), 1.8, "#5795ff");
        pen = true;
      }
      s += '<path data-line d="' + d + '" fill="none" stroke="#5795ff" stroke-width="1.9" stroke-linejoin="round"/>';
    }
    const candles = solids("prix");
    for (let i = from; i < to; i++) {
      let r = bars[i],
        x = X(i),
        c = r.c >= r.o ? up : down;
      if (r.cut) s += line(x - dx / 2, 0, x - dx / 2, ph, amber, "5 3", 1) + txt(clamp(x - dx / 2 + 4, 2, R - 90), 12, "nouvelle base 100", amber, "start", 10);
      // Bougie sans valeur : sa place reste vide, et se voit.
      if (settings.gaps && !r.c) s += rect(x - dx / 2, 0, dx, ph, amber, 0.09);
      if (r.c && style !== "line") {
        candles.add(x - 0.5, Y(r.h), 1, Y(r.l) - Y(r.h), c);
        candles.add(x - bw / 2, Math.min(Y(r.c), Y(r.o)), bw, Math.max(1, Math.abs(Y(r.c) - Y(r.o))), c, r.approx ? 0.6 : 1);
      }
      if (r.gaps.length) candles.add(x - bw / 2, ph - 4, bw, 2.4, amber);
    }
    s += candles.out();
    let prevLabel = -50;
    for (let m of marks) {
      if (m.i < from || m.i >= to) continue;
      let x = X(m.i),
        y = Y(m.y);
      if (m.extra) {
        s += dot(x, y, m.extra, m.col, 0.5);
        continue;
      }
      if (x - prevLabel < 24 && m.id !== "alpha") {
        s += dot(x, y, 2, m.col);
        continue;
      }
      prevLabel = x;
      let ty = clamp(y + (m.y === bars[m.i].h ? -6 : 14), 11, ph - 6);
      s += txt(clamp(x, 18, R - 18), ty, m.label, m.col, "middle", 9);
    }
    if (settings.tags)
      for (const t of placeTags(
        visible.flatMap((r, k) => (r.c ? [{ x: X(from + k), top: Y(r.h), bottom: Y(r.l), up: r.c >= r.o, text: r.tag ?? "", size: r.tag ? r.h - r.l : -1 }] : [])),
        { width: R, height: ph },
        mobile ? 7 : 12,
      ))
        if (t.text) s += '<g data-tag="' + t.text + '">' + rect(t.x, t.y, t.w, t.h, dark ? "#dfe8f7" : "#1f3350") + txt(t.x + t.w / 2, t.y + 12.5, t.text, dark ? "#1f3350" : "#ffd28a", "middle", 11.5) + "</g>";
    s += "</g>";
    if (!visible.some((r) => r.c && Y(r.l) > 0 && Y(r.h) < ph)) s += txt(R / 2, ph / 2, visible.some((r) => r.c) ? "Prix hors de la vue · double appui pour recentrer" : "Aucun prix sur cette période", mut, "middle", 12);
    if (last.c && Y(last.c) >= 0 && Y(last.c) <= ph) {
      let y = tagged,
        c = last.c >= last.o ? up : down;
      s +=
        line(0, y, R, y, c, "3 4", 0.7) +
        rect(R, y - 8, axis, 16, c) +
        txt(w - 4, y + 3, fmt(last.c, dec), dark ? "white" : "#090b13", "end");
    }
    parts.plot = s;
    s = parts.names = "";
    panels.forEach((p, j) => {
      let top = ph + j * sub,
        bottom = top + sub - 6;
      let vals = [...p.lines.map((l) => l[0]), p.hist || [], p.part || [], p.single || []].flatMap((a) => a.slice(from, to)).filter(ok),
        all = vals.concat(p.base);
      let a = all.length ? min(all) : 0,
        b = all.length ? max(all) : 1;
      if (a === b) {
        b += 0.01;
        a -= 0.01;
      }
      const Z = (x) => bottom - ((bottom - top - 23) * (x - a)) / (b - a);
      geom.scales.push({ top, bottom, Z, back: (y) => a + ((bottom - y) * (b - a)) / (bottom - top - 23) });
      // 2026-12-28 (Mathieu) : chaque indicateur du bas a sa bande teintée et son nom dans sa couleur,
      // séparée de la voisine par un espace, sans ligne horizontale ni verticale.
      const tint = paneTint(p),
        name = nameOf(p.id),
        chip = Math.round(name.length * 6.4 + 16);
      parts.names +=
        rect(0, top + 3, w, sub - 5, tint, dark ? 0.1 : 0.07) +
        rect(0, top + 3, 3, sub - 5, tint, 0.85) +
        rect(8, top + 6, chip, 17, tint, dark ? 0.28 : 0.18) +
        txt(16, top + 18, name, tint, "start", 11).replace("<text ", '<text font-weight="700" ');
      if (p.kind === "stack") {
        const stack = solids(p.id);
        for (let i = from; i < to; i++) {
          const r = bars[i],
            total = r.up + r.down + r.flat + r.unknown;
          let y = top + 26;
          const full = bottom - y;
          if (total) for (const [n, c, o] of [[r.up, up, 0.9], [r.flat, mut, 0.7], [r.unknown, amber, 0.35], [r.down, down, 0.9]]) if (n) { stack.add(X(i) - bw / 2, y, bw, (full * n) / total, c, o); y += (full * n) / total; }
        }
        s += stack.out();
        return;
      }
      if (!vals.length) {
        s += txt(8, top + sub * 0.66, "Données insuffisantes", amber);
        return;
      }
      let lab = (x) => (Math.abs(x) < 1 && x !== 0 ? fmt(x, Math.min(dec + 1, 7)) : abbr(x));
      parts.names += txt(w - 4, top + 26, lab(b), mut, "end") + txt(w - 4, bottom, lab(a), mut, "end");
      const columns = solids(p.id);
      for (let i = from; i < to; i++) {
        let whole = ok(p.hist?.[i]),
          v = whole ? p.hist[i] : p.part?.[i],
          x = X(i),
          r = bars[i];
        if (ok(v) && v) {
          let c = p.kind === "vol" ? (r.c >= r.o ? up : down) : p.kind === "count" ? "#5285ed" : v > 0 ? up : down;
          columns.add(x - bw / 2, Math.min(Z(v), Z(0)), bw, Math.abs(Z(v) - Z(0)), c, p.kind === "vol" ? (whole ? 0.55 : 0.28) : whole ? 0.9 : 0.42);
        }
        if (!ok(v) && ok(p.single?.[i]) && p.single[i]) columns.add(x - bw / 2, Math.min(Z(p.single[i]), Z(0)), bw, Math.abs(Z(p.single[i]) - Z(0)), mut, 0.5);
      }
      s += columns.out();
      if (p.id === "ttm") for (let i = from; i < to; i++) if (summary.squeeze[i]) s += dot(X(i), Z(0), 1.8, amber);
      for (let [a, c] of p.lines) s += trace(a, Z, c);
    });
    parts.panels = s;
    draw(w, height, parts);
    say("range", spanText(bars[from].t, bars[to - 1].t + step * 60000));
    settings.onView?.({ left: seen.left, span: seen.span, from, to, slot: dx, plot: R, width: w, price: ph, height, high: hi, low: lo, pane: geom.pane, following: seen.following, first: bars[0].t, step: step * 60000 });
    remember();
    inspect();
  }
  /** Boutons, styles et légende : refaits quand un réglage change, jamais pendant un geste. */
  function chrome() {
    const shown = [...active].filter(usable),
      on = shown.length + extras.filter((x) => x.on).length;
    $("tf").innerHTML =
      steps.map((k) => '<button aria-pressed="' + (k === step) + '" data-step="' + k + '">' + (k >= 60 ? k / 60 + " h" : k + " min") + "</button>").join("") +
      (settings.styles?.length > 1
        ? '<select id="kind" aria-label="Style du graphique">' + STYLES.filter(([k]) => settings.styles.includes(k)).map(([k, n]) => '<option value="' + k + '"' + (k === style ? " selected" : "") + ">" + n + "</option>").join("") + "</select>"
        : "") +
      '<button id="open" class="chosen">ƒx Indicateurs · ' + on + "</button>";
    $("legend").innerHTML = shown
      .map((id) => {
        const l = over.find((l) => l.id === id);
        return (
          '<button data-remove="' +
          id +
          '" aria-label="Retirer ' +
          nameOf(id) +
          '"><i class="dot" style="background:' +
          (l?.col || "#6194ee") +
          '"></i>' +
          nameOf(id) +
          " ×</button>"
        );
      })
      .join("");
  }
  function remember() {
    if (settings.memory && bars.length)
      kept.set(settings.memory, { span: view.span, rightT: view.right === null ? null : bars[0].t + view.right * step * 60000, scale, keep: held && !scale ? auto : null, sel: sel === null ? null : bars[sel].t });
  }
  /** Dernière bougie visible qui a une valeur : celle qu'on lit quand rien n'est choisi. */
  const resting = () => {
    let i = geom.to - 1;
    while (i > geom.from && (bars[i].pending || (settings.gaps && !bars[i].c))) i--;
    return i;
  };
  function inspect() {
    if (!geom.to || !bars.length) return;
    const { from, to, w, R, dx, ph, sub, height, X, Y, back, axis, scales } = geom,
      i = sel ?? resting(),
      r = bars[i],
      x = X(i),
      price = r.c,
      [mut, grid, up, down, ink, soft, amber] = palette();
    let s = "",
      y = clamp(cursorY ?? (price ? Y(price) : ph / 2), 0, height - 23);
    if (sel !== null && sel >= from && sel < to) {
      let panel = Math.floor((y - ph) / sub),
        v = y < ph ? fmt(back(y), dec) : abbr(scales[panel]?.back(y));
      let t = fullDate(r.t),
        tag = dark ? "#27344c" : "#edf1f5",
        fg = dark ? "white" : "#090b13";
      s +=
        line(x, 0, x, height - 22, mut, "2 3") +
        line(0, y, R, y, mut, "2 3") +
        dot(x, y, 2.7, ink) +
        rect(R, clamp(y - 9, 0, height - 42), axis, 18, tag) +
        txt(w - 4, clamp(y - 9, 0, height - 42) + 12, v, fg, "end") +
        rect(clamp(x - 54, 0, R - 108), height - 21, 108, 20, tag) +
        txt(clamp(x, 54, R - 54), height - 7, t, fg, "middle");
    }
    panels.forEach((p, j) => {
      let top = ph + j * sub,
        vals = p.hist ? [p.hist[i]] : p.lines.map((l) => l[0][i]),
        value = vals
          .map((v) => (ok(v) && v !== 0 && Math.abs(v) < 1 ? fmt(v, Math.min(dec + 1, 7)) : abbr(v)))
          .join("  ");
      if (p.kind === "stack") value = r.up + " ↑  " + r.down + " ↓" + (r.flat ? "  " + r.flat + " =" : "") + (r.unknown ? "  " + r.unknown + " ?" : "");
      if (!ok(p.hist?.[i]) && ok(p.part?.[i]))
        value = p.id === "vol" ? "≥ " + abbr(p.part[i]) : abbr(p.part[i]) + " lu";
      else if (!ok(p.hist?.[i]) && ok(p.single?.[i])) value = abbr(p.single[i]) + " · " + (VENUE_LABEL[ref] ?? ref) + " seul";
      s += txt(w - 5, top + 14, value, ink, "end");
    });
    put("overlay", s && svg(w, height, s));
    settings.onCursor?.({ at: r.t, picked: sel !== null, price: sel !== null && cursorY !== null && cursorY >= 0 && cursorY <= ph ? back(cursorY) : null });
    let change = r.o ? (r.c / r.o - 1) * 100 : null;
    say("price", fmt(price, dec));
    $("diff").className = tone(change);
    say("diff", change == null ? "—" : sign(change, 3) + " %");
    $("inspectTrades").hidden = !r.hasTrades || !callbacks.onTrades;
    say("ref", settings.label ?? (r.approx ? "Prix partiel · " : "Prix · ") + ref);
    put(
      "ohlc",
      ["O", "H", "B", "C"].map((k, j) => "<span>" + k + " <b>" + fmt([r.o, r.h, r.l, r.c][j], dec) + "</b></span>").join(""),
    );
    // Bloc masqué par la page (Market Pulse, Dérivés) : rien à calculer.
    if (settings.sum === false) return;
    $("when").textContent = spanText(r.t, r.t + step * 60000);
    $("status").textContent = r.pending
      ? "En cours"
      : r.archive
        ? "Prix seuls"
        : r.gaps.length
          ? "Flux partiel"
          : src === "ALL"
            ? "Flux agrégé"
            : src;
    $("status").className = r.archive || r.gaps.length ? "gold" : "note";
    // Un volume troué est un minimum ; un delta troué n'est que celui des transactions lues.
    const part = r.partial,
      flow = part ?? r;
    let share = flow.v ? (100 * flow.a) / flow.v : null;
    $("metrics").innerHTML = [
      !part && !ok(r.v) && ok(r.pv)
        ? ["Volume " + (VENUE_LABEL[ref] ?? ref) + " seul", abbr(r.pv)]
        : ["Volume", (part ? "≥ " : "") + abbr(flow.v)],
      [part ? "Delta lu" : "Delta", abbr(flow.d), tone(flow.d)],
      [part ? "Delta norm. lu" : "Delta norm.", share == null ? "—" : sign(share * 2 - 100, 1) + " %", tone(flow.d)],
    ]
      .map(([n, v, c]) => "<div><small>" + n + '</small><b class="' + (c || "") + '">' + v + "</b></div>")
      .join("");
    const late = "Flux incomplet · " + r.gaps.map((k) => VENUE_LABEL[k] ?? k).join(", ");
    $("bias").innerHTML =
      share == null
        ? r.pending
          ? "Flux disponible après clôture."
          : r.archive
            ? "Flux indisponible sur cet intervalle."
            : r.gaps.length
              ? late
              : "Aucun volume observé."
        : '<div class="row"><span class="up">Achats ' +
          fmt(share, 1) +
          ' %</span><span class="down">Ventes ' +
          fmt(100 - share, 1) +
          ' %</span></div><div class="pct"><span style="width:' +
          share +
          '%"></span></div>' +
          (part ? "<small>" + late + "</small>" : "");
    let note = [];
    if (bars.slice(from, to).some((b) => b.gaps.length)) note.push("Trait doré et barres pâles = lecture incomplète");
    if (usable("cvd")) note.push("CVD réinitialisé après un trou");
    if (usable("vol") && bars.slice(from, to).some((b) => !ok(b.v) && ok(b.pv)))
      note.push("Barres grises = volume de " + (VENUE_LABEL[ref] ?? ref) + " seul, avant les transactions lues (sans delta)");
    if (usable("vp") || usable("zones") || usable("vwap"))
      note.push("Profil / VWAP estimés sur les flux couverts");
    let missing = [...active].filter(usable).filter(
      (id) =>
        !["sr", "ob", "alpha", "sessions", "bos", "sweep", "div", "big", "fvg", "zones", "vp"].includes(id) &&
        !panels.some((p) => p.id === id) &&
        !over.some((l) => l.id === id && l.a.slice(from, to).some(ok)),
    );
    if (missing.length) note.push("Historique insuffisant · " + missing.map(nameOf).join(", "));
    if (usable("alpha")) {
      note.push("Alpha CAT · simulation historique");
      let a = summary.alpha;
      if (a && i >= a.i)
        note.push(
          "E " +
            fmt(a.p, dec) +
            " / SL " +
            fmt(a.p - a.d * a.risk, dec) +
            " / TP1 " +
            fmt(a.p + a.d * a.risk, dec) +
            " / TP2 " +
            fmt(a.p + 2 * a.d * a.risk, dec),
        );
    }
    if (!cross) note.push("Défilement actif. Touche ⌖ pour réactiver la croix.");
    if (usable("sessions") && !zones.some((z) => z.id === "sessions")) note.push("Hors sessions configurées");
    if (!r.pending && !r.archive && usable("vol") && !ok(panels.find((p) => p.id === "vol").lines[0][0][i]))
      note.push("MA20 en attente de 20 volumes consécutifs");
    if (usable("big") && r.big) note.push("Plus grand groupe observé · " + abbr(r.big[1]) + " USDT");
    $("tip").textContent = note.join(" · ");
  }
  /** Zoom du clavier et de la molette ; `ratio` : place du point fixe, de gauche à droite. */
  function zoom(factor, ratio = 0.5) {
    view = widened(view, factor, ratio, 0, bars.length);
    render();
  }
  function recentre() {
    view = { span: 48, right: null };
    scale = auto = held = null;
    sel = null;
    cursorY = null;
    render();
  }
  function show() {
    cat = 0;
    $("search").value = "";
    list();
    $("library").showModal();
    $("cards").scrollTop = 0;
  }
  function list() {
    let str = (x) =>
      x
        .normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "")
        .toLowerCase();
    let filter = str($("search").value.trim()),
      before = $("cards").scrollTop;
    $("categories").innerHTML = groups
      .map(
        (g, i) =>
          '<button data-cat="' +
          i +
          '" aria-pressed="' +
          (i === cat) +
          '">' +
          g +
          (i === 0 ? " (" + catalog.length + ")" : "") +
          "</button>",
      )
      .join("");
    const extra = cat === 0 && !filter && extras.length
      ? "<h3>" + (settings.extrasTitle ?? "Sur ce graphique") + "</h3>" + extras.map((x) => '<button class="item" data-extra="' + x.id + '" aria-pressed="' + x.on + '"><span><b>' + x.title + "</b>" + (x.description ? "<small>" + x.description + "</small>" : "") + "</span><em>" + (x.on ? "✓" : "") + "</em></button>").join("") + "<h3>Catalogue</h3>"
      : "";
    $("cards").innerHTML = extra + (
      catalog
        .map(([id, title, description], j) => {
          let group = j < 8 ? 1 : j < 15 ? 2 : j < 27 || j === 39 || j === 40 ? 3 : j < 41 ? 4 : 5;
          if (
            (cat !== 0 && (cat === 6 ? !active.has(id) : cat !== group)) ||
            !str([id, title, description].join(" ")).includes(filter)
          )
            return "";
          const why = blocked(id);
          return (
            '<button class="item"' + (why ? " disabled" : "") + ' aria-pressed="' +
            usable(id) +
            '" data-id="' +
            id +
            '"><span><b><i class="dot" style="background:' +
            ["", "#5596ee", "#13b493", "#ac7eff", "#e79739", "#e94d73"][group] +
            '"></i>' +
            title +
            "</b><small>" +
            description +
            (j >= 31 ? " · Ajout CAT" : "") +
            "</small>" + (why ? '<small class="why">' + why + "</small>" : "") + "</span><em>" +
            (usable(id) ? "✓" : "") +
            "</em></button>"
          );
        })
        .join("") || '<p class="note">Aucun indicateur dans cette sélection.</p>');
    $("cards").scrollTop = before;
    const n = [...active].filter(usable).length + extras.filter((x) => x.on).length;
    $("count").textContent = n + " actif" + (n === 1 ? "" : "s");
  }
  function toggle(id) {
    if (active.has(id)) active.delete(id);
    else active.add(id);
    changed();
  }
  function changed() {
    settings.onActive?.([...active]);
    render();
    chrome();
  }
  $("venue").innerHTML =
    '<option value="ALL">Tous les exchanges</option>' + VENUES.map((k) => '<option value="' + k + '">' + VENUE_LABEL[k] + "</option>").join("");
  $("presets").innerHTML = templates.map(([n], i) => '<button data-preset="' + i + '">' + n + "</button>").join("");
  $("venue").onchange = (e) => {
    callbacks.onSource(e.target.value);
  };
  $("inspectTrades").onclick = () => {
    const r = bars[sel ?? resting()];
    if (r?.hasTrades) callbacks.onTrades(r.t, step * 60000);
  };
  $("tf").onclick = (e) => {
    if (e.target.id === "open") show();
    else if (e.target.dataset.step)
      callbacks.onInterval(STEP_KEY[e.target.dataset.step]);
  };
  $("tf").onchange = (e) => {
    if (e.target.id === "kind") settings.onStyle?.(e.target.value);
  };
  $("cards").onclick = (e) => {
    const extra = e.target.closest("[data-extra]")?.dataset.extra;
    if (extra) return settings.onExtra?.(extra);
    let id = e.target.closest("[data-id]")?.dataset.id;
    if (id) {
      toggle(id);
      list();
    }
  };
  $("presets").onclick = (e) => {
    let n = e.target.dataset.preset;
    if (n != null) {
      active = new Set(templates[n][1].split(" "));
      cat = 6;
      $("search").value = "";
      changed();
      list();
    }
  };
  $("categories").onclick = (e) => {
    if (e.target.dataset.cat != null) {
      cat = +e.target.dataset.cat;
      list();
      $("cards").scrollTop = 0;
    }
  };
  $("legend").onclick = (e) => {
    let id = e.target.closest("button")?.dataset.remove;
    if (id) toggle(id);
  };
  $("search").oninput = () => {
    list();
    $("cards").scrollTop = 0;
  };
  $("clear").onclick = () => {
    active.clear();
    cat = 0;
    changed();
    list();
  };
  $("close").onclick = $("done").onclick = () => $("library").close();
  // 2026-12-28 (Mathieu) : le bouton met le graphique en vrai plein écran, comme un poste d'observation.
  // Sans l'API du navigateur, le graphique couvre quand même toute la fenêtre. Retour, Échap ou le même bouton en sortent.
  let entered = false;
  const setWide = (on) => {
    wide = on;
    host.classList.toggle("wide", on);
    $("wide").setAttribute("aria-pressed", String(on));
    $("wide").setAttribute("aria-label", on ? "Quitter le plein écran" : "Plein écran");
    $("wide").textContent = on ? "✕" : "⛶";
    settings.onWide?.(on);
    render();
  };
  const leaveWide = () => {
    if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => undefined);
    entered = false;
    setWide(false);
  };
  $("wide").onclick = () => {
    if (wide) return leaveWide();
    setWide(true);
    host.scrollTop = 0;
    host.requestFullscreen?.({ navigationUI: "hide" })?.then(() => {
      entered = true;
      screen.orientation?.lock?.("landscape").catch(() => undefined);
    }).catch(() => undefined);
  };
  const onFullscreen = () => {
    if (document.fullscreenElement) render();
    else if (entered && wide) {
      entered = false;
      setWide(false);
    }
  };
  const onEscape = (e) => {
    if (e.key === "Escape" && wide && !document.fullscreenElement) leaveWide();
  };
  document.addEventListener("fullscreenchange", onFullscreen);
  document.addEventListener("keydown", onEscape);
  // Un doigt glisse dans le temps. Deux doigts élargissent les bougies ou étirent les prix, autour du point visé, et
  // rien ne bouge au relâchement. Appui : lit une bougie. Appui long : promène la croix. Double appui : recentre.
  const TAP = 7,
    HOLD_MS = 380,
    TWICE_MS = 320;
  const fingers = new Map();
  let gesture = null,
    held = null,
    tapped = null,
    frame = 0;
  const chart = $("chart");
  $("touch").onclick = () => {
    cross = !cross;
    chart.classList.toggle("scroll", !cross);
    $("touch").setAttribute("aria-pressed", String(cross));
    $("touch").textContent = cross ? "⌖" : "↕";
    drop();
    sel = null;
    cursorY = null;
    inspect();
  };
  /** Un dessin par image au plus : les mouvements du doigt arrivent plus vite que l'écran ne se rafraîchit. */
  function paint() {
    if (frame || typeof requestAnimationFrame !== "function") return frame || render();
    frame = requestAnimationFrame(() => {
      frame = 0;
      render();
    });
  }
  const flush = () => {
    if (!frame) return;
    cancelAnimationFrame(frame);
    frame = 0;
    render();
  };
  /** Geste interrompu (rotation, onglet quitté, appel) : la vue reste où elle est. */
  function drop() {
    clearTimeout(gesture?.timer);
    fingers.clear();
    gesture = null;
    flush();
  }
  function locate(e) {
    if (!geom.to || !bars.length) return;
    let b = chart.getBoundingClientRect(),
      x = e.clientX - b.left;
    cursorY = e.clientY - b.top;
    sel = clamp(Math.floor(geom.left + (x - 6) / geom.dx), geom.from, geom.to - 1);
    remember();
    inspect();
  }
  const ratioAt = (clientX) =>
    clamp((clientX - chart.getBoundingClientRect().left - 6) / Math.max(1, (geom.R || 1) - 7), 0, 1);
  const box = () => chart.getBoundingClientRect();
  function begin(e, moved = false) {
    clearTimeout(gesture?.timer);
    const two = [...fingers.values()];
    if (!two.length) return void (gesture = null);
    const x = two.reduce((sum, p) => sum + p[0], 0) / two.length,
      y = two.reduce((sum, p) => sum + p[1], 0) / two.length;
    gesture = {
      x,
      y,
      view: settle(view, bars.length).following ? { ...view, right: null } : view,
      range: auto,
      axis: null,
      dx: two.length > 1 ? Math.abs(two[0][0] - two[1][0]) : 0,
      dy: two.length > 1 ? Math.abs(two[0][1] - two[1][1]) : 0,
      ratio: ratioAt(x),
      at: clamp((y - box().top - 5) / Math.max(1, (geom.ph || 16) - 15), 0, 1),
      moved: moved || two.length > 1,
      pan: false,
      aim: false,
      timer: null,
    };
    if (two.length === 1 && !moved && e && e.pointerType !== "mouse")
      gesture.timer = setTimeout(() => {
        if (gesture && !gesture.moved) {
          gesture.aim = true;
          locate(e);
        }
      }, HOLD_MS);
  }
  chart.onpointerdown = (e) => {
    if (!cross || e.button || fingers.size > 1) return;
    chart.setPointerCapture?.(e.pointerId);
    fingers.set(e.pointerId, [e.clientX, e.clientY]);
    begin(e);
  };
  chart.onpointermove = (e) => {
    if (!cross) return;
    if (!fingers.has(e.pointerId)) {
      if (e.pointerType === "mouse" && !fingers.size) locate(e);
      return;
    }
    fingers.set(e.pointerId, [e.clientX, e.clientY]);
    const from = gesture;
    if (!from || !geom.to) return;
    const two = [...fingers.values()];
    if (two.length > 1) {
      const now = { dx: Math.abs(two[0][0] - two[1][0]), dy: Math.abs(two[0][1] - two[1][1]) };
      from.axis ??= pinchAxis(from, now);
      if (!from.axis) return;
      if (from.axis !== "price") {
        const factor = spreadRatio(from.dx, now.dx),
          next = settle(widened(from.view, factor, from.ratio, 0, bars.length), bars.length),
          slide = ((two[0][0] + two[1][0]) / 2 - from.x) / Math.max(1, ((geom.R || 1) - 7) / next.span);
        view = widened(from.view, factor, from.ratio, slide, bars.length);
        from.keep = from.range;
      }
      if (from.axis !== "time") {
        const slide = ((two[0][1] + two[1][1]) / 2 - from.y) / Math.max(1, geom.ph - 15),
          next = squeezed(from.range, spreadRatio(from.dy, now.dy), from.at),
          shift = slide * (next.hi - next.lo);
        scale = { lo: next.lo + shift, hi: next.hi + shift };
      }
      return paint();
    }
    if (from.aim) return locate(e);
    const far = e.clientX - from.x;
    if (!from.pan) {
      if (Math.max(Math.abs(far), Math.abs(e.clientY - from.y)) <= TAP) return;
      from.pan = from.moved = true;
      clearTimeout(from.timer);
    }
    held = null;
    view = panned(from.view, far / Math.max(1, geom.dx), bars.length);
    paint();
  };
  chart.onpointerup = chart.onpointercancel = (e) => {
    if (!fingers.delete(e.pointerId)) return;
    const from = gesture;
    clearTimeout(from?.timer);
    flush();
    // Un doigt levé sur deux : l'autre ne déplace rien avant un vrai mouvement. L'échelle atteinte est gardée.
    if (from?.keep) {
      held = { view };
      remember();
    }
    begin(null, true);
    if (e.type !== "pointerup" || !from || from.moved || from.aim) return;
    const twice = tapped && e.timeStamp - tapped.at < TWICE_MS && Math.hypot(e.clientX - tapped.x, e.clientY - tapped.y) < 32;
    if (twice) {
      tapped = null;
      return recentre();
    }
    tapped = { at: e.timeStamp, x: e.clientX, y: e.clientY };
    if (e.pointerType === "mouse") return settings.pick ? locate(e) : undefined;
    // Appui : pose la croix, ou la retire si elle est déjà sur cette bougie.
    const before = sel;
    locate(e);
    if (before !== null && before === sel) {
      sel = null;
      cursorY = null;
      remember();
      inspect();
    }
  };
  chart.onwheel = (e) => {
    if (e.ctrlKey || e.metaKey) {
      e.preventDefault();
      zoom(e.deltaY > 0 ? 0.83 : 1.2, ratioAt(e.clientX));
    }
  };
  chart.onkeydown = (e) => {
    if (!geom.to) return;
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      sel = clamp((sel ?? geom.to - 1) + (e.key === "ArrowLeft" ? -1 : 1), 0, bars.length - 1);
      cursorY = null;
      const seen = settle(view, bars.length);
      if (sel < seen.left) view = panned(view, seen.left - sel, bars.length);
      else if (sel + 1 > seen.right) view = panned(view, seen.right - sel - 1, bars.length);
      render();
    } else if (e.shiftKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      scale = squeezed(auto, e.key === "ArrowUp" ? 1.25 : 0.8, 0.5);
      render();
    } else if (e.key === "+" || e.key === "-") zoom(e.key === "+" ? 1.35 : 0.74, 1);
    else if (e.key === "End") recentre();
    else if (e.key === "Escape" && sel !== null) {
      sel = null;
      inspect();
    } else return;
    e.preventDefault();
  };
  const onHidden = () => document.visibilityState === "hidden" && drop();
  document.addEventListener("visibilitychange", onHidden);
  const onResize = () => {
    drop();
    render();
  };

  function syncTheme() {
    dark = document.documentElement.dataset.theme === "dark";
    host.classList.toggle("dark", dark);
    render();
  }
  const observer = new MutationObserver(syncTheme);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  window.addEventListener("resize", onResize);
  const sized = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => chart.clientWidth && Math.abs(chart.clientWidth - (geom.w || 0)) > 1 && onResize());
  sized?.observe(chart);
  syncTheme();
  return {
    update(data, props) {
      callbacks = props;
      const first = !previous,
        before = [style, steps.join(), extras.map((x) => x.id + x.on).join(), settings.pane, settings.levels?.join(), settings.why, settings.fixed?.join()].join("|");
      settings = props.chart ?? {};
      if (first) active = new Set(settings.active ?? ["ema20", "ema50", "vol", "delta"]);
      blocked = settings.blocked ?? (() => null);
      style = settings.style ?? "candles";
      steps = settings.steps ?? [1, 5, 15, 60];
      extras = settings.extras ?? [];
      host.classList.toggle("stage", style === "footprint" || style === "imbalance");
      host.classList.toggle("nosum", settings.sum === false);
      host.classList.toggle("noq", settings.head === false);
      host.classList.toggle("noohlc", settings.ohlc === false);
      host.classList.toggle("novenue", settings.venue === false);
      const after = [style, steps.join(), extras.map((x) => x.id + x.on).join(), settings.pane, settings.levels?.join(), settings.why, settings.fixed?.join()].join("|");
      if (previous === data) {
        if (before !== after) {
          version++;
          render();
          chrome();
          if ($("library").open) list();
        }
        return;
      }
      // Autre durée, autre exchange ou nouvelles bougies : le même instant reste à l'écran.
      const saved = first ? kept.get(settings.memory) : null,
        pin = saved ? saved.sel : sel === null ? null : bars[sel]?.t,
        oldStep = step,
        seen = settle(view, bars.length),
        rightT = saved ? saved.rightT : first || seen.following || !bars.length ? null : bars[0].t + seen.right * oldStep * 60000,
        moved = first || data.step !== step || data.source !== src || data.reference !== ref;
      if (saved) {
        ({ span: view.span, scale } = saved);
        if (saved.keep) ((auto = saved.keep), (held = { view }));
      }
      else if (moved) scale = held = null;
      bars = data.bars;
      step = data.step;
      src = data.source;
      ref = data.reference;
      previous = data;
      version++;
      $("venue").value = src;
      view = { span: view.span, right: rightT === null || !bars.length ? null : (rightT - bars[0].t) / (step * 60000) };
      if (held) held = { view };
      const at = first && settings.at != null ? settings.at : pin;
      if (at != null) {
        const i = edge(at);
        sel = i < 0 ? null : i;
        // L'instant demandé est montré, au deux tiers de l'écran s'il n'y est pas déjà.
        const now = settle(view, bars.length);
        if (sel !== null && (sel < now.left || sel >= now.right) && (moved || first)) view = { span: now.span, right: sel + now.span / 3 };
      }
      const price = bars.findLast((r) => r.c)?.c ?? 1;
      dec =
        settings.decimals ?? (price < 0.0001 ? 10 : price < 0.01 ? 8 : price < 0.1 ? 6 : price < 1 ? 5 : price < 10 ? 4 : price < 100 ? 3 : 2);
      render();
      chrome();
      if (first) settings.ready?.();
    },
    dispose() {
      observer.disconnect();
      clearTimeout(gesture?.timer);
      if (frame) cancelAnimationFrame(frame);
      sized?.disconnect();
      window.removeEventListener("resize", onResize);
      document.removeEventListener("visibilitychange", onHidden);
      document.removeEventListener("fullscreenchange", onFullscreen);
      document.removeEventListener("keydown", onEscape);
      if (wide && document.fullscreenElement) document.exitFullscreen?.().catch(() => undefined);
      root.replaceChildren();
    },
  };
}
