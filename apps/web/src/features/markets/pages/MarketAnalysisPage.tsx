import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import { ChartParamControl } from '../components/ChartParamControl';
import {
  isLayerHiddenOn,
  loadHiddenIntervals,
  loadStyleOverrides,
  saveHiddenIntervals,
  saveStyleOverrides,
  type ObjectStyleOverrides,
} from '../chartObjectStyle';
import { paramDisplayName } from '../paramDisplay';
import { addGroupItem, fetchGroupItems, getDefaultGroup, removeGroupItem } from '../../watchlists/api';
import {
  fetchCandles,
  fetchCnTrend,
  fetchCustomIndicatorList,
  fetchCustomIndicatorSeries,
  fetchIndicators,
  fetchInstrument,
  syncCn,
  syncCrypto,
} from '../api';
import {
  compileChartStudy,
  fetchChartArtifacts,
  type ChartArtifact,
  type ChartParamValue,
  type ChartCandleRow,
  type ChartCompileError,
  type ChartCompileSuccess,
  type ChartStudyKind,
} from '../chartStudiesApi';
import {
  buildChartStudiesView,
  type ChartStudiesDisplayToggles,
} from '../chartStudyRender';
import type { ChartStudySelection } from '../useChartStudies';
import { useChartStudies } from '../useChartStudies';
import { CandleChart } from '../components/CandleChart';
import { IntradayTrendChart } from '../components/IntradayTrendChart';
import { MainIndicatorPicker, SubIndicatorPicker } from '../components/IndicatorPicker';
import { ChartStudyPicker, type ChartStudyImportResult } from '../components/ChartStudyPicker';
import { ChartStudyLayers } from '../components/ChartStudyLayers';
import {
  formatAsOf,
  formatPct,
  formatPrice,
  toAssetClass,
} from '../marketId';
import type {
  Candle,
  CandleInterval,
  CnTrendPoint,
  CustomIndicatorSeriesResponse,
  CustomIndicatorSummary,
  IndicatorKind,
  IndicatorsResponse,
  Instrument,
  MainIndicatorKind,
  SubIndicatorKind,
} from '../types';
import { connectMarketdataWs, type MarketdataFrame, type MarketdataWs } from '../ws';

type ChartPeriod = 'trend' | CandleInterval;

const PERIODS: { key: CandleInterval; label: string }[] = [
  { key: '5m', label: '5 分' },
  { key: '15m', label: '15 分' },
  { key: '1h', label: '1 小时' },
  { key: '4h', label: '4 小时' },
  { key: '1d', label: '日 K' },
  { key: '1w', label: '周 K' },
  { key: '1M', label: '月 K' },
  { key: '1y', label: '年 K' },
];

const CN_PERIODS: { key: ChartPeriod; label: string }[] = [
  { key: 'trend', label: '分时' },
  ...PERIODS.filter((period) => period.key !== '4h'),
];
const CRYPTO_PERIODS: { key: ChartPeriod; label: string }[] = PERIODS;
const CN_INTRADAY = new Set<CandleInterval>(['5m', '15m', '1h']);
const CRYPTO_SYNCABLE = new Set<CandleInterval>(['5m', '15m', '1h', '4h', '1d', '1w', '1M']);

const PAGE_SIZE = 300;
const CUSTOM_PARAMS_STORAGE_KEY = 'tradepulse.customIndicatorParams';
const CHART_LAYER_TOGGLES_STORAGE_KEY = 'tradepulse.chartLayerToggles';
/** 图层开关持久化的键数上限：超出时丢弃最早写入的键，防止无限增长。 */
const CHART_LAYER_TOGGLES_MAX_KEYS = 2000;

function loadCustomParams(): Record<string, Record<string, string>> {
  try {
    return JSON.parse(localStorage.getItem(CUSTOM_PARAMS_STORAGE_KEY) ?? '{}');
  } catch {
    return {};
  }
}

/** 读取持久化的图层开关：任何异常/形状不对都回退 {}，只接受布尔值。 */
function loadLayerToggles(): ChartStudiesDisplayToggles {
  try {
    const raw = localStorage.getItem(CHART_LAYER_TOGGLES_STORAGE_KEY);
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const out: ChartStudiesDisplayToggles = {};
    for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
      if (typeof value === 'boolean') out[key] = value;
    }
    return out;
  } catch {
    return {};
  }
}

function isCandleInterval(period: ChartPeriod): period is CandleInterval {
  return period !== 'trend';
}

/** 图表产物参数的本地校验（与自定义指标同规则）：非法/越界不发请求。 */
function validateChartParams(
  artifact: ChartArtifact,
  raw: Record<string, string>,
): { ok: true; values: Record<string, ChartParamValue> } | { ok: false; message: string } {
  const values: Record<string, ChartParamValue> = {};
  for (const spec of artifact.params) {
    const v = raw[spec.key];
    // Switch / enum / color arrive as strings from the panel and are validated by kind.
    if (spec.type === 'bool') {
      if (v === undefined || v === '') {
        values[spec.key] = spec.default === true;
      } else {
        values[spec.key] = v === 'true' || v === '1';
      }
      continue;
    }
    if (spec.type === 'enum') {
      const options = spec.options ?? [];
      if (v === undefined || v === '') {
        values[spec.key] = String(spec.default);
      } else if (!options.includes(v)) {
        return { ok: false, message: `${artifact.name}: ${spec.key}=${v} is not one of ${options.join('/')}` };
      } else {
        values[spec.key] = v;
      }
      continue;
    }
    if (spec.type === 'timeframe') {
      const fallback = typeof spec.default === 'string' ? spec.default : '';
      if (v === undefined || v === '') {
        values[spec.key] = fallback;
      } else if (!/^(?:\d{1,4}[mhHdDwW]|[1-9]\d{0,3}|[DWM])$/.test(v)) {
        return { ok: false, message: `${artifact.name}: ${spec.key}=${v} must be a timeframe like 15m or 1D` };
      } else {
        values[spec.key] = v;
      }
      continue;
    }
    if (spec.type === 'color') {
      const fallback = typeof spec.default === 'string' ? spec.default : '#7a6ff0';
      if (v === undefined || v === '') {
        values[spec.key] = fallback;
      } else if (!/^#[0-9A-Fa-f]{6}$/.test(v)) {
        return { ok: false, message: `${artifact.name}: ${spec.key}=${v} must be #RRGGBB` };
      } else {
        values[spec.key] = v.toUpperCase();
      }
      continue;
    }
    const fallback = typeof spec.default === 'number' ? spec.default : 0;
    if (v === undefined || v === '') {
      values[spec.key] = fallback;
      continue;
    }
    const n = Number(v);
    if (!Number.isFinite(n)) {
      return { ok: false, message: `${artifact.name}: ${spec.key}=${v} is not a number` };
    }
    if (spec.type === 'int' && !Number.isInteger(n)) {
      return { ok: false, message: `${artifact.name}: ${spec.key} must be an integer` };
    }
    if (spec.min !== undefined && n < spec.min) {
      return { ok: false, message: `${artifact.name}: ${spec.key}=${v} below min ${spec.min}` };
    }
    if (spec.max !== undefined && n > spec.max) {
      return { ok: false, message: `${artifact.name}: ${spec.key}=${v} above max ${spec.max}` };
    }
    values[spec.key] = n;
  }
  return { ok: true, values };
}
export function MarketAnalysisPage() {
  const { marketId = 'cn-stock', instrumentId: rawId = '' } = useParams();
  const instrumentId = decodeURIComponent(rawId);
  const assetClass = toAssetClass(marketId);

  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [period, setPeriod] = useState<ChartPeriod>(assetClass === 'CN_STOCK' ? 'trend' : '1d');
  const [mainIndicators, setMainIndicators] = useState<MainIndicatorKind[]>(['MA']);
  const [subIndicator, setSubIndicator] = useState<SubIndicatorKind>('MACD');
  const [candles, setCandles] = useState<Candle[]>([]);
  const [trendPoints, setTrendPoints] = useState<CnTrendPoint[]>([]);
  const [preClose, setPreClose] = useState<string | null>(null);
  const [indicators, setIndicators] = useState<IndicatorsResponse | null>(null);
  const [customIndicators, setCustomIndicators] = useState<CustomIndicatorSummary[]>([]);
  const [customMainIds, setCustomMainIds] = useState<string[]>([]);
  const [customParams, setCustomParams] = useState<Record<string, Record<string, string>>>(
    loadCustomParams,
  );
  const [customSeries, setCustomSeries] = useState<
    Record<string, CustomIndicatorSeriesResponse>
  >({});
  const [customError, setCustomError] = useState<string | null>(null);
  const [chartArtifacts, setChartArtifacts] = useState<ChartArtifact[]>([]);
  const [chartStudyIds, setChartStudyIds] = useState<string[]>([]);
  const [chartParams, setChartParams] = useState<Record<string, Record<string, string>>>({});
  const [layerToggles, setLayerToggles] = useState<ChartStudiesDisplayToggles>(loadLayerToggles);
  /** 「样式」页签：逐图层的逐元素线型/线宽/字号覆盖（本地持久化）。 */
  const [objectStyles, setObjectStyles] = useState<ObjectStyleOverrides>(loadStyleOverrides);
  /** 「可见范围」页签：图层在哪些周期上隐藏。 */
  const [hiddenIntervals, setHiddenIntervals] = useState<Record<string, string[]>>(loadHiddenIntervals);
  const [importOpen, setImportOpen] = useState(false);
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState<ChartStudyImportResult | null>(null);
  const [asOf, setAsOf] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [starred, setStarred] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [hasMoreOlder, setHasMoreOlder] = useState(true);
  const loadingOlderRef = useRef(false);
  /** 研究层历史是否已翻到起点（K 线侧先到头时也要独立判断，避免每帧都打 /history）。 */
  const studyHistoryExhaustedRef = useRef(false);
  /** 图表研究层的历史翻页（会话建立后由 useChartStudies 填入；向左滚动时同步补旧图层）。 */
  const studyHistoryRef = useRef<((pageSize?: number) => Promise<{ loaded: number; hasMore: boolean }>) | null>(
    null,
  );
  const candlesRef = useRef(candles);
  candlesRef.current = candles;
  const instrumentIdRef = useRef(instrumentId);
  instrumentIdRef.current = instrumentId;

  const isTrend = period === 'trend';
  const candleInterval = isCandleInterval(period) ? period : '1d';
  const candleIntervalRef = useRef(candleInterval);
  candleIntervalRef.current = candleInterval;
  /** 图表会话是否激活：至少选中一个图表产物（分时视图不激活）。 */
  const chartSessionActive = !isTrend && chartStudyIds.length > 0;

  const indicatorList = useMemo(() => {
    if (isTrend) return [] as IndicatorKind[];
    const list: IndicatorKind[] = [];
    if (mainIndicators.includes('MA')) list.push('MA');
    if (mainIndicators.includes('EMA')) list.push('EMA');
    if (mainIndicators.includes('BOLL')) list.push('BOLL');
    if (subIndicator === 'MACD') list.push('MACD');
    if (subIndicator === 'KDJ') list.push('KDJ');
    if (subIndicator === 'RSI') list.push('RSI');
    return list;
  }, [isTrend, mainIndicators, subIndicator]);

  useEffect(() => {
    setPeriod(assetClass === 'CN_STOCK' ? 'trend' : '1d');
  }, [assetClass, instrumentId]);

  // 分时模式只支持 MACD 副图：KDJ/RSI/custom:* 统一回落，避免残留选项导致副图空白
  useEffect(() => {
    if (isTrend && subIndicator !== 'MACD' && subIndicator !== 'off') setSubIndicator('MACD');
  }, [isTrend, subIndicator]);

  useEffect(() => {
    let cancelled = false;
    fetchInstrument(instrumentId)
      .then((inst) => {
        if (!cancelled) setInstrument(inst);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      });
    return () => {
      cancelled = true;
    };
  }, [instrumentId]);

  const loadTrend = useCallback(async () => {
    const trend = await fetchCnTrend({ instrumentId, ndays: 1 });
    setTrendPoints(trend.points);
    setPreClose(trend.preClose);
    setCandles([]);
    setIndicators(null);
    setHasMoreOlder(false);
    setAsOf(trend.asOf);
  }, [instrumentId]);

  const loadCandles = useCallback(async () => {
    let candleRes = await fetchCandles({
      instrumentId,
      interval: candleInterval,
      limit: PAGE_SIZE,
    });
    const needCnPull =
      assetClass === 'CN_STOCK' &&
      CN_INTRADAY.has(candleInterval) &&
      candleRes.items.length === 0;
    const needCryptoPull =
      assetClass === 'CRYPTO' &&
      CRYPTO_SYNCABLE.has(candleInterval) &&
      candleRes.items.length === 0;
    if (needCnPull || needCryptoPull) {
      setSyncing(true);
      try {
        if (needCnPull) {
          await syncCn({ instrumentId, interval: candleInterval, limit: PAGE_SIZE });
        } else {
          const inst = await fetchInstrument(instrumentId);
          const venue = inst.venue === 'OKX' ? 'OKX' : 'BINANCE';
          await syncCrypto({
            venue,
            symbol: inst.symbol,
            interval: candleInterval,
            productType: inst.productType,
          });
        }
        candleRes = await fetchCandles({
          instrumentId,
          interval: candleInterval,
          limit: PAGE_SIZE,
        });
      } finally {
        setSyncing(false);
      }
    }
    setTrendPoints([]);
    setPreClose(null);
    setCandles(candleRes.items);
    setHasMoreOlder(candleRes.items.length >= PAGE_SIZE);
    setAsOf(candleRes.asOf ?? candleRes.items[0]?.asOf ?? null);
  }, [assetClass, candleInterval, instrumentId]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    void (async () => {
      try {
        if (isTrend) await loadTrend();
        else await loadCandles();
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
        else setError(isTrend ? '加载分时失败' : '加载 K 线失败');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [isTrend, loadCandles, loadTrend]);

  useEffect(() => {
    let cancelled = false;
    if (isTrend || indicatorList.length === 0) {
      setIndicators(null);
      return;
    }
    const limit = Math.min(Math.max(candles.length, PAGE_SIZE), 2000);
    fetchIndicators({
      instrumentId,
      interval: candleInterval,
      indicators: indicatorList,
      limit,
    })
      .then((ind) => {
        if (cancelled) return;
        setIndicators(ind);
        if (ind.asOf) setAsOf(ind.asOf);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      });
    return () => {
      cancelled = true;
    };
  }, [instrumentId, candleInterval, indicatorList, candles.length, isTrend]);

  // ---- 自定义指标 ----

  useEffect(() => {
    let cancelled = false;
    fetchCustomIndicatorList()
      .then((items) => {
        if (cancelled) return;
        setCustomIndicators(items);
        // 清理已删除/失效的选择
        const okMain = items.filter((i) => i.overlay).map((i) => i.publicId);
        setCustomMainIds((prev) => prev.filter((id) => okMain.includes(id)));
        setSubIndicator((prev) => {
          if (!prev.startsWith('custom:')) return prev;
          const id = prev.slice('custom:'.length);
          return items.some((i) => !i.overlay && i.publicId === id) ? prev : 'MACD';
        });
      })
      .catch(() => {
        if (!cancelled) setCustomIndicators([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    localStorage.setItem(CUSTOM_PARAMS_STORAGE_KEY, JSON.stringify(customParams));
  }, [customParams]);

  const customSubId = subIndicator.startsWith('custom:')
    ? subIndicator.slice('custom:'.length)
    : null;
  const customMainList = customIndicators.filter(
    (c) => c.overlay && customMainIds.includes(c.publicId),
  );
  const customSub = customIndicators.find((c) => !c.overlay && c.publicId === customSubId) ?? null;

  /** 发请求前的本地校验：非法/越界/非整数不发请求，直接标错（避免后端 400 被吞）。 */
  function validateParams(
    item: CustomIndicatorSummary,
  ): { ok: true; values: Record<string, string> } | { ok: false; message: string } {
    const raw = customParams[item.publicId] ?? {};
    const values: Record<string, string> = {};
    for (const spec of item.params) {
      const v = raw[spec.key];
      if (v === undefined || v === '') {
        values[spec.key] = String(spec.default);
        continue;
      }
      const n = Number(v);
      if (!Number.isFinite(n)) {
        return { ok: false, message: `${item.name}：参数 ${spec.key}=${v} 不是数字` };
      }
      if (spec.type === 'int' && !Number.isInteger(n)) {
        return { ok: false, message: `${item.name}：参数 ${spec.key} 必须是整数` };
      }
      if (spec.min !== undefined && n < spec.min) {
        return { ok: false, message: `${item.name}：参数 ${spec.key}=${v} 低于下限 ${spec.min}` };
      }
      if (spec.max !== undefined && n > spec.max) {
        return { ok: false, message: `${item.name}：参数 ${spec.key}=${v} 高于上限 ${spec.max}` };
      }
      values[spec.key] = v;
    }
    return { ok: true, values };
  }

  // 会话激活时，主图自定义指标改由图表会话计算并渲染，旧序列拉取跳过它们（避免画两遍）
  const legacyCustomMainList = chartSessionActive ? [] : customMainList;
  const selectedCustoms = [...legacyCustomMainList, ...(customSub ? [customSub] : [])];
  const paramsSignature = selectedCustoms
    .map((c) => `${c.publicId}:${JSON.stringify(customParams[c.publicId] ?? {})}`)
    .join('|');
  const customFetchKey = selectedCustoms.map((c) => c.publicId).join(',');
  // 参数键入做轻量延迟：避免每键击一次沙箱计算
  const deferredParamsSignature = useDeferredValue(paramsSignature);

  useEffect(() => {
    let cancelled = false;
    if (isTrend || customFetchKey === '') {
      setCustomSeries({});
      setCustomError(null);
      return;
    }
    const ids = customFetchKey.split(',');
    // 本地校验不过 → 不发请求，直接展示错误
    for (const item of selectedCustoms) {
      const check = validateParams(item);
      if (!check.ok) {
        setCustomSeries({});
        setCustomError(check.message);
        return;
      }
    }
    setCustomError(null);
    setCustomSeries({}); // 先清旧数据：避免快速切标的时旧序列画到新图上
    const limit = Math.min(Math.max(candles.length, PAGE_SIZE), 2000);
    void (async () => {
      const results = await Promise.allSettled(
        ids.map((publicId) => {
          const item = customIndicators.find((c) => c.publicId === publicId);
          const check = item ? validateParams(item) : null;
          return fetchCustomIndicatorSeries({
            publicId,
            instrumentId,
            interval: candleInterval,
            limit,
            params: check && check.ok ? check.values : {},
          });
        }),
      );
      if (cancelled) return;
      const next: Record<string, CustomIndicatorSeriesResponse> = {};
      const errors: string[] = [];
      results.forEach((r, i) => {
        if (r.status === 'fulfilled') next[ids[i]] = r.value;
        else if (r.reason instanceof ApiError) errors.push(`${r.reason.code}: ${r.reason.message}`);
      });
      setCustomSeries(next);
      if (errors.length > 0) setCustomError(`指标计算失败 — ${errors[0]}`);
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [instrumentId, candleInterval, customFetchKey, deferredParamsSignature, candles.length, isTrend]);

  /** 参数面板显示原始输入（允许空串），不回弹默认值。 */
  function rawParamValue(item: CustomIndicatorSummary, key: string): string {
    const v = customParams[item.publicId]?.[key];
    const spec = item.params.find((p) => p.key === key);
    return v === undefined || v === '' ? String(spec?.default ?? '') : v;
  }

  function setParamValue(publicId: string, key: string, value: string) {
    setCustomParams((prev) => ({
      ...prev,
      [publicId]: { ...(prev[publicId] ?? {}), [key]: value },
    }));
  }

  const paramsEditable = [...customMainList, ...(customSub ? [customSub] : [])].filter(
    (c) => c.params.length > 0,
  );

  const loadOlderCandles = useCallback(async () => {
    if (isTrend || loadingOlderRef.current) return;
    const current = candlesRef.current;
    if (current.length === 0) return;

    // K 线与图表研究是两条独立的历史：
    // 页面拉 K 线的 limit 是 min(max(count, PAGE_SIZE), 2000)，数据集不超过 2000 根时一次
    // 就拿完了，`to=` 再往回要必然是空——此时研究层（点/事件/对象）仍可能还有更早的一页，
    // 所以「K 线侧已到起点」不能变成「研究层也停止翻页」。
    if (!hasMoreOlder) {
      if (studyHistoryExhaustedRef.current) return;
      const studyPage = await studyHistoryRef.current?.(PAGE_SIZE).catch(() => null);
      if (studyPage && studyPage.hasMore === false) {
        studyHistoryExhaustedRef.current = true;
      }
      return;
    }

    const oldest = [...current].sort(
      (a, b) => new Date(a.openTime).getTime() - new Date(b.openTime).getTime(),
    )[0];
    loadingOlderRef.current = true;
    try {
      const older = await fetchCandles({
        instrumentId,
        interval: candleInterval,
        limit: PAGE_SIZE,
        to: oldest.openTime,
      });
      if (older.items.length === 0) {
        setHasMoreOlder(false);
        void studyHistoryRef.current?.(PAGE_SIZE).catch(() => {});
        return;
      }
      setHasMoreOlder(older.items.length >= PAGE_SIZE);
      setCandles((prev) => {
        const seen = new Set(prev.map((c) => c.openTime));
        const merged = [...older.items.filter((c) => !seen.has(c.openTime)), ...prev];
        return merged.sort(
          (a, b) => new Date(a.openTime).getTime() - new Date(b.openTime).getTime(),
        );
      });
      // 同一屏向左翻页时，图表研究层也要补更早的点与事件（只补旧数据，实时侧不被覆盖）
      void studyHistoryRef.current?.(PAGE_SIZE).catch(() => {});
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
    } finally {
      loadingOlderRef.current = false;
    }
  }, [hasMoreOlder, instrumentId, candleInterval, isTrend]);

  async function reloadSeries() {
    setLoading(true);
    setError(null);
    try {
      if (isTrend) await loadTrend();
      else {
        setHasMoreOlder(true);
        await loadCandles();
        if (indicatorList.length > 0) {
          const ind = await fetchIndicators({
            instrumentId,
            interval: candleInterval,
            indicators: indicatorList,
            limit: Math.min(Math.max(candlesRef.current.length, PAGE_SIZE), 2000),
          });
          setIndicators(ind);
          if (ind.asOf) setAsOf(ind.asOf);
        } else {
          setIndicators(null);
        }
      }
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      else setError(isTrend ? '加载分时失败' : '加载 K 线失败');
    } finally {
      setLoading(false);
    }
  }

  // 行情 WS：K 线推送直入 candles；图表协议帧经 frameHandlerRef 转交图表会话 hook。
  // 连接句柄存进 state（ws），供图表会话 hook 作为依赖复用。
  const frameHandlerRef = useRef<((frame: MarketdataFrame) => void) | null>(null);
  const [ws, setWs] = useState<MarketdataWs | null>(null);
  const handleCandle = useCallback((candle: Candle) => {
    if (candle.instrumentId !== instrumentIdRef.current) return;
    if (candle.interval !== candleIntervalRef.current) return;
    setCandles((prev) => {
      const next = [...prev];
      const idx = next.findIndex((c) => c.openTime === candle.openTime);
      if (idx >= 0) next[idx] = candle;
      else next.push(candle);
      return next;
    });
    setAsOf(candle.asOf);
  }, []);

  useEffect(() => {
    if (isTrend) return;
    const conn = connectMarketdataWs(handleCandle, {
      onFrame: (frame) => frameHandlerRef.current?.(frame),
    });
    setWs(conn);
    conn.subscribe(instrumentId, candleInterval);
    return () => {
      setWs(null);
      conn.unsubscribe(instrumentId, candleInterval);
      conn.close();
    };
  }, [handleCandle, instrumentId, candleInterval, isTrend]);

  // ---- 图表会话（信号策略 + 会话挂载的自定义指标） ----

  const refreshChartArtifacts = useCallback(() => {
    fetchChartArtifacts()
      .then((items) => setChartArtifacts(items))
      .catch(() => setChartArtifacts([]));
  }, []);

  useEffect(() => {
    refreshChartArtifacts();
  }, [refreshChartArtifacts]);

  const onChartImport = useCallback(
    async (kind: ChartStudyKind, sourceText: string) => {
      setImporting(true);
      setImportResult(null);
      try {
        const res = await compileChartStudy({ studyKind: kind, sourceText });
        if (res.status === 200 || res.status === 201) {
          const ok = res.body as ChartCompileSuccess;
          setImportResult({ ok: true, text: `编译成功：${ok.name}（已挂载到图表）` });
          refreshChartArtifacts();
          setChartStudyIds((prev) =>
            prev.includes(ok.artifactId) ? prev : [...prev, ok.artifactId],
          );
        } else {
          const errBody = res.body as ChartCompileError;
          const diag = (errBody.diagnostics ?? [])
            .map((d) => (d.line != null ? `行 ${d.line}：${d.message}` : d.message))
            .join('\n');
          setImportResult({
            ok: false,
            text:
              diag ||
              `${errBody.code ?? 'ERROR'}: ${errBody.message ?? `编译失败（HTTP ${res.status}）`}`,
          });
        }
      } catch (err) {
        setImportResult({
          ok: false,
          text: err instanceof ApiError ? `${err.code}: ${err.message}` : '编译请求失败',
        });
      } finally {
        setImporting(false);
      }
    },
    [refreshChartArtifacts],
  );

  /** 图表产物的参数输入（显示原始串；未输入时回显声明的默认值，清空仍表示"用默认值"）。 */

  function setChartParamValue(artifactId: string, key: string, value: string) {
    setChartParams((prev) => ({
      ...prev,
      [artifactId]: { ...(prev[artifactId] ?? {}), [key]: value },
    }));
  }

  /** 会话参数本地校验错误（有错误时不为该实例创建会话）。 */
  const chartParamError = useMemo(() => {
    if (!chartSessionActive) return null;
    for (const artifactId of chartStudyIds) {
      const art = chartArtifacts.find((a) => a.artifactId === artifactId);
      if (!art) continue;
      const check = validateChartParams(art, chartParams[artifactId] ?? {});
      if (!check.ok) return check.message;
    }
    for (const publicId of customMainIds) {
      const item = customIndicators.find((c) => c.publicId === publicId);
      if (!item || !item.overlay) continue;
      const check = validateParams(item);
      if (!check.ok) return check.message;
    }
    return null;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chartSessionActive, chartStudyIds, chartArtifacts, chartParams, customMainIds, customIndicators]);

  const studySelections = useMemo(() => {
    if (!chartSessionActive) return [] as ChartStudySelection[];
    const list: ChartStudySelection[] = [];
    chartStudyIds.forEach((artifactId, i) => {
      const art = chartArtifacts.find((a) => a.artifactId === artifactId);
      if (!art) return;
      // 「可见范围」：当前周期被隐藏的图层不参与会话（不挂载也就不消耗计算）
      if (isLayerHiddenOn(`a:${artifactId}`, String(period), hiddenIntervals)) return;
      const check = validateChartParams(art, chartParams[artifactId] ?? {});
      if (!check.ok) return;
      list.push({
        instanceId: `s${i}`,
        sourceRef: { kind: 'artifact', artifactId },
        params: check.values,
      });
    });
    customMainIds.forEach((publicId, j) => {
      const item = customIndicators.find((c) => c.publicId === publicId);
      if (!item || !item.overlay) return;
      const check = validateParams(item);
      if (!check.ok) return;
      const params: Record<string, number> = {};
      for (const [k, v] of Object.entries(check.values)) {
        const n = Number(v);
        if (Number.isFinite(n)) params[k] = n;
      }
      list.push({
        instanceId: `m${j}`,
        sourceRef: { kind: 'indicator', publicId },
        params,
      });
    });
    return list;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chartSessionActive, chartStudyIds, chartArtifacts, chartParams, customMainIds, customIndicators]);

  // 图层开关持久化：键基于稳定的来源标识（产物/指标），切换图层/实例集合后设置保留。
  // 写入失败（隐私模式等）静默；键数超上限时丢弃最早写入的键，防止无限增长。
  useEffect(() => {
    try {
      const keys = Object.keys(layerToggles);
      let trimmed = layerToggles;
      if (keys.length > CHART_LAYER_TOGGLES_MAX_KEYS) {
        trimmed = {};
        for (const key of keys.slice(keys.length - CHART_LAYER_TOGGLES_MAX_KEYS)) {
          trimmed[key] = layerToggles[key];
        }
      }
      localStorage.setItem(CHART_LAYER_TOGGLES_STORAGE_KEY, JSON.stringify(trimmed));
    } catch {
      // 忽略写入失败
    }
  }, [layerToggles]);

  useEffect(() => {
    saveStyleOverrides(objectStyles);
  }, [objectStyles]);

  useEffect(() => {
    saveHiddenIntervals(hiddenIntervals);
  }, [hiddenIntervals]);

  // 参数键入做轻量延迟：避免每次键击都重建服务端会话
  const deferredStudySelections = useDeferredValue(studySelections);

  /** 会话 patch 里的 candle.upsert 并回页面 K 线（新增收盘 bar 即便错过旧行情帧也会出现）。 */
  const mergeSessionCandles = useCallback(
    (rows: ChartCandleRow[]) => {
      if (rows.length === 0) return;
      const venue = instrument?.venue ?? '';
      setCandles((prev) => {
        let next = prev;
        for (const row of rows) {
          const idx = next.findIndex((c) => c.openTime === row.openTime);
          if (idx >= 0) {
            const updated: Candle = {
              ...next[idx],
              open: row.open,
              high: row.high,
              low: row.low,
              close: row.close,
              volume: row.volume,
              asOf: row.closeTime,
            };
            next = next.slice();
            next[idx] = updated;
          } else {
            const candle: Candle = {
              instrumentId,
              venue,
              interval: candleInterval,
              openTime: row.openTime,
              open: row.open,
              high: row.high,
              low: row.low,
              close: row.close,
              volume: row.volume,
              source: 'chart-session',
              asOf: row.closeTime,
            };
            next = [...next, candle];
          }
        }
        return next;
      });
      setAsOf(rows[rows.length - 1].closeTime);
    },
    [candleInterval, instrument?.venue, instrumentId],
  );

  const chartStudies = useChartStudies({
    instrumentId,
    interval: candleInterval,
    enabled: !isTrend,
    selections: deferredStudySelections,
    limit: Math.min(Math.max(candles.length, 300), 2000),
    ws,
    frameHandlerRef,
    onCandlesUpserted: mergeSessionCandles,
  });
  studyHistoryRef.current = chartStudies.loadHistory;

  const chartStudiesView = useMemo(
    () => buildChartStudiesView(chartStudies.state, layerToggles, chartStudies.preview, objectStyles),
    [chartStudies.state, layerToggles, chartStudies.preview, objectStyles],
  );

  const studyNames = useMemo(() => {
    const names: Record<string, string> = {};
    for (const s of studySelections) {
      const ref = s.sourceRef;
      if (ref.kind === 'artifact') {
        names[s.instanceId] =
          chartArtifacts.find((a) => a.artifactId === ref.artifactId)?.name ?? ref.artifactId;
      } else {
        names[s.instanceId] =
          customIndicators.find((c) => c.publicId === ref.publicId)?.name ?? ref.publicId;
      }
    }
    return names;
  }, [chartArtifacts, customIndicators, studySelections]);

  /** 面板回调：一次写入一批「键 → 新值」（对象类别开关一次控制该类别全部 type）。 */
  const toggleLayer = useCallback((keys: ChartStudiesDisplayToggles) => {
    setLayerToggles((prev) => ({ ...prev, ...keys }));
  }, []);

  async function onToggleStar() {
    try {
      const group = await getDefaultGroup();
      if (starred) {
        await removeGroupItem(group.groupId, instrumentId);
        setStarred(false);
      } else {
        await addGroupItem(group.groupId, instrumentId);
        setStarred(true);
      }
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
    }
  }

  useEffect(() => {
    let cancelled = false;
    setStarred(false);
    void (async () => {
      try {
        const group = await getDefaultGroup();
        const itemsInGroup = await fetchGroupItems(group.groupId);
        if (cancelled) return;
        setStarred(itemsInGroup.some((i) => i.instrumentId === instrumentId));
      } catch {
        if (!cancelled) setStarred(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [instrumentId]);

  async function onSync() {
    if (!instrument) return;
    setSyncing(true);
    setError(null);
    try {
      if (isTrend) {
        await reloadSeries();
        return;
      }
      if (assetClass === 'CRYPTO') {
        if (!CRYPTO_SYNCABLE.has(candleInterval)) {
          setError('该周期请用日线聚合或换 5m–1M 拉取');
          return;
        }
        const venue = instrument.venue === 'OKX' ? 'OKX' : 'BINANCE';
        await syncCrypto({
          venue,
          symbol: instrument.symbol,
          interval: candleInterval,
          productType: instrument.productType,
        });
      } else if (assetClass === 'CN_STOCK') {
        if (!CN_INTRADAY.has(candleInterval)) {
          setError('A 股分钟拉取仅支持 5 分 / 15 分 / 1 小时；日线由盘后任务更新');
          return;
        }
        await syncCn({ instrumentId, interval: candleInterval, limit: PAGE_SIZE });
      } else {
        return;
      }
      await reloadSeries();
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      else setError('同步失败');
    } finally {
      setSyncing(false);
    }
  }

  const sortedCandles = [...candles].sort(
    (a, b) => new Date(a.openTime).getTime() - new Date(b.openTime).getTime(),
  );
  const availablePeriods = assetClass === 'CRYPTO' ? CRYPTO_PERIODS : CN_PERIODS;
  const canSync =
    isTrend ||
    (assetClass === 'CRYPTO' && CRYPTO_SYNCABLE.has(candleInterval)) ||
    (assetClass === 'CN_STOCK' && CN_INTRADAY.has(candleInterval));

  useEffect(() => {
    if (!availablePeriods.some((p) => p.key === period)) {
      setPeriod(assetClass === 'CN_STOCK' ? 'trend' : '1d');
    }
  }, [availablePeriods, period, assetClass]);

  const lastCandle = sortedCandles[sortedCandles.length - 1] ?? null;
  const lastTrend = trendPoints[trendPoints.length - 1] ?? null;
  const lastPrice = isTrend ? lastTrend?.price : lastCandle?.close;
  const pct = formatPct(instrument?.changePct);

  return (
    <AppShell activeNav="market" marketId={marketId}>
      <div className="page">
        <section className="instrument-head">
          <div>
            <div className="instrument-title">
              <h1>{instrument?.name ?? instrumentId}</h1>
              <span className="badge mono">{instrument?.symbol ?? '—'}</span>
              <span className="badge">{assetClass === 'CRYPTO' ? '加密' : 'A 股'}</span>
            </div>
            <div className="market-price mono">
              {formatPrice(lastPrice ?? instrument?.lastPrice)}
            </div>
            <div className="price-meta">
              <span className={`${pct.tone} mono`}>{pct.text}</span>
              <span className="muted mono">更新于 {formatAsOf(asOf)}</span>
            </div>
            {instrument?.categories?.length ? (
              <div className="toolbar-group" style={{ marginTop: 8 }}>
                {instrument.categories.map((c) => (
                  <span key={c.categoryId} className="badge">
                    {c.name}
                  </span>
                ))}
              </div>
            ) : null}
          </div>
          <div className="page-actions">
            <button
              className={`btn star-btn${starred ? ' is-active' : ''}`}
              type="button"
              aria-pressed={starred}
              style={{ width: 'auto', padding: '0 16px' }}
              onClick={() => void onToggleStar()}
            >
              {starred ? '已自选 · 点按取消' : '加自选'}
            </button>
            {canSync ? (
              <button
                className="btn"
                type="button"
                onClick={() => void onSync()}
                disabled={syncing || !instrument}
              >
                {syncing ? '拉取中…' : isTrend ? '刷新分时' : '拉取行情'}
              </button>
            ) : null}
            <Link className="btn btn-primary" to={`/markets/${marketId}`}>
              返回列表
            </Link>
          </div>
        </section>

        <div className="toolbar">
          <div className="toolbar-group">
            <div className="segmented" aria-label="K 线周期">
              {availablePeriods.map((p) => (
                <button
                  key={p.key}
                  type="button"
                  className={period === p.key ? 'is-active' : undefined}
                  onClick={() => setPeriod(p.key)}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
          <div className="toolbar-group">
            {isTrend ? null : (
              <MainIndicatorPicker
                value={mainIndicators}
                onChange={setMainIndicators}
                customOptions={customIndicators
                  .filter((c) => c.overlay)
                  .map((c) => ({ key: c.publicId, label: c.name }))}
                customValue={customMainIds}
                onCustomChange={setCustomMainIds}
              />
            )}
            {isTrend ? null : (
              <ChartStudyPicker
                artifacts={chartArtifacts}
                value={chartStudyIds}
                onChange={setChartStudyIds}
                importOpen={importOpen}
                onImportOpenChange={setImportOpen}
                importing={importing}
                importResult={importResult}
                onImport={(kind, source) => void onChartImport(kind, source)}
              />
            )}
            <SubIndicatorPicker
              value={subIndicator}
              onChange={setSubIndicator}
              allowOscillators={!isTrend}
              customOptions={
                isTrend
                  ? []
                  : customIndicators
                      .filter((c) => !c.overlay)
                      .map((c) => ({ key: `custom:${c.publicId}`, label: c.name }))
              }
            />
          </div>
        </div>

        {(paramsEditable.length > 0 || chartSessionActive) && !isTrend ? (
          <div className="toolbar" style={{ marginTop: 8 }}>
            <div className="toolbar-group">
              {paramsEditable.map((item) => (
                <span key={item.publicId} className="toolbar-group">
                  <span className="muted small">{item.name}</span>
                  {item.params.map((spec) => (
                    <label key={spec.key} className="picker-option" style={{ minHeight: 0 }}>
                      <span className="mono small">{spec.key}</span>
                      <input
                        className="input mono"
                        style={{ width: 84 }}
                        type="number"
                        value={rawParamValue(item, spec.key)}
                        min={spec.min}
                        max={spec.max}
                        step={spec.step ?? (spec.type === 'int' ? 1 : 'any')}
                        onChange={(e) => setParamValue(item.publicId, spec.key, e.target.value)}
                      />
                    </label>
                  ))}
                </span>
              ))}
              {chartSessionActive
                ? chartStudyIds.map((artifactId) => {
                    const art = chartArtifacts.find((a) => a.artifactId === artifactId);
                    if (!art || art.params.length === 0) return null;
                    return (
                      <span key={artifactId} className="toolbar-group">
                        <span className="muted small">{art.name}</span>
                        {art.params.map((spec) => (
                          <label key={spec.key} className="picker-option" style={{ minHeight: 0 }}>
                            <span className="mono small" title={paramDisplayName(spec)}>
                              {paramDisplayName(spec)}
                            </span>
                            <ChartParamControl
                              spec={spec}
                              raw={chartParams[artifactId]?.[spec.key]}
                              testId={`chart-study-param-${artifactId}-${spec.key}`}
                              onChange={(next) => setChartParamValue(artifactId, spec.key, next)}
                            />
                          </label>
                        ))}
                      </span>
                    );
                  })
                : null}
            </div>
          </div>
        ) : null}
        {customError && !isTrend ? <p className="field-error">{customError}</p> : null}
        {chartParamError && !isTrend ? <p className="field-error">{chartParamError}</p> : null}

        {error ? <p className="field-error">{error}</p> : null}
        {loading ? <p className="muted small">加载图表…</p> : null}

        {chartSessionActive ? (
          <ChartStudyLayers
            state={chartStudies.state}
            status={chartStudies.status}
            error={chartStudies.error}
            names={studyNames}
            toggles={layerToggles}
            onToggle={toggleLayer}
            objectStyles={objectStyles}
            onObjectStyleChange={setObjectStyles}
            hiddenIntervals={hiddenIntervals}
            onHiddenIntervalsChange={setHiddenIntervals}
            currentInterval={period}
            hasMoreHistory={chartStudies.hasMoreHistory}
            onLoadOlder={() => {
              if (chartStudies.state) void chartStudies.loadHistory(PAGE_SIZE, chartStudies.state);
            }}
          />
        ) : null}

        {isTrend ? (
          <IntradayTrendChart
            points={trendPoints}
            preClose={preClose}
            showMacd={subIndicator === 'MACD'}
            resetKey={`${instrumentId}:trend`}
          />
        ) : (
          <CandleChart
            candles={candles}
            mainIndicators={mainIndicators}
            subIndicator={subIndicator}
            maSeries={indicators?.series.MA}
            emaSeries={indicators?.series.EMA}
            bollSeries={indicators?.series.BOLL}
            macdSeries={indicators?.series.MACD}
            kdjSeries={indicators?.series.KDJ}
            rsiSeries={indicators?.series.RSI}
            customMainSeries={legacyCustomMainList.map((c) => ({
              id: c.publicId,
              name: c.name,
              specs: c.series,
              points: customSeries[c.publicId]?.points,
            }))}
            studies={chartStudiesView ?? undefined}
            customSubSeries={
              customSub
                ? {
                    id: customSub.publicId,
                    name: customSub.name,
                    specs: customSub.series,
                    points: customSeries[customSub.publicId]?.points,
                  }
                : null
            }
            resetKey={`${instrumentId}:${candleInterval}`}
            onNeedOlderData={loadOlderCandles}
          />
        )}
      </div>
    </AppShell>
  );
}
