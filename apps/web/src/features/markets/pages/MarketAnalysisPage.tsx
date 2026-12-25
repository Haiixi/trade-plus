import { useCallback, useDeferredValue, useEffect, useId, useMemo, useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import { AppShell } from '../../shell/AppShell';
import { useI18n, readStoredLang, type DictKey } from '../../../shared/i18n';
import { ChartParamPanel } from '../components/ChartParamPanel';
import {
  StudyConfigModal,
  type ObjectStyleRow,
  type SeriesStyleRow,
} from '../components/StudyConfigModal';
import {
  BASIC_INDICATOR_INTERVALS,
  activeBasicIndicatorKeys,
  basicIndicatorDef,
  basicIndicatorParamSpecs,
  basicIndicatorParamsPayload,
  loadBasicIndicatorConfigs,
  resetBasicIndicatorConfig,
  saveBasicIndicatorConfigs,
  type BasicIndicatorConfigs,
  type BasicIndicatorKey,
} from '../basicIndicatorConfig';
import {
  isLayerHiddenOn,
  loadHiddenIntervals,
  loadStyleOverrides,
  saveHiddenIntervals,
  saveStyleOverrides,
  VISIBILITY_INTERVALS,
  type ObjectStyleOverrides,
} from '../chartObjectStyle';
import {
  OBJECT_GROUPS,
  objectGroupCounts,
  objectGroupOf,
  objectGroupTitle,
  studySourceKey,
} from '../chartStudyState';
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
  deleteChartArtifact,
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
import { fetchPermissionStates, type PermissionStateView } from '../permissionsApi';
import type { ChartStudySelection } from '../useChartStudies';
import { useChartStudies } from '../useChartStudies';
import { CandleChart } from '../components/CandleChart';
import { MarketZonePanel } from '../components/MarketZonePanel';
import { MarketPermissionBar } from '../components/MarketPermissionBar';
import { ChartErrorBoundary } from '../components/ChartErrorBoundary';
import { IntradayTrendChart } from '../components/IntradayTrendChart';
import { formatPlatformDisplayName } from '../paramDisplay';
import { MainIndicatorPicker, SubIndicatorPicker } from '../components/IndicatorPicker';
import { ChartStudyPicker, type ChartStudyImportResult } from '../components/ChartStudyPicker';
import { PositionZoneToggle } from '../components/PositionZoneToggle';
import { PositionZoneWindow, type ZoneWindowUiState } from '../components/PositionZoneWindow';
import { MarketReplayInline } from '../components/MarketReplayInline';
import { MarketReplayDock } from '../components/MarketReplayDock';
import { downloadChartScreenshot } from '../chartScreenshot';
import {
  alignDatetimeLocalToInterval,
  datetimeLocalToIso,
  defaultReplayAsOf,
  isoToDatetimeLocal,
  replaySessionWindowEnd,
  replayScreenshotName,
  shiftReplayAsOf,
  type ReplaySpeed,
} from '../marketReplay';
import { sliceReplayState } from '../replayState';
import { zoneTitleRr } from '../positionZoneExplain';
import { derivePositionZoneSeeds, resolveResetTarget, type PositionZoneSeed } from '../positionZone';
import { usePositionZone } from '../usePositionZone';
import { chartPalette as P } from '../chartTheme';
import { ChartStudyLayers, OBJECT_GROUP_EN } from '../components/ChartStudyLayers';
import {
  MARKET_ZONE_STORAGE_KEYS,
  lastClosedCandleOpenTime,
  mergeMarketZones,
  nextZoneExpiryMs,
  readStoredZoneFlag,
  writeStoredZoneFlag,
} from '../marketZoneModel';
import { useMarketZones } from '../useMarketZones';
import { useMarketSignals } from '../useMarketSignals';
import { groupSignalsByTime, signalToMarker } from '../marketSignalModel';
import {
  formatAsOf,
  formatPct,
  formatPrice,
  toAssetClass,
} from '../marketId';
import { allowedCandleIntervals, parseIntervalParam } from '../intervalParam';
import { recordRecent } from '../recentInstruments';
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

const PERIODS: { key: CandleInterval; labelKey: string }[] = [
  { key: '5m', labelKey: 'period_5m' },
  { key: '15m', labelKey: 'period_15m' },
  { key: '1h', labelKey: 'period_1h' },
  { key: '4h', labelKey: 'period_4h' },
  { key: '1d', labelKey: 'period_1d' },
  { key: '1w', labelKey: 'period_1w' },
  { key: '1M', labelKey: 'period_1M' },
  { key: '1y', labelKey: 'period_1y' },
];

const CN_PERIODS: { key: ChartPeriod; labelKey: string }[] = [
  { key: 'trend', labelKey: 'period_trend' },
  ...PERIODS.filter((period) => period.key !== '4h'),
];
const CRYPTO_PERIODS: { key: ChartPeriod; labelKey: string }[] = PERIODS;
const CN_INTRADAY = new Set<CandleInterval>(['5m', '15m', '1h']);
const CRYPTO_SYNCABLE = new Set<CandleInterval>(['1m', '5m', '15m', '1h', '4h', '1d', '1w', '1M']);

const PAGE_SIZE = 300;
const CUSTOM_PARAMS_STORAGE_KEY = 'tradepulse.customIndicatorParams';
const CHART_LAYER_TOGGLES_STORAGE_KEY = 'tradepulse.chartLayerToggles';
/** 平台策略「在行情图查看」写入的自动挂载键（StrategiesPage 生成）。 */
const CHART_STUDY_AUTOLOAD_KEY = 'tradepulse.chartStudyAutoload';
/** 图层开关持久化的键数上限：超出时丢弃最早写入的键，防止无限增长。 */
const CHART_LAYER_TOGGLES_MAX_KEYS = 2000;

/** 统一配置弹窗的目标：基础指标 / 自定义指标 / 图表产物（artifactId 或实例 id）。 */
type ConfigTarget =
  | { kind: 'basic'; id: BasicIndicatorKey }
  | { kind: 'custom'; id: string }
  | { kind: 'chart'; id: string }
  | { kind: 'instance'; id: string }
  /** 「策略仓位」区的样式目标（owner = position-zone，只有颜色行）。 */
  | { kind: 'position-zone' };

/** StudyConfigModal 的归一化数据模型（四种目标统一成一个形状）。 */
type ModalModel = {
  testIdPrefix: string;
  name: string;
  params: import('../chartStudiesApi').ChartParamSpec[];
  values: Record<string, string>;
  seriesStyleRows: SeriesStyleRow[];
  objectStyleRows: ObjectStyleRow[];
  /** null → 无「可见范围」页签（自定义指标）。 */
  visibilityIntervals: readonly string[] | null;
  visibleIntervals: readonly string[] | null;
  /** 图表研究 owner 键（样式/可见范围持久化）。 */
  owner?: string;
};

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

/** 图表产物参数的本地校验（与自定义指标同规则）：非法/越界不发请求；报错文案走 t()。 */
function validateChartParams(
  artifact: ChartArtifact,
  raw: Record<string, string>,
  t: (key: DictKey) => string,
): { ok: true; values: Record<string, ChartParamValue> } | { ok: false; message: string } {
  // 词典消息带 {name}/{key}/{value}/{min}/{max}/{options} 占位符（lib 为 ES2020，用 split/join 全量替换）
  const tf = (key: DictKey, vars: Record<string, string>): string =>
    Object.entries(vars).reduce(
      (acc, [name, value]) => acc.split(`{${name}}`).join(value),
      t(key),
    );
  const vName = artifact.name;
  const values: Record<string, ChartParamValue> = {};
  for (const spec of artifact.params) {
    const v = raw[spec.key];
    const keyVars = () => ({ name: vName, key: spec.key, value: v ?? '' });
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
        return {
          ok: false,
          message: tf('param_err_enum', { ...keyVars(), options: options.join('/') }),
        };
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
        return { ok: false, message: tf('param_err_timeframe', keyVars()) };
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
        return { ok: false, message: tf('param_err_color', keyVars()) };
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
      return { ok: false, message: tf('param_err_number', keyVars()) };
    }
    if (spec.type === 'int' && !Number.isInteger(n)) {
      return { ok: false, message: tf('param_err_int', keyVars()) };
    }
    if (spec.min !== undefined && n < spec.min) {
      return { ok: false, message: tf('param_err_min', { ...keyVars(), min: String(spec.min) }) };
    }
    if (spec.max !== undefined && n > spec.max) {
      return { ok: false, message: tf('param_err_max', { ...keyVars(), max: String(spec.max) }) };
    }
    values[spec.key] = n;
  }
  return { ok: true, values };
}
export function MarketAnalysisPage() {
  const { t, lang, toggleLang } = useI18n();
  const { marketId = 'cn-stock', instrumentId: rawId = '' } = useParams();
  const instrumentId = decodeURIComponent(rawId);
  const assetClass = toAssetClass(marketId);
  // 「查看行情」深链的初始周期参数（M1）：提醒中心带 ?interval=<周期> 打开时优先生效；
  // 非法 / 不在该市场允许列表的值解析为 null，走现有默认逻辑
  const [searchParams] = useSearchParams();
  const intervalParam = searchParams.get('interval');
  const allowedIntervals = useMemo(() => allowedCandleIntervals(assetClass), [assetClass]);

  const [instrument, setInstrument] = useState<Instrument | null>(null);
  useEffect(() => {
    if (!instrumentId) return;
    recordRecent({ instrumentId, marketId, name: instrument?.name });
  }, [instrumentId, marketId, instrument?.name]);
  // 首次进入：带合法 interval 参数时直接以该周期起图，避免「先默认周期再跳一次」的闪烁
  const [period, setPeriod] = useState<ChartPeriod>(
    () => parseIntervalParam(intervalParam, allowedIntervals) ?? (assetClass === 'CN_STOCK' ? 'trend' : '1d'),
  );
  const [mainIndicators, setMainIndicators] = useState<MainIndicatorKind[]>([]);
  const [subIndicator, setSubIndicator] = useState<SubIndicatorKind>('MACD');
  // ---- 基础指标可配置（需求 #8）：参数 / 样式 / 可见范围，localStorage 持久化 ----
  const [basicConfigs, setBasicConfigs] = useState<BasicIndicatorConfigs>(loadBasicIndicatorConfigs);
  useEffect(() => {
    saveBasicIndicatorConfigs(basicConfigs);
  }, [basicConfigs]);
  /** 统一 TV 配置弹窗目标（Active Studies Bar 与图层 ⚙ 打开）。 */
  const [configTarget, setConfigTarget] = useState<ConfigTarget | null>(null);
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
  /** 后端区域面板（B36/B38）：显示开关与本地预览开关持久化到 localStorage。 */
  const [zoneShow, setZoneShow] = useState<boolean>(() =>
    readStoredZoneFlag(MARKET_ZONE_STORAGE_KEYS.show, true),
  );
  const [zoneLocalPreview, setZoneLocalPreview] = useState<boolean>(() =>
    readStoredZoneFlag(MARKET_ZONE_STORAGE_KEYS.localPreview, false),
  );
  /** 「样式」页签：逐图层的逐元素线型/线宽/字号覆盖（本地持久化）。 */
  const [objectStyles, setObjectStyles] = useState<ObjectStyleOverrides>(loadStyleOverrides);
  /** 「可见范围」页签：图层在哪些周期上隐藏。 */
  const [hiddenIntervals, setHiddenIntervals] = useState<Record<string, string[]>>(loadHiddenIntervals);
  const [importOpen, setImportOpen] = useState(false);
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState<ChartStudyImportResult | null>(null);
  const [deletingArtifactId, setDeletingArtifactId] = useState<string | null>(null);
  /** 入场权限可观测（B30）：图表页顶部的权限条。 */
  const [permissionStates, setPermissionStates] = useState<PermissionStateView[]>([]);
  const [asOf, setAsOf] = useState<string | null>(null);
  // ---- 行情回放：历史 asOf 只读会话；回放时不接实时 K 线/信号/区域 ----
  const [replayActive, setReplayActive] = useState(false);
  const [replayAsOf, setReplayAsOf] = useState<string | null>(null);
  /** 用户点「开始回放」时选择的起点，用于回放进度条和拖动 seek。 */
  const [replayStartAsOf, setReplayStartAsOf] = useState<string | null>(null);
  /** 服务端历史会话的固定截止时间（= 游标 + 300 根）；单步只移动游标，不重建会话。 */
  const [replaySessionAsOf, setReplaySessionAsOf] = useState<string | null>(null);
  const [replayInput, setReplayInput] = useState(() => isoToDatetimeLocal(defaultReplayAsOf()));
  const [replaySpeed, setReplaySpeed] = useState<ReplaySpeed>(1);
  const [replayPlaying, setReplayPlaying] = useState(false);
  const [screenshotBusy, setScreenshotBusy] = useState(false);
  const replayActiveRef = useRef(false);
  replayActiveRef.current = replayActive;
  const chartHostRef = useRef<HTMLDivElement | null>(null);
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
  /** K 线数据集签名：切换周期后即使根数相同（常见 300→300），首/末根变化也必须触发指标重取。 */
  const candleSpanSig = useMemo(() => {
    if (candles.length === 0) return '0';
    return `${candles.length}:${candles[0].openTime}:${candles[candles.length - 1].openTime}`;
  }, [candles]);
  /** 图表会话是否激活：至少选中一个图表产物（分时视图不激活）。 */
  const chartSessionActive = !isTrend && chartStudyIds.length > 0;

  // 入场权限状态（B30）：按标的 + 周期读取，30 秒轮询一次；分时视图不请求。
  useEffect(() => {
    if (isTrend || replayActive) {
      setPermissionStates([]);
      return;
    }
    let cancelled = false;
    const load = async () => {
      try {
        const permissionList = await fetchPermissionStates(instrumentId, candleInterval);
        if (!cancelled) setPermissionStates(permissionList);
      } catch {
        if (!cancelled) setPermissionStates([]);
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 30_000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [instrumentId, candleInterval, isTrend, replayActive]);

  /**
   * 当前周期下仍可见的基础指标（可见范围页签隐藏的不取数也不绘制）。
   * 主图 MA/EMA/BOLL + 副图 MACD/KDJ/RSI。
   */
  const activeBasic = useMemo(
    () =>
      activeBasicIndicatorKeys(basicConfigs, {
        main: mainIndicators,
        sub: subIndicator,
        interval: candleInterval,
      }),
    [basicConfigs, mainIndicators, subIndicator, candleInterval],
  );

  const indicatorList = useMemo(() => {
    if (isTrend) return [] as IndicatorKind[];
    return activeBasic as IndicatorKind[];
  }, [isTrend, activeBasic]);

  /** `fetchIndicators(params=...)` 载荷：当前可见指标的自定义参数。 */
  const basicParamsPayload = useMemo(
    () => basicIndicatorParamsPayload(basicConfigs, activeBasic),
    [basicConfigs, activeBasic],
  );

  useEffect(() => {
    // 切标的 / 市场，或深链 interval 参数值变化时恢复周期：合法参数优先，否则走原默认（M1）。
    // 用户平时手动切换周期不经过这里（依赖不变），不会被参数改回去。
    setPeriod(parseIntervalParam(intervalParam, allowedIntervals) ?? (assetClass === 'CN_STOCK' ? 'trend' : '1d'));
  }, [assetClass, instrumentId, intervalParam, allowedIntervals]);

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
        if (err instanceof ApiError) setError(apiErrorText(err, readStoredLang()));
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
    const interval = candleInterval;
    const stillCurrent = () =>
      candleIntervalRef.current === interval && instrumentIdRef.current === instrumentId;
    let candleRes = await fetchCandles({
      instrumentId,
      interval,
      limit: PAGE_SIZE,
    });
    if (!stillCurrent()) return;
    const needCnPull =
      assetClass === 'CN_STOCK' &&
      CN_INTRADAY.has(interval) &&
      candleRes.items.length === 0;
    const needCryptoPull =
      assetClass === 'CRYPTO' &&
      CRYPTO_SYNCABLE.has(interval) &&
      candleRes.items.length === 0;
    if (needCnPull || needCryptoPull) {
      setSyncing(true);
      try {
        if (needCnPull) {
          await syncCn({ instrumentId, interval, limit: PAGE_SIZE });
        } else {
          const inst = await fetchInstrument(instrumentId);
          const venue = inst.venue === 'OKX' ? 'OKX' : 'BINANCE';
          await syncCrypto({
            venue,
            symbol: inst.symbol,
            interval,
            productType: inst.productType,
          });
        }
        if (!stillCurrent()) return;
        candleRes = await fetchCandles({
          instrumentId,
          interval,
          limit: PAGE_SIZE,
        });
        if (!stillCurrent()) return;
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
        if (err instanceof ApiError) setError(apiErrorText(err, readStoredLang()));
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
    if (isTrend || replayActive || indicatorList.length === 0) {
      setIndicators(null);
      return;
    }
    const limit = Math.min(Math.max(candles.length, PAGE_SIZE), 2000);
    fetchIndicators({
      instrumentId,
      interval: candleInterval,
      indicators: indicatorList,
      limit,
      params: basicParamsPayload,
    })
      .then((ind) => {
        if (cancelled) return;
        setIndicators(ind);
        if (ind.asOf) setAsOf(ind.asOf);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError) setError(apiErrorText(err, readStoredLang()));
      });
    return () => {
      cancelled = true;
    };
  }, [instrumentId, candleInterval, indicatorList, basicParamsPayload, candles.length, candleSpanSig, isTrend, replayActive]);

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
    if (isTrend || replayActive || customFetchKey === '') {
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
  }, [instrumentId, candleInterval, customFetchKey, deferredParamsSignature, candleSpanSig, isTrend, replayActive]);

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
    const interval = candleInterval;
    const stillCurrent = () =>
      candleIntervalRef.current === interval && instrumentIdRef.current === instrumentId;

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
        interval,
        limit: PAGE_SIZE,
        to: oldest.openTime,
      });
      if (!stillCurrent()) return;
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
      if (err instanceof ApiError) setError(apiErrorText(err, readStoredLang()));
    } finally {
      loadingOlderRef.current = false;
    }
  }, [hasMoreOlder, instrumentId, candleInterval, isTrend]);

  async function reloadSeries() {
    setLoading(true);
    setError(null);
    const interval = candleInterval;
    const instId = instrumentId;
    const stillCurrent = () =>
      candleIntervalRef.current === interval && instrumentIdRef.current === instId;
    try {
      if (isTrend) await loadTrend();
      else {
        setHasMoreOlder(true);
        await loadCandles();
        if (!stillCurrent()) return;
        if (indicatorList.length > 0) {
          const ind = await fetchIndicators({
            instrumentId,
            interval,
            indicators: indicatorList,
            limit: Math.min(Math.max(candlesRef.current.length, PAGE_SIZE), 2000),
            params: basicIndicatorParamsPayload(basicConfigs, activeBasic),
          });
          if (!stillCurrent()) return;
          setIndicators(ind);
          if (ind.asOf) setAsOf(ind.asOf);
        } else {
          setIndicators(null);
        }
      }
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, readStoredLang()));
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
    if (replayActiveRef.current) return;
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

  // 平台策略「在行情图查看」的自动挂载键（StrategiesPage 编译后写入）：消费一次。
  useEffect(() => {
    try {
      const artifactId = localStorage.getItem(CHART_STUDY_AUTOLOAD_KEY);
      if (!artifactId) return;
      localStorage.removeItem(CHART_STUDY_AUTOLOAD_KEY);
      setChartStudyIds((prev) => (prev.includes(artifactId) ? prev : [...prev, artifactId]));
    } catch {
      /* 忽略存储异常 */
    }
  }, []);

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
          text: err instanceof ApiError ? apiErrorText(err, readStoredLang()) : '编译请求失败',
        });
      } finally {
        setImporting(false);
      }
    },
    [refreshChartArtifacts],
  );

  const onDeleteChartArtifact = useCallback(
    async (artifactId: string) => {
      // 验收 C.2：删除手动导入副本前必须二次确认，取消则不发请求
      if (!window.confirm(t('chart_artifact_delete_confirm'))) return;
      setDeletingArtifactId(artifactId);
      setError(null);
      try {
        await deleteChartArtifact(artifactId);
        setChartStudyIds((prev) => prev.filter((id) => id !== artifactId));
        setConfigTarget((prev) =>
          prev && prev.kind === 'chart' && prev.id === artifactId ? null : prev,
        );
        refreshChartArtifacts();
      } catch (err) {
        if (err instanceof ApiError) setError(apiErrorText(err, readStoredLang()));
        else setError(t('delete_artifact_failed'));
      } finally {
        setDeletingArtifactId((prev) => (prev === artifactId ? null : prev));
      }
    },
    [refreshChartArtifacts, t],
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
      const check = validateChartParams(art, chartParams[artifactId] ?? {}, t);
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
  }, [chartSessionActive, chartStudyIds, chartArtifacts, chartParams, customMainIds, customIndicators, t]);

  const studySelections = useMemo(() => {
    if (!chartSessionActive) return [] as ChartStudySelection[];
    const list: ChartStudySelection[] = [];
    chartStudyIds.forEach((artifactId, i) => {
      const art = chartArtifacts.find((a) => a.artifactId === artifactId);
      if (!art) return;
      // 「可见范围」：当前周期被隐藏的图层不参与会话（不挂载也就不消耗计算）
      if (isLayerHiddenOn(`a:${artifactId}`, String(period), hiddenIntervals)) return;
      const check = validateChartParams(art, chartParams[artifactId] ?? {}, t);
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
  }, [chartSessionActive, chartStudyIds, chartArtifacts, chartParams, customMainIds, customIndicators, t, period, hiddenIntervals]);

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
    limit: replayActive ? 600 : Math.min(Math.max(candles.length, 300), 2000),
    asOf: replayActive ? replaySessionAsOf : null,
    ws: replayActive ? null : ws,
    frameHandlerRef,
    onCandlesUpserted: mergeSessionCandles,
  });
  studyHistoryRef.current = chartStudies.loadHistory;

  /** 回放视图：历史会话只创建一次，单步/播放只裁剪游标，避免每根 K 线重建会话。 */
  const replayViewState = useMemo(
    () =>
      replayActive && replayAsOf && chartStudies.state
        ? sliceReplayState(chartStudies.state, replayAsOf)
        : null,
    [replayActive, replayAsOf, chartStudies.state],
  );

  const chartStudiesView = useMemo(
    () =>
      buildChartStudiesView(
        replayActive ? replayViewState : chartStudies.state,
        layerToggles,
        replayActive ? null : chartStudies.preview,
        objectStyles,
      ),
    [
      chartStudies.state,
      chartStudies.preview,
      layerToggles,
      replayViewState,
      replayActive,
      objectStyles,
    ],
  );

  /** 回放模式使用历史会话裁剪后的 K 线；实时模式继续用 WS/拉取缓存。 */
  const displayCandles = useMemo<Candle[]>(() => {
    if (!replayActive) return candles;
    if (!replayViewState) return [];
    const venue = instrument?.venue ?? '';
    return replayViewState.candles.map((row) => ({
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
    }));
  }, [
    replayActive,
    candles,
    replayViewState,
    instrument?.venue,
    instrumentId,
    candleInterval,
  ]);

  // ---- 后端区域（B10/B36/B38）：优先读后端区域，本地四类对象降为可选的预览层 ----
  /** 刷新键 = 最新一根已收盘 K 线的开盘时间（无 K 线或分时下为 null）。 */
  const zoneRefreshKey = useMemo(() => {
    if (isTrend) return null;
    const ordered = [...displayCandles].sort(
      (a, b) => new Date(a.openTime).getTime() - new Date(b.openTime).getTime(),
    );
    return lastClosedCandleOpenTime(ordered, candleInterval, Date.now());
  }, [displayCandles, candleInterval, isTrend]);
  const marketZones = useMarketZones({
    instrumentId,
    interval: candleInterval,
    enabled: !isTrend && !replayActive,
    refreshKey: zoneRefreshKey,
  });
  /** 区域有效性判定用的当前时间：首次加载、刷新键变化、区域数据到达时刷新。 */
  const [zoneNowMs, setZoneNowMs] = useState(() => Date.now());
  useEffect(() => {
    setZoneNowMs(Date.now());
  }, [zoneRefreshKey, marketZones.zones]);
  /**
   * 区域在两根 K 线之间到期时也要及时停止绘制：按最近一个未来到期时间设一次性定时器。
   * 等待超过一天时按一天分段重设，避免超过定时器上限；区域变化或卸载时清理。
   */
  useEffect(() => {
    const now = Date.now();
    const expiry = nextZoneExpiryMs(marketZones.zones, now);
    if (expiry == null) return;
    const delay = Math.min(expiry - now, 24 * 60 * 60 * 1000);
    const timer = window.setTimeout(() => setZoneNowMs(Date.now()), Math.max(0, delay));
    return () => window.clearTimeout(timer);
  }, [marketZones.zones, zoneNowMs]);
  /**
   * 只有传给 CandleChart 的视图合并后端区域；ChartStudyLayers 等其它使用处仍用
   * chartStudiesView。接口加载中 / 空 / 全无效 / 失败时 mergeMarketZones 原样返回，
   * 图表显示与改动前一致。
   */
  const chartStudiesViewWithZones = useMemo(
    () =>
      replayActive
        ? chartStudiesView
        : mergeMarketZones(chartStudiesView, marketZones.zones, {
            showZones: zoneShow,
            localPreview: zoneLocalPreview,
            nowMs: zoneNowMs,
          }),
    [chartStudiesView, marketZones.zones, zoneShow, zoneLocalPreview, zoneNowMs, replayActive],
  );

  // ---- 后端信号（B37）：当前用户策略/策略组合在该标的与周期的信号箭头 + thesis ----
  const marketSignals = useMarketSignals({
    instrumentId,
    interval: candleInterval,
    enabled: !isTrend && !replayActive,
    refreshKey: zoneRefreshKey,
  });
  const marketSignalOverlay = useMemo(() => {
    if (replayActive || marketSignals.signals.length === 0) return undefined;
    return {
      markers: marketSignals.signals.map(signalToMarker),
      signalsByTime: groupSignalsByTime(marketSignals.signals),
    };
  }, [marketSignals.signals, replayActive]);

  const studyNames = useMemo(() => {
    const names: Record<string, string> = {};
    for (const s of studySelections) {
      const ref = s.sourceRef;
      if (ref.kind === 'artifact') {
        const art = chartArtifacts.find((a) => a.artifactId === ref.artifactId);
        names[s.instanceId] = art ? formatPlatformDisplayName(art, lang) : ref.artifactId;
      } else {
        names[s.instanceId] =
          customIndicators.find((c) => c.publicId === ref.publicId)?.name ?? ref.publicId;
      }
    }
    return names;
  }, [chartArtifacts, customIndicators, studySelections, lang]);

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
      if (err instanceof ApiError) setError(apiErrorText(err, readStoredLang()));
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
      if (err instanceof ApiError) setError(apiErrorText(err, readStoredLang()));
      else setError('同步失败');
    } finally {
      setSyncing(false);
    }
  }

  const sortedCandles = [...displayCandles].sort(
    (a, b) => new Date(a.openTime).getTime() - new Date(b.openTime).getTime(),
  );
  const availablePeriods = assetClass === 'CRYPTO' ? CRYPTO_PERIODS : CN_PERIODS;
  const canSync =
    isTrend ||
    (assetClass === 'CRYPTO' && CRYPTO_SYNCABLE.has(candleInterval)) ||
    (assetClass === 'CN_STOCK' && CN_INTRADAY.has(candleInterval));

  // ---- 策略仓位区（需求 §15.2 P0 + §15.5 P1）：信号推导默认值 → 面板生成 → 图上画区 ----
  // seed 推导要带上策略显示名（保存计划的 note 用），把 studyNames 并进 studies 形状
  const zoneSeedStudies = useMemo(() => {
    const studies = chartStudies.state?.studies;
    if (!studies) return null;
    const out: Record<string, typeof studies[string] & { name?: string | null }> = {};
    for (const [instanceId, inst] of Object.entries(studies)) {
      out[instanceId] = { ...inst, name: studyNames[instanceId] ?? null };
    }
    return out;
  }, [chartStudies.state, studyNames]);
  // P2 多策略：每个有开仓事件的研究实例各推导一个 seed（升序，最后一个 = 最新信号）
  const zoneSeeds = useMemo<PositionZoneSeed[]>(
    () =>
      isTrend || replayActive
        ? []
        : derivePositionZoneSeeds({
            studies: zoneSeedStudies,
            candles: displayCandles,
            interval: candleInterval,
          }),
    [isTrend, replayActive, zoneSeedStudies, displayCandles, candleInterval],
  );
  const zone = usePositionZone({
    instrumentId,
    interval: candleInterval,
    enabled: !isTrend && !replayActive,
    seeds: zoneSeeds,
  });
  // 样式覆盖（需求 §15.5 P1）：owner = position-zone，分组 止损区/止盈区/入场线 →
  // 颜色经 positionZone.colors 注入；缺省回落图表主题 up / down / 中性文字色
  const zoneColors = useMemo(() => {
    const layer = objectStyles['position-zone'];
    return {
      down: layer?.stopZone?.color,
      up: layer?.targetZone?.color,
      entry: layer?.entryLine?.color,
    };
  }, [objectStyles]);
  const zoneOverlay = useMemo(
    () => (zone.overlay ? { ...zone.overlay, colors: zoneColors } : null),
    [zone.overlay, zoneColors],
  );
  // ---- §16.1 独立浮窗：工具栏 / 全屏头各一个开关按钮 + 页面级唯一浮窗 ----
  // 关闭 / 收起只改这里的 UI 状态，usePositionZone 的草稿参数（表单 / 来源 / 自动跟随）原样保留。
  const [zoneWindowState, setZoneWindowState] = useState<ZoneWindowUiState>('closed');
  const zoneWindowId = useId();
  // 标题栏盈亏比（修复 M8）：有计算结果用后端 rr（与面板同一个数）；本地区域用表单当前三价本地计算
  const zoneSummary = zone.overlay
    ? `${zone.overlay.model.direction} · ${t('zone_rr')} ${zoneTitleRr(zone.calc?.rr ?? null, zone.form.entry, zone.form.stop, zone.form.target)}`
    : t('none');
  // §16.2 重置目标：表单与「生成时基线」一致时按钮禁用
  const zoneReset = resolveResetTarget({ form: zone.form, baseline: zone.generatedBaseline, seed: zone.activeSeed });
  const zoneResetTitle = !zoneReset.changed
    ? t('zone_reset_disabled_title')
    : zoneReset.source === 'generated'
      ? t('zone_reset_title_generated')
      : t('zone_reset_title_default');
  const positionZoneToggle = isTrend ? null : (
    <PositionZoneToggle
      summary={zoneSummary}
      open={zoneWindowState === 'open'}
      windowId={zoneWindowId}
      onToggle={() => setZoneWindowState((v) => (v === 'open' ? 'closed' : 'open'))}
    />
  );
  const positionZoneWindow = isTrend ? null : (
    <PositionZoneWindow
      state={zoneWindowState}
      onStateChange={setZoneWindowState}
      windowId={zoneWindowId}
      summary={zoneSummary}
      instrumentId={instrumentId}
      form={zone.form}
      patchForm={zone.patchForm}
      accounts={zone.accounts}
      calc={zone.calc}
      calcError={zone.calcError}
      generating={zone.generating}
      overlay={zone.overlay}
      onGenerate={() => void zone.generate()}
      onClear={zone.clear}
      autoFollow={zone.autoFollow}
      onAutoFollowChange={zone.setAutoFollow}
      staleSignal={zone.staleSignal}
      onApplyStaleSignal={zone.applyStaleSignal}
      onOpenStyle={() => setConfigTarget({ kind: 'position-zone' })}
      canSave={zone.canSave}
      saveDisabledReason={zone.saveDisabledReason}
      saveBusy={zone.saveBusy}
      savedPlanId={zone.savedPlanId}
      saveError={zone.saveError}
      onSavePlan={() => void zone.saveAsPlan()}
      seeds={zone.seeds}
      activeSeed={zone.activeSeed}
      onSelectSeed={zone.selectSeed}
      showOverlays={zone.showOverlays}
      onShowOverlaysChange={zone.setShowOverlays}
      onReset={() => void zone.resetToGenerated()}
      resetChanged={zoneReset.changed}
      resetTitle={zoneResetTitle}
      onAdjust={zone.applyAdjustment}
      calcResult={zone.calcResult}
      paramsChanged={zone.paramsChangedAfterGenerate}
      seedDetail={zone.seedDetail}
      loadSeedDetail={zone.loadSeedDetail}
      closeSeedDetail={zone.closeSeedDetail}
    />
  );

  // ---- 统一 TV 配置弹窗（Active Studies Bar ⚙ / 图层 ⚙ 打开） ----

  /** instanceId / artifactId → 稳定 owner 键（样式与可见范围持久化键）。 */
  const chartOwnerOf = (target: ConfigTarget): string | null => {
    if (target.kind === 'chart') return `a:${target.id}`;
    if (target.kind === 'instance') {
      const inst = chartStudies.state?.studies[target.id];
      return inst ? studySourceKey(inst) : null;
    }
    return null;
  };

  /** 当前实例的对象类别样式行（与 ChartStudyLayers 一致：有对象的类别才展示）。 */
  const objectStyleRowsOf = (target: ConfigTarget): ObjectStyleRow[] => {
    if (target.kind !== 'instance' && target.kind !== 'chart') return [];
    let inst = null;
    if (target.kind === 'instance') {
      inst = chartStudies.state?.studies[target.id] ?? null;
    } else {
      inst =
        Object.values(chartStudies.state?.studies ?? {}).find((s) => {
          const ref = s.sourceRef;
          return !!ref && ref.kind === 'artifact' && ref.artifactId === target.id;
        }) ?? null;
    }
    if (!inst) return [];
    const owner = studySourceKey(inst);
    const counts = chartStudies.state
      ? (objectGroupCounts(chartStudies.state)[inst.instanceId] ?? {})
      : {};
    const layer = objectStyles[owner] ?? {};
    const rows: ObjectStyleRow[] = [];
    const knownGroupKeys = new Set(OBJECT_GROUPS.map((g) => g.key));
    for (const group of OBJECT_GROUPS) {
      if ((counts[group.key] ?? 0) <= 0) continue;
      const entry = layer[group.key] ?? {};
      rows.push({
        key: group.key,
        label:
          lang === 'en'
            ? OBJECT_GROUP_EN[group.key] ?? objectGroupTitle(group.key)
            : objectGroupTitle(group.key),
        lineStyle: entry.lineStyle ?? 'dashed',
        lineWidth: entry.lineWidth ?? 1,
        labelSize: entry.labelSize ?? 'small',
      });
    }
    for (const [key, total] of Object.entries(counts)) {
      if (knownGroupKeys.has(key) || total <= 0) continue;
      const entry = layer[key] ?? {};
      const label =
        Object.values(inst.objects).find((o) => objectGroupOf(o.type) === key)?.label ?? key;
      rows.push({
        key,
        label,
        lineStyle: entry.lineStyle ?? 'dashed',
        lineWidth: entry.lineWidth ?? 1,
        labelSize: entry.labelSize ?? 'small',
      });
    }
    return rows;
  };

  /** 弹窗数据：按目标类型取参数 / 样式 / 可见范围。 */
  const modalModel: ModalModel | null = (() => {
    if (!configTarget) return null;
    if (configTarget.kind === 'basic') {
      const key = configTarget.id;
      const def = basicIndicatorDef(key);
      const cfg = basicConfigs[key];
      const params = basicIndicatorParamSpecs(key);
      const values: Record<string, string> = {};
      for (const p of params) {
        const v = cfg.params[p.key];
        values[p.key] = v === undefined ? String(p.default) : String(v);
      }
      return {
        testIdPrefix: `basic-${key}`,
        name: key,
        params,
        values,
        seriesStyleRows: def.series.map((s) => ({
          key: s.key,
          label: s.labels[lang] || s.labels.zh,
          style: cfg.style[s.key] ?? {
            visible: true,
            color: s.color,
            lineWidth: s.lineWidth,
            lineStyle: s.lineStyle,
          },
        })),
        objectStyleRows: [],
        visibilityIntervals: BASIC_INDICATOR_INTERVALS,
        visibleIntervals: cfg.intervals,
      };
    }
    if (configTarget.kind === 'custom') {
      const item = customIndicators.find((c) => c.publicId === configTarget.id);
      if (!item) return null;
      const values: Record<string, string> = {};
      for (const spec of item.params) values[spec.key] = rawParamValue(item, spec.key);
      return {
        testIdPrefix: `custom-${item.publicId}`,
        name: item.name,
        params: item.params.map((p) => ({
          key: p.key,
          type: p.type,
          default: p.default,
          min: p.min,
          max: p.max,
          step: p.step,
        })),
        values,
        seriesStyleRows: [],
        objectStyleRows: [],
        visibilityIntervals: null,
        visibleIntervals: null,
      };
    }
    // position-zone：「策略仓位」区只有颜色行（线型/线宽/字号对它无意义）
    if (configTarget.kind === 'position-zone') {
      const layer = objectStyles['position-zone'];
      const colorRow = (key: 'stopZone' | 'targetZone' | 'entryLine', labelKey: DictKey, fallback: string): ObjectStyleRow => ({
        key,
        label: t(labelKey),
        color: layer?.[key]?.color ?? fallback,
        colorOnly: true,
        lineStyle: 'dashed',
        lineWidth: 1,
        labelSize: 'small',
      });
      return {
        testIdPrefix: 'position-zone-config',
        name: t('pane_position'),
        params: [],
        values: {},
        seriesStyleRows: [],
        objectStyleRows: [
          colorRow('stopZone', 'zone_style_stop', P.down),
          colorRow('targetZone', 'zone_style_target', P.up),
          colorRow('entryLine', 'zone_style_entry', P.text),
        ],
        visibilityIntervals: null,
        visibleIntervals: null,
        owner: 'position-zone',
      };
    }
    // chart / instance：产物参数 + 对象样式 + 可见范围（隐藏列表语义取反）
    const artifact =
      configTarget.kind === 'chart'
        ? chartArtifacts.find((a) => a.artifactId === configTarget.id)
        : (() => {
            const inst = chartStudies.state?.studies[configTarget.id];
            const ref = inst?.sourceRef;
            if (!ref || ref.kind !== 'artifact') return null;
            return chartArtifacts.find((a) => a.artifactId === ref.artifactId) ?? null;
          })();
    if (!artifact) return null;
    const owner = chartOwnerOf(configTarget) ?? `a:${artifact.artifactId}`;
    const values: Record<string, string> = {};
    for (const spec of artifact.params) {
      const v = chartParams[artifact.artifactId]?.[spec.key];
      values[spec.key] = v === undefined || v === '' ? String(spec.default) : v;
    }
    const hiddenList = hiddenIntervals[owner] ?? [];
    return {
      testIdPrefix: `chart-study-config-${artifact.artifactId}`,
      name: formatPlatformDisplayName(artifact, lang),
      params: artifact.params,
      values,
      seriesStyleRows: [],
      objectStyleRows: objectStyleRowsOf(configTarget),
      visibilityIntervals: VISIBILITY_INTERVALS,
      visibleIntervals: VISIBILITY_INTERVALS.filter((iv) => !hiddenList.includes(iv)),
      owner,
    };
  })();

  /** Active Studies Bar：当前周期开启且可见的基础指标 + 自定义指标 + 图表研究。 */
  const activeStudyChips = (() => {
    const chips: Array<{ key: string; label: string; target: ConfigTarget }> = [];
    if (!isTrend) {
      if (!replayActive) {
        for (const key of activeBasic) {
          chips.push({ key: `basic:${key}`, label: key, target: { kind: 'basic', id: key } });
        }
        for (const item of paramsEditable) {
          chips.push({
            key: `custom:${item.publicId}`,
            label: item.name,
            target: { kind: 'custom', id: item.publicId },
          });
        }
      }
      for (const artifactId of chartStudyIds) {
        const art = chartArtifacts.find((a) => a.artifactId === artifactId);
        chips.push({
          key: `chart:${artifactId}`,
          label: art ? formatPlatformDisplayName(art, lang) : artifactId,
          target: { kind: 'chart', id: artifactId },
        });
      }
    }
    return chips;
  })();

  useEffect(() => {
    if (!availablePeriods.some((p) => p.key === period)) {
      setPeriod(assetClass === 'CN_STOCK' ? 'trend' : '1d');
    }
  }, [availablePeriods, period, assetClass]);

  const replayBusy = chartStudies.status === 'loading';
  const canReplay = !isTrend && chartStudyIds.length > 0;
  const replayEndIso = chartStudies.state?.asOf ?? replaySessionAsOf;
  const replayEndMs = replayEndIso ? Date.parse(replayEndIso) : NaN;
  const replayFirstIso = chartStudies.state?.candles[0]?.closeTime ?? replayStartAsOf;
  const replayFirstMs = replayFirstIso ? Date.parse(replayFirstIso) : NaN;

  useEffect(() => {
    // 输入框是“下一次回放/跳转”的截止时间，不跟随播放游标覆盖；
    // 周期变化时按新周期对齐，避免出现 18:01 这类无效分钟。
    setReplayInput((prev) => alignDatetimeLocalToInterval(prev, candleInterval));
  }, [candleInterval]);

  useEffect(() => {
    if (!replayActive || !replayPlaying || replayBusy) return;
    const every = Math.max(120, Math.round(700 / replaySpeed));
    const timer = window.setInterval(() => {
      setReplayAsOf((prev) => (prev ? shiftReplayAsOf(prev, candleInterval, 1) : prev));
    }, every);
    return () => window.clearInterval(timer);
  }, [replayActive, replayPlaying, replayBusy, replaySpeed, candleInterval]);

  useEffect(() => {
    if (
      replayActive &&
      replayPlaying &&
      Number.isFinite(replayEndMs) &&
      replayAsOf &&
      Date.parse(replayAsOf) >= replayEndMs
    ) {
      setReplayPlaying(false);
    }
  }, [replayActive, replayPlaying, replayAsOf, replayEndMs]);

  function startReplay() {
    const iso = datetimeLocalToIso(replayInput);
    if (!iso) {
      setError('请选择合法的回放截止时间');
      return;
    }
    if (!canReplay) {
      setError('请先选择至少一个趋势/SMC 研究图层，再开始回放');
      return;
    }
    const startMs = Date.parse(iso);
    if (startMs > Date.now()) {
      setError('回放截止时间不能晚于当前时间');
      return;
    }
    // 已知的最近收盘 K 线优先；避免浏览器时钟略快于服务端导致未来 asOf 被拒。
    const lastClosedAt = candles.reduce<string | null>((latest, candle) => {
      const ms = Date.parse(candle.asOf);
      if (!Number.isFinite(ms)) return latest;
      return latest == null || ms > Date.parse(latest) ? candle.asOf : latest;
    }, null);
    // 一次历史会话覆盖游标之后约 300 根；单步/播放后续只裁剪本地状态。
    const endIso = replaySessionWindowEnd(iso, candleInterval, { lastClosedAt });
    setError(null);
    setReplayPlaying(false);
    setReplayAsOf(iso);
    setReplayStartAsOf(iso);
    setReplaySessionAsOf(endIso);
    setReplayActive(true);
  }

  function stopReplay() {
    setReplayPlaying(false);
    setReplayActive(false);
    setReplayAsOf(null);
    setReplayStartAsOf(null);
    setReplaySessionAsOf(null);
    void reloadSeries();
  }

  function stepReplay(steps: number) {
    if (!replayActive) return;
    const base = replayAsOf ?? datetimeLocalToIso(replayInput);
    if (!base) return;
    const next = shiftReplayAsOf(base, candleInterval, steps);
    const nextMs = Date.parse(next);
    setReplayPlaying(false);
    if (Number.isFinite(nextMs) && Number.isFinite(replayEndMs) && nextMs > replayEndMs) {
      setReplayAsOf(replayEndIso);
      return;
    }
    if (Number.isFinite(nextMs) && Number.isFinite(replayFirstMs) && nextMs < replayFirstMs) {
      setReplayAsOf(replayFirstIso);
      return;
    }
    setReplayAsOf(next);
  }

  function seekReplay(next: string) {
    const ms = Date.parse(next);
    if (!Number.isFinite(ms)) return;
    const target = Number.isFinite(replayEndMs) ? Math.min(ms, replayEndMs) : ms;
    setReplayPlaying(false);
    setReplayAsOf(new Date(target).toISOString());
  }

  async function screenshotReplay() {
    if (!replayActive || screenshotBusy) return;
    setScreenshotBusy(true);
    try {
      const asOf = replayAsOf ?? new Date().toISOString();
      await downloadChartScreenshot(
        chartHostRef.current,
        replayScreenshotName(instrumentId, candleInterval, asOf),
      );
    } finally {
      setScreenshotBusy(false);
    }
  }

  const displayAsOf = replayActive ? replayAsOf : asOf;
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
              <span className="badge">{assetClass === 'CRYPTO' ? t('badge_crypto') : t('badge_cn')}</span>
            </div>
            <div className="market-price mono">
              {formatPrice(lastPrice ?? instrument?.lastPrice)}
            </div>
            <div className="price-meta">
              <span className={`${pct.tone} mono`}>{pct.text}</span>
              <span className="muted mono">
                {t('updated_at')} {formatAsOf(displayAsOf)}
              </span>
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
              className={`btn${starred ? '' : ' btn-primary'}`}
              type="button"
              aria-pressed={starred}
              style={{ width: 'auto', padding: '0 16px' }}
              onClick={() => void onToggleStar()}
            >
              ★ {starred ? t('remove_star') : t('add_star')}
            </button>
            {canSync ? (
              <button
                className="btn"
                type="button"
                onClick={() => void onSync()}
                disabled={syncing || !instrument}
              >
                {syncing ? t('fetching') : isTrend ? t('refresh_trend') : t('fetch_data')}
              </button>
            ) : null}
            <Link className="btn btn-ghost" to={`/markets/${marketId}`}>
              {t('back_to_list')}
            </Link>
          </div>
        </section>

        <div className="toolbar">
          <div className="toolbar-group">
            <div className="segmented" aria-label={lang === 'zh' ? 'K 线周期' : 'Intervals'}>
              {availablePeriods.map((p) => (
                <button
                  key={p.key}
                  type="button"
                  className={period === p.key ? 'is-active' : undefined}
                  disabled={replayActive}
                  onClick={() => setPeriod(p.key)}
                >
                  {t(p.labelKey as DictKey)}
                </button>
              ))}
            </div>
            <MarketReplayInline
              active={replayActive}
              input={replayInput}
              interval={candleInterval}
              canReplay={canReplay}
              onInputChange={(value) =>
                setReplayInput(alignDatetimeLocalToInterval(value, candleInterval))
              }
              onStart={startReplay}
            />
          </div>
          <div className="toolbar-group">
            {!isTrend && !replayActive ? (
              <MainIndicatorPicker
                value={mainIndicators}
                onChange={setMainIndicators}
                customOptions={customIndicators
                  .filter((c) => c.overlay)
                  .map((c) => ({ key: c.publicId, label: c.name }))}
                customValue={customMainIds}
                onCustomChange={setCustomMainIds}
              />
            ) : null}
            {!isTrend && !replayActive ? (
              <ChartStudyPicker
                artifacts={chartArtifacts}
                value={chartStudyIds}
                onChange={setChartStudyIds}
                importOpen={importOpen}
                onImportOpenChange={setImportOpen}
                importing={importing}
                importResult={importResult}
                onImport={(kind, source) => void onChartImport(kind, source)}
                deletingArtifactId={deletingArtifactId}
                onDeleteArtifact={(artifactId) => void onDeleteChartArtifact(artifactId)}
              />
            ) : null}
            {!replayActive ? positionZoneToggle : null}
            {!replayActive ? (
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
            ) : null}
          </div>
        </div>

        {replayActive ? (
          <MarketReplayDock
            asOf={replayAsOf}
            startAsOf={replayStartAsOf}
            endAsOf={replayEndIso}
            speed={replaySpeed}
            playing={replayPlaying}
            busy={replayBusy}
            screenshotBusy={screenshotBusy}
            onStep={stepReplay}
            onSeek={seekReplay}
            onTogglePlay={() => setReplayPlaying((value) => !value)}
            onSpeedChange={setReplaySpeed}
            onScreenshot={() => void screenshotReplay()}
            onStop={stopReplay}
          />
        ) : null}

        {/* Active Studies Bar：所有开启的基础指标 / 自定义指标 / 图表研究，⚙ 打开统一 TV 配置弹窗 */}
        {activeStudyChips.length > 0 ? (
          <div className="active-studies-bar" data-testid="active-studies-bar">
            <span className="active-studies-title">{t('active_studies_bar')}</span>
            {activeStudyChips.map((chip) => (
              <span key={chip.key} className="study-chip" data-testid={`study-chip-${chip.key}`}>
                <span className="study-chip-name">{chip.label}</span>
                <button
                  type="button"
                  className="study-chip-config"
                  title={t('settings')}
                  aria-label={`${t('settings')} · ${chip.label}`}
                  data-testid={`study-chip-config-${chip.key}`}
                  onClick={() => setConfigTarget(chip.target)}
                >
                  ⚙
                </button>
              </span>
            ))}
          </div>
        ) : null}

        {(paramsEditable.length > 0 || chartSessionActive) && !isTrend ? (
          <div className="param-panels">
            {paramsEditable.map((item) => (
              <ChartParamPanel
                key={item.publicId}
                name={item.name}
                params={item.params}
                values={Object.fromEntries(
                  item.params.map((spec) => [spec.key, rawParamValue(item, spec.key)]),
                )}
                onChange={(key, next) => setParamValue(item.publicId, key, next)}
                testIdPrefix={`indicator-param-${item.publicId}`}
                status={t('ready')}
                headerExtra={
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    title={t('settings')}
                    onClick={() => setConfigTarget({ kind: 'custom', id: item.publicId })}
                  >
                    ⚙
                  </button>
                }
              />
            ))}
            {chartSessionActive
              ? chartStudyIds.map((artifactId) => {
                  const art = chartArtifacts.find((a) => a.artifactId === artifactId);
                  if (!art || art.params.length === 0) return null;
                  return (
                    <ChartParamPanel
                      key={artifactId}
                      name={formatPlatformDisplayName(art, lang)}
                      params={art.params}
                      values={chartParams[artifactId]}
                      onChange={(key, next) => setChartParamValue(artifactId, key, next)}
                      testIdPrefix={`chart-study-param-${artifactId}`}
                      status={t('ready')}
                      headerExtra={
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          title={t('settings')}
                          onClick={() => setConfigTarget({ kind: 'chart', id: artifactId })}
                        >
                          ⚙
                        </button>
                      }
                    />
                  );
                })
              : null}
          </div>
        ) : null}
        {customError && !isTrend ? <p className="field-error">{customError}</p> : null}
        {chartParamError && !isTrend ? <p className="field-error">{chartParamError}</p> : null}

        {error ? <p className="field-error">{error}</p> : null}
        {loading ? <p className="muted small">{t('loading_chart')}</p> : null}

        {chartSessionActive ? (
          <ChartStudyLayers
            state={replayActive ? replayViewState : chartStudies.state}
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
            historical={replayActive}
            hasMoreHistory={chartStudies.hasMoreHistory}
            onConfigure={(instanceId) => setConfigTarget({ kind: 'instance', id: instanceId })}
            onLoadOlder={() => {
              if (chartStudies.state) void chartStudies.loadHistory(PAGE_SIZE, chartStudies.state);
            }}
          />
        ) : null}

        {!isTrend && !replayActive ? (
          <>
            <MarketPermissionBar permissions={permissionStates} />
            <MarketZonePanel
              status={marketZones.status}
              zones={marketZones.zones}
              total={marketZones.total}
              showZones={zoneShow}
              localPreview={zoneLocalPreview}
              nowMs={zoneNowMs}
              onShowZonesChange={(value) => {
                setZoneShow(value);
                writeStoredZoneFlag(MARKET_ZONE_STORAGE_KEYS.show, value);
              }}
              onLocalPreviewChange={(value) => {
                setZoneLocalPreview(value);
                writeStoredZoneFlag(MARKET_ZONE_STORAGE_KEYS.localPreview, value);
              }}
              onRetry={marketZones.reload}
            />
          </>
        ) : null}

        {isTrend ? (
          <IntradayTrendChart
            points={trendPoints}
            preClose={preClose}
            showMacd={subIndicator === 'MACD'}
            resetKey={`${instrumentId}:trend`}
          />
        ) : (
          <ChartErrorBoundary resetKey={`${instrumentId}:${candleInterval}:${replayActive ? replaySessionAsOf ?? 'replay' : 'live'}`}>
            <div ref={chartHostRef} className="chart-replay-host">
            <CandleChart
              candles={displayCandles}
            mainIndicators={replayActive ? [] : mainIndicators}
            subIndicator={replayActive ? 'off' : subIndicator}
            maSeries={replayActive ? undefined : indicators?.series.MA}
            emaSeries={replayActive ? undefined : indicators?.series.EMA}
            bollSeries={replayActive ? undefined : indicators?.series.BOLL}
            macdSeries={replayActive ? undefined : indicators?.series.MACD}
            kdjSeries={replayActive ? undefined : indicators?.series.KDJ}
            rsiSeries={replayActive ? undefined : indicators?.series.RSI}
            basicIndicatorConfig={basicConfigs}
            fullscreenHeader={
              <div className="chart-fs-bar">
                <div className="chart-fs-group chart-fs-title">
                  <strong>{instrument?.name ?? instrumentId}</strong>
                  {instrument?.symbol ? (
                    <span className="badge mono">{instrument.symbol}</span>
                  ) : null}
                </div>
                <div className="chart-fs-group">
                  <div className="segmented" aria-label={lang === 'zh' ? 'K 线周期' : 'Intervals'}>
                    {availablePeriods.map((p) => (
                      <button
                        key={p.key}
                        type="button"
                        className={period === p.key ? 'is-active' : undefined}
                        disabled={replayActive}
                        onClick={() => setPeriod(p.key)}
                      >
                        {t(p.labelKey as DictKey)}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="chart-fs-group">
                  {!replayActive ? (
                    <>
                      <MainIndicatorPicker
                        value={mainIndicators}
                        onChange={setMainIndicators}
                        customOptions={customIndicators
                          .filter((c) => c.overlay)
                          .map((c) => ({ key: c.publicId, label: c.name }))}
                        customValue={customMainIds}
                        onCustomChange={setCustomMainIds}
                      />
                      <ChartStudyPicker
                        artifacts={chartArtifacts}
                        value={chartStudyIds}
                        onChange={setChartStudyIds}
                        importOpen={importOpen}
                        onImportOpenChange={setImportOpen}
                        importing={importing}
                        importResult={importResult}
                        onImport={(kind, source) => void onChartImport(kind, source)}
                        deletingArtifactId={deletingArtifactId}
                        onDeleteArtifact={(artifactId) => void onDeleteChartArtifact(artifactId)}
                      />
                      {positionZoneToggle}
                      <SubIndicatorPicker
                        value={subIndicator}
                        onChange={setSubIndicator}
                        allowOscillators
                        customOptions={customIndicators
                          .filter((c) => !c.overlay)
                          .map((c) => ({ key: `custom:${c.publicId}`, label: c.name }))}
                      />
                    </>
                  ) : null}
                </div>
                {activeStudyChips.length > 0 ? (
                  <div className="chart-fs-group chart-fs-studies">
                    {activeStudyChips.map((chip) => (
                      <span key={chip.key} className="study-chip">
                        <span className="study-chip-name">{chip.label}</span>
                        <button
                          type="button"
                          className="study-chip-config"
                          title={t('settings')}
                          aria-label={`${t('settings')} · ${chip.label}`}
                          onClick={() => setConfigTarget(chip.target)}
                        >
                          ⚙
                        </button>
                      </span>
                    ))}
                  </div>
                ) : null}
                <div className="chart-fs-group chart-fs-end">
                  <button
                    type="button"
                    className="btn btn-sm"
                    aria-label={t('lang_switch_aria')}
                    onClick={toggleLang}
                  >
                    {lang === 'zh' ? 'EN' : '中文'}
                  </button>
                </div>
              </div>
            }
            customMainSeries={replayActive ? [] : legacyCustomMainList.map((c) => ({
              id: c.publicId,
              name: c.name,
              specs: c.series,
              points: customSeries[c.publicId]?.points,
            }))}
            studies={replayActive ? chartStudiesView ?? undefined : chartStudiesViewWithZones ?? undefined}
            marketSignals={replayActive ? undefined : marketSignalOverlay}
            positionZone={replayActive ? undefined : zoneOverlay ?? undefined}
            onZoneDrag={zone.onZoneDrag}
            onZoneDragEnd={zone.onZoneDragEnd}
            customSubSeries={
              !replayActive && customSub
                ? {
                    id: customSub.publicId,
                    name: customSub.name,
                    specs: customSub.series,
                    points: customSeries[customSub.publicId]?.points,
                  }
                : null
            }
            resetKey={`${instrumentId}:${candleInterval}:${replayActive ? replaySessionAsOf ?? 'replay' : 'live'}`}
            followTail={replayActive && replayPlaying}
            onNeedOlderData={replayActive ? undefined : loadOlderCandles}
          />
            </div>
          </ChartErrorBoundary>
        )}
      </div>

      {/* §16.1 策略仓位独立浮窗：portal 挂 body，工具栏 / 全屏头共用这一份（分时视图不渲染） */}
      {replayActive ? null : positionZoneWindow}

      {modalModel && configTarget ? (
        <StudyConfigModal
          name={modalModel.name}
          params={modalModel.params}
          values={modalModel.values}
          testIdPrefix={modalModel.testIdPrefix}
          initialTab={configTarget.kind === 'position-zone' ? 'style' : undefined}
          onClose={() => setConfigTarget(null)}
          onReset={() => {
            if (configTarget.kind === 'position-zone') {
              // 恢复默认：清掉策略仓位区的全部颜色覆盖
              setObjectStyles((prev) => {
                const next = { ...prev };
                delete next['position-zone'];
                return next;
              });
            } else if (configTarget.kind === 'basic') {
              setBasicConfigs((prev) => resetBasicIndicatorConfig(prev, configTarget.id));
            } else if (configTarget.kind === 'custom') {
              const item = customIndicators.find((c) => c.publicId === configTarget.id);
              if (item) {
                setCustomParams((prev) => ({
                  ...prev,
                  [item.publicId]: Object.fromEntries(item.params.map((p) => [p.key, ''])),
                }));
              }
            } else {
              const art =
                configTarget.kind === 'chart'
                  ? chartArtifacts.find((a) => a.artifactId === configTarget.id)
                  : null;
              if (art) {
                setChartParams((prev) => ({
                  ...prev,
                  [art.artifactId]: Object.fromEntries(art.params.map((p) => [p.key, ''])),
                }));
              } else {
                // instance 目标：通过 sourceRef 找回产物
                const inst = chartStudies.state?.studies[configTarget.id];
                const ref = inst?.sourceRef;
                if (ref && ref.kind === 'artifact') {
                  const a = chartArtifacts.find((x) => x.artifactId === ref.artifactId);
                  if (a) {
                    setChartParams((prev) => ({
                      ...prev,
                      [a.artifactId]: Object.fromEntries(a.params.map((p) => [p.key, ''])),
                    }));
                  }
                }
              }
            }
          }}
          onChange={(key, next) => {
            if (configTarget.kind === 'basic') {
              const basicKey = configTarget.id;
              setBasicConfigs((prev) => ({
                ...prev,
                [basicKey]: {
                  ...prev[basicKey],
                  params: {
                    ...prev[basicKey].params,
                    [key]: next === '' ? prev[basicKey].params[key] : Number(next),
                  },
                },
              }));
            } else if (configTarget.kind === 'custom') {
              setParamValue(configTarget.id, key, next);
            } else if (configTarget.kind === 'chart') {
              setChartParamValue(configTarget.id, key, next);
            } else if (configTarget.kind === 'instance') {
              const inst = chartStudies.state?.studies[configTarget.id];
              const ref = inst?.sourceRef;
              if (ref && ref.kind === 'artifact') {
                setChartParamValue(ref.artifactId, key, next);
              }
            }
          }}
          seriesStyleRows={modalModel.seriesStyleRows}
          onSeriesStyleChange={
            configTarget.kind === 'basic'
              ? (seriesKey, patch) => {
                  const basicKey = configTarget.id;
                  setBasicConfigs((prev) => ({
                    ...prev,
                    [basicKey]: {
                      ...prev[basicKey],
                      style: {
                        ...prev[basicKey].style,
                        [seriesKey]: { ...prev[basicKey].style[seriesKey], ...patch },
                      },
                    },
                  }));
                }
              : undefined
          }
          objectStyleRows={modalModel.objectStyleRows}
          onObjectStyleChange={
            modalModel.objectStyleRows.length > 0
              ? (groupKey, patch) => {
                  const owner = modalModel.owner ?? chartOwnerOf(configTarget);
                  if (!owner) return;
                  const layer = objectStyles[owner] ?? {};
                  setObjectStyles({
                    ...objectStyles,
                    [owner]: {
                      ...layer,
                      [groupKey]: { ...layer[groupKey], ...patch },
                    },
                  });
                }
              : undefined
          }
          visibilityIntervals={modalModel.visibilityIntervals ?? undefined}          visibleIntervals={modalModel.visibleIntervals ?? undefined}
          onVisibleIntervalToggle={
            configTarget.kind === 'basic'
              ? (interval, next) => {
                  const basicKey = configTarget.id;
                  setBasicConfigs((prev) => {
                    const set = new Set(prev[basicKey].intervals);
                    if (next) set.add(interval);
                    else set.delete(interval);
                    const nextList = BASIC_INDICATOR_INTERVALS.filter((iv) => set.has(iv));
                    return { ...prev, [basicKey]: { ...prev[basicKey], intervals: nextList } };
                  });
                }
              : configTarget.kind === 'chart' || configTarget.kind === 'instance'
                ? (interval, next) => {
                    const owner = chartOwnerOf(configTarget);
                    if (!owner) return;
                    const list = new Set(hiddenIntervals[owner] ?? []);
                    if (next) list.delete(interval);
                    else list.add(interval);
                    const nextList = VISIBILITY_INTERVALS.filter((iv) => list.has(iv));
                    setHiddenIntervals({ ...hiddenIntervals, [owner]: nextList });
                  }
                : undefined
          }
        />
      ) : null}
    </AppShell>
  );
}
