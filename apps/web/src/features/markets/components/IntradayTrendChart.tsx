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
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import { useEffect, useRef } from 'react';
import type { CnTrendPoint } from '../types';

type IntradayTrendChartProps = {
  points: CnTrendPoint[];
  preClose: string | null;
  resetKey?: string;
};

function toTs(iso: string): UTCTimestamp {
  return Math.floor(new Date(iso).getTime() / 1000) as UTCTimestamp;
}

function shanghaiParts(sec: number): { hh: string; mm: string; m: string; d: string } {
  const fmt = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Shanghai',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  });
  const bag: Record<string, string> = {};
  for (const part of fmt.formatToParts(new Date(sec * 1000))) {
    if (part.type !== 'literal') bag[part.type] = part.value;
  }
  return {
    m: bag.month ?? '',
    d: bag.day ?? '',
    hh: bag.hour ?? '',
    mm: bag.minute ?? '',
  };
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

export function IntradayTrendChart({ points, preClose, resetKey }: IntradayTrendChartProps) {
  const priceRef = useRef<HTMLDivElement>(null);
  const volRef = useRef<HTMLDivElement>(null);
  const chartsRef = useRef<{ price: IChartApi; vol: IChartApi } | null>(null);
  const seriesRef = useRef<{
    price: ISeriesApi<'Area'>;
    avg: ISeriesApi<'Line'>;
    pre: ISeriesApi<'Line'>;
    vol: ISeriesApi<'Histogram'>;
  } | null>(null);

  useEffect(() => {
    if (!priceRef.current || !volRef.current) return;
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

    const price = createChart(priceRef.current, {
      ...common,
      height: priceRef.current.clientHeight || 350,
      autoSize: true,
    });
    const vol = createChart(volRef.current, {
      ...common,
      height: volRef.current.clientHeight || 130,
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
    chartsRef.current = { price, vol };
    seriesRef.current = { price: priceSeries, avg: avgSeries, pre: preSeries, vol: volSeries };

    const sync = () => {
      const r = price.timeScale().getVisibleLogicalRange();
      if (r) vol.timeScale().setVisibleLogicalRange(r);
    };
    price.timeScale().subscribeVisibleLogicalRangeChange(sync);

    return () => {
      price.timeScale().unsubscribeVisibleLogicalRangeChange(sync);
      price.remove();
      vol.remove();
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

    charts.price.timeScale().fitContent();
    charts.vol.timeScale().fitContent();
  }, [points, preClose, resetKey]);

  return (
    <div className="chart-stack" style={{ marginTop: 12 }}>
      <section className="chart-shell">
        <div className="chart-legend">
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
        <div ref={volRef} style={{ width: '100%', height: 160 }} />
      </section>
    </div>
  );
}
