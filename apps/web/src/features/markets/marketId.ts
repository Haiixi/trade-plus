import type { AssetClass, MarketId } from './types';

export function toAssetClass(marketId: string): AssetClass {
  return marketId === 'crypto' ? 'CRYPTO' : 'CN_STOCK';
}

export function toMarketId(assetClass: AssetClass): MarketId {
  return assetClass === 'CRYPTO' ? 'crypto' : 'cn-stock';
}

export function marketLabel(marketId: string): string {
  return marketId === 'crypto' ? '加密货币现货' : 'A 股市场';
}

export function analysisPath(marketId: string, instrumentId: string): string {
  return `/markets/${marketId}/${encodeURIComponent(instrumentId)}`;
}

/** Derive market + display bits from `{VENUE}:{PRODUCT}:{SYMBOL}`. */
export function parseInstrumentId(instrumentId: string): {
  marketId: MarketId;
  assetClass: AssetClass;
  venue: string;
  symbol: string;
} {
  const parts = instrumentId.split(':');
  const venue = (parts[0] ?? '').toUpperCase();
  const symbol = parts[2] ?? instrumentId;
  const crypto = venue === 'BINANCE' || venue === 'OKX';
  return {
    marketId: crypto ? 'crypto' : 'cn-stock',
    assetClass: crypto ? 'CRYPTO' : 'CN_STOCK',
    venue,
    symbol,
  };
}

export function formatPrice(value?: string | null): string {
  if (value == null || value === '') return '—';
  const n = Number(value);
  if (Number.isNaN(n)) return value;
  return n.toLocaleString(undefined, { maximumFractionDigits: 8 });
}

export function formatPct(value?: string | null): { text: string; tone: 'success' | 'danger' | 'muted' } {
  if (value == null || value === '') return { text: '—', tone: 'muted' };
  const n = Number(value);
  if (Number.isNaN(n)) return { text: value, tone: 'muted' };
  const sign = n > 0 ? '+' : '';
  const text = `${sign}${n.toFixed(2)}%`;
  if (n > 0) return { text, tone: 'success' };
  if (n < 0) return { text, tone: 'danger' };
  return { text, tone: 'muted' };
}

export function formatAsOf(value?: string | null): string {
  if (!value) return '—';
  try {
    return new Date(value).toLocaleString();
  } catch {
    return value;
  }
}
