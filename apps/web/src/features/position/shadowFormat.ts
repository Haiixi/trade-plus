import type { BookDetail } from '../books/types';

/**
 * 影子订单面板的纯格式化 / 判定函数（需求 §15.3 Q7）。
 * 放在 .ts 文件是为了让 node:test 直接加载（组件 .tsx 依赖 React 不能进单测）。
 */

/** 空值统一显示的占位符。 */
export const SHADOW_EMPTY_TEXT = '—';

export type PnlTone = 'win' | 'loss' | 'flat';

function toNumber(value: string | null | undefined): number | null {
  if (value == null || value === '') return null;
  const n = Number(value);
  return Number.isNaN(n) ? null : n;
}

/**
 * 胜率：后端是 0–1 小数字符串（"0.5" → "50%"，"1" → "100%"）；
 * null / 非法值显示「—」。保留最多 1 位小数（0.333 → 33.3%）。
 */
export function formatWinRate(winRate: string | null | undefined): string {
  const n = toNumber(winRate);
  if (n == null) return SHADOW_EMPTY_TEXT;
  const pct = n * 100;
  const rounded = Math.round(pct * 10) / 10;
  return `${rounded}%`;
}

/** 收益率（百分数）：null 显示「—」，正数带 + 号。 */
export function formatReturnPct(returnPct: string | null | undefined): string {
  const n = toNumber(returnPct);
  if (n == null) return SHADOW_EMPTY_TEXT;
  return n > 0 ? `+${returnPct}%` : `${returnPct}%`;
}

/** 假设盈亏金额：null 显示「—」，正数带 + 号（负数自带 - 号）。 */
export function formatSignedAmount(pnl: string | null | undefined): string {
  const n = toNumber(pnl);
  if (n == null) return SHADOW_EMPTY_TEXT;
  return n > 0 ? `+${pnl}` : `${pnl}`;
}

/** 盈亏颜色语义：>0 胜（绿）、<0 负（红）、0 / null / 非法值中性。 */
export function pnlTone(pnl: string | null | undefined): PnlTone {
  const n = toNumber(pnl);
  if (n == null || n === 0) return 'flat';
  return n > 0 ? 'win' : 'loss';
}

/** 原因说明截断到 maxChars 字符（默认 60），超出补省略号；空值返回 null（不渲染小字）。 */
export function truncateReasonDetail(
  detail: string | null | undefined,
  maxChars = 60,
): string | null {
  if (!detail) return null;
  const text = detail.trim();
  if (text.length === 0) return null;
  return text.length > maxChars ? `${text.slice(0, maxChars)}…` : text;
}

/**
 * R2 反向冲突：已启用执行（executionEnabled=true）组合里的策略 publicId 集合。
 * 未启用执行的组合不计入；组合列表为空 / 缺字段时返回空集合。
 */
export function collectExecutingBookStrategyIds(
  books: Pick<BookDetail, 'executionEnabled' | 'members'>[],
): Set<string> {
  const ids = new Set<string>();
  for (const book of books ?? []) {
    if (!book?.executionEnabled) continue;
    for (const member of book.members ?? []) {
      if (member?.strategyPublicId) {
        ids.add(member.strategyPublicId);
      }
    }
  }
  return ids;
}

/** 分页信息：总页数至少为 1（空列表显示「第 1 / 1 页」）。 */
export function shadowTotalPages(total: number, size: number): number {
  if (size <= 0) return 1;
  return Math.max(1, Math.ceil(total / size));
}
