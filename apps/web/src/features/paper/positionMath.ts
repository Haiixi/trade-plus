import { enumLabel, ORDER_REJECT_REASON_LABELS } from '../../shared/enumLabels.ts';
import type { UiLang } from '../../shared/i18n';
import { parseInstrumentId } from '../markets/marketId.ts';
import type { PaperAuditItem, Position, OrderSide, PositionEffect, TradeDirection } from './types';

/**
 * 持仓的纯计算与格式化（需求 §16.4 / §16.6）：
 * - 不依赖 DOM，可被 node --experimental-strip-types --test 直接加载；
 * - 浮动盈亏 =（现价 − 开仓均价）× 数量，本地用实时价重算以覆盖后端的快照值；
 * - 金额 / 数量统一「去尾零 + 千分位」格式化，避免 1400.000000000000000000 这类长尾。
 */

/** 安全把后端 decimal 字符串转成 number；缺失 / 非法返回 null。 */
export function toNumber(raw: string | number | null | undefined): number | null {
  if (raw == null || raw === '') return null;
  const n = typeof raw === 'number' ? raw : Number(raw);
  return Number.isFinite(n) ? n : null;
}

/** -0 归一成 0，避免界面出现「-0.00」。 */
function noNegZero(n: number): number {
  return Object.is(n, -0) ? 0 : n;
}

/** 千分位：只处理整数部分。 */
function thousands(intPart: string): string {
  return intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

/**
 * 通用数字格式化：定长舍入 → 去尾零 → 千分位。
 * 舍入后为 0 时丢掉负号（不输出「-0」）。
 */
export function formatNumberHuman(value: number, maxDecimals: number): string {
  const absFixed = Math.abs(value).toFixed(maxDecimals);
  const [intRaw, fracRaw = ''] = absFixed.split('.');
  const frac = fracRaw.replace(/0+$/, '');
  const isZero = parseFloat(absFixed) === 0;
  const sign = value < 0 && !isZero ? '-' : '';
  return `${sign}${thousands(intRaw)}${frac ? `.${frac}` : ''}`;
}

/** 数量：最多 8 位小数，去尾零 + 千分位；输入缺失返回 null。 */
export function formatQty(raw: string | number | null | undefined): string | null {
  const n = toNumber(raw);
  if (n == null) return null;
  return formatNumberHuman(n, 8);
}

/** 价格：≥1 用 6 位小数、<1 用 8 位（兼容低价币），去尾零 + 千分位；输入缺失返回 null。 */
export function formatPrice(raw: string | number | null | undefined): string | null {
  const n = toNumber(raw);
  if (n == null) return null;
  return formatNumberHuman(n, Math.abs(n) >= 1 ? 6 : 8);
}

/** 金额（市值 / 回收金额等）：最多 2 位小数，去尾零 + 千分位；输入缺失返回 null。 */
export function formatAmount(raw: string | number | null | undefined): string | null {
  const n = toNumber(raw);
  if (n == null) return null;
  return formatNumberHuman(n, 2);
}

/** 盈亏金额：固定 2 位小数，带正负号（0 不带号）。 */
export function formatPnl(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—';
  const abs = formatNumberHuman(Math.abs(value), 2);
  if (parseFloat(Math.abs(value).toFixed(2)) === 0) return `0.00`;
  return value > 0 ? `+${abs}` : `-${abs}`;
}

/** 盈亏百分比：输入是百分数数值（-0.1124 = -0.1124%），固定 2 位小数带正负号。 */
export function formatPnlPct(pct: number | null | undefined): string {
  if (pct == null || !Number.isFinite(pct)) return '—';
  const abs = Math.abs(pct).toFixed(2);
  if (parseFloat(abs) === 0) return '0.00%';
  return `${pct > 0 ? '+' : '-'}${abs}%`;
}

/** ISO 时间 → 本地 yyyy-MM-dd（悬停提示用）；非法输入原样截前 10 位。 */
export function formatIsoDate(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

// ---- 盈亏 / 市值 / 合计 ----

/** 持仓方向（与后端 Position.side / 订单 direction 一致）。 */
export type PositionDirection = TradeDirection;

/** 方向因子：SHORT 为 -1；LONG / 缺失为 +1（旧后端没有 side 时按多头）。 */
export function sideFactor(side: PositionDirection | null | undefined): 1 | -1 {
  return side === 'SHORT' ? -1 : 1;
}

/**
 * 浮动盈亏 =（现价 − 均价）× 数量 × 方向因子；任一输入缺失返回 null。
 * 不给 side 时按多头（兼容旧调用）；空头传入 'SHORT' 后符号翻转。
 */
export function unrealizedPnl(
  avgPrice: number | null,
  markPrice: number | null,
  quantity: number | null,
  side: PositionDirection | null | undefined = 'LONG',
): number | null {
  if (avgPrice == null || markPrice == null || quantity == null) return null;
  return noNegZero((markPrice - avgPrice) * quantity * sideFactor(side));
}

/**
 * 盈亏百分比（百分数数值）：（现价 − 均价）÷ 均价 × 100 × 方向因子；
 * 均价为 0 时返回 null；不给 side 时按多头。
 */
export function unrealizedPnlPct(
  avgPrice: number | null,
  markPrice: number | null,
  side: PositionDirection | null | undefined = 'LONG',
): number | null {
  if (avgPrice == null || markPrice == null || avgPrice === 0) return null;
  return noNegZero(((markPrice - avgPrice) / avgPrice) * 100 * sideFactor(side));
}

/** 持仓市值 = 现价 × 数量；任一输入缺失返回 null。 */
export function marketValue(
  markPrice: number | null,
  quantity: number | null,
): number | null {
  if (markPrice == null || quantity == null) return null;
  return noNegZero(markPrice * quantity);
}

/** 合计：跳过缺失项；全缺失返回 null（界面显示「—」）。 */
export function sumPresent(values: (number | null | undefined)[]): number | null {
  let total = 0;
  let seen = false;
  for (const v of values) {
    if (v == null || !Number.isFinite(v)) continue;
    total += v;
    seen = true;
  }
  return seen ? noNegZero(total) : null;
}

// ---- 单行派生：后端快照 + WebSocket 实时价合并 ----

/** 现价来源：LIVE = WebSocket 实时推送；其余透传后端标记（CANDLE / AVG_PRICE）。 */
export type LiveMarkSource = 'LIVE' | 'CANDLE' | 'AVG_PRICE' | null;

export type LivePositionView = {
  position: Position;
  markPrice: number | null;
  markPriceSource: LiveMarkSource;
  marketValue: number | null;
  unrealizedPnl: number | null;
  /** 百分比数值（-0.1124 = -0.1124%）。 */
  unrealizedPnlPct: number | null;
  /** true = 用了 WebSocket 实时价重算（后端字段缺失时也能显示盈亏）。 */
  live: boolean;
};

/**
 * 合并一条持仓的后端快照与实时价：
 * - 有实时价 → 本地按持仓方向（side）重算盈亏 / 市值（空头符号翻转）；
 * - 没有实时价 → 透传后端 markPrice 等；全都没有 → null（界面显示「—」）。
 */
export function derivePositionView(
  position: Position,
  livePrice: number | null | undefined,
): LivePositionView {
  const qty = toNumber(position.quantity);
  const avg = toNumber(position.avgPrice);
  const side: PositionDirection = position.side === 'SHORT' ? 'SHORT' : 'LONG';
  const hasLive = livePrice != null && Number.isFinite(livePrice);
  const mark = hasLive ? (livePrice as number) : toNumber(position.markPrice);
  const markSource: LiveMarkSource = hasLive
    ? 'LIVE'
    : mark != null
      ? (position.markPriceSource ?? 'CANDLE')
      : null;
  const localPnl = unrealizedPnl(avg, mark, qty, side);
  return {
    position,
    markPrice: mark,
    markPriceSource: markSource,
    marketValue: marketValue(mark, qty) ?? toNumber(position.marketValue),
    unrealizedPnl: localPnl ?? toNumber(position.unrealizedPnl),
    unrealizedPnlPct: unrealizedPnlPct(avg, mark, side) ?? toNumber(position.unrealizedPnlPct),
    live: hasLive,
  };
}

// ---- 市场识别（复用 markets/marketId.ts 的口径） ----

export function isCryptoInstrument(instrumentId: string): boolean {
  try {
    return parseInstrumentId(instrumentId).assetClass === 'CRYPTO';
  } catch {
    return false;
  }
}

/** A 股（平仓数量须 100 股整数倍）。 */
export function isCnInstrument(instrumentId: string): boolean {
  return instrumentId.startsWith('CN:');
}

// ---- 模拟盘做空与杠杆（下单表单） ----

/** 手工下单的杠杆档位（接口接受 1–10 的任意整数；下拉只给常用档）。 */
export const LEVERAGE_OPTIONS: readonly number[] = [1, 2, 3, 5, 10];

/** 默认 1 倍（不带杠杆），避免用户以为开的是现货却实际用了杠杆。 */
export const DEFAULT_LEVERAGE = 1;

/** 下单动作：做多 / 开空（模拟盘只允许开仓；平仓走独立的平仓接口）。 */
export type OrderAction = 'OPEN_LONG' | 'OPEN_SHORT';

/**
 * 动作 + 杠杆 → 下单字段：
 * - 做多 = BUY + LONG + OPEN；开空 = SELL + SHORT + OPEN；
 * - 杠杆非法（非 1–10 的整数）返回 null，由调用方提示而不是发出会被拒的请求。
 */
export function orderFieldsForAction(
  action: OrderAction,
  leverage: number,
): { side: OrderSide; direction: TradeDirection; positionEffect: PositionEffect; leverage: number } | null {
  if (!Number.isInteger(leverage) || leverage < 1 || leverage > 10) return null;
  if (action === 'OPEN_LONG') {
    return { side: 'BUY', direction: 'LONG', positionEffect: 'OPEN', leverage };
  }
  if (action === 'OPEN_SHORT') {
    return { side: 'SELL', direction: 'SHORT', positionEffect: 'OPEN', leverage };
  }
  return null;
}

/**
 * 预计占用保证金 = 数量 × 价格 ÷ 杠杆。
 * 数量 / 价格缺失、非法或非正数返回 null（界面显示「—」）；杠杆非法时按 1 倍兜底。
 */
export function estimateMargin(
  quantity: number | null,
  price: number | null,
  leverage: number | null,
): number | null {
  if (quantity == null || price == null) return null;
  if (!Number.isFinite(quantity) || !Number.isFinite(price)) return null;
  if (quantity <= 0 || price <= 0) return null;
  const lev =
    leverage != null && Number.isInteger(leverage) && leverage >= 1 && leverage <= 10 ? leverage : 1;
  return noNegZero((quantity * price) / lev);
}

/**
 * 持仓行 / 平仓请求用的方向：后端 side 缺失（旧后端）按 LONG（与平仓接口缺省一致）。
 */
export function positionDirection(side: string | null | undefined): TradeDirection {
  return side === 'SHORT' ? 'SHORT' : 'LONG';
}

/**
 * 持仓行的稳定 key / data-testid 后缀：同标的可多空并存，必须带方向；
 * V66 D3 起优先用 positionId（同标的同方向同桶的多笔交易份额也能分辨），
 * positionId 缺失（旧后端）时回退旧键：同向多桶带资金桶 publicId，默认桶保持原样。
 */
export function positionRowKey(
  p: Pick<Position, 'instrumentId' | 'side'> &
    Partial<Pick<Position, 'allocationPublicId' | 'positionId'>>,
): string {
  const base = `${p.instrumentId}-${positionDirection(p.side)}`;
  if (p.positionId != null) {
    return `${base}-pos-${p.positionId}`;
  }
  return p.allocationPublicId ? `${base}-${p.allocationPublicId}` : base;
}

// ---- 账户选中决策（走查 X1：仓位风控页深链 ?account= 偶发选中错误账户） ----

/**
 * 「URL 指定 > 当前已选 > 第一个」的账户选中决策：
 * - wanted（URL ?account=）在列表里 → 永远选它（深链优先，自愈生效）；
 * - 否则保持当前已选（仍在新列表里时），避免刷新覆盖用户手动切换；
 * - 都没有 → 第一个；列表为空 → null（调用方维持现状）。
 * 配合「单一 effect 拥有选中决策 + 过期响应丢弃」使用，消除两个 effect 互相覆盖的竞态。
 */
export function pickAccountPublicId(
  publicIds: readonly string[],
  wanted: string | null | undefined,
  current: string | null | undefined,
): string | null {
  if (wanted && publicIds.includes(wanted)) return wanted;
  if (current && publicIds.includes(current)) return current;
  return publicIds[0] ?? null;
}

// ---- 标的展示（走查 F2：旧后端没有 instrumentName，名称回退成编码会显示两遍） ----

/**
 * 「名称 + 编码」两行的标的展示拆分：
 * - 名称缺失或与编码相同 → 只显示编码一次（secondary 为 null）；
 * - 名称不同 → primary 是名称、secondary 是编码。
 * 持仓面板与平仓弹窗共用，保证口径一致。
 */
export function instrumentDisplayParts(
  instrumentId: string,
  instrumentName?: string | null,
): { primary: string; secondary: string | null } {
  const name = instrumentName?.trim() ?? '';
  if (!name || name === instrumentId) return { primary: instrumentId, secondary: null };
  return { primary: name, secondary: instrumentId };
}

// ---- 订单拒绝原因（需求 §16.6 B6） ----

/**
 * 走查 X4：已落库的历史原因形如「风控校验未通过：<大写检查码> <说明>…（LOW）」。
 * 新后端对新产生的拒绝原因已改用中文检查名，这里只在前端兜底历史数据：
 * - 去掉检查码（保留「风控校验未通过：」和后面的说明）；
 * - 说明里的风险档英文标记换成中文（保留全角括号，读起来更自然）；
 * - 仅中文模式替换；英文模式与其它格式原样（与 humanizeAlertTitle 的约定一致）。
 */
const RISK_CHECK_REASON_RE = /^(风控校验未通过：)\s*([A-Z][A-Z0-9_]*)(?:\s+([\s\S]+))?$/;

const RISK_TIER_TOKENS: Record<string, string> = {
  '（LOW）': '（低风险）',
  '（MEDIUM）': '（中风险）',
  '（HIGH）': '（高风险）',
};

function humanizeRiskCheckReason(reason: string): string {
  const match = RISK_CHECK_REASON_RE.exec(reason);
  if (!match) return reason;
  let rest = match[3] ?? '';
  for (const [token, zh] of Object.entries(RISK_TIER_TOKENS)) {
    rest = rest.split(token).join(zh);
  }
  return `${match[1]}${rest}`;
}

/** 已知原因按语言映射；历史风控原因去检查码；未知值原样返回（码值放 title 悬浮）。 */
export function rejectReasonText(raw: string | null | undefined, lang: UiLang): string {
  if (raw == null || raw === '') return '';
  if (lang === 'zh') return humanizeRiskCheckReason(enumLabel(ORDER_REJECT_REASON_LABELS, raw, lang));
  return enumLabel(ORDER_REJECT_REASON_LABELS, raw, lang);
}

/** 是否有已知的中文 / 英文映射（决定 title 里放不放原码）。 */
export function hasRejectReasonLabel(raw: string): boolean {
  return Object.prototype.hasOwnProperty.call(ORDER_REJECT_REASON_LABELS, raw);
}

// ---- 操作记录（审计）分页（走查 P1：此前只取前 50 条且无翻页入口） ----

/** 操作记录每页条数（后端 PaperAuditService 的 MAX_SIZE = 100 之内）。 */
export const AUDITS_PAGE_SIZE = 50;

/** 下一页页码：append 模式整页追加，已加载条数恒为页大小整数倍；空列表从第 0 页开始。 */
export function nextAuditsPage(loadedCount: number, size: number): number {
  if (loadedCount <= 0) return 0;
  return Math.ceil(loadedCount / size);
}

/** 是否还有下一页：total 缺失（后端未返回）按没有下一页处理。 */
export function auditsHasMore(loadedCount: number, total: number | null | undefined): boolean {
  if (total == null) return false;
  return loadedCount < total;
}

/** 合并下一页记录：按 id 去重，防止两次请求之间新增记录造成的页间重叠。 */
export function mergeAuditItems(loaded: PaperAuditItem[], incoming: PaperAuditItem[]): PaperAuditItem[] {
  const seen = new Set(loaded.map((item) => item.id));
  return [...loaded, ...incoming.filter((item) => !seen.has(item.id))];
}

// ---- 轮询节奏（快速轮询何时结束的决策抽成纯函数，便于单测） ----

export const POSITION_POLL_MS = 3000;
export const FAST_POLL_MS = 1000;
/** 下单 / 平仓后快速轮询的最长窗口。 */
export const FAST_POLL_WINDOW_MS = 40000;

/** refreshToken 变化时计算快速轮询的截止时间。 */
export function fastPollDeadlineFor(now: number): number {
  return now + FAST_POLL_WINDOW_MS;
}

/**
 * 下一次轮询间隔（毫秒；0 = 暂停轮询）：
 * - 快速窗口内且有 NEW / SUBMITTED 订单 → 每 1 秒（下单成交后持仓立刻出现 / 平仓后立刻消失）；
 * - 其余情况：有持仓或有未完成订单 → 每 3 秒；空仓且无订单 → 0。
 */
export function pollIntervalMs(
  now: number,
  fastDeadline: number | null,
  hasOpenOrders: boolean,
  hasPositions: boolean,
): number {
  const inFastWindow = fastDeadline != null && now < fastDeadline;
  if (inFastWindow && hasOpenOrders) return FAST_POLL_MS;
  if (hasOpenOrders || hasPositions) return POSITION_POLL_MS;
  return 0;
}
