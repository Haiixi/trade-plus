import {
  AreaSeries,
  ColorType,
  createChart,
  HistogramSeries,
  LineSeries,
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

function formatTickMark(time: Time, tickMarkType: TickMarkType): string {
  const sec = typeof time === 'number' ? time : null;
  if (sec == null) return '';
  const p = shanghaiParts(sec);
  if (tickMarkType === TickMarkType.DayOfMonth) return `${p.m}-${p.d}`;
  return `${p.hh}:${p.mm}`;
}

function formatCrosshairTime(time: Time): string {
  const sec = typeof time === 'number' ? time : null;
  if (sec == null) return '';
  const p = shanghaiParts(sec);
  return `${p.m}-${p.d} ${p.hh}:${p.mm}`;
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
        tickMarkFormatter: formatTickMark,
      },
      localization: { timeFormatter: formatCrosshairTime },
      handleScroll: { vertTouchDrag: false },
    } as const;

    const price = createChart(priceRef.current, { ...common, height: 360, autoSize: true });
    const vol = createChart(volRef.current, { ...common, height: 120, autoSize: true });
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
      lineStyle: 2,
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

    const priceData = points.map((p) => ({
      time: toTs(p.time),
      value: Number(p.price),
    }));
    const avgData = points
      .filter((p) => p.avgPrice != null && p.avgPrice !== '')
      .map((p) => ({
        time: toTs(p.time),
        value: Number(p.avgPrice),
      }));
    const pre = preClose != null && preClose !== '' ? Number(preClose) : NaN;
    const volData = points.map((p) => {
      const value = Number(p.volume);
      const price = Number(p.price);
      const up = !Number.isFinite(pre) || price >= pre;
      return {
        time: toTs(p.time),
        value,
        color: up ? 'rgba(77, 143, 90, 0.55)' : 'rgba(184, 76, 76, 0.55)',
      };
    });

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
    <div className="chart-stack">
      <div ref={priceRef} className="chart-panel" />
      <div className="small muted" style={{ margin: '4px 0 2px' }}>
        蓝线现价 · 橙线均价 · 虚线昨收
      </div>
      <div ref={volRef} className="chart-panel chart-panel-sub" />
    </div>
  );
}
