/**
 * 提醒中心筛选的纯函数模块（需求 §16.7：分类查询 + 筛选条件刷新后保持）：
 * - 筛选与分页状态全部存 URL，本模块负责 URL ↔ 状态的双向转换；
 * - 不依赖 DOM / React，可被 `node --experimental-strip-types --test` 直接加载。
 *
 * 路由由前端拼接：行情图 /markets/:marketId/:instrumentId、仓位风控 /position?account=、
 * 模拟盘 /paper?ac=、策略页 /strategies?id=。
 */
// 带 .ts 扩展：本模块会被 node --experimental-strip-types 直接加载（同 positionMath.ts 先例）
import { parseInstrumentId, toMarketId, analysisPath } from '../markets/marketId.ts';
import { formatLocaleDateTime } from '../../shared/enumLabels.ts';
import { ApiError, apiErrorText } from '../../shared/http/errors.ts';
import type { DictKey, UiLang } from '../../shared/i18n';
import type { AlertDetailLink, AlertEvent, AlertEventQuery, AlertFact } from './types';

export type AlertFilterLevel = '' | 'INFO' | 'WARN' | 'CRITICAL';
export type AlertFilterMarket = '' | 'CN_STOCK' | 'CRYPTO';
/** 时间范围预设；custom 使用 from / to（datetime-local 本地时间串）。 */
export type AlertTimeRange = 'all' | 'today' | '7d' | '30d' | 'custom';

/** 筛选状态（分页 page / size 另存，见 readPagination）。 */
export type AlertFilters = {
  level: AlertFilterLevel;
  market: AlertFilterMarket;
  instrumentId: string;
  eventType: string;
  range: AlertTimeRange;
  /** datetime-local 本地时间串（YYYY-MM-DDTHH:mm），仅 range=custom 时参与请求与 URL。 */
  from: string;
  to: string;
  q: string;
  unread: boolean;
};

export type AlertPagination = { page: number; size: number };

/** 解析后的请求时间区间；非法自定义区间返回 null（由界面提示）。 */
export type ResolvedTimeRange = { from: string | null; to: string | null };

export const DEFAULT_PAGE_SIZE = 20;
export const ALERT_PAGE_SIZES: readonly number[] = [20, 50, 100];

export const DEFAULT_ALERT_FILTERS: AlertFilters = {
  level: '',
  market: '',
  instrumentId: '',
  eventType: '',
  range: 'all',
  from: '',
  to: '',
  q: '',
  unread: false,
};

const LEVEL_VALUES: readonly AlertFilterLevel[] = ['', 'INFO', 'WARN', 'CRITICAL'];
const MARKET_VALUES: readonly AlertFilterMarket[] = ['', 'CN_STOCK', 'CRYPTO'];
const RANGE_VALUES: readonly AlertTimeRange[] = ['all', 'today', '7d', '30d', 'custom'];

/** datetime-local 的合法形态（浏览器可能带秒 / 毫秒）。 */
const LOCAL_DATETIME_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,3})?)?$/;

/** URL 里只接受白名单内的枚举值，非法值回退默认。 */
function pick<T extends string>(raw: string | null, allowed: readonly T[], fallback: T): T {
  return raw !== null && (allowed as readonly string[]).includes(raw) ? (raw as T) : fallback;
}

/** URL → 筛选状态；缺省键取默认值（与 toSearchParams 往返一致）。 */
export function readFilters(searchParams: URLSearchParams): AlertFilters {
  return {
    level: pick(searchParams.get('level'), LEVEL_VALUES, ''),
    market: pick(searchParams.get('market'), MARKET_VALUES, ''),
    instrumentId: searchParams.get('instrument') ?? '',
    eventType: searchParams.get('type') ?? '',
    range: pick(searchParams.get('range'), RANGE_VALUES, 'all'),
    from: searchParams.get('from') ?? '',
    to: searchParams.get('to') ?? '',
    q: searchParams.get('q') ?? '',
    unread: searchParams.get('unread') === '1',
  };
}

/** URL → 分页；page 只接受非负整数，size 只接受 20 / 50 / 100。 */
export function readPagination(searchParams: URLSearchParams): AlertPagination {
  const rawPage = Number.parseInt(searchParams.get('page') ?? '', 10);
  const page = Number.isInteger(rawPage) && rawPage > 0 ? rawPage : 0;
  const rawSize = Number.parseInt(searchParams.get('size') ?? '', 10);
  const size = ALERT_PAGE_SIZES.includes(rawSize) ? rawSize : DEFAULT_PAGE_SIZE;
  return { page, size };
}

/** 筛选 + 分页 → URL；默认值不写入，保持 URL 短小可分享。 */
export function toSearchParams(filters: AlertFilters, page: number, size: number): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.level) params.set('level', filters.level);
  if (filters.market) params.set('market', filters.market);
  if (filters.instrumentId) params.set('instrument', filters.instrumentId);
  if (filters.eventType) params.set('type', filters.eventType);
  if (filters.range !== 'all') params.set('range', filters.range);
  // 自定义区间才把 from / to 写进 URL；切回预设后不残留
  if (filters.range === 'custom' && filters.from) params.set('from', filters.from);
  if (filters.range === 'custom' && filters.to) params.set('to', filters.to);
  if (filters.q) params.set('q', filters.q);
  if (filters.unread) params.set('unread', '1');
  if (page > 0) params.set('page', String(page));
  if (size !== DEFAULT_PAGE_SIZE) params.set('size', String(size));
  return params;
}

/** datetime-local 本地时间串 → ISO；格式或日期非法返回 null。 */
function localDatetimeToIso(value: string): string | null {
  if (!LOCAL_DATETIME_RE.test(value)) return null;
  // 无时区后缀的 date-time 按 ES 规范解析为本地时间
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/**
 * 预设时间范围 → 请求用 ISO 区间：
 * - today：本地当天 0 点到现在；
 * - 7d / 30d：now 往前推（不设上界）；
 * - custom：用传入的 from / to，缺一端或 from ≥ to 返回 null；
 * - all：均为空。
 */
export function resolveTimeRange(
  range: AlertTimeRange,
  from: string,
  to: string,
  now: Date,
): ResolvedTimeRange | null {
  if (range === 'all') return { from: null, to: null };
  if (range === 'today') {
    const start = new Date(now);
    start.setHours(0, 0, 0, 0);
    return { from: start.toISOString(), to: now.toISOString() };
  }
  if (range === '7d' || range === '30d') {
    const days = range === '7d' ? 7 : 30;
    return { from: new Date(now.getTime() - days * 24 * 60 * 60 * 1000).toISOString(), to: null };
  }
  const fromIso = localDatetimeToIso(from);
  const toIso = localDatetimeToIso(to);
  if (!fromIso || !toIso || fromIso >= toIso) return null;
  return { from: fromIso, to: toIso };
}

/**
 * 筛选 → 后端查询参数对象（空值不传；unread 为 true 才传）。
 * 自定义区间非法时返回 null，调用方应提示而不是发请求。
 */
export function buildQuery(
  filters: AlertFilters,
  page: number,
  size: number,
  now: Date,
): AlertEventQuery | null {
  const range = resolveTimeRange(filters.range, filters.from, filters.to, now);
  if (range === null) return null;
  const q = filters.q.trim();
  return {
    ...(filters.unread ? { unread: true } : {}),
    ...(filters.level ? { level: filters.level } : {}),
    ...(filters.eventType ? { eventType: filters.eventType } : {}),
    ...(filters.market ? { market: filters.market } : {}),
    ...(filters.instrumentId ? { instrumentId: filters.instrumentId } : {}),
    ...(range.from ? { from: range.from } : {}),
    ...(range.to ? { to: range.to } : {}),
    ...(q ? { q } : {}),
    ...(page > 0 ? { page } : {}),
    ...(size !== DEFAULT_PAGE_SIZE ? { size } : {}),
  };
}

/** 是否有任一筛选生效（分页不算）；用于「清除筛选」按钮的显隐。 */
export function hasActiveFilters(filters: AlertFilters): boolean {
  return Boolean(
    filters.level ||
      filters.market ||
      filters.instrumentId ||
      filters.eventType ||
      filters.q ||
      filters.unread ||
      filters.range !== 'all',
  );
}

/**
 * 旧后端降级模式下「级别」与「只看未读」互斥（走查 F6）：
 * 旧后端带 unread=true 时会忽略 level，界面上就会出现「选了警告却显示全部未读」。
 * - 勾选「只看未读」→ 清掉已选级别；点某个级别 → 取消「只看未读」；
 * - 取消勾选、清空级别、其它筛选不受影响，原样透传。
 * 仅应在 legacyBackend 为 true 时调用；新后端支持组合筛选，直接用原 patch。
 */
export function applyLegacyExclusive(patch: Partial<AlertFilters>): Partial<AlertFilters> {
  if (patch.unread === true) return { ...patch, level: '' };
  if (patch.level) return { ...patch, unread: false };
  return patch;
}

/**
 * 语义化深链 → 站内路径；缺关键数据（如无 instrumentId / accountPublicId）返回 null，
 * 调用方不渲染该按钮。marketId 算法复用 features/markets/marketId.ts。
 */
export function buildAlertLink(
  link: AlertDetailLink,
  event?: Pick<AlertEvent, 'instrumentId' | 'assetClass'>,
): string | null {
  switch (link.kind) {
    case 'market': {
      const instrumentId = link.instrumentId || event?.instrumentId || '';
      if (!instrumentId) return null;
      const base = analysisPath(toMarketId(parseInstrumentId(instrumentId).assetClass), instrumentId);
      return link.interval ? `${base}?interval=${encodeURIComponent(link.interval)}` : base;
    }
    case 'position':
      return link.accountPublicId
        ? `/position?account=${encodeURIComponent(link.accountPublicId)}`
        : null;
    case 'paper': {
      // 账户的资产类别前端拿不到：ac 用事件上的 assetClass 兜底；
      // 带 accountPublicId 时同时定位到具体账户（P2），模拟盘页按它选中。
      const ac = event?.assetClass === 'CN_STOCK' || event?.assetClass === 'CRYPTO' ? event.assetClass : null;
      const account = link.accountPublicId
        ? `account=${encodeURIComponent(link.accountPublicId)}`
        : null;
      if (ac && account) return `/paper?ac=${ac}&${account}`;
      if (ac) return `/paper?ac=${ac}`;
      if (account) return `/paper?${account}`;
      return '/paper';
    }
    case 'strategy':
      return link.strategyPublicId
        ? `/strategies?id=${encodeURIComponent(link.strategyPublicId)}`
        : '/strategies';
    case 'trade':
      return link.tradeTaskPublicId
        ? `/trades?task=${encodeURIComponent(link.tradeTaskPublicId)}`
        : null;
    default:
      return null;
  }
}

/** 正文里的长尾小数（BigDecimal 全精度输出）：200.000000000000000000 → 200、6.170000000000000000 → 6.17。 */
const LONG_DECIMAL_RE = /-?\d+\.\d{9,}/g;

/** 只处理数字，不改其它内容；纯字符串去尾零，避免浮点精度丢失。 */
export function humanizeEventText(text: string): string {
  if (!text) return '';
  return text.replace(LONG_DECIMAL_RE, (raw) =>
    raw.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, ''),
  );
}

// ---- 历史提醒标题中文化（走查 F4；新后端会改写历史标题，届时自动不命中） ----

/**
 * 只认两种已知的历史标题格式，其余原样返回（已是中文的标题不会被匹配）：
 * - `^(BUY|SELL)\s*·\s*(编码)\s*(周期)$`（方向不分大小写）→ 「买入|卖出 · 短代码 周期」；
 * - `^(已成交|订单被拒)\s+(BUY|SELL)\s+(编码)$` → 「已成交|订单被拒 买入|卖出 短代码」。
 * 短代码 = 编码按冒号分段不少于 3 段时取最后一段（CN:SPOT:000019.SZ → 000019.SZ），其余原样。
 */
const TITLE_SIGNAL_RE = /^(BUY|SELL)\s*·\s*(\S+)\s+(\S+)$/i;
const TITLE_ORDER_RE = /^(已成交|订单被拒)\s+(BUY|SELL)\s+(\S+)$/i;

/** 编码短代码：分段不少于 3 段取最后一段，其余原样。 */
function instrumentShortCode(instrumentId: string): string {
  const parts = instrumentId.split(':');
  return parts.length >= 3 ? (parts[parts.length - 1] as string) : instrumentId;
}

export function humanizeAlertTitle(title: string): string {
  if (!title) return '';
  const signal = TITLE_SIGNAL_RE.exec(title);
  if (signal) {
    const direction = signal[1].toUpperCase() === 'BUY' ? '买入' : '卖出';
    return `${direction} · ${instrumentShortCode(signal[2] as string)} ${signal[3]}`;
  }
  const order = TITLE_ORDER_RE.exec(title);
  if (order) {
    const direction = order[2].toUpperCase() === 'BUY' ? '买入' : '卖出';
    return `${order[1]} ${direction} ${instrumentShortCode(order[3] as string)}`;
  }
  return title;
}

/**
 * 事件列表加载失败的界面文案（需求 §16.0 第 1、4 条：不出现英文技术文案，失败有明确提示）：
 * - ApiError：服务端返回了错误体，继续走 apiErrorText（后端中文消息优先）；
 * - 其它错误（后端没启动 / 网络断开时 fetch 抛 TypeError 等）：用
 *   alerts_load_failed 的三段式人话文案（发生了什么 → 为什么 → 怎么办）。
 */
export function eventsErrorText(
  err: unknown,
  lang: UiLang,
  t: (key: DictKey) => string,
): string {
  if (err instanceof ApiError) return apiErrorText(err, lang);
  return t('alerts_load_failed');
}

/**
 * 关键数值条目的显示文本（需求 §16.0「每个数字可解释」/ §16.7）：
 * - 有 `time`（时间类条目，ISO-8601 时刻）→ formatLocaleDateTime 按浏览器本地时区
 *   显示，与列表「时间」列同口径；坏值由 formatLocaleDateTime 回退原文；
 * - 没有 `time` → 显示 `value`（纯数字 / 文本类条目，旧后端兼容）；
 * - 两者都没有 → 返回 null，调用方不渲染该条。
 */
export function factDisplayText(fact: AlertFact, lang: UiLang): string | null {
  if (fact.time) return formatLocaleDateTime(fact.time, lang);
  if (fact.value != null && fact.value !== '') return fact.value;
  return null;
}
