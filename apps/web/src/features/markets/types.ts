import type {
  CustomIndicatorParamSpec,
  CustomIndicatorSeriesSpec,
} from '../indicators/types';

export type AssetClass = 'CN_STOCK' | 'CRYPTO';
export type MarketId = 'cn-stock' | 'crypto';
export type CandleInterval = '1m' | '5m' | '15m' | '1h' | '4h' | '1d' | '1w' | '1M' | '1y';
export type IndicatorKind = 'MA' | 'EMA' | 'BOLL' | 'MACD' | 'KDJ' | 'RSI';
export type MainIndicatorKind = 'MA' | 'EMA' | 'BOLL';
/** 副图：内置单选（MACD/KDJ/RSI）+ 自定义指标（`custom:${publicId}`）。 */
export type SubIndicatorKind = 'MACD' | 'KDJ' | 'RSI' | 'off' | `custom:${string}`;

export type { CustomIndicatorParamSpec, CustomIndicatorSeriesSpec };

export type CustomIndicatorSummary = {
  publicId: string;
  name: string;
  overlay: boolean;
  params: CustomIndicatorParamSpec[];
  series: CustomIndicatorSeriesSpec[];
  status: 'ACTIVE' | 'ERROR';
};

export type CustomIndicatorPoint = {
  openTime: string;
  values: Record<string, string>;
};

export type CustomIndicatorSeriesResponse = {
  instrumentId: string;
  interval: string;
  asOf?: string | null;
  indicator: { publicId: string; name: string; overlay: boolean };
  series: CustomIndicatorSeriesSpec[];
  points: CustomIndicatorPoint[];
};

export type Instrument = {
  instrumentId: string;
  assetClass: AssetClass;
  venue: string;
  symbol: string;
  name: string;
  baseCurrency?: string | null;
  quoteCurrency?: string | null;
  productType: string;
  status: string;
  lastPrice?: string | null;
  changePct?: string | null;
  volume?: string | null;
  asOf?: string | null;
  categories?: CategorySummary[];
};

export type CategorySummary = {
  categoryId: string;
  name: string;
  scope: string;
  slug?: string;
};

export type Category = {
  categoryId: string;
  scope: 'SYSTEM' | 'USER';
  assetClass: AssetClass;
  name: string;
  slug: string;
  description?: string | null;
  sortOrder?: number;
  instrumentCount?: number;
};

export type PageResult<T> = {
  items: T[];
  page: number;
  size: number;
  total: number;
};

export type Candle = {
  instrumentId: string;
  venue: string;
  interval: CandleInterval | string;
  openTime: string;
  open: string;
  high: string;
  low: string;
  close: string;
  volume: string;
  source: string;
  asOf: string;
};

export type CandleListResponse = {
  items: Candle[];
  source?: string | null;
  asOf?: string | null;
};

export type CnTrendPoint = {
  time: string;
  price: string;
  avgPrice: string | null;
  volume: string;
};

export type CnTrendResponse = {
  instrumentId: string;
  source: string;
  preClose: string | null;
  asOf: string;
  points: CnTrendPoint[];
};

export type IndicatorPoint = {
  openTime: string;
  values: Record<string, string>;
};

export type IndicatorSeries = {
  paramsHash: string;
  points: IndicatorPoint[];
};

export type IndicatorsResponse = {
  instrumentId: string;
  interval: string;
  asOf?: string | null;
  series: Partial<Record<IndicatorKind, IndicatorSeries>>;
};

export type RecomputeJob = {
  jobId: string;
  status: 'PENDING' | 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'CANCELLED';
  progressDone: number;
  progressTotal: number;
  errorMessage?: string | null;
  createdAt: string;
  startedAt?: string | null;
  finishedAt?: string | null;
};

export type CsvImportResponse = {
  instrumentsUpserted: number;
  candlesUpserted: number;
  categoriesUpserted: number;
  membershipsUpserted: number;
};

export type CryptoSyncResponse = {
  instrumentId: string;
  upsertedBars: number;
};
