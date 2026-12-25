import { apiFetch } from '../../shared/http';
import type {
  AssetClass,
  CandleInterval,
  CandleListResponse,
  Category,
  CryptoSyncResponse,
  CsvImportResponse,
  CnTrendResponse,
  CustomIndicatorSeriesResponse,
  CustomIndicatorSummary,
  IndicatorKind,
  IndicatorsResponse,
  Instrument,
  PageResult,
  RecomputeJob,
} from './types';

function qs(params: Record<string, string | number | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue;
    sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : '';
}

export async function fetchInstruments(opts: {
  assetClass: AssetClass;
  q?: string;
  categoryId?: string;
  page?: number;
  size?: number;
}): Promise<PageResult<Instrument>> {
  return apiFetch(
    `/api/v1/marketdata/instruments${qs({
      assetClass: opts.assetClass,
      q: opts.q,
      categoryId: opts.categoryId,
      page: opts.page ?? 0,
      size: opts.size ?? 50,
    })}`,
  );
}

export async function fetchInstrument(instrumentId: string): Promise<Instrument> {
  return apiFetch(
    `/api/v1/marketdata/instruments/${encodeURIComponent(instrumentId)}`,
  );
}

export async function fetchCategories(assetClass: AssetClass): Promise<Category[]> {
  const res = await apiFetch<{ items: Category[] }>(
    `/api/v1/marketdata/categories${qs({ assetClass })}`,
  );
  return res.items;
}

export async function fetchCandles(opts: {
  instrumentId: string;
  interval: CandleInterval;
  limit?: number;
  from?: string;
  to?: string;
}): Promise<CandleListResponse> {
  return apiFetch(
    `/api/v1/marketdata/candles${qs({
      instrumentId: opts.instrumentId,
      interval: opts.interval,
      limit: opts.limit ?? 300,
      from: opts.from,
      to: opts.to,
    })}`,
  );
}

export async function fetchIndicators(opts: {
  instrumentId: string;
  interval: CandleInterval;
  indicators: IndicatorKind[];
  limit?: number;
  /** 基础指标可配置参数（需求 #8）：非空时序列化为 `params=` query 参数（JSON）。 */
  params?: Record<string, Record<string, number>>;
}): Promise<IndicatorsResponse> {
  const params = opts.params && Object.keys(opts.params).length > 0 ? JSON.stringify(opts.params) : undefined;
  return apiFetch(
    `/api/v1/marketdata/indicators${qs({
      instrumentId: opts.instrumentId,
      interval: opts.interval,
      indicators: opts.indicators.join(','),
      limit: opts.limit ?? 300,
      params,
    })}`,
  );
}

/** 我的自定义指标（仅 ACTIVE 可上图表）；平台内置指标（isPlatform）不在此列，
 *  它经由图表产物的「平台内置」区块（fetchChartArtifacts）上图表。 */
export async function fetchCustomIndicatorList(): Promise<CustomIndicatorSummary[]> {
  const items = await apiFetch<
    (CustomIndicatorSummary & { status: 'ACTIVE' | 'ERROR'; isPlatform?: boolean })[]
  >('/api/v1/custom-indicators');
  return items.filter((i) => i.status === 'ACTIVE' && i.isPlatform !== true);
}

export async function fetchCustomIndicatorSeries(opts: {
  publicId: string;
  instrumentId: string;
  interval: CandleInterval;
  limit?: number;
  params?: Record<string, string>;
}): Promise<CustomIndicatorSeriesResponse> {
  return apiFetch(
    `/api/v1/custom-indicators/${encodeURIComponent(opts.publicId)}/series${qs({
      instrumentId: opts.instrumentId,
      interval: opts.interval,
      limit: opts.limit ?? 300,
      ...(opts.params ?? {}),
    })}`,
  );
}

export async function syncCrypto(body: {
  venue: 'BINANCE' | 'OKX';
  symbol: string;
  interval: CandleInterval;
  productType?: string;
  limit?: number;
}): Promise<CryptoSyncResponse> {
  return apiFetch('/api/v1/marketdata/sync/crypto', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function syncCn(body: {
  instrumentId: string;
  interval: CandleInterval;
  limit?: number;
}): Promise<CryptoSyncResponse> {
  return apiFetch('/api/v1/marketdata/sync/cn', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function fetchCnTrend(opts: {
  instrumentId: string;
  ndays?: number;
}): Promise<CnTrendResponse> {
  return apiFetch(
    `/api/v1/marketdata/cn-trend${qs({
      instrumentId: opts.instrumentId,
      ndays: opts.ndays ?? 1,
    })}`,
  );
}

export async function importCsv(files: {
  instruments?: File | null;
  candles?: File | null;
  categories?: File | null;
  memberships?: File | null;
}): Promise<CsvImportResponse> {
  const form = new FormData();
  if (files.instruments) form.append('instruments', files.instruments);
  if (files.candles) form.append('candles', files.candles);
  if (files.categories) form.append('categories', files.categories);
  if (files.memberships) form.append('memberships', files.memberships);
  return apiFetch('/api/v1/marketdata/import/csv', {
    method: 'POST',
    body: form,
  });
}

export async function startRecompute(body: {
  assetClass: AssetClass;
  instrumentIds?: string[] | null;
  intervals?: CandleInterval[];
  indicators?: IndicatorKind[];
}): Promise<{ jobId: string }> {
  return apiFetch('/api/v1/marketdata/indicators/recompute', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function fetchRecomputeJobs(): Promise<RecomputeJob[]> {
  const res = await apiFetch<{ items: RecomputeJob[] }>(
    '/api/v1/marketdata/indicators/recompute',
  );
  return res.items;
}

export async function fetchRecomputeJob(jobId: string): Promise<RecomputeJob> {
  return apiFetch(`/api/v1/marketdata/indicators/recompute/${encodeURIComponent(jobId)}`);
}

export async function cancelRecompute(jobId: string): Promise<RecomputeJob> {
  return apiFetch(
    `/api/v1/marketdata/indicators/recompute/${encodeURIComponent(jobId)}/cancel`,
    { method: 'POST' },
  );
}
