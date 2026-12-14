/**
 * 行情回放（历史 asOf）时间工具。
 *
 * 回放只允许看到所选截止时间之前已收盘的 K 线；这里不负责绘图，
 * 只负责 datetime-local 与 ISO 的转换、按周期单步/播放推进。
 */

const INTERVAL_MS: Record<string, number> = {
  '1m': 60_000,
  '5m': 5 * 60_000,
  '15m': 15 * 60_000,
  '1h': 60 * 60_000,
  '4h': 4 * 60 * 60_000,
  '1d': 24 * 60 * 60_000,
  '1w': 7 * 24 * 60 * 60_000,
  '1M': 30 * 24 * 60 * 60_000,
  '1y': 365 * 24 * 60 * 60_000,
};

export const REPLAY_SPEEDS = [0.5, 1, 2, 4] as const;
export type ReplaySpeed = (typeof REPLAY_SPEEDS)[number];

export function replayIntervalMs(interval: string): number {
  return INTERVAL_MS[interval] ?? 60_000;
}

/** ISO → `<input type=datetime-local>` 的本地时间字符串。 */
export function isoToDatetimeLocal(iso: string | null | undefined): string {
  if (!iso) return '';
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return '';
  const d = new Date(ms);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** `<input type=datetime-local>` → ISO；非法值返回 null。 */
export function datetimeLocalToIso(value: string): string | null {
  if (!value) return null;
  const ms = Date.parse(value);
  if (!Number.isFinite(ms)) return null;
  return new Date(ms).toISOString();
}

/** 回放单步：按周期前进/后退，返回新的 ISO；非法值原样返回。 */
export function shiftReplayAsOf(iso: string, interval: string, steps: number): string {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return iso;
  return new Date(ms + replayIntervalMs(interval) * steps).toISOString();
}

/**
 * 回放会话的窗口终点：覆盖游标之后约 `lookahead` 根 K 线，但绝不越过
 * 最近一根已收盘 K 线（服务端会拒绝未来 asOf）。
 *
 * 优先使用上游已知的收盘时间，其次把当前时间按周期向下对齐并留 60 秒余量，
 * 避免浏览器/服务端时钟差导致 `asOf must not be in the future`。
 */
export function replaySessionWindowEnd(
  startIso: string,
  interval: string,
  options: { lastClosedAt?: string | null; now?: number; lookahead?: number } = {},
): string {
  const startMs = Date.parse(startIso);
  if (!Number.isFinite(startMs)) return startIso;
  const step = replayIntervalMs(interval);
  const now = options.now ?? Date.now();
  const lookahead = options.lookahead ?? 300;
  const lastClosedMs = options.lastClosedAt ? Date.parse(options.lastClosedAt) : NaN;
  const alignedNow = Math.floor((now - 60_000) / step) * step;
  const safeEnd =
    Number.isFinite(lastClosedMs) && lastClosedMs <= now ? lastClosedMs : alignedNow;
  const endMs = Math.max(startMs, Math.min(startMs + step * lookahead, safeEnd));
  return new Date(endMs).toISOString();
}

/** 当前时间或最近一根 K 线，作为回放默认截止时间。 */
export function defaultReplayAsOf(latestOpenTime?: string | null): string {
  const ms = latestOpenTime ? Date.parse(latestOpenTime) : NaN;
  return new Date(Number.isFinite(ms) ? ms : Date.now()).toISOString();
}

export function replayScreenshotName(instrumentId: string, interval: string, asOf: string): string {
  const safe = instrumentId.replace(/[^A-Za-z0-9_-]+/g, '-');
  const stamp = asOf.replace(/[:.]/g, '-');
  return `tradepulse-replay-${safe}-${interval}-${stamp}.png`;
}
