import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import { addGroupItem, fetchGroupItems, getDefaultGroup, removeGroupItem } from '../../watchlists/api';
import { fetchCandles, fetchIndicators, fetchInstrument, syncCn, syncCrypto } from '../api';
import { CandleChart } from '../components/CandleChart';
import {
  formatAsOf,
  formatPct,
  formatPrice,
  toAssetClass,
} from '../marketId';
import type {
  Candle,
  CandleInterval,
  IndicatorKind,
  IndicatorsResponse,
  Instrument,
} from '../types';
import { connectMarketdataWs } from '../ws';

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
/** A-share: Sina on-demand 5m/15m/1h + daily aggregates. */
const CN_PERIODS = PERIODS.filter((period) => period.key !== '4h');
const CRYPTO_PERIODS = PERIODS;
const CN_INTRADAY = new Set<CandleInterval>(['5m', '15m', '1h']);
const CRYPTO_SYNCABLE = new Set<CandleInterval>(['5m', '15m', '1h', '4h', '1d', '1w', '1M']);

const PAGE_SIZE = 300;

type SubIndicator = 'MACD' | 'KDJ' | 'off';

export function MarketAnalysisPage() {
  const { marketId = 'cn-stock', instrumentId: rawId = '' } = useParams();
  const instrumentId = decodeURIComponent(rawId);
  const assetClass = toAssetClass(marketId);

  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [interval, setInterval] = useState<CandleInterval>('1d');
  const [showMa, setShowMa] = useState(true);
  const [showBoll, setShowBoll] = useState(false);
  const [subIndicator, setSubIndicator] = useState<SubIndicator>('MACD');
  const [candles, setCandles] = useState<Candle[]>([]);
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

  const indicatorList = useMemo(() => {
    const list: IndicatorKind[] = [];
    if (showMa) list.push('MA');
    if (showBoll) list.push('BOLL');
    if (subIndicator === 'MACD') list.push('MACD');
    if (subIndicator === 'KDJ') list.push('KDJ');
    return list;
  }, [showMa, showBoll, subIndicator]);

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

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    setHasMoreOlder(true);
    void (async () => {
      try {
        let candleRes = await fetchCandles({ instrumentId, interval, limit: PAGE_SIZE });
        const needCnPull =
          assetClass === 'CN_STOCK' &&
          CN_INTRADAY.has(interval) &&
          candleRes.items.length === 0;
        const needCryptoPull =
          assetClass === 'CRYPTO' &&
          CRYPTO_SYNCABLE.has(interval) &&
          candleRes.items.length === 0;
        if (!cancelled && (needCnPull || needCryptoPull)) {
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
            candleRes = await fetchCandles({ instrumentId, interval, limit: PAGE_SIZE });
          } catch (syncErr) {
            if (!cancelled) {
              if (syncErr instanceof ApiError) setError(`${syncErr.code}: ${syncErr.message}`);
              else setError('自动拉取时分行情失败');
            }
          } finally {
            if (!cancelled) setSyncing(false);
          }
        }
        if (cancelled) return;
        setCandles(candleRes.items);
        setHasMoreOlder(candleRes.items.length >= PAGE_SIZE);
        setSource(candleRes.source ?? candleRes.items[0]?.source ?? null);
        setAsOf(candleRes.asOf ?? candleRes.items[0]?.asOf ?? null);
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
        else setError('加载 K 线失败');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [instrumentId, interval, assetClass]);

  useEffect(() => {
    let cancelled = false;
    if (indicatorList.length === 0) {
      setIndicators(null);
      return;
    }
    const limit = Math.min(Math.max(candles.length, PAGE_SIZE), 2000);
    fetchIndicators({
      instrumentId,
      interval,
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
  }, [instrumentId, interval, indicatorList, candles.length]);

  const loadOlderCandles = useCallback(async () => {
    if (loadingOlderRef.current || !hasMoreOlder) return;
    const current = candlesRef.current;
    if (current.length === 0) return;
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
  }, [hasMoreOlder, instrumentId, interval]);

  async function reloadSeries() {
    setLoading(true);
    setError(null);
    setHasMoreOlder(true);
    try {
      const candleRes = await fetchCandles({ instrumentId, interval, limit: PAGE_SIZE });
      setCandles(candleRes.items);
      setHasMoreOlder(candleRes.items.length >= PAGE_SIZE);
      setSource(candleRes.source ?? candleRes.items[0]?.source ?? null);
      setAsOf(candleRes.asOf ?? candleRes.items[0]?.asOf ?? null);
      if (indicatorList.length > 0) {
        const ind = await fetchIndicators({
          instrumentId,
          interval,
          indicators: indicatorList,
          limit: Math.min(Math.max(candleRes.items.length, PAGE_SIZE), 2000),
        });
        setIndicators(ind);
        if (ind.asOf) setAsOf(ind.asOf);
      } else {
        setIndicators(null);
      }
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      else setError('加载 K 线失败');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    const ws = connectMarketdataWs((candle) => {
      if (candle.instrumentId !== instrumentId || candle.interval !== interval) return;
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
    ws.subscribe(instrumentId, interval);
    return () => {
      ws.unsubscribe(instrumentId, interval);
      ws.close();
    };
  }, [instrumentId, interval]);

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
      if (assetClass === 'CRYPTO') {
        if (!CRYPTO_SYNCABLE.has(interval)) {
          setError('该周期请用日线聚合或换 5m–1M 拉取');
          return;
        }
        const venue = instrument.venue === 'OKX' ? 'OKX' : 'BINANCE';
        await syncCrypto({
          venue,
          symbol: instrument.symbol,
          interval,
          productType: instrument.productType,
        });
      } else if (assetClass === 'CN_STOCK') {
        if (!CN_INTRADAY.has(interval)) {
          setError('A 股时分拉取仅支持 5 分 / 15 分 / 1 小时；日线由盘后任务更新');
          return;
        }
        await syncCn({ instrumentId, interval, limit: PAGE_SIZE });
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
    (assetClass === 'CRYPTO' && CRYPTO_SYNCABLE.has(interval)) ||
    (assetClass === 'CN_STOCK' && CN_INTRADAY.has(interval));

  useEffect(() => {
    if (!availablePeriods.some((p) => p.key === interval)) {
      setInterval('1d');
    }
  }, [availablePeriods, interval]);

  const last = sortedCandles[sortedCandles.length - 1] ?? null;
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
              {formatPrice(last?.close ?? instrument?.lastPrice)}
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
                {syncing ? '拉取中…' : '拉取行情'}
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
                  className={interval === p.key ? 'is-active' : undefined}
                  onClick={() => setInterval(p.key)}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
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
        </div>

        {error ? <p className="field-error">{error}</p> : null}
        {loading ? <p className="muted small">加载图表…</p> : null}

        <div className="ohlc-bar">
          <span>
            时间 <strong>{last ? formatAsOf(last.openTime) : '—'}</strong>
          </span>
          <span>
            开 <strong className="mono">{formatPrice(last?.open)}</strong>
          </span>
          <span>
            高 <strong className="mono">{formatPrice(last?.high)}</strong>
          </span>
          <span>
            低 <strong className="mono">{formatPrice(last?.low)}</strong>
          </span>
          <span>
            收 <strong className="mono">{formatPrice(last?.close)}</strong>
          </span>
          <span>
            量 <strong className="mono">{formatPrice(last?.volume)}</strong>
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
          resetKey={`${instrumentId}:${interval}`}
          onNeedOlderData={loadOlderCandles}
        />

        <section className="metric-strip" style={{ marginTop: 16 }}>
          <div className="metric">
            <div className="metric-label">今开</div>
            <div className="metric-value mono">{formatPrice(last?.open)}</div>
            <div className="metric-context">最近一根</div>
          </div>
          <div className="metric">
            <div className="metric-label">最高 / 最低</div>
            <div className="metric-value mono">
              {formatPrice(last?.high)} / {formatPrice(last?.low)}
            </div>
            <div className="metric-context">最近一根</div>
          </div>
          <div className="metric">
            <div className="metric-label">成交量</div>
            <div className="metric-value mono">{formatPrice(last?.volume)}</div>
            <div className="metric-context">{interval}</div>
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
