import {
  CandlestickSeries,
  ColorType,
  createChart,
  HistogramSeries,
  LineSeries,
  TickMarkType,
  type IChartApi,
  type ISeriesApi,
  LineStyle,
  type LogicalRange,
  type MouseEventParams,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import { useEffect, useRef, useState, type RefObject } from 'react';
import { formatPrice } from '../marketId';
import type {
  Candle,
  IndicatorSeries,
  MainIndicatorKind,
  SubIndicatorKind,
} from '../types';
import { syncCrosshairToChart } from './crosshairSync';

type SubIndicator = SubIndicatorKind;
type SubKind = 'MACD' | 'KDJ' | 'placeholder' | 'off';

type CandleChartProps = {
  candles: Candle[];
  mainIndicators: readonly MainIndicatorKind[];
  subIndicator: SubIndicator;
  maSeries?: IndicatorSeries;
  emaSeries?: IndicatorSeries;
  bollSeries?: IndicatorSeries;
  macdSeries?: IndicatorSeries;
  kdjSeries?: IndicatorSeries;
  /** Change when instrument/interval resets — triggers fitContent. */
  resetKey?: string;
  /** Fired when user scrolls near the left edge and older bars may exist. */
  onNeedOlderData?: () => void;
};

type LinePoint = { time: UTCTimestamp; value: number };
type HistPoint = { time: UTCTimestamp; value: number; color: string };
type Timed = { time: UTCTimestamp };

type MainSeriesBundle = {
  candles: ISeriesApi<'Candlestick'>;
  ma: ISeriesApi<'Line'>[];
  ema: ISeriesApi<'Line'>[];
  boll: ISeriesApi<'Line'>[];
};

type SubSeriesBundle = {
  kind: SubKind;
  lines: ISeriesApi<'Line'>[];
  hist: ISeriesApi<'Histogram'> | null;
};

function toTs(iso: string): UTCTimestamp {
  return Math.floor(new Date(iso).getTime() / 1000) as UTCTimestamp;
}

function shanghaiParts(sec: number): {
  y: string;
  m: string;
  d: string;
  hh: string;
  mm: string;
  ss: string;
} {
  const fmt = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  });
  const bag: Record<string, string> = {};
  for (const part of fmt.formatToParts(new Date(sec * 1000))) {
    if (part.type !== 'literal') bag[part.type] = part.value;
  }
  return {
    y: bag.year ?? '',
    m: bag.month ?? '',
    d: bag.day ?? '',
    hh: bag.hour ?? '',
    mm: bag.minute ?? '',
    ss: bag.second ?? '',
  };
}

/** Asia/Shanghai axis labels (A-share session times; crypto shown in CST). */
function formatTickMark(time: Time, tickMarkType: TickMarkType): string {
  const sec = typeof time === 'number' ? time : null;
  if (sec == null) return '';
  const parts = shanghaiParts(sec);
  switch (tickMarkType) {
    case TickMarkType.Year:
      return parts.y;
    case TickMarkType.Month:
      return `${parts.y}-${parts.m}`;
    case TickMarkType.DayOfMonth:
      return `${parts.m}-${parts.d}`;
    case TickMarkType.Time:
      return `${parts.hh}:${parts.mm}`;
    case TickMarkType.TimeWithSeconds:
      return `${parts.hh}:${parts.mm}:${parts.ss}`;
    default:
      return `${parts.y}-${parts.m}-${parts.d}`;
  }
}

function formatCrosshairTime(time: Time): string {
  const sec = typeof time === 'number' ? time : null;
  if (sec == null) return '';
  const p = shanghaiParts(sec);
  return `${p.y}-${p.m}-${p.d} ${p.hh}:${p.mm}`;
}

function num(v: string | undefined): number | null {
  if (v == null || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function sortedCandles(candles: Candle[]): Candle[] {
  return [...candles].sort(
    (a, b) => new Date(a.openTime).getTime() - new Date(b.openTime).getTime(),
  );
}

function candleTimes(sorted: Candle[]): UTCTimestamp[] {
  return sorted.map((c) => toTs(c.openTime));
}

function dataSignature(sorted: Candle[]): string {
  if (sorted.length === 0) return '0';
  return `${sorted.length}:${sorted[0].openTime}:${sorted[sorted.length - 1].openTime}`;
}

function alignLine(
  times: UTCTimestamp[],
  series: IndicatorSeries | undefined,
  key: string,
): (LinePoint | Timed)[] {
  const byTime = new Map<number, number>();
  for (const p of series?.points ?? []) {
    const v = num(p.values[key]);
    if (v != null) byTime.set(toTs(p.openTime), v);
  }
  return times.map((time) => {
    const value = byTime.get(time);
    return value == null ? { time } : { time, value };
  });
}

function alignHist(
  times: UTCTimestamp[],
  series: IndicatorSeries | undefined,
): (HistPoint | Timed)[] {
  const byTime = new Map<number, number>();
  for (const p of series?.points ?? []) {
    const v = num(p.values.hist);
    if (v != null) byTime.set(toTs(p.openTime), v);
  }
  return times.map((time) => {
    const value = byTime.get(time);
    if (value == null) return { time };
    return { time, value, color: value >= 0 ? '#4d8f5a' : '#b84c4c' };
  });
}

function sameLogicalRange(a: LogicalRange | null, b: LogicalRange | null): boolean {
  if (!a || !b) return a === b;
  return Math.abs(a.from - b.from) < 1e-6 && Math.abs(a.to - b.to) < 1e-6;
}

function clearSub(sub: IChartApi, bundle: SubSeriesBundle | null) {
  if (!bundle) return;
  for (const s of bundle.lines) {
    try {
      sub.removeSeries(s);
    } catch {
      /* disposed */
    }
  }
  if (bundle.hist) {
    try {
      sub.removeSeries(bundle.hist);
    } catch {
      /* disposed */
    }
  }
}

function resolveSubKind(
  subIndicator: SubIndicator,
  macdSeries?: IndicatorSeries,
  kdjSeries?: IndicatorSeries,
): SubKind {
  if (subIndicator === 'off') return 'off';
  if (subIndicator === 'MACD') {
    return macdSeries && macdSeries.points.length > 0 ? 'MACD' : 'placeholder';
  }
  if (subIndicator === 'KDJ') {
    return kdjSeries && kdjSeries.points.length > 0 ? 'KDJ' : 'placeholder';
  }
  return 'off';
}

export function CandleChart({
  candles,
  mainIndicators,
  subIndicator,
  maSeries,
  emaSeries,
  bollSeries,
  macdSeries,
  kdjSeries,
  resetKey = '',
  onNeedOlderData,
}: CandleChartProps) {
  const mainRef = useRef<HTMLDivElement>(null);
  const subRef = useRef<HTMLDivElement>(null);
  const stackRef = useRef<HTMLDivElement>(null);
  const crosshairBridgeRef = useRef<HTMLDivElement>(null);
  const mainChart = useRef<IChartApi | null>(null);
  const subChart = useRef<IChartApi | null>(null);
  const mainBundle = useRef<MainSeriesBundle | null>(null);
  const subBundle = useRef<SubSeriesBundle | null>(null);
  const syncing = useRef(false);
  const syncingCrosshair = useRef(false);
  const fittedFor = useRef<string>('');
  const barCountRef = useRef(0);
  const onNeedOlderRef = useRef(onNeedOlderData);
  onNeedOlderRef.current = onNeedOlderData;
  const prevLenRef = useRef(0);
  const candleByTimeRef = useRef<Map<number, Candle>>(new Map());
  const [hover, setHover] = useState<{ candle: Candle; ts: number } | null>(null);

  useEffect(() => {
    if (!mainRef.current || !subRef.current) return;

    const common = {
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: '#5a4b43',
      },
      grid: {
        vertLines: { color: 'rgba(218, 200, 185, 0.45)' },
        horzLines: { color: 'rgba(218, 200, 185, 0.45)' },
      },
      rightPriceScale: { borderColor: '#dac8b9' },
      localization: {
        locale: 'zh-CN',
        timeFormatter: formatCrosshairTime,
      },
      crosshair: {
        vertLine: {
          color: 'rgba(90, 75, 67, 0.7)',
          style: LineStyle.Dashed,
          width: 1,
        },
        horzLine: { visible: false },
      },
      timeScale: {
        borderColor: '#dac8b9',
        rightOffset: 4,
        fixLeftEdge: true,
        fixRightEdge: true,
        minBarSpacing: 2,
        tickMarkFormatter: formatTickMark,
      },
      handleScroll: { vertTouchDrag: false },
    } as const;

    const main = createChart(mainRef.current, {
      ...common,
      height: 360,
      autoSize: true,
    });
    const sub = createChart(subRef.current, {
      ...common,
      height: 160,
      autoSize: true,
    });
    mainChart.current = main;
    subChart.current = sub;
    fittedFor.current = '';
    prevLenRef.current = 0;

    mainBundle.current = {
      candles: main.addSeries(CandlestickSeries, {
        upColor: '#4d8f5a',
        downColor: '#b84c4c',
        borderVisible: false,
        wickUpColor: '#4d8f5a',
        wickDownColor: '#b84c4c',
      }),
      ma: [],
      ema: [],
      boll: [],
    };
    subBundle.current = { kind: 'off', lines: [], hist: null };

    const applyRange = (target: IChartApi, range: LogicalRange) => {
      const current = target.timeScale().getVisibleLogicalRange();
      if (sameLogicalRange(current, range)) return;
      syncing.current = true;
      try {
        target.timeScale().setVisibleLogicalRange(range);
      } finally {
        syncing.current = false;
      }
    };

    const onMainRange = (range: LogicalRange | null) => {
      if (!range || syncing.current) return;
      applyRange(sub, range);
      // Near left edge → ask parent to prepend older history.
      if (range.from < 8) {
        onNeedOlderRef.current?.();
      }
    };
    const onSubRange = (range: LogicalRange | null) => {
      if (!range || syncing.current) return;
      applyRange(main, range);
      if (range.from < 8) {
        onNeedOlderRef.current?.();
      }
    };
    main.timeScale().subscribeVisibleLogicalRangeChange(onMainRange);
    sub.timeScale().subscribeVisibleLogicalRangeChange(onSubRange);

    const hideCrosshairBridge = () => {
      if (crosshairBridgeRef.current) {
        crosshairBridgeRef.current.style.display = 'none';
      }
    };

    const updateCrosshairBridge = (
      sourceRef: RefObject<HTMLDivElement | null>,
      point?: { x: number; y: number },
    ) => {
      const bridge = crosshairBridgeRef.current;
      const stack = stackRef.current;
      const mainHost = mainRef.current;
      const subHost = subRef.current;
      if (!bridge || !stack || !mainHost || !subHost || !point) {
        hideCrosshairBridge();
        return;
      }

      const stackRect = stack.getBoundingClientRect();
      const sourceRect = sourceRef.current?.getBoundingClientRect();
      const mainRect = mainHost.getBoundingClientRect();
      const subRect = subHost.getBoundingClientRect();
      if (!sourceRect || stackRect.width <= 0) {
        hideCrosshairBridge();
        return;
      }

      const gapTop = mainRect.bottom - stackRect.top;
      const gapHeight = subRect.top - mainRect.bottom;
      if (gapHeight <= 0) {
        hideCrosshairBridge();
        return;
      }

      bridge.style.display = 'block';
      bridge.style.left = `${sourceRect.left - stackRect.left + point.x}px`;
      bridge.style.top = `${gapTop}px`;
      bridge.style.height = `${gapHeight}px`;
    };

    /** 主图/副图任一 crosshair 移动都驱动浮动 legend（无命中回落到最后一根）。 */
    const updateHover = (param: MouseEventParams<Time>) => {
      if (param.time == null) {
        setHover(null);
        return;
      }
      const found = candleByTimeRef.current.get(param.time as number);
      setHover(found ? { candle: found, ts: param.time as number } : null);
    };

    const onMainCrosshair = (param: MouseEventParams<Time>) => {
      updateHover(param);
      if (syncingCrosshair.current) return;
      const targetBundle = subBundle.current;
      const targetSeries = targetBundle?.lines[0] ?? targetBundle?.hist;
      if (!targetSeries) {
        sub.clearCrosshairPosition();
        hideCrosshairBridge();
        return;
      }
      syncingCrosshair.current = true;
      let synced = false;
      try {
        synced = syncCrosshairToChart(sub, targetSeries, param);
      } finally {
        syncingCrosshair.current = false;
      }
      if (synced) updateCrosshairBridge(mainRef, param.point);
      else hideCrosshairBridge();
    };

    const onSubCrosshair = (param: MouseEventParams<Time>) => {
      updateHover(param);
      if (syncingCrosshair.current) return;
      const sourceSeries = mainBundle.current?.candles;
      if (!sourceSeries) return;
      syncingCrosshair.current = true;
      let synced = false;
      try {
        synced = syncCrosshairToChart(main, sourceSeries, param);
      } finally {
        syncingCrosshair.current = false;
      }
      if (synced) updateCrosshairBridge(subRef, param.point);
      else hideCrosshairBridge();
    };
    main.subscribeCrosshairMove(onMainCrosshair);
    sub.subscribeCrosshairMove(onSubCrosshair);

    const onResize = () => {
      if (mainRef.current) main.applyOptions({ width: mainRef.current.clientWidth });
      if (subRef.current) sub.applyOptions({ width: subRef.current.clientWidth });
    };
    window.addEventListener('resize', onResize);

    return () => {
      window.removeEventListener('resize', onResize);
      main.timeScale().unsubscribeVisibleLogicalRangeChange(onMainRange);
      sub.timeScale().unsubscribeVisibleLogicalRangeChange(onSubRange);
      main.unsubscribeCrosshairMove(onMainCrosshair);
      sub.unsubscribeCrosshairMove(onSubCrosshair);
      main.remove();
      sub.remove();
      mainChart.current = null;
      subChart.current = null;
      mainBundle.current = null;
      subBundle.current = null;
    };
  }, []);

  useEffect(() => {
    fittedFor.current = '';
    prevLenRef.current = 0;
  }, [resetKey]);

  useEffect(() => {
    const main = mainChart.current;
    const sub = subChart.current;
    const mb = mainBundle.current;
    if (!main || !sub || !mb) return;

    const sorted = sortedCandles(candles);
    const times = candleTimes(sorted);
    const sig = dataSignature(sorted);
    const prevLen = prevLenRef.current;
    const added = Math.max(0, sorted.length - prevLen);
    const mainRangeBefore = main.timeScale().getVisibleLogicalRange();
    barCountRef.current = sorted.length;
    const byTime = new Map<number, Candle>();
    for (const c of sorted) byTime.set(toTs(c.openTime), c);
    candleByTimeRef.current = byTime;

    const showMa = mainIndicators.includes('MA');
    const showEma = mainIndicators.includes('EMA');
    const showBoll = mainIndicators.includes('BOLL');

    mb.candles.setData(
      sorted.map((c) => ({
        time: toTs(c.openTime),
        open: Number(c.open),
        high: Number(c.high),
        low: Number(c.low),
        close: Number(c.close),
      })),
    );

    if (showMa && maSeries) {
      if (mb.ma.length === 0) {
        for (const color of ['#b46a46', '#c88735', '#5a4b43'] as const) {
          mb.ma.push(
            main.addSeries(LineSeries, {
              color,
              lineWidth: 1,
              priceLineVisible: false,
              lastValueVisible: false,
            }),
          );
        }
      }
      const keys = ['ma5', 'ma10', 'ma20'] as const;
      mb.ma.forEach((line, i) => line.setData(alignLine(times, maSeries, keys[i])));
    } else if (mb.ma.length > 0) {
      for (const s of mb.ma) {
        try {
          main.removeSeries(s);
        } catch {
          /* disposed */
        }
      }
      mb.ma = [];
    }

    if (showEma && emaSeries) {
      if (mb.ema.length === 0) {
        for (const color of ['#7c5cbf', '#2f6fed', '#b5496c'] as const) {
          mb.ema.push(
            main.addSeries(LineSeries, {
              color,
              lineWidth: 1,
              priceLineVisible: false,
              lastValueVisible: false,
            }),
          );
        }
      }
      const keys = ['ema5', 'ema10', 'ema20'] as const;
      mb.ema.forEach((line, i) => line.setData(alignLine(times, emaSeries, keys[i])));
    } else if (mb.ema.length > 0) {
      for (const s of mb.ema) {
        try {
          main.removeSeries(s);
        } catch {
          /* disposed */
        }
      }
      mb.ema = [];
    }

    if (showBoll && bollSeries) {
      if (mb.boll.length === 0) {
        for (const color of ['#8a7a70', '#b46a46', '#8a7a70'] as const) {
          mb.boll.push(
            main.addSeries(LineSeries, {
              color,
              lineWidth: 1,
              priceLineVisible: false,
              lastValueVisible: false,
            }),
          );
        }
      }
      const keys = ['upper', 'mid', 'lower'] as const;
      mb.boll.forEach((line, i) => line.setData(alignLine(times, bollSeries, keys[i])));
    } else if (mb.boll.length > 0) {
      for (const s of mb.boll) {
        try {
          main.removeSeries(s);
        } catch {
          /* disposed */
        }
      }
      mb.boll = [];
    }

    const nextKind = resolveSubKind(subIndicator, macdSeries, kdjSeries);
    let sb = subBundle.current;

    if (!sb || sb.kind !== nextKind) {
      syncing.current = true;
      clearSub(sub, sb);
      if (nextKind === 'MACD') {
        sb = {
          kind: 'MACD',
          lines: [
            sub.addSeries(LineSeries, { color: '#b46a46', lineWidth: 1 }),
            sub.addSeries(LineSeries, { color: '#c88735', lineWidth: 1 }),
          ],
          hist: sub.addSeries(HistogramSeries, { color: '#4d8f5a' }),
        };
      } else if (nextKind === 'KDJ') {
        sb = {
          kind: 'KDJ',
          lines: (['#b46a46', '#c88735', '#5a4b43'] as const).map((color) =>
            sub.addSeries(LineSeries, { color, lineWidth: 1 }),
          ),
          hist: null,
        };
      } else if (nextKind === 'placeholder') {
        sb = {
          kind: 'placeholder',
          lines: [
            sub.addSeries(LineSeries, {
              color: 'rgba(0,0,0,0)',
              lastValueVisible: false,
              priceLineVisible: false,
              crosshairMarkerVisible: false,
            }),
          ],
          hist: null,
        };
      } else {
        sb = { kind: 'off', lines: [], hist: null };
      }
      subBundle.current = sb;
      syncing.current = false;
    }

    sb = subBundle.current!;
    if (sb.kind === 'MACD' && sb.lines.length >= 2 && sb.hist) {
      sb.lines[0].setData(alignLine(times, macdSeries, 'dif'));
      sb.lines[1].setData(alignLine(times, macdSeries, 'dea'));
      sb.hist.setData(alignHist(times, macdSeries));
    } else if (sb.kind === 'KDJ' && sb.lines.length >= 3) {
      const keys = ['k', 'd', 'j'] as const;
      sb.lines.forEach((line, i) => line.setData(alignLine(times, kdjSeries, keys[i])));
    } else if (sb.kind === 'placeholder' && sb.lines[0]) {
      sb.lines[0].setData(times.map((time) => ({ time })));
    }

    const fitBoth = () => {
      main.timeScale().fitContent();
      sub.timeScale().fitContent();
      fittedFor.current = sig;
      prevLenRef.current = sorted.length;
    };

    if (fittedFor.current === '' || fittedFor.current.split(':')[0] === '0') {
      // First paint for this resetKey
      if ((mainRef.current?.clientWidth ?? 0) < 40) {
        requestAnimationFrame(() => requestAnimationFrame(fitBoth));
      } else {
        fitBoth();
      }
      return;
    }

    // Prepended older bars: shift logical range so the viewport stays put.
    if (added > 0 && prevLen > 0 && mainRangeBefore) {
      const shifted = {
        from: mainRangeBefore.from + added,
        to: mainRangeBefore.to + added,
      };
      syncing.current = true;
      try {
        main.timeScale().setVisibleLogicalRange(shifted);
        sub.timeScale().setVisibleLogicalRange(shifted);
      } finally {
        syncing.current = false;
      }
      fittedFor.current = sig;
      prevLenRef.current = sorted.length;
      return;
    }

    const keep = mainRangeBefore ?? main.timeScale().getVisibleLogicalRange();
    if (keep) {
      syncing.current = true;
      try {
        main.timeScale().setVisibleLogicalRange(keep);
        sub.timeScale().setVisibleLogicalRange(keep);
      } finally {
        syncing.current = false;
      }
    }
    fittedFor.current = sig;
    prevLenRef.current = sorted.length;
  }, [
    candles,
    mainIndicators,
    subIndicator,
    maSeries,
    emaSeries,
    bollSeries,
    macdSeries,
    kdjSeries,
  ]);

  const sorted = sortedCandles(candles);
  const shown = hover?.candle ?? sorted[sorted.length - 1] ?? null;
  const shownTs = hover?.ts ?? (sorted.length > 0 ? toTs(sorted[sorted.length - 1].openTime) : null);
  const up = shown ? Number(shown.close) >= Number(shown.open) : true;
  const toneClass = up ? 'legend-up' : 'legend-down';

  return (
    <div ref={stackRef} className="chart-stack" style={{ marginTop: 12, position: 'relative' }}>
      <section className="chart-shell">
        <div className="chart-ohlc" aria-live="polite">
          {shown ? (
            <>
              <span className="chart-ohlc-time">{formatCrosshairTime(shownTs as UTCTimestamp)}</span>
              <span>
                开 <strong className={toneClass}>{formatPrice(shown.open)}</strong>
              </span>
              <span>
                高 <strong className={toneClass}>{formatPrice(shown.high)}</strong>
              </span>
              <span>
                低 <strong className={toneClass}>{formatPrice(shown.low)}</strong>
              </span>
              <span>
                收 <strong className={toneClass}>{formatPrice(shown.close)}</strong>
              </span>
              <span>
                量 <strong>{formatPrice(shown.volume)}</strong>
              </span>
            </>
          ) : (
            <span>暂无数据</span>
          )}
        </div>
        <div className="chart-legend chart-legend-secondary">
          {mainIndicators.includes('MA') ? (
            <span className="legend-item" style={{ color: '#b46a46' }}>
              <span className="legend-line" />
              MA
            </span>
          ) : null}
          {mainIndicators.includes('EMA') ? (
            <span className="legend-item" style={{ color: '#7c5cbf' }}>
              <span className="legend-line" />
              EMA
            </span>
          ) : null}
          {mainIndicators.includes('BOLL') ? (
            <span className="legend-item" style={{ color: 'var(--warn)' }}>
              <span className="legend-line" />
              BOLL
            </span>
          ) : null}
        </div>
        <div ref={mainRef} style={{ width: '100%', height: 360 }} />
      </section>
      <section
        className="chart-shell subchart"
        style={{ display: subIndicator === 'off' ? 'none' : undefined }}
      >
        <div className="chart-legend">
          <strong>{subIndicator === 'off' ? '' : subIndicator}</strong>
          <span>共享时间轴</span>
        </div>
        <div ref={subRef} style={{ width: '100%', height: 160 }} />
      </section>
      <div ref={crosshairBridgeRef} className="chart-crosshair-bridge" aria-hidden="true" />
    </div>
  );
}
