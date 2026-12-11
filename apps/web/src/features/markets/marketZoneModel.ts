import { chartPalette } from './chartTheme.ts';
import type { ChartStudyObjectView, ChartStudiesView } from './chartStudyRender.ts';
import type { MarketZone } from './marketZonesApi';

/**
 * 后端区域 → 图表对象的纯变换与面板排序（B10 / B36 / B38）。
 *
 * 本模块不依赖 React，可被 node --experimental-strip-types --test 直接加载。
 * 设计口径：
 * - 「有效区域」= 状态 ACTIVE / MITIGATED / PROVISIONAL，且 expiresAt 为空或晚于当前时间；
 *   状态仍是这三种但已过有效期的区域按过期处理（图上不画、面板显示已过期）。
 * - 接口加载中、返回空、全是无效区域或失败时，合并函数原样返回传入视图（同一个引用）。
 * - 本地研究层里与后端区域同类的四类对象（订单块、缺口、摆动点、突破线）默认隐藏，
 *   打开「本地预览」后以预览样式叠加；其余本地对象不受影响。
 */

/** 图上生效的三种区域状态；其余状态（INVALIDATED / EXPIRED）不画。 */
const LIVE_ZONE_STATUSES = ['ACTIVE', 'MITIGATED', 'PROVISIONAL'] as const;

/** 本地研究层中与后端区域同类的对象 type：有后端区域时默认隐藏。 */
export const LOCAL_ZONE_TYPES: readonly string[] = [
  'orderBlock',
  'fvgUp',
  'fvgDown',
  'swingHigh',
  'swingLow',
  'bos',
  'choch',
];

const LOCAL_ZONE_TYPE_SET = new Set<string>(LOCAL_ZONE_TYPES);

/** 区域类型 → 图上短标签（面板的本地化类型名在 shared/enumLabels 的 ZONE_TYPE_LABELS）。 */
const ZONE_SHORT_LABELS: Record<string, string> = {
  ORDER_BLOCK: 'OB',
  FVG: 'FVG',
  SWING: 'SWING',
  STRUCTURE: 'STRUCT',
};

/** 状态 → 视觉样式：ACTIVE 最醒目，其余更淡；面板状态文案另行本地化。 */
const ZONE_STATUS_STYLE: Record<
  string,
  { opacity: number; lineStyle: ChartStudyObjectView['lineStyle'] }
> = {
  ACTIVE: { opacity: 0.18, lineStyle: 'solid' },
  MITIGATED: { opacity: 0.1, lineStyle: 'dashed' },
  PROVISIONAL: { opacity: 0.07, lineStyle: 'dotted' },
  INVALIDATED: { opacity: 0.06, lineStyle: 'dotted' },
  EXPIRED: { opacity: 0.05, lineStyle: 'dotted' },
};

export type MarketZonesStatus = 'idle' | 'loading' | 'ready' | 'error';

export type ZoneSource = 'backend' | 'local-loading' | 'local-empty' | 'local-error';

/** localStorage 键（与文档、浏览器脚本共用，改名会破坏兼容）。 */
export const MARKET_ZONE_STORAGE_KEYS = {
  show: 'tradepulse.marketZones.show',
  localPreview: 'tradepulse.marketZones.localPreview',
  expanded: 'tradepulse.marketZones.expanded',
} as const;

/** 周期 → 毫秒（月线/年线按 30/365 天近似，只用于判断最新一根是否已收盘）。 */
const INTERVAL_DURATION_MS: Record<string, number> = {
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

/**
 * 最新一根已收盘 K 线的开盘时间（作为区域刷新键）：从后向前找第一根
 * `openTime + 周期时长 <= nowMs` 的 K 线；都未收盘时返回 null。
 */
export function lastClosedCandleOpenTime(
  candles: ReadonlyArray<{ openTime: string }>,
  interval: string,
  nowMs: number,
): string | null {
  const duration = INTERVAL_DURATION_MS[interval];
  if (!duration) return null;
  for (let i = candles.length - 1; i >= 0; i--) {
    const open = Date.parse(candles[i].openTime);
    if (!Number.isFinite(open)) continue;
    if (open + duration <= nowMs) return candles[i].openTime;
  }
  return null;
}

/** 读取布尔开关；存储不可用或未写入时回退默认值。 */
export function readStoredZoneFlag(key: string, fallback: boolean): boolean {
  try {
    if (typeof localStorage === 'undefined') return fallback;
    const raw = localStorage.getItem(key);
    if (raw === null) return fallback;
    return raw === '1' || raw === 'true';
  } catch {
    return fallback;
  }
}

export function writeStoredZoneFlag(key: string, value: boolean): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.setItem(key, value ? '1' : '0');
  } catch {
    /* 配额 / 隐私模式：忽略 */
  }
}

function toSec(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return null;
  return Math.floor(ms / 1000);
}

function parseExpiresMs(expiresAt: string | null | undefined): number | null {
  if (!expiresAt) return null;
  const ms = Date.parse(expiresAt);
  return Number.isFinite(ms) ? ms : null;
}

/**
 * 有效状态：ACTIVE / MITIGATED / PROVISIONAL 一旦过了 expiresAt 一律视为 EXPIRED；
 * INVALIDATED / EXPIRED 保持原状态（已失效优先于已过期）。
 */
export function effectiveZoneStatus(zone: MarketZone, nowMs: number): string {
  const status = zone.status ?? '';
  if (!(LIVE_ZONE_STATUSES as readonly string[]).includes(status)) return status;
  const expires = parseExpiresMs(zone.expiresAt);
  if (expires != null && expires <= nowMs) return 'EXPIRED';
  return status;
}

/** 图上是否绘制：状态为三种生效状态之一，且未过有效期。 */
export function isZoneVisibleOnChart(zone: MarketZone, nowMs: number): boolean {
  return (LIVE_ZONE_STATUSES as readonly string[]).includes(effectiveZoneStatus(zone, nowMs));
}

/**
 * 图上可见区域里最近的未来到期时间（毫秒）；没有可见区域、或可见区域都没有
 * 未来有效期时返回 null。已过期/不可见区域一律忽略，等于 nowMs 的到期按已过期处理。
 */
export function nextZoneExpiryMs(zones: MarketZone[], nowMs: number): number | null {
  let next: number | null = null;
  for (const zone of zones) {
    if (!isZoneVisibleOnChart(zone, nowMs)) continue;
    const expires = parseExpiresMs(zone.expiresAt);
    if (expires == null || expires <= nowMs) continue;
    if (next == null || expires < next) next = expires;
  }
  return next;
}

/** 区域方向 → 图表方向。未知方向返回 null（中性绘制）。 */
function zoneDirection(zone: MarketZone): 'bullish' | 'bearish' | null {
  if (zone.direction === 'BULL') return 'bullish';
  if (zone.direction === 'BEAR') return 'bearish';
  return null;
}

function zoneColor(direction: 'bullish' | 'bearish' | null): string {
  if (direction === 'bullish') return chartPalette.up;
  if (direction === 'bearish') return chartPalette.down;
  return chartPalette.legendMuted;
}

/**
 * 区域 → ChartStudyObjectView。价格不是有限正数、或上沿不大于下沿时返回 null
 * （坏数据丢弃，不打断整层绘制）。
 */
export function zoneToStudyObject(zone: MarketZone, nowMs: number): ChartStudyObjectView | null {
  const top = Number(zone.top);
  const bottom = Number(zone.bottom);
  if (!Number.isFinite(top) || !Number.isFinite(bottom)) return null;
  if (top <= 0 || bottom <= 0 || top <= bottom) return null;

  const anchorSec = toSec(zone.anchorTime);
  const confirmedSec = toSec(zone.confirmedAt);
  const invalidatedSec = toSec(zone.invalidatedAt);
  const direction = zoneDirection(zone);
  const status = effectiveZoneStatus(zone, nowMs);
  const style = ZONE_STATUS_STYLE[status] ?? ZONE_STATUS_STYLE.EXPIRED;
  const hideLabel = status === 'MITIGATED' || status === 'PROVISIONAL';
  return {
    instanceId: 'market-zones',
    id: `mz:${zone.publicId}`,
    type: 'marketZone',
    direction,
    label: ZONE_SHORT_LABELS[zone.zoneType] ?? zone.zoneType.slice(0, 4),
    status,
    color: zoneColor(direction),
    opacity: style.opacity,
    lineStyle: style.lineStyle,
    lineWidth: 1,
    labelSize: 'small',
    price: { top, bottom },
    anchorSec,
    // 绘制起点不早于确认时间：只有 confirmedAt 严格晚于 anchorTime 时才作为起点
    startSec: confirmedSec != null && anchorSec != null && confirmedSec > anchorSec ? confirmedSec : null,
    endSec: invalidatedSec,
    display: true,
    ...(hideLabel ? { hideLabel } : {}),
  };
}

/** 图上可见且几何合法的区域对象（合并与来源判定共用同一口径）。 */
function chartZoneObjects(zones: MarketZone[], nowMs: number): ChartStudyObjectView[] {
  const objects: ChartStudyObjectView[] = [];
  for (const zone of zones) {
    if (!isZoneVisibleOnChart(zone, nowMs)) continue;
    const object = zoneToStudyObject(zone, nowMs);
    if (!object || object.anchorSec == null) continue;
    objects.push(object);
  }
  return objects;
}

/** 数据来源：ready 且至少有一条图上可见的区域才是 backend。 */
export function resolveZoneSource(
  status: MarketZonesStatus,
  zones: MarketZone[],
  nowMs: number,
): ZoneSource {
  if (status === 'error') return 'local-error';
  if (status !== 'ready') return 'local-loading';
  return chartZoneObjects(zones, nowMs).length > 0 ? 'backend' : 'local-empty';
}

export type MergeMarketZonesOptions = {
  showZones: boolean;
  localPreview: boolean;
  nowMs: number;
};

/**
 * 把后端区域合并进图表研究视图。
 * - 关闭显示、或没有图上可见的区域时，原样返回 view（同一个引用）；
 * - 否则后端区域对象排在前面；本地四类对象默认丢弃、打开本地预览后改为预览样式；
 *   其余本地对象保持不变；排序沿用「价格带在前、水平线在后，同类按锚点升序」。
 * - view 为 null 时返回只含区域对象的合法视图。
 */
export function mergeMarketZones(
  view: ChartStudiesView | null,
  zones: MarketZone[],
  options: MergeMarketZonesOptions,
): ChartStudiesView | null {
  if (!options.showZones) return view;
  const backendObjects = chartZoneObjects(zones, options.nowMs);
  if (backendObjects.length === 0) return view;

  const localObjects: ChartStudyObjectView[] = [];
  for (const obj of view?.objects ?? []) {
    if (!LOCAL_ZONE_TYPE_SET.has(obj.type)) {
      localObjects.push(obj);
      continue;
    }
    if (!options.localPreview) continue;
    localObjects.push({
      ...obj,
      preview: true,
      hideLabel: true,
      opacity: obj.opacity / 2,
      lineStyle: 'dotted',
    });
  }

  const bandRank = (o: ChartStudyObjectView) => ('top' in o.price ? 0 : 1);
  const backendRank = (o: ChartStudyObjectView) => (o.instanceId === 'market-zones' ? 0 : 1);
  const objects = [...backendObjects, ...localObjects].sort(
    (a, b) =>
      bandRank(a) - bandRank(b) ||
      backendRank(a) - backendRank(b) ||
      (a.anchorSec ?? 0) - (b.anchorSec ?? 0),
  );

  if (!view) {
    return {
      series: [],
      fills: [],
      markers: [],
      eventsByTime: new Map(),
      objects,
      candleColors: new Map(),
      candleColorsSig: '',
      preview: null,
    };
  }
  return { ...view, objects };
}

export type ZoneCountdown =
  | { kind: 'none'; ms: 0 }
  | { kind: 'active'; ms: number }
  | { kind: 'expired'; ms: number };

/**
 * 有效期倒计时：expiresAt 为空/无法解析 → none；剩余毫秒 > 0 → active；
 * 等于或早于当前时间 → expired（临界值按已过期处理）。ms 为与当前时间的差值。
 */
export function zoneCountdown(expiresAt: string | null | undefined, nowMs: number): ZoneCountdown {
  const expires = parseExpiresMs(expiresAt);
  if (expires == null) return { kind: 'none', ms: 0 };
  const diff = expires - nowMs;
  return diff > 0 ? { kind: 'active', ms: diff } : { kind: 'expired', ms: diff };
}

export type ZoneCountdownParts = {
  days: number;
  hours: number;
  minutes: number;
  seconds: number;
};

/** 毫秒差 → 天/时/分/秒（向零取整；负数按 0 处理）。 */
export function splitCountdown(ms: number): ZoneCountdownParts {
  const total = Math.max(0, Math.floor(ms / 1000));
  return {
    days: Math.floor(total / 86400),
    hours: Math.floor((total % 86400) / 3600),
    minutes: Math.floor((total % 3600) / 60),
    seconds: total % 60,
  };
}

/** 失效价：看涨取区域下沿、看跌取区域上沿；无法解析返回 null。 */
export function zoneInvalidationPrice(zone: MarketZone): number | null {
  const raw = zone.direction === 'BULL' ? zone.bottom : zone.direction === 'BEAR' ? zone.top : null;
  if (raw == null) return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

const PANEL_STATUS_RANK: Record<string, number> = {
  ACTIVE: 0,
  MITIGATED: 1,
  PROVISIONAL: 2,
  INVALIDATED: 3,
  EXPIRED: 4,
};

/**
 * 面板排序：状态顺序 ACTIVE、MITIGATED、PROVISIONAL、INVALIDATED、EXPIRED，
 * 同状态内按锚点时间倒序。已过有效期的区域按 EXPIRED 排序。
 */
export function sortZonesForPanel(zones: MarketZone[], nowMs: number): MarketZone[] {
  const rank = (zone: MarketZone) => PANEL_STATUS_RANK[effectiveZoneStatus(zone, nowMs)] ?? 5;
  const anchorMs = (zone: MarketZone) => {
    const ms = Date.parse(zone.anchorTime);
    return Number.isFinite(ms) ? ms : 0;
  };
  return [...zones].sort((a, b) => rank(a) - rank(b) || anchorMs(b) - anchorMs(a));
}
