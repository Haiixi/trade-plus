import { formatPnl } from '../paper/positionMath.ts';
import { formatWinRate } from '../position/shadowFormat.ts';

/**
 * 交易管理的纯格式化 / 判定函数（需求 §5.7 列表列 + §5.8 汇总）：
 * - 周期 → 周期档（剥头皮 1m/5m、短线 15m/1h、波段 4h/1d、长线 1w 及以上，
 *   与 features/position/pages/PositionPage.tsx 的 PERIODS 分组一致）；
 * - 默认交易名「策略名 · 标的 · 周期」（§5.3 字段 8）；
 * - 累计盈亏 / 净盈亏（realized + unrealized − fees）：后端金额是字符串，转数字再格式化；
 * - 胜率：winCount / closedTrades；
 * - 状态 → 徽标色调；已归档筛选值解析。
 * 不依赖 DOM / React，可被 `node --experimental-strip-types --test` 直接加载。
 */

import { PERIOD_TIER_LABELS } from '../../shared/enumLabels.ts';
import { enumLabel } from '../../shared/enumLabels.ts';
import type { UiLang } from '../../shared/i18n';
import type { TradeFilterArchived, TradeFilterStatus } from './tradeFilters.ts';
import type { TradeStatus } from './types.ts';

/** 周期档标识（features/position/types.ts Period 的四个档位）。 */
export type TradePeriodTier = 'SCALP' | 'INTRADAY' | 'SWING' | 'POSITION';

/** 周期 → 周期档；不在九档白名单内返回 null。 */
export function periodTierOf(interval: string | null | undefined): TradePeriodTier | null {
  switch (interval) {
    case '1m':
    case '5m':
      return 'SCALP';
    case '15m':
    case '1h':
      return 'INTRADAY';
    case '4h':
    case '1d':
      return 'SWING';
    case '1w':
    case '1M':
    case '1y':
      return 'POSITION';
    default:
      return null;
  }
}

/** 周期 + 周期档的显示文本：`1h · 短线`；未知周期只显示原码。 */
export function intervalWithTier(interval: string, lang: UiLang): string {
  const tier = periodTierOf(interval);
  if (!tier) return interval;
  return `${interval} · ${enumLabel(PERIOD_TIER_LABELS, tier, lang)}`;
}

/** 默认交易名「策略名 · 标的 · 周期」；三段都去首尾空白，空段跳过。 */
export function defaultTradeName(
  strategyName: string | null | undefined,
  instrumentId: string | null | undefined,
  interval: string | null | undefined,
): string {
  return [strategyName?.trim(), instrumentId?.trim(), interval?.trim()]
    .filter((part): part is string => Boolean(part))
    .join(' · ');
}

/** 后端 decimal 字符串 → number；缺失 / 非法回退 0（统计口径：缺项按 0 计）。 */
function decimalToNumber(raw: string | null | undefined): number {
  if (raw == null || raw === '') return 0;
  const n = Number(raw);
  return Number.isFinite(n) ? n : 0;
}

/**
 * 累计盈亏（需求 §5.7 列「累计盈亏（已实现加浮动）」）：realized + unrealized。
 * 三个输入都是后端金额字符串；格式化失败 / 缺失按 0 计，输出固定 2 位小数带正负号。
 */
export function grossPnlText(realized: string | null | undefined, unrealized: string | null | undefined): string {
  return formatPnl(decimalToNumber(realized) + decimalToNumber(unrealized));
}

/** 单个后端金额（或数字）→ 带符号 2 位小数文本；缺失 / 非法按 0。 */
export function pnlText(raw: string | number | null | undefined): string {
  if (typeof raw === 'number') {
    return formatPnl(Number.isFinite(raw) ? raw : 0);
  }
  return formatPnl(decimalToNumber(raw));
}

/** 盈亏色调 class：正 success、负 danger、0 / 缺失空串（用于汇总卡片和数值列）。 */
export function pnlToneClass(raw: string | number | null | undefined): string {
  const n = typeof raw === 'number' ? raw : decimalToNumber(raw);
  if (!Number.isFinite(n) || n === 0) return '';
  return n > 0 ? 'success' : 'danger';
}

/**
 * 净盈亏（需求 §5.8 汇总「净盈亏」）：realized + unrealized − fees。
 */
export function netPnlText(
  realized: string | null | undefined,
  unrealized: string | null | undefined,
  fees: string | null | undefined,
): string {
  return formatPnl(decimalToNumber(realized) + decimalToNumber(unrealized) - decimalToNumber(fees));
}

/**
 * 胜率文本：winCount / closedTrades（百分比，最多 1 位小数）。
 * closedTrades = 0 显示「—」（没有可统计的平仓）。
 */
export function tradeWinRateText(winCount: number | null | undefined, closedTrades: number | null | undefined): string {
  const closed = closedTrades ?? 0;
  if (closed <= 0) return '—';
  return formatWinRate(String((winCount ?? 0) / closed));
}

/**
 * 盈亏比 = 盈利总额 ÷ 亏损总额。后端无亏损时给 "INF"，这里显示 ∞；无平仓为 —。
 * 展示保留 2 位小数，不做四舍五入以外的修饰。
 */
export function profitFactorText(raw: string | number | null | undefined): string {
  if (raw == null || raw === '') return '—';
  if (typeof raw === 'string' && raw.trim().toUpperCase() === 'INF') return '∞';
  const n = typeof raw === 'number' ? raw : Number(raw);
  if (!Number.isFinite(n)) return '—';
  return n.toFixed(2);
}

/** 状态 → 徽标色调：OFF 中性、RUNNING 绿、PAUSED 橙、SHADOW 专用紫（醒目标识）。 */
export type TradeStatusTone = 'neutral' | 'success' | 'warn' | 'shadow';

export function tradeStatusTone(status: string | null | undefined): TradeStatusTone {
  switch (status) {
    case 'RUNNING':
      return 'success';
    case 'PAUSED':
      return 'warn';
    case 'SHADOW':
      return 'shadow';
    case 'OFF':
      return 'neutral';
    default:
      return 'neutral';
  }
}

/** 徽标 class：neutral 不加修饰类（badge 默认即中性）。 */
export function tradeStatusBadgeClass(status: string | null | undefined): string {
  const tone = tradeStatusTone(status);
  return tone === 'neutral' ? 'badge' : `badge badge-${tone}`;
}

const ARCHIVED_VALUES: readonly TradeFilterArchived[] = ['false', 'true', 'all'];

/** 已归档筛选值解析：只接受 false / true / all，其余回退 false（缺省只看未归档）。 */
export function parseArchivedFilter(raw: string | null | undefined): TradeFilterArchived {
  return raw != null && (ARCHIVED_VALUES as readonly string[]).includes(raw)
    ? (raw as TradeFilterArchived)
    : 'false';
}

/** 状态筛选下拉选项（含「全部」空值）。 */
export const TRADE_STATUS_FILTER_OPTIONS: readonly TradeFilterStatus[] = [
  '',
  'RUNNING',
  'PAUSED',
  'SHADOW',
  'OFF',
];

/** 全部交易状态的徽标色调映射（测试与图例用）。 */
export const TRADE_STATUS_TONES: Record<TradeStatus, TradeStatusTone> = {
  OFF: 'neutral',
  RUNNING: 'success',
  PAUSED: 'warn',
  SHADOW: 'shadow',
};

/** 词典文案里的 {key} 占位符替换（同 AccountFreezeDialog 的 fillTemplate）。 */
export function fillTemplate(template: string, vars: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) =>
    key in vars ? String(vars[key]) : match,
  );
}

/**
 * 金额展示（列表「金额」列 / 明细头部 / 账户页「关联交易」共用）：
 * - 子额度型（sharedBucket != true）：「已用 / 额度」= `used / quota`；
 * - 整桶型（sharedBucket === true）：「已用 {used} · 整桶 {quota}」——不占独立子额度，
 *   上限就是整个资金桶；
 * - 未建桶（quota 为 null）：额度位置显示「未建桶」占位文案。
 */
export function tradeAmountDisplay(
  usedAmount: string,
  allocatedAmount: string | null | undefined,
  sharedBucket: boolean | undefined,
  wholeBucketLabel: string,
  noBucketLabel: string,
  configuredAmount?: string | null,
): string {
  const subLimit = configuredAmount != null && configuredAmount !== '' ? configuredAmount : null;
  if (allocatedAmount == null || allocatedAmount === '') {
    // 未开启 / 未建桶：显示交易里已配置的金额（子额度），而不是笼统的“未建桶”。
    return subLimit != null ? `${usedAmount} / ${subLimit}` : `${usedAmount} / ${noBucketLabel}`;
  }
  if (sharedBucket) {
    return `${usedAmount} · ${wholeBucketLabel} ${allocatedAmount}`;
  }
  return subLimit != null ? `${usedAmount} / ${subLimit}` : `${usedAmount} / ${allocatedAmount}`;
}
