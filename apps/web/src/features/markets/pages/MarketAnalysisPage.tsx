import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import { addGroupItem, fetchGroupItems, getDefaultGroup, removeGroupItem } from '../../watchlists/api';
import {
  fetchCandles,
  fetchCnTrend,
  fetchIndicators,
  fetchInstrument,
  syncCn,
  syncCrypto,
} from '../api';
import { CandleChart } from '../components/CandleChart';
import { IntradayTrendChart } from '../components/IntradayTrendChart';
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
  IndicatorKind,
  IndicatorsResponse,
  Instrument,
} from '../types';
import { connectMarketdataWs } from '../ws';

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

type SubIndicator = 'MACD' | 'KDJ' | 'off';

function isCandleInterval(period: ChartPeriod): period is CandleInterval {
  return period !== 'trend';
}

export function MarketAnalysisPage() {
  const { marketId = 'cn-stock', instrumentId: rawId = '' } = useParams();
  const instrumentId = decodeURIComponent(rawId);
  const assetClass = toAssetClass(marketId);

  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [period, setPeriod] = useState<ChartPeriod>(assetClass === 'CN_STOCK' ? 'trend' : '1d');
  const [showMa, setShowMa] = useState(true);
  const [showBoll, setShowBoll] = useState(false);
  const [subIndicator, setSubIndicator] = useState<SubIndicator>('MACD');
  const [candles, setCandles] = useState<Candle[]>([]);
  const [trendPoints, setTrendPoints] = useState<CnTrendPoint[]>([]);
  const [preClose, setPreClose] = useState<string | null>(null);
  const [indicators, setIndicators] = useState<IndicatorsResponse | null>(null);
  const [source, setSource] = useState<string | null>(null);
  const [asOf, setAsOf] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [starred, setStarred] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [hasMoreOlder, setHasMoreOlder] = useState(true);
  const loadingOlderRef = useRef(false);
  const candlesRef = useRef(candles);
  candlesRef.current = candles;

  const isTrend = period === 'trend';
  const candleInterval = isCandleInterval(period) ? period : '1d';

  const indicatorList = useMemo(() => {
    if (isTrend) return [] as IndicatorKind[];
    const list: IndicatorKind[] = [];
    if (showMa) list.push('MA');
    if (showBoll) list.push('BOLL');
    if (subIndicator === 'MACD') list.push('MACD');
    if (subIndicator === 'KDJ') list.push('KDJ');
    return list;
  }, [isTrend, showMa, showBoll, subIndicator]);

  useEffect(() => {
    setPeriod(assetClass === 'CN_STOCK' ? 'trend' : '1d');
  }, [assetClass, instrumentId]);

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
    setSource(trend.source);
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
    setSource(candleRes.source ?? candleRes.items[0]?.source ?? null);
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

  const loadOlderCandles = useCallback(async () => {
    if (isTrend || loadingOlderRef.current || !hasMoreOlder) return;
    const current = candlesRef.current;
    if (current.length === 0) return;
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
      if (older.source) setSource(older.source);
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

  useEffect(() => {
    if (isTrend) return;
    const ws = connectMarketdataWs((candle) => {
      if (candle.instrumentId !== instrumentId || candle.interval !== candleInterval) return;
      setCandles((prev) => {
        const next = [...prev];
        const idx = next.findIndex((c) => c.openTime === candle.openTime);
        if (idx >= 0) next[idx] = candle;
        else next.push(candle);
        return next;
      });
      setSource(candle.source);
      setAsOf(candle.asOf);
    });
    ws.subscribe(instrumentId, candleInterval);
    return () => {
      ws.unsubscribe(instrumentId, candleInterval);
      ws.close();
    };
  }, [instrumentId, candleInterval, isTrend]);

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
              <span className="data-note">{source ?? '—'}</span>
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
          {!isTrend ? (
            <div className="toolbar-group">
              <span className="muted small">主图</span>
              <button
                className={`btn btn-sm${showMa ? ' is-active' : ''}`}
                type="button"
                onClick={() => setShowMa((v) => !v)}
              >
                MA
              </button>
              <button
                className={`btn btn-sm${showBoll ? ' is-active' : ''}`}
                type="button"
                onClick={() => setShowBoll((v) => !v)}
              >
                BOLL
              </button>
              <span className="muted small">副图</span>
              <div className="segmented">
                {(['MACD', 'KDJ', 'off'] as const).map((key) => (
                  <button
                    key={key}
                    type="button"
                    className={subIndicator === key ? 'is-active' : undefined}
                    onClick={() => setSubIndicator(key)}
                  >
                    {key === 'off' ? '关闭' : key}
                  </button>
                ))}
              </div>
            </div>
          ) : null}
        </div>

        {error ? <p className="field-error">{error}</p> : null}
        {loading ? <p className="muted small">加载图表…</p> : null}

        {isTrend ? (
          <>
            <div className="ohlc-bar">
              <span>
                时间 <strong>{lastTrend ? formatAsOf(lastTrend.time) : '—'}</strong>
              </span>
              <span>
                现价 <strong className="mono">{formatPrice(lastTrend?.price)}</strong>
              </span>
              <span>
                均价 <strong className="mono">{formatPrice(lastTrend?.avgPrice)}</strong>
              </span>
              <span>
                昨收 <strong className="mono">{formatPrice(preClose)}</strong>
              </span>
              <span>
                量 <strong className="mono">{formatPrice(lastTrend?.volume)}</strong>
              </span>
            </div>
            <IntradayTrendChart
              points={trendPoints}
              preClose={preClose}
              resetKey={`${instrumentId}:trend`}
            />
          </>
        ) : (
          <>
            <div className="ohlc-bar">
              <span>
                时间 <strong>{lastCandle ? formatAsOf(lastCandle.openTime) : '—'}</strong>
              </span>
              <span>
                开 <strong className="mono">{formatPrice(lastCandle?.open)}</strong>
              </span>
              <span>
                高 <strong className="mono">{formatPrice(lastCandle?.high)}</strong>
              </span>
              <span>
                低 <strong className="mono">{formatPrice(lastCandle?.low)}</strong>
              </span>
              <span>
                收 <strong className="mono">{formatPrice(lastCandle?.close)}</strong>
              </span>
              <span>
                量 <strong className="mono">{formatPrice(lastCandle?.volume)}</strong>
              </span>
            </div>
            <CandleChart
              candles={candles}
              showMa={showMa}
              showBoll={showBoll}
              subIndicator={subIndicator}
              maSeries={indicators?.series.MA}
              bollSeries={indicators?.series.BOLL}
              macdSeries={indicators?.series.MACD}
              kdjSeries={indicators?.series.KDJ}
              resetKey={`${instrumentId}:${candleInterval}`}
              onNeedOlderData={loadOlderCandles}
            />
          </>
        )}

        <section className="metric-strip" style={{ marginTop: 16 }}>
          <div className="metric">
            <div className="metric-label">{isTrend ? '现价' : '今开'}</div>
            <div className="metric-value mono">
              {formatPrice(isTrend ? lastTrend?.price : lastCandle?.open)}
            </div>
            <div className="metric-context">{isTrend ? '分时最新' : '最近一根'}</div>
          </div>
          <div className="metric">
            <div className="metric-label">{isTrend ? '均价 / 昨收' : '最高 / 最低'}</div>
            <div className="metric-value mono">
              {isTrend
                ? `${formatPrice(lastTrend?.avgPrice)} / ${formatPrice(preClose)}`
                : `${formatPrice(lastCandle?.high)} / ${formatPrice(lastCandle?.low)}`}
            </div>
            <div className="metric-context">{isTrend ? '东财分时' : '最近一根'}</div>
          </div>
          <div className="metric">
            <div className="metric-label">成交量</div>
            <div className="metric-value mono">
              {formatPrice(isTrend ? lastTrend?.volume : lastCandle?.volume)}
            </div>
            <div className="metric-context">{isTrend ? '分时累计点' : candleInterval}</div>
          </div>
          <div className="metric">
            <div className="metric-label">数据源</div>
            <div className="metric-value" style={{ fontSize: 18 }}>
              {source ?? '—'}
            </div>
            <div className="metric-context">asOf {formatAsOf(asOf)}</div>
          </div>
        </section>
      </div>
    </AppShell>
  );
}
