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
import { MainIndicatorPicker, SubIndicatorPicker } from '../components/IndicatorPicker';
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
  MainIndicatorKind,
  SubIndicatorKind,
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

function isCandleInterval(period: ChartPeriod): period is CandleInterval {
  return period !== 'trend';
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
    if (mainIndicators.includes('MA')) list.push('MA');
    if (mainIndicators.includes('EMA')) list.push('EMA');
    if (mainIndicators.includes('BOLL')) list.push('BOLL');
    if (subIndicator === 'MACD') list.push('MACD');
    if (subIndicator === 'KDJ') list.push('KDJ');
    return list;
  }, [isTrend, mainIndicators, subIndicator]);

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
              <MainIndicatorPicker value={mainIndicators} onChange={setMainIndicators} />
            )}
            <SubIndicatorPicker
              value={subIndicator}
              onChange={setSubIndicator}
              allowKdj={!isTrend}
            />
          </div>
        </div>

        {error ? <p className="field-error">{error}</p> : null}
        {loading ? <p className="muted small">加载图表…</p> : null}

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
            resetKey={`${instrumentId}:${candleInterval}`}
            onNeedOlderData={loadOlderCandles}
          />
        )}
      </div>
    </AppShell>
  );
}
