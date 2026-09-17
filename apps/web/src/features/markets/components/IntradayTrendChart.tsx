import {
  AreaSeries,
  ColorType,
  createChart,
  HistogramSeries,
  LineSeries,
  LineStyle,
  TickMarkType,
  type IChartApi,
  type ISeriesApi,
  type LogicalRange,
  type MouseEventParams,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import { useEffect, useRef, useState } from 'react';
import { formatPrice } from '../marketId';
import type { CnTrendPoint } from '../types';
import { syncCrosshairToChart } from './crosshairSync';
import { computeTrendMacd } from './trendMacd';

type IntradayTrendChartProps = {
  points: CnTrendPoint[];
  preClose: string | null;
  /** 显示分时 MACD 副图（基于分时价格序列前端计算）。 */
  showMacd: boolean;
  resetKey?: string;
};

function toTs(iso: string): UTCTimestamp {
  return Math.floor(new Date(iso).getTime() / 1000) as UTCTimestamp;
}

function shanghaiParts(sec: number): { hh: string; mm: string } {
  const fmt = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Shanghai',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  });
  const bag: Record<string, string> = {};
  for (const part of fmt.formatToParts(new Date(sec * 1000))) {
    if (part.type !== 'literal') bag[part.type] = part.value;
  }
  return { hh: bag.hour ?? '', mm: bag.minute ?? '' };
}

function formatTickMark(time: Time, _tickMarkType: TickMarkType): string {
  const sec = typeof time === 'number' ? time : null;
  if (sec == null) return '';
  // 分时全日都在同一交易日：强制 HH:mm，避免库选 DayOfMonth 后全变成「08-28」
  const p = shanghaiParts(sec);
  return `${p.hh}:${p.mm}`;
}

function formatCrosshairTime(time: Time): string {
  const sec = typeof time === 'number' ? time : null;
  if (sec == null) return '';
  const p = shanghaiParts(sec);
  return `${p.hh}:${p.mm}`;
}

export function IntradayTrendChart({ points, preClose, showMacd, resetKey }: IntradayTrendChartProps) {
  const priceRef = useRef<HTMLDivElement>(null);
  const volRef = useRef<HTMLDivElement>(null);
  const macdRef = useRef<HTMLDivElement>(null);
  const chartsRef = useRef<{ price: IChartApi; vol: IChartApi; macd: IChartApi } | null>(null);
  const seriesRef = useRef<{
    price: ISeriesApi<'Area'>;
    avg: ISeriesApi<'Line'>;
    pre: ISeriesApi<'Line'>;
    vol: ISeriesApi<'Histogram'>;
    macdDif: ISeriesApi<'Line'>;
    macdDea: ISeriesApi<'Line'>;
    macdHist: ISeriesApi<'Histogram'>;
  } | null>(null);
  const syncingRange = useRef(false);
  const syncingCrosshair = useRef(false);
  const pointByTimeRef = useRef<Map<number, CnTrendPoint>>(new Map());
  const [hover, setHover] = useState<{ point: CnTrendPoint; ts: number } | null>(null);

  useEffect(() => {
    if (!priceRef.current || !volRef.current || !macdRef.current) return;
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
      timeScale: {
        borderColor: '#dac8b9',
        rightOffset: 4,
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: formatTickMark,
      },
      localization: { timeFormatter: formatCrosshairTime },
      handleScroll: { vertTouchDrag: false },
    } as const;
    const crosshair = {
      vertLine: {
        color: 'rgba(90, 75, 67, 0.7)',
        style: LineStyle.Dashed,
        width: 1,
      },
      horzLine: { visible: false },
    } as const;

    const price = createChart(priceRef.current, {
      ...common,
      crosshair,
      height: priceRef.current.clientHeight || 350,
      autoSize: true,
    });
    const vol = createChart(volRef.current, {
      ...common,
      crosshair,
      height: volRef.current.clientHeight || 130,
      autoSize: true,
    });
    const macd = createChart(macdRef.current, {
      ...common,
      crosshair,
      height: macdRef.current.clientHeight || 130,
      autoSize: true,
    });
    const priceSeries = price.addSeries(AreaSeries, {
      lineColor: '#2f6fed',
      topColor: 'rgba(47, 111, 237, 0.28)',
      bottomColor: 'rgba(47, 111, 237, 0.02)',
      lineWidth: 2,
      priceLineVisible: false,
      lastValueVisible: true,
    });
    const avgSeries = price.addSeries(LineSeries, {
      color: '#c47a2c',
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    const preSeries = price.addSeries(LineSeries, {
      color: 'rgba(90, 75, 67, 0.7)',
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    const volSeries = vol.addSeries(HistogramSeries, {
      color: 'rgba(90, 75, 67, 0.45)',
      priceLineVisible: false,
      lastValueVisible: false,
    });
    const macdDif = macd.addSeries(LineSeries, {
      color: '#b46a46',
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    const macdDea = macd.addSeries(LineSeries, {
      color: '#c88735',
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    const macdHist = macd.addSeries(HistogramSeries, {
      color: '#4d8f5a',
      priceLineVisible: false,
      lastValueVisible: false,
    });

    chartsRef.current = { price, vol, macd };
    seriesRef.current = {
      price: priceSeries,
      avg: avgSeries,
      pre: preSeries,
      vol: volSeries,
      macdDif,
      macdDea,
      macdHist,
    };

    const applyRange = (targets: IChartApi[], range: LogicalRange | null) => {
      if (!range) return;
      syncingRange.current = true;
      try {
        for (const target of targets) {
          target.timeScale().setVisibleLogicalRange(range);
        }
      } finally {
        syncingRange.current = false;
      }
    };

    const onPriceRange = (range: LogicalRange | null) => {
      if (!range || syncingRange.current) return;
      applyRange([vol, macd], range);
    };
    const onSubRange = (source: IChartApi) => (range: LogicalRange | null) => {
      if (!range || syncingRange.current) return;
      applyRange([price, source === vol ? macd : vol], range);
    };
    price.timeScale().subscribeVisibleLogicalRangeChange(onPriceRange);
    vol.timeScale().subscribeVisibleLogicalRangeChange(onSubRange(vol));
    macd.timeScale().subscribeVisibleLogicalRangeChange(onSubRange(macd));

    const syncOthers = (
      source: 'price' | 'vol' | 'macd',
      param: MouseEventParams<Time>,
    ) => {
      const charts = chartsRef.current;
      const series = seriesRef.current;
      if (!charts || !series) return;
      const targets: { chart: IChartApi; series: ISeriesApi<'Area'> | ISeriesApi<'Histogram'> | ISeriesApi<'Line'> }[] = [];
      if (source !== 'price') targets.push({ chart: charts.price, series: series.price });
      if (source !== 'vol') targets.push({ chart: charts.vol, series: series.vol });
      if (source !== 'macd') targets.push({ chart: charts.macd, series: series.macdHist });
      syncingCrosshair.current = true;
      try {
        for (const t of targets) syncCrosshairToChart(t.chart, t.series, param);
      } finally {
        syncingCrosshair.current = false;
      }
    };

    const onCrosshair = (source: 'price' | 'vol' | 'macd') => (param: MouseEventParams<Time>) => {
      // 任一图的 crosshair 都驱动浮动 legend（无命中回落到最后一分钟）
      if (param.time == null) {
        setHover(null);
      } else {
        const found = pointByTimeRef.current.get(param.time as number);
        setHover(found ? { point: found, ts: param.time as number } : null);
      }
      if (syncingCrosshair.current) return;
      syncOthers(source, param);
    };

    price.subscribeCrosshairMove(onCrosshair('price'));
    vol.subscribeCrosshairMove(onCrosshair('vol'));
    macd.subscribeCrosshairMove(onCrosshair('macd'));

    return () => {
      price.remove();
      vol.remove();
      macd.remove();
      chartsRef.current = null;
      seriesRef.current = null;
    };
  }, []);

  useEffect(() => {
    const series = seriesRef.current;
    const charts = chartsRef.current;
    if (!series || !charts) return;

    const priceData = points
      .map((p) => ({ time: toTs(p.time), value: Number(p.price) }))
      .filter((p) => Number.isFinite(p.value));
    const avgData = points
      .filter((p) => p.avgPrice != null && p.avgPrice !== '')
      .map((p) => ({ time: toTs(p.time), value: Number(p.avgPrice) }))
      .filter((p) => Number.isFinite(p.value));
    const pre = preClose != null && preClose !== '' ? Number(preClose) : NaN;
    const volData = points
      .map((p) => {
        const value = Number(p.volume);
        const price = Number(p.price);
        if (!Number.isFinite(value)) return null;
        const up = !Number.isFinite(pre) || price >= pre;
        return {
          time: toTs(p.time),
          value,
          color: up ? 'rgba(77, 143, 90, 0.55)' : 'rgba(184, 76, 76, 0.55)',
        };
      })
      .filter((p): p is NonNullable<typeof p> => p != null);

    series.price.setData(priceData);
    series.avg.setData(avgData);
    series.vol.setData(volData);
    if (Number.isFinite(pre) && priceData.length > 0) {
      series.pre.setData(priceData.map((p) => ({ time: p.time, value: pre })));
    } else {
      series.pre.setData([]);
    }

    const byTime = new Map<number, CnTrendPoint>();
    for (const p of points) byTime.set(toTs(p.time), p);
    pointByTimeRef.current = byTime;

    if (showMacd) {
      const { dif, dea, hist } = computeTrendMacd(priceData.map((p) => p.value));
      series.macdDif.setData(
        priceData
          .map((p, i) => (dif[i] == null ? { time: p.time } : { time: p.time, value: dif[i] as number }))
          .filter((p) => 'value' in p),
      );
      series.macdDea.setData(
        priceData
          .map((p, i) => (dea[i] == null ? { time: p.time } : { time: p.time, value: dea[i] as number }))
          .filter((p) => 'value' in p),
      );
      series.macdHist.setData(
        priceData
          .map((p, i) => {
            const v = hist[i];
            if (v == null) return null;
            return {
              time: p.time,
              value: v,
              color: v >= 0 ? 'rgba(77, 143, 90, 0.7)' : 'rgba(184, 76, 76, 0.7)',
            };
          })
          .filter((p): p is NonNullable<typeof p> => p != null),
      );
    } else {
      series.macdDif.setData([]);
      series.macdDea.setData([]);
      series.macdHist.setData([]);
    }

    charts.price.timeScale().fitContent();
    charts.vol.timeScale().fitContent();
    charts.macd.timeScale().fitContent();
  }, [points, preClose, showMacd, resetKey]);

  const shown = hover?.point ?? points[points.length - 1] ?? null;
  const up = shown
    ? preClose != null && preClose !== '' && Number(shown.price) >= Number(preClose)
    : true;
  const toneClass = up ? 'legend-up' : 'legend-down';

  return (
    <div className="chart-stack" style={{ marginTop: 12 }}>
      <section className="chart-shell">
        <div className="chart-ohlc" aria-live="polite">
          {shown ? (
            <>
              <span className="chart-ohlc-time">
                {formatCrosshairTime((hover?.ts ?? toTs(shown.time)) as UTCTimestamp)}
              </span>
              <span>
                现 <strong className={toneClass}>{formatPrice(shown.price)}</strong>
              </span>
              <span>
                均 <strong>{formatPrice(shown.avgPrice)}</strong>
              </span>
              <span>
                昨收 <strong>{formatPrice(preClose)}</strong>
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
          <span className="legend-item" style={{ color: '#2f6fed' }}>
            <span className="legend-line" />
            现价
          </span>
          <span className="legend-item" style={{ color: '#c47a2c' }}>
            <span className="legend-line" />
            均价
          </span>
          <span className="legend-item" style={{ color: 'rgba(90, 75, 67, 0.85)' }}>
            <span className="legend-line" />
            昨收
          </span>
        </div>
        <div ref={priceRef} style={{ width: '100%', height: 360 }} />
      </section>
      <section className="chart-shell subchart">
        <div className="chart-legend">
          <span className="legend-item">成交量</span>
        </div>
        <div ref={volRef} style={{ width: '100%', height: 130 }} />
      </section>
      <section
        className="chart-shell subchart"
        style={{ display: showMacd ? undefined : 'none' }}
      >
        <div className="chart-legend">
          <span className="legend-item" style={{ color: '#b46a46' }}>
            <span className="legend-line" />
            DIF
          </span>
          <span className="legend-item" style={{ color: '#c88735' }}>
            <span className="legend-line" />
            DEA
          </span>
          <span className="legend-item">MACD</span>
        </div>
        <div ref={macdRef} style={{ width: '100%', height: 130 }} />
      </section>
    </div>
  );
}
