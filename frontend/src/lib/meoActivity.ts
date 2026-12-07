export const ACTIVITY_TRACKS = [
  ["structure", "Structure"], ["flow", "Flux"], ["liquidity", "Liquidité"],
  ["activity", "Activité"], ["volatility", "Volatilité"], ["quality", "Qualité"], ["expert", "Expert"],
] as const;

export type ActivityRole = typeof ACTIVITY_TRACKS[number][0];
export type ActivityState = "RUNNING" | "IDLE" | "SUSPENDED" | "ERROR" | "UNKNOWN" | "NOT_CONNECTED";
export type ActivitySegment = { role: ActivityRole; state: ActivityState; start: number; end: number };
export type SyntheticActivity = {
  kind: "SYNTHETIC"; instrumentId: string; start: number; end: number; segments: readonly ActivitySegment[];
};

export const ACTIVITY_WINDOW = 900_000;

export function activityWindow(now: number, publication: number, activity?: SyntheticActivity) {
  const currentStart = now - ACTIVITY_WINDOW;
  const covered = activity !== undefined && publication >= activity.start && publication < activity.end;
  const historical = covered && publication < currentStart;
  const start = historical
    ? Math.max(activity.start, Math.min(publication - ACTIVITY_WINDOW / 2, now - ACTIVITY_WINDOW))
    : currentStart;
  return { start, end: start + ACTIVITY_WINDOW, marker: covered ? publication : undefined, historical };
}
