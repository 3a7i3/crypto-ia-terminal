export interface TimeView { span: number; /** Bord droit, en numéro de bougie ; nul : suit la plus récente. */ right: number | null }
export interface Range { lo: number; hi: number }
export type PinchAxis = "time" | "price" | "both" | null;
export const LEAST: number, MOST: number, DAY: number;
export function settle(view: TimeView, count: number): { span: number; right: number; left: number; following: boolean };
export function panned(view: TimeView, bars: number, count: number): TimeView;
export function widened(view: TimeView, factor: number, ratio: number, shift: number, count: number): TimeView;
export function squeezed(range: Range, factor: number, at: number): Range;
export function pinchAxis(from: { dx: number; dy: number }, to: { dx: number; dy: number }): PinchAxis;
export function spreadRatio(from: number, to: number): number;
export function dayOf(ms: number): string;
export function fullDate(ms: number): string;
export function spanText(from: number, to: number): string;
export function timeTicks(from: number, to: number, pxPerMs: number, step: number): { at: number; label: string; midnight: boolean }[];
export function placeTags(items: { x: number; top: number; bottom: number; up: boolean; text: string; size: number }[], area: { width: number; height: number }, most?: number): { x: number; y: number; w: number; h: number; text: string; index: number }[];
