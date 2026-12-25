/**
 * 行情回放悬浮控制条的纯逻辑：时间展示、进度、拖拽边界。
 * 与 React/DOM 解耦，便于 node --test 直接覆盖。
 */

export type ReplayDockPosition = { left: number; top: number };

/** 悬浮条距离视口边缘的最小留白。 */
export const REPLAY_DOCK_MARGIN = 8;

/** 把拖拽位置夹在视口内；控制条本身也受 max-width 约束。 */
export function clampReplayDockPosition(
  left: number,
  top: number,
  width: number,
  height: number,
  viewportWidth: number,
  viewportHeight: number,
  margin = REPLAY_DOCK_MARGIN,
): ReplayDockPosition {
  const maxLeft = Math.max(margin, viewportWidth - width - margin);
  const maxTop = Math.max(margin, viewportHeight - height - margin);
  return {
    left: Math.min(Math.max(left, margin), maxLeft),
    top: Math.min(Math.max(top, margin), maxTop),
  };
}

/** 回放进度：从用户选择的起点到会话终点，0..1；无法计算时返回 null。 */
export function replayDockProgress(
  startIso: string | null | undefined,
  endIso: string | null | undefined,
  asOfIso: string | null | undefined,
): number | null {
  if (!startIso || !endIso || !asOfIso) return null;
  const start = Date.parse(startIso);
  const end = Date.parse(endIso);
  const current = Date.parse(asOfIso);
  if (!Number.isFinite(start) || !Number.isFinite(end) || !Number.isFinite(current)) {
    return null;
  }
  if (end <= start) return null;
  return Math.min(1, Math.max(0, (current - start) / (end - start)));
}

/** 拖动进度条：把 0..1 的比例映射回回放时间；窗口非法时返回 null。 */
export function replaySeekIso(
  startIso: string | null | undefined,
  endIso: string | null | undefined,
  fraction: number,
): string | null {
  if (!startIso || !endIso || !Number.isFinite(fraction)) return null;
  const start = Date.parse(startIso);
  const end = Date.parse(endIso);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return null;
  const clamped = Math.min(1, Math.max(0, fraction));
  return new Date(start + (end - start) * clamped).toISOString();
}

function pad(value: number): string {
  return String(value).padStart(2, '0');
}

/**
 * 悬浮条的紧凑时间：本年度显示 `MM/DD`，跨年补年份；时间固定 24 小时制。
 * 返回结构化字段，便于组件分别排版 date/time。
 */
export function formatReplayDockTime(
  iso: string | null | undefined,
  now = new Date(),
): { date: string; time: string; full: string } {
  if (!iso) return { date: '--/--', time: '--:--', full: '未选择回放时间' };
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return { date: '--/--', time: '--:--', full: String(iso) };
  const d = new Date(ms);
  const date =
    d.getFullYear() === now.getFullYear()
      ? `${pad(d.getMonth() + 1)}/${pad(d.getDate())}`
      : `${d.getFullYear()}/${pad(d.getMonth() + 1)}/${pad(d.getDate())}`;
  const time = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return { date, time, full: d.toLocaleString() };
}
