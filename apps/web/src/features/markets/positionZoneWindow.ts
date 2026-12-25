/**
 * 「策略仓位」独立浮窗的位置持久化与视口夹取（需求 §16.1）：
 * 位置 {x, y} 存 localStorage（tradepulse.positionZone.windowPos）；打开 / 拖动 /
 * 窗口 resize 时把窗口夹回视口内（至少保证标题栏可见）。纯函数 + 存取助手，
 * node 单测可直接加载。
 */

export const WINDOW_POS_STORAGE_KEY = 'tradepulse.positionZone.windowPos';

export type ZoneWindowPos = { x: number; y: number };

/** 读取保存的位置；没有保存过 / 数据损坏返回 null（用 CSS 默认位置：视口右上）。 */
export function readWindowPos(): ZoneWindowPos | null {
  try {
    const raw = localStorage.getItem(WINDOW_POS_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<ZoneWindowPos> | null;
    if (
      !parsed ||
      typeof parsed.x !== 'number' ||
      typeof parsed.y !== 'number' ||
      !Number.isFinite(parsed.x) ||
      !Number.isFinite(parsed.y)
    ) {
      return null;
    }
    return { x: parsed.x, y: parsed.y };
  } catch {
    return null;
  }
}

/** 保存位置；隐私模式等写入失败静默忽略。 */
export function rememberWindowPos(pos: ZoneWindowPos): void {
  try {
    localStorage.setItem(WINDOW_POS_STORAGE_KEY, JSON.stringify(pos));
  } catch {
    /* 忽略写入失败 */
  }
}

/**
 * 视口夹取：左右各至少保留 120px 宽、纵向至少保留 56px 高（≈标题栏）可见。
 * 视口过窄导致区间倒挂时兜底 8px。
 */
export function clampWindowPos(
  pos: ZoneWindowPos,
  viewportW: number,
  viewportH: number,
  width: number,
): ZoneWindowPos {
  const minX = 120 - width;
  const maxX = viewportW - 120;
  const minY = 0;
  const maxY = viewportH - 56;
  const clamp = (v: number, lo: number, hi: number): number => Math.min(Math.max(v, lo), hi);
  const x = minX < maxX ? clamp(pos.x, minX, maxX) : 8;
  const y = minY < maxY ? clamp(pos.y, minY, maxY) : 8;
  return { x: Math.round(x), y: Math.round(y) };
}
