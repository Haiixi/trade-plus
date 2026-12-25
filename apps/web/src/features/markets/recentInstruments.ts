export type RecentInstrument = {
  instrumentId: string;
  marketId: string;
  name: string;
  at: number;
};

const KEY = 'tp_recent_instruments';
const LIMIT = 12;

/** 同一标的可能以 `CN:SPOT:000001.SZ` 与 `000001.SZ` 两种写法出现，统一按代码去重。 */
function symbolKey(instrumentId: string): string {
  return instrumentId.split(':').pop() || instrumentId;
}

function read(): RecentInstrument[] {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as RecentInstrument[];
    const valid = Array.isArray(parsed) ? parsed.filter((x) => x && x.instrumentId) : [];
    // 历史数据里可能同时存在短 ID 与完整 ID：按代码折叠成一条，保留完整 ID 的写法。
    const indexBySymbol = new Map<string, number>();
    const items: RecentInstrument[] = [];
    for (const item of valid) {
      const key = symbolKey(item.instrumentId);
      const index = indexBySymbol.get(key);
      if (index === undefined) {
        indexBySymbol.set(key, items.length);
        items.push(item);
        continue;
      }
      const prev = items[index];
      if (!prev) continue;
      const keepFullId = prev.instrumentId.includes(':') || !item.instrumentId.includes(':');
      items[index] = {
        ...prev,
        ...item,
        instrumentId: keepFullId ? prev.instrumentId : item.instrumentId,
        at: Math.max(prev.at ?? 0, item.at ?? 0),
      };
    }
    return items;
  } catch {
    return [];
  }
}

function write(items: RecentInstrument[]): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(items.slice(-LIMIT)));
  } catch {
    /* 忽略配额错误 */
  }
  window.dispatchEvent(new Event('tp-recent-changed'));
}

export function listRecent(): RecentInstrument[] {
  return read();
}

/**
 * 记录最近浏览的标的。
 *
 * <p>保持稳定顺序：已存在只更新时间戳，不移动位置；新标的追加到末尾。
 * 当前选中的标的由 UI 固定在最前面展示，避免点击后整条列表跳动。
 */
export function recordRecent(input: { instrumentId: string; marketId: string; name?: string }): void {
  if (!input.instrumentId) return;
  const name = input.name?.trim() || input.instrumentId.split(':').pop() || input.instrumentId;
  const items = read();
  const key = symbolKey(input.instrumentId);
  const index = items.findIndex((item) => symbolKey(item.instrumentId) === key);
  if (index >= 0) {
    const existing = items[index];
    const instrumentId =
      existing.instrumentId.includes(':') && !input.instrumentId.includes(':')
        ? existing.instrumentId
        : input.instrumentId;
    items[index] = { ...existing, instrumentId, name, marketId: input.marketId, at: Date.now() };
  } else {
    items.push({ instrumentId: input.instrumentId, marketId: input.marketId, name, at: Date.now() });
  }
  write(items);
}

export function removeRecent(instrumentId: string): void {
  if (!instrumentId) return;
  write(read().filter((item) => item.instrumentId !== instrumentId));
}

export function clearRecent(): void {
  write([]);
}

const LAST_MARKET_KEY = 'tp_last_market';

export function rememberMarket(marketId: string): void {
  try {
    localStorage.setItem(LAST_MARKET_KEY, marketId);
  } catch {
    /* 忽略 */
  }
}

export function lastMarket(): string {
  try {
    const value = localStorage.getItem(LAST_MARKET_KEY);
    return value === 'crypto' ? 'crypto' : 'cn-stock';
  } catch {
    return 'cn-stock';
  }
}
