// Horloges de séance de l'en-tête. Présentation seule : horaires publiés par les bourses, convertis avec l'horloge et
// la base de fuseaux de l'appareil. Aucun appel réseau, aucune lecture d'état réel, aucun effet sur la machine.
export type ExchangeId = "new-york" | "londres" | "chine" | "toronto" | "paris" | "mexico" | "tokyo" | "hong-kong";
type Hours = readonly (readonly [string, string])[];
export interface Exchange {
  id: ExchangeId;
  city: string;
  venue: string;
  zone: string;
  /** Fuseau dans lequel les horaires sont fixes, s'il diffère de celui de la ville. */
  hoursZone?: string;
  hours: Hours;
  /** Jours de semaine fermés, date locale de la bourse. */
  closed: readonly string[];
  /** Séances écourtées : date locale → heure de fermeture. */
  early: Readonly<Record<string, string>>;
  /** Dernier jour couvert par le calendrier recopié ; au-delà, seuls les week-ends sont connus. */
  through: string;
}

const days = (text: string) => text.trim().split(/\s+/);
const at = (close: string, text: string) => Object.fromEntries(days(text).map((day) => [day, close]));

// Calendriers relevés le 2026-12-25 sur les pages officielles citées. À prolonger avant chaque date `through`.
export const EXCHANGES: Record<ExchangeId, Exchange> = {
  // https://www.nyse.com/trade/hours-calendars
  "new-york": {
    id: "new-york", city: "New York", venue: "NYSE", zone: "America/New_York", hours: [["09:30", "16:00"]],
    closed: days(`2026-12-25 2027-01-01 2027-01-18 2027-02-15 2027-03-26 2027-05-31 2027-06-18 2027-07-05 2027-09-06
      2027-11-25 2027-12-24 2028-01-17 2028-02-21 2028-04-14 2028-05-29 2028-06-19 2028-07-04 2028-09-04 2028-11-23 2028-12-25`),
    early: at("13:00", "2026-12-24 2027-11-26 2028-07-03 2028-11-24"), through: "2028-12-31",
  },
  // https://www.londonstockexchange.com/equities-trading/business-days
  londres: {
    id: "londres", city: "Londres", venue: "London Stock Exchange", zone: "Europe/London", hours: [["08:00", "16:30"]],
    closed: days(`2026-12-25 2026-12-28 2027-01-01 2027-03-26 2027-03-29 2027-05-03 2027-05-31 2027-08-30 2027-12-27 2027-12-28
      2028-01-03 2028-04-14 2028-04-17 2028-05-01 2028-05-29 2028-08-28 2028-12-25 2028-12-26`),
    early: at("12:30", "2026-12-24 2026-12-31 2027-12-24 2027-12-31 2028-12-22 2028-12-29"), through: "2028-12-31",
  },
  // https://www.sse.com.cn/disclosure/dealinstruc/closed/ (le calendrier 2028 paraîtra fin 2027)
  chine: {
    id: "chine", city: "Shanghai", venue: "Bourse de Shanghai", zone: "Asia/Shanghai", hours: [["09:30", "11:30"], ["13:00", "15:00"]],
    closed: days(`2027-01-01 2027-02-05 2027-02-08 2027-02-09 2027-02-10 2027-02-11 2027-02-12 2027-04-05 2027-05-03 2027-05-04
      2027-05-05 2027-06-09 2027-09-15 2027-10-01 2027-10-04 2027-10-05 2027-10-06 2027-10-07`),
    early: {}, through: "2027-12-31",
  },
  // https://tsx.com/en/trading/calendars-and-trading-hours/calendar
  toronto: {
    id: "toronto", city: "Toronto", venue: "TSX", zone: "America/Toronto", hours: [["09:30", "16:00"]],
    closed: days(`2026-12-25 2026-12-28 2027-01-01 2027-02-15 2027-03-26 2027-05-24 2027-07-01 2027-08-02 2027-09-06 2027-10-11
      2027-12-27 2027-12-28`),
    early: at("13:00", "2026-12-24 2027-12-24"), through: "2027-12-31",
  },
  // https://live.euronext.com/en/resources/trading-hours-holidays
  paris: {
    id: "paris", city: "Paris", venue: "Euronext Paris", zone: "Europe/Paris", hours: [["09:00", "17:30"]],
    closed: days("2026-12-25 2027-01-01 2027-03-26 2027-03-29"),
    early: at("14:05", "2026-12-24 2026-12-31 2027-12-24 2027-12-31"), through: "2027-12-31",
  },
  // https://bmv.com.mx/es/grupo-bmv/calendario-de-dias-festivos
  // Mexico n'a plus d'heure d'été, mais la BMV suit New York : 07:30 à 14:00 l'été, 08:30 à 15:00 l'hiver.
  mexico: {
    id: "mexico", city: "Mexico", venue: "Bourse mexicaine (BMV)", zone: "America/Mexico_City", hoursZone: "America/New_York",
    hours: [["09:30", "16:00"]],
    closed: days("2026-12-25 2027-01-01 2027-02-01 2027-03-15 2027-03-25 2027-03-26 2027-09-16 2027-11-02 2027-11-15"),
    early: {}, through: "2027-12-31",
  },
  // https://www.jpx.co.jp/english/corporate/about-jpx/calendar/index.html
  tokyo: {
    id: "tokyo", city: "Tokyo", venue: "Bourse de Tokyo", zone: "Asia/Tokyo", hours: [["09:00", "11:30"], ["12:30", "15:30"]],
    closed: days(`2026-12-31 2027-01-01 2027-01-11 2027-02-11 2027-02-23 2027-03-22 2027-04-29 2027-05-03 2027-05-04 2027-05-05
      2027-07-19 2027-08-11 2027-09-20 2027-09-23 2027-10-11 2027-11-03 2027-11-23 2027-12-31`),
    early: {}, through: "2027-12-31",
  },
  // HKEX, circulaire SEHK CT/077/26
  "hong-kong": {
    id: "hong-kong", city: "Hong Kong", venue: "HKEX", zone: "Asia/Hong_Kong", hours: [["09:30", "12:00"], ["13:00", "16:00"]],
    closed: days(`2026-12-25 2027-01-01 2027-02-08 2027-02-09 2027-03-26 2027-03-29 2027-04-05 2027-05-13 2027-06-09 2027-07-01
      2027-09-16 2027-10-01 2027-10-08 2027-12-27`),
    early: at("12:00", "2026-12-24 2026-12-31 2027-02-05 2027-12-24 2027-12-31"), through: "2027-12-31",
  },
};
export const FIXED: readonly ExchangeId[] = ["new-york", "londres", "chine"];

const MINUTE = 60_000, DAY = 86_400_000;
const formats = new Map<string, Intl.DateTimeFormat>();
function format(zone: string): Intl.DateTimeFormat {
  let f = formats.get(zone);
  if (!f) {
    f = new Intl.DateTimeFormat("en-CA", { timeZone: zone, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit" });
    formats.set(zone, f);
  }
  return f;
}
/** Date et heure affichées par une horloge murale placée dans ce fuseau. */
export function wallClock(ms: number, zone: string): { date: string; time: string } {
  const p = Object.fromEntries(format(zone).formatToParts(ms).map((x) => [x.type, x.value]));
  return { date: `${p.year}-${p.month}-${p.day}`, time: `${p.hour}:${p.minute}` };
}
/** Décalage d'un fuseau par rapport à UTC : « −6 h », « +5 h 30 », « même heure ». */
export function utcOffset(ms: number, zone: string): string {
  const seen = wallClock(ms, zone);
  const minutes = Math.round((Date.parse(`${seen.date}T${seen.time}:00Z`) - Math.floor(ms / MINUTE) * MINUTE) / MINUTE);
  if (!minutes) return "même heure";
  const size = Math.abs(minutes), rest = size % 60;
  return `${minutes < 0 ? "\u2212" : "+"}${Math.floor(size / 60)} h${rest ? ` ${String(rest).padStart(2, "0")}` : ""}`;
}
/** Instant où l'horloge murale du fuseau affiche cette date et cette heure (heure d'été comprise). */
export function instant(date: string, time: string, zone: string): number {
  const wanted = Date.parse(`${date}T${time}:00Z`);
  let ms = wanted;
  for (let i = 0; i < 2; i++) {
    const seen = wallClock(ms, zone);
    ms += wanted - Date.parse(`${seen.date}T${seen.time}:00Z`);
  }
  return ms;
}
const addDays = (date: string, n: number) => new Date(Date.parse(`${date}T00:00:00Z`) + n * DAY).toISOString().slice(0, 10);

/** Séances d'une date locale, vide un jour de fermeture. */
export function sessionsOn(x: Exchange, date: string): [number, number][] {
  const weekday = new Date(`${date}T00:00:00Z`).getUTCDay();
  if (weekday === 0 || weekday === 6 || x.closed.includes(date)) return [];
  const limit = x.early[date], zone = x.hoursZone ?? x.zone;
  return x.hours.filter(([open]) => !limit || open < limit)
    .map(([open, close]) => [instant(date, open, zone), instant(date, limit && limit < close ? limit : close, zone)]);
}

export type SessionState = {
  state: "open" | "pause" | "closed";
  /** Prochain changement prévu : fermeture (ou pause) si ouverte, ouverture sinon. */
  next: number;
  /** Pourquoi la bourse ne cote pas aujourd'hui, ou séance écourtée. */
  note: "holiday" | "weekend" | "early" | null;
  /** Faux quand la date du jour ou celle du prochain changement sort du calendrier recopié. */
  calendarKnown: boolean;
};
export function sessionState(x: Exchange, now: number): SessionState {
  const today = wallClock(now, x.zone).date;
  const current = sessionsOn(x, today);
  const weekday = new Date(`${today}T00:00:00Z`).getUTCDay();
  const note = weekday === 0 || weekday === 6 ? "weekend" : x.closed.includes(today) ? "holiday" : x.early[today] ? "early" : null;
  const result = (state: SessionState["state"], next: number): SessionState =>
    ({ state, next, note, calendarKnown: wallClock(next, x.zone).date <= x.through });
  const running = current.find(([open, close]) => now >= open && now < close);
  if (running) return result("open", running[1]);
  // La plus longue fermeture connue (Nouvel An chinois) dure onze jours.
  for (let n = 0; n <= 21; n++) {
    const coming = sessionsOn(x, addDays(today, n)).find(([open]) => open > now);
    if (coming) return result(n === 0 && current.some(([, close]) => close <= now) ? "pause" : "closed", coming[0]);
  }
  throw new Error(`Aucune séance à venir : ${x.id}`);
}

/** « 45 min », « 3 h 05 », « 2 j 4 h » : arrondi à la minute supérieure pour ne jamais annoncer zéro avant l'heure. */
export function duration(ms: number): string {
  const total = Math.max(0, Math.ceil(ms / MINUTE));
  const d = Math.floor(total / 1440), h = Math.floor((total % 1440) / 60), m = total % 60;
  if (d) return `${d} j ${h} h`;
  return h ? `${h} h ${String(m).padStart(2, "0")}` : `${m} min`;
}

// ── Horloge au choix ──────────────────────────────────────────────────────
export type Place = { id: string; city: string; zone: string; exchange: ExchangeId | null };
const place = (id: string, city: string, zone: string): Place => ({ id, city, zone, exchange: null });
export const PLACES: readonly Place[] = [
  ...(["mexico", "toronto", "paris", "tokyo", "hong-kong"] as const).map((id) =>
    ({ id, city: EXCHANGES[id].city, zone: EXCHANGES[id].zone, exchange: id })),
  place("vancouver", "Vancouver", "America/Vancouver"), place("los-angeles", "Los Angeles", "America/Los_Angeles"),
  place("chicago", "Chicago", "America/Chicago"),
  place("sao-paulo", "São Paulo", "America/Sao_Paulo"), place("casablanca", "Casablanca", "Africa/Casablanca"),
  place("dubai", "Dubaï", "Asia/Dubai"), place("bombay", "Bombay", "Asia/Kolkata"), place("bangkok", "Bangkok", "Asia/Bangkok"),
  place("singapour", "Singapour", "Asia/Singapore"), place("seoul", "Séoul", "Asia/Seoul"),
  place("sydney", "Sydney", "Australia/Sydney"),
];
/** Fuseaux d'un même pays rattachés à sa bourse ; un fuseau absent de cette table n'a pas de bourse suivie. */
const LOCAL_EXCHANGE: Record<ExchangeId, readonly string[]> = {
  toronto: days(`America/Toronto America/Montreal America/Vancouver America/Edmonton America/Winnipeg America/Regina America/Halifax
    America/Moncton America/St_Johns America/Whitehorse America/Iqaluit America/Thunder_Bay`),
  "new-york": days(`America/New_York America/Detroit America/Chicago America/Denver America/Phoenix America/Los_Angeles
    America/Anchorage Pacific/Honolulu America/Indiana/Indianapolis America/Kentucky/Louisville America/Boise`),
  mexico: days(`America/Mexico_City America/Monterrey America/Merida America/Cancun America/Mazatlan America/Chihuahua
    America/Ciudad_Juarez America/Ojinaga America/Matamoros America/Hermosillo America/Tijuana America/Bahia_Banderas`),
  londres: ["Europe/London"], paris: ["Europe/Paris"], chine: ["Asia/Shanghai", "Asia/Urumqi"], tokyo: ["Asia/Tokyo"],
  "hong-kong": ["Asia/Hong_Kong"],
};
export const PLACE_KEY = "crypto-terminal.clock-place";
export const DEVICE = "device";

export function deviceZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}
export function devicePlace(zone: string = deviceZone()): Place {
  const exchange = (Object.keys(LOCAL_EXCHANGE) as ExchangeId[]).find((id) => LOCAL_EXCHANGE[id].includes(zone)) ?? null;
  const city = [...PLACES, ...FIXED.map((id) => EXCHANGES[id])].find((p) => p.zone === zone)?.city
    ?? zone.split("/").at(-1)!.replaceAll("_", " ");
  return { id: DEVICE, city, zone, exchange };
}
export function readPlace(): string {
  try {
    const stored = localStorage.getItem(PLACE_KEY);
    if (stored && PLACES.some((p) => p.id === stored)) return stored;
  } catch { /* Stockage indisponible : l'horloge suit l'appareil. */ }
  return DEVICE;
}
export function savePlace(id: string): boolean {
  try { localStorage.setItem(PLACE_KEY, id); return true; } catch { return false; }
}
