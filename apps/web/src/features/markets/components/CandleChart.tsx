import {
  CandlestickSeries,
  ColorType,
  createChart,
  HistogramSeries,
  LineSeries,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from 'lightweight-charts';
import { useEffect, useRef } from 'react';
import type { Candle, IndicatorSeries } from '../types';

type SubIndicator = 'MACD' | 'KDJ' | 'off';

type CandleChartProps = {
  candles: Candle[];
  showMa: boolean;
  showBoll: boolean;
  subIndicator: SubIndicator;
  maSeries?: IndicatorSeries;
  bollSeries?: IndicatorSeries;
  macdSeries?: IndicatorSeries;
  kdjSeries?: IndicatorSeries;
};

function toTs(iso: string): UTCTimestamp {
  return Math.floor(new Date(iso).getTime() / 1000) as UTCTimestamp;
}

function num(v: string | undefined): number | null {
  if (v == null || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export function CandleChart({
  candles,
  showMa,
  showBoll,
  subIndicator,
  maSeries,
  bollSeries,
  macdSeries,
  kdjSeries,
}: CandleChartProps) {
  const mainRef = useRef<HTMLDivElement>(null);
  const subRef = useRef<HTMLDivElement>(null);
  const mainChart = useRef<IChartApi | null>(null);
  const subChart = useRef<IChartApi | null>(null);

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
      timeScale: { borderColor: '#dac8b9' },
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

    main.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (range) sub.timeScale().setVisibleLogicalRange(range);
    });
    sub.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (range) main.timeScale().setVisibleLogicalRange(range);
    });

    const onResize = () => {
      if (mainRef.current) {
        main.applyOptions({ width: mainRef.current.clientWidth });
      }
      if (subRef.current) {
        sub.applyOptions({ width: subRef.current.clientWidth });
      }
    };
    window.addEventListener('resize', onResize);

    return () => {
      window.removeEventListener('resize', onResize);
      main.remove();
      sub.remove();
      mainChart.current = null;
      subChart.current = null;
    };
  }, []);

  useEffect(() => {
    const main = mainChart.current;
    const sub = subChart.current;
    if (!main || !sub) return;

    // lightweight-charts has no clear-all; rebuild by removing prior series via chart recreation is heavy.
    // Instead track series in refs locally for this effect cycle.
    const createdMain: ISeriesApi<'Candlestick' | 'Line'>[] = [];
    const createdSub: ISeriesApi<'Line' | 'Histogram'>[] = [];

    const candleSeries = main.addSeries(CandlestickSeries, {
      upColor: '#4d8f5a',
      downColor: '#b84c4c',
      borderVisible: false,
      wickUpColor: '#4d8f5a',
      wickDownColor: '#b84c4c',
    });
    createdMain.push(candleSeries);

    const sorted = [...candles].sort(
      (a, b) => new Date(a.openTime).getTime() - new Date(b.openTime).getTime(),
    );
    candleSeries.setData(
      sorted.map((c) => ({
        time: toTs(c.openTime),
        open: Number(c.open),
        high: Number(c.high),
        low: Number(c.low),
        close: Number(c.close),
      })),
    );

    if (showMa && maSeries) {
      for (const [key, color] of [
        ['ma5', '#b46a46'],
        ['ma10', '#c88735'],
        ['ma20', '#5a4b43'],
      ] as const) {
        const line = main.addSeries(LineSeries, {
          color,
          lineWidth: 1,
          priceLineVisible: false,
          lastValueVisible: false,
        });
        line.setData(
          maSeries.points
            .map((p) => {
              const v = num(p.values[key]);
              return v == null ? null : { time: toTs(p.openTime), value: v };
            })
            .filter((x): x is { time: UTCTimestamp; value: number } => x != null),
        );
        createdMain.push(line);
      }
    }

    if (showBoll && bollSeries) {
      for (const [key, color] of [
        ['upper', '#8a7a70'],
        ['mid', '#b46a46'],
        ['lower', '#8a7a70'],
      ] as const) {
        const line = main.addSeries(LineSeries, {
          color,
          lineWidth: 1,
          priceLineVisible: false,
          lastValueVisible: false,
        });
        line.setData(
          bollSeries.points
            .map((p) => {
              const v = num(p.values[key]);
              return v == null ? null : { time: toTs(p.openTime), value: v };
            })
            .filter((x): x is { time: UTCTimestamp; value: number } => x != null),
        );
        createdMain.push(line);
      }
    }

    if (subIndicator === 'MACD' && macdSeries) {
      const dif = sub.addSeries(LineSeries, { color: '#b46a46', lineWidth: 1 });
      const dea = sub.addSeries(LineSeries, { color: '#c88735', lineWidth: 1 });
      const hist = sub.addSeries(HistogramSeries, { color: '#4d8f5a' });
      dif.setData(
        macdSeries.points
          .map((p) => {
            const v = num(p.values.dif);
            return v == null ? null : { time: toTs(p.openTime), value: v };
          })
          .filter((x): x is { time: UTCTimestamp; value: number } => x != null),
      );
      dea.setData(
        macdSeries.points
          .map((p) => {
            const v = num(p.values.dea);
            return v == null ? null : { time: toTs(p.openTime), value: v };
          })
          .filter((x): x is { time: UTCTimestamp; value: number } => x != null),
      );
      hist.setData(
        macdSeries.points
          .map((p) => {
            const v = num(p.values.hist);
            return v == null
              ? null
              : {
                  time: toTs(p.openTime),
                  value: v,
                  color: v >= 0 ? '#4d8f5a' : '#b84c4c',
                };
          })
          .filter(
            (x): x is { time: UTCTimestamp; value: number; color: string } => x != null,
          ),
      );
      createdSub.push(dif, dea, hist);
    } else if (subIndicator === 'KDJ' && kdjSeries) {
      for (const [key, color] of [
        ['k', '#b46a46'],
        ['d', '#c88735'],
        ['j', '#5a4b43'],
      ] as const) {
        const line = sub.addSeries(LineSeries, { color, lineWidth: 1 });
        line.setData(
          kdjSeries.points
            .map((p) => {
              const v = num(p.values[key]);
              return v == null ? null : { time: toTs(p.openTime), value: v };
            })
            .filter((x): x is { time: UTCTimestamp; value: number } => x != null),
        );
        createdSub.push(line);
      }
    }

    main.timeScale().fitContent();
    sub.timeScale().fitContent();

    return () => {
      for (const s of createdMain) {
        try {
          main.removeSeries(s);
        } catch {
          /* chart may be disposed */
        }
      }
      for (const s of createdSub) {
        try {
          sub.removeSeries(s);
        } catch {
          /* chart may be disposed */
        }
      }
    };
  }, [
    candles,
    showMa,
    showBoll,
    subIndicator,
    maSeries,
    bollSeries,
    macdSeries,
    kdjSeries,
  ]);

  return (
    <div className="chart-stack" style={{ marginTop: 12 }}>
      <section className="chart-shell">
        <div className="chart-legend">
          {showMa ? (
            <span className="legend-item" style={{ color: 'var(--accent)' }}>
              <span className="legend-line" />
              MA
            </span>
          ) : null}
          {showBoll ? (
            <span className="legend-item" style={{ color: 'var(--warn)' }}>
              <span className="legend-line" />
              BOLL
            </span>
          ) : null}
          <span>K 线</span>
        </div>
        <div ref={mainRef} style={{ width: '100%', height: 360 }} />
      </section>
      <section className="chart-shell subchart" style={{ display: subIndicator === 'off' ? 'none' : undefined }}>
        <div className="chart-legend">
          <strong>{subIndicator === 'off' ? '' : subIndicator}</strong>
          <span>共享时间轴</span>
        </div>
        <div ref={subRef} style={{ width: '100%', height: 160 }} />
      </section>
    </div>
  );
}
