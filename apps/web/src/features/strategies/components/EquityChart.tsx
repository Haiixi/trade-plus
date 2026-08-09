import {
  ColorType,
  createChart,
  LineSeries,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from 'lightweight-charts';
import { useEffect, useRef } from 'react';
import type { EquityPoint } from '../backtestTypes';

type EquityChartProps = {
  points: EquityPoint[];
  height?: number;
};

function toTs(iso: string): UTCTimestamp {
  return Math.floor(new Date(iso).getTime() / 1000) as UTCTimestamp;
}

export function EquityChart({ points, height = 280 }: EquityChartProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<'Line'> | null>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    const chart = createChart(host, {
      height,
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: 'var(--muted)',
      },
      grid: {
        vertLines: { color: 'color-mix(in oklab, var(--border-soft), transparent 20%)' },
        horzLines: { color: 'color-mix(in oklab, var(--border-soft), transparent 20%)' },
      },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false },
    });
    const series = chart.addSeries(LineSeries, {
      color: 'var(--accent)',
      lineWidth: 2,
    });
    chartRef.current = chart;
    seriesRef.current = series;

    const ro = new ResizeObserver(() => {
      if (hostRef.current) {
        chart.applyOptions({ width: hostRef.current.clientWidth });
      }
    });
    ro.observe(host);
    chart.applyOptions({ width: host.clientWidth });

    return () => {
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, [height]);

  useEffect(() => {
    const series = seriesRef.current;
    const chart = chartRef.current;
    if (!series || !chart) return;
    const data = points
      .map((p) => ({ time: toTs(p.ts), value: Number(p.equity) }))
      .filter((p) => Number.isFinite(p.value))
      .sort((a, b) => a.time - b.time);
    series.setData(data);
    if (data.length > 0) chart.timeScale().fitContent();
  }, [points]);

  if (points.length === 0) {
    return <p className="muted small">暂无权益点</p>;
  }

  return <div ref={hostRef} style={{ width: '100%', height }} />;
}
