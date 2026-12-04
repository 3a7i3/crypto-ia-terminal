import { ACTIVITY_TRACKS, type ActivityRole, type ActivitySegment, type ActivityState, type SyntheticActivity } from "../src/lib/meoActivity";

const origin = Date.parse("2026-11-29T00:33:32Z");
const at = (seconds: number) => origin + seconds * 1000;
type FixtureInterval = [number, number, ActivityState?];
const intervals: Record<ActivityRole, FixtureInterval[]> = {
  structure: [[-820, -755], [-532, -440], [0, 70], [155, 207], [384, 452], [604, 678]],
  flow: [[-700, -670], [-250, -210], [0, 52], [95, 133], [209, 280], [360, 410], [500, 574], [690, 749]],
  liquidity: [[-900, 900, "SUSPENDED"]],
  activity: [[-630,-580], [61,120], [279,350], [471,518], [671,737]],
  volatility: [[137,194],[206,293,"UNKNOWN"],[418,487],[698,745]],
  quality: [[0,26],[78,104],[156,182],[234,260],[312,338],[390,416],[468,494],[546,572],[624,650],[702,728],[789,807,"ERROR"]],
  expert: [[-724,-689], [-515,-481], [292,350],[561,638],[810,855]],
};
const segments: ActivitySegment[] = [];
for (const [role] of ACTIVITY_TRACKS) {
  // Attente explicitement programmée dans cette fixture synthétique uniquement.
  let previous = -900;
  for (const [start, end, state = "RUNNING"] of intervals[role]) {
    if (previous < start) segments.push({ role, state: "IDLE", start: at(previous), end: at(start) });
    segments.push({ role, state, start: at(start), end: at(end) });
    previous = end;
  }
  if (previous < 900) segments.push({ role, state: "IDLE", start: at(previous), end: at(900) });
}
export const syntheticActivity: SyntheticActivity = {
  kind: "SYNTHETIC", instrumentId: "BTC/USDT", start: at(-900), end: at(900), segments,
};
