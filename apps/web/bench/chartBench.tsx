import { StrictMode, useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { CandleChart } from '../src/features/markets/components/CandleChart.tsx';
import type { Candle } from '../src/features/markets/types.ts';
import type { ChartStudyEvent, ChartStudyObject } from '../src/features/markets/chartStudiesApi.ts';
import type { ChartStudyInstanceState, ChartStudySeriesState, ChartStudySessionState } from '../src/features/markets/chartStudyState.ts';
import { buildChartStudiesView } from '../src/features/markets/chartStudyRender.ts';
import '../src/index.css';

/**
 * 图表渲染基准页（AC-03）：挂真实 CandleChart，用生成的 K 线与研究对象制造
 * 指定数量的同屏对象，供 drivers/chart-bench.mjs 通过 CDP 驱动并采样帧间隔。
 *
 * 查询参数：
 * - bars: K 线根数（默认 2000）
 * - objects: 同屏对象数（带文字的信号标记；默认 900）
 * - shape: mixed | markers | lines（默认 mixed，对象定义见 docs 交付记录）
 *
 * 页面只暴露采样接口，不做任何断言：判定在驱动脚本里。
 */

const params = new URLSearchParams(location.search);
/** SMC 对象图层开关（AC-08）：0 = 不画对象，用于和默认视图对照墨量。 */
const BENCH_OBJS = (params.get('objs') ?? '1') !== '0';
/** 逐 bar 着色开关（AC-09）：0 = 不着色。 */
const BENCH_COLORS = (params.get('colors') ?? '0') === '1';
const BAR_COUNT = Math.max(50, Number(params.get('bars') ?? '2000'));
const OBJECT_COUNT = Math.max(0, Number(params.get('objects') ?? '900'));
const SHAPE = params.get('shape') ?? 'mixed';

// 驱动脚本要靠这个全局判断页面是否挂了（模块加载失败也在这里留痕）。
(window as unknown as { __TP_CHART_DEBUG?: boolean }).__TP_CHART_DEBUG = true;
window.addEventListener('error', (ev) => {
  (window as unknown as { __benchError?: string }).__benchError = String(ev.message ?? ev.error);
});
window.addEventListener('unhandledrejection', (ev) => {
  (window as unknown as { __benchError?: string }).__benchError = String(
    (ev.reason as Error | undefined)?.message ?? ev.reason,
  );
});

const START = Date.UTC(2026, 0, 1, 0, 0, 0);
const STEP_MS = 5 * 60 * 1000;

function makeCandles(count: number): Candle[] {
  const rows: Candle[] = [];
  let price = 100;
  let seed = 123456789;
  const rand = () => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed / 2147483648;
  };
  for (let i = 0; i < count; i++) {
    const drift = Math.sin(i / 37) * 0.35 + (rand() - 0.5) * 0.9;
    const open = price;
    const close = Math.max(5, open + drift);
    const high = Math.max(open, close) + rand() * 0.6;
    const low = Math.min(open, close) - rand() * 0.6;
    const volume = 800 + Math.round(rand() * 1200);
    const t = new Date(START + i * STEP_MS).toISOString().replace('.000Z', 'Z');
    rows.push({
      instrumentId: 'BENCH:SPOT:BENCH',
      venue: 'BENCH',
      interval: '5m',
      openTime: t,
      open: open.toFixed(4),
      high: high.toFixed(4),
      low: low.toFixed(4),
      close: close.toFixed(4),
      volume: String(volume),
      source: 'BENCH',
      asOf: t,
    });
    price = close;
  }
  return rows;
}

function isoAt(i: number): string {
  return new Date(START + i * STEP_MS).toISOString().replace('.000Z', 'Z');
}

/** SuperTrend 式两条断线 + 两组填充 + 指定数量的带文字标记。 */
function makeStudy(candles: Candle[], objects: number): ChartStudyInstanceState {
  const n = candles.length;
  const bull: { t: string; v: string | null; segmentId: string }[] = [];
  const bear: { t: string; v: string | null; segmentId: string }[] = [];
  const hl2: { t: string; v: string | null; segmentId: string }[] = [];
  let run = 0;
  let prevDir: 0 | 1 | -1 = 0;
  // 用 20 根收盘均值做趋势方向：段数接近真实 SuperTrend（几十根一段），
  // 不会因为逐根抖动把「段」拆成上千个。
  let sum = 0;
  const window: number[] = [];
  for (let i = 0; i < n; i++) {
    const bar = candles[i];
    const close = Number(bar.close);
    const high = Number(bar.high);
    const low = Number(bar.low);
    window.push(close);
    sum += close;
    if (window.length > 20) sum -= window.shift() as number;
    const sma = sum / window.length;
    const dir: 1 | -1 = i < 20 ? 1 : close < sma ? -1 : 1;
    if (dir !== prevDir) run += 1;
    prevDir = dir;
    const band = dir === 1 ? high + 0.4 : low - 0.4;
    bull.push({ t: isoAt(i), v: dir === -1 ? band.toFixed(4) : null, segmentId: `b${run}` });
    bear.push({ t: isoAt(i), v: dir === 1 ? band.toFixed(4) : null, segmentId: `s${run}` });
    hl2.push({ t: isoAt(i), v: ((high + low) / 2).toFixed(4), segmentId: `h${run}` });
  }

  const events: Record<string, ChartStudyEvent> = {};
  const anchors = objects;
  for (let k = 0; k < anchors; k++) {
    // 均匀落在最后可见的 ~300 根内，保证同屏
    const idx = n - 1 - Math.floor((k * 300) / Math.max(1, anchors));
    const up = k % 2 === 0;
    const id = `mk-${k}`;
    events[id] = {
      id,
      kind: up ? 'reversalUp' : 'reversalDown',
      order: k % 3,
      anchorTime: isoAt(Math.max(0, idx)),
      observedAt: isoAt(Math.max(0, idx)),
      confirmedAt: isoAt(Math.max(0, idx)),
      state: 'confirmed',
      marker: {
        position: up ? 'belowBar' : 'aboveBar',
        shape: up ? 'labelUp' : 'labelDown',
        text: up ? '进' : '出',
        color: up ? '#4CAF50' : '#FF5252',
        textColor: '#FFFFFF',
        size: 'small',
      },
    };
  }

  const decl = (
    id: string,
    color: string,
    visible: boolean,
    points: { t: string; v: string | null; segmentId: string }[],
  ): ChartStudySeriesState => ({
    decl: {
      id,
      kind: 'line',
      title: id,
      visible,
      gapPolicy: 'segments',
      style: { color, width: 2 },
    },
    points,
  });

  return {
    instanceId: 'bench',
    paneId: 'main',
    sourceRef: { kind: 'artifact', artifactId: 'bench-artifact' },
    sourceDigest: null,
    studyStatus: 'ready',
    params: {},
    series: {
      bull: decl('bull', '#E84A54', true, bull),
      bear: decl('bear', '#00B883', true, bear),
      hl2: decl('hl2', '#808080', false, hl2),
    },
    fills: [
      { id: 'bullFill', a: 'bull', b: 'hl2', gapPolicy: 'intersection', style: { color: '#E84A54', opacity: 0.1 } },
      { id: 'bearFill', a: 'bear', b: 'hl2', gapPolicy: 'intersection', style: { color: '#00B883', opacity: 0.1 } },
    ],
    objects: BENCH_OBJS ? buildBenchObjects(candles) : {},
    objectHistory: null,
    candleColors: BENCH_COLORS ? buildBenchCandleColors(candles) : {},
    events,
  };
}

/** 基准页的对象层：按 K 线造一批 band/level，让渲染基准也覆盖 SMC 对象绘制。 */
function buildBenchObjects(candles: Candle[]): Record<string, ChartStudyObject> {
  const out: Record<string, ChartStudyObject> = {};
  const step = Math.max(1, Math.floor(candles.length / 12));
  for (let i = 0; i < candles.length; i += step) {
    const bar = candles[i];
    const high = Number(bar.high);
    const low = Number(bar.low);
    if (!Number.isFinite(high) || !Number.isFinite(low)) continue;
    out[`bench-ob-${i}`] = {
      id: `bench-ob-${i}`,
      type: 'orderBlock',
      scope: 'swing',
      direction: 'bullish',
      label: 'OB',
      status: 'active',
      price: { top: high * 1.001, bottom: low * 0.999 },
      style: { color: '#00B883', opacity: 0.12, lineStyle: 'dashed' },
      anchorTime: bar.openTime,
    };
  }
  return out;
}

/** 基准页的逐 bar 着色（AC-09）：按涨跌给一半蜡烛上色，验证着色通道的绘制成本。 */
function buildBenchCandleColors(candles: Candle[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (let i = 0; i < candles.length; i += 2) {
    const bar = candles[i];
    // 与默认涨跌色明显不同，便于像素探针区分「是否真的着色」
    out[bar.openTime] = Number(bar.close) >= Number(bar.open) ? '#F0B90B' : '#9C27B0';
  }
  return out;
}

function makeState(candles: Candle[], objects: number): ChartStudySessionState {
  return {
    sessionId: 'bench-session',
    epoch: 'bench-epoch',
    revision: 1,
    streamable: false,
    asOf: null,
    dataAsOf: null,
    status: 'live',
    hasMore: false,
    candles: [],
    studies: { bench: makeStudy(candles, objects) },
  } as ChartStudySessionState;
}

type BenchApi = {
  ready: boolean;
  counts: { bars: number; markers: number; linePoints: number; fillBars: number; shape: string; dpr: number };
  start: () => void;
  stop: () => { frames: number[]; startedAt: number; endedAt: number };
  setLastClose: (close: number) => number;
  pixels: () => { scanned: number; green: number; red: number; lineRed: number; lineGreen: number; gold: number; purple: number; ink: number };
  debug: () => unknown;
};

function Bench() {
  // 真实页面里 K 线来自 REST、研究对象来自快照，都是异步到达的。基准页复现同一
  // 时序：先挂空图，再灌 K 线，最后挂 studies（否则图元会在无数据时 attach）。
  const [candles, setCandles] = useState<Candle[]>([]);
  const [state] = useState(() => makeState(makeCandles(BAR_COUNT), OBJECT_COUNT));
  const [studiesReady, setStudiesReady] = useState(false);
  useEffect(() => {
    const t1 = setTimeout(() => setCandles(makeCandles(BAR_COUNT)), 60);
    const t2 = setTimeout(() => setStudiesReady(true), 400);
    return () => {
      clearTimeout(t1);
      clearTimeout(t2);
    };
  }, []);
  // 视图对象只随会话状态变化：真实页面的补丁频率远低于每帧，这里也要一致。
  const view = useMemo(() => buildChartStudiesView(state, {}), [state]);

  const frames = useRef<number[]>([]);
  const recording = useRef(false);
  const startedAt = useRef(0);

  useEffect(() => {
    const api: BenchApi = {
      ready: true,
      counts: {
        bars: BAR_COUNT,
        markers: view?.markers.length ?? 0,
        linePoints: (view?.series ?? []).reduce<number>((sum, s) => sum + s.values.size, 0),
        fillBars: (view?.fills ?? []).reduce<number>((sum, f) => sum + f.bars.size, 0),
        shape: SHAPE,
        dpr: window.devicePixelRatio,
      },
      start() {
        frames.current = [];
        startedAt.current = performance.now();
        recording.current = true;
        const tick = (ts: number) => {
          if (!recording.current) return;
          frames.current.push(ts);
          requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
      },
      stop() {
        recording.current = false;
        return { frames: frames.current, startedAt: startedAt.current, endedAt: performance.now() };
      },
      setLastClose(close: number) {
        const t0 = performance.now();
        setCandles((rows) => {
          const next = rows.slice();
          const last = { ...next[next.length - 1] };
          last.close = close.toFixed(4);
          last.high = Math.max(Number(last.high), close).toFixed(4);
          last.low = Math.min(Number(last.low), close).toFixed(4);
          next[next.length - 1] = last;
          return next;
        });
        return t0;
      },
      pixels() {
        // 与端到端驱动同一口径：未预乘 RGBA，按颜色邻近与不透明度统计。
        const near = (r: number, g: number, b: number, tr: number, tg: number, tb: number, tol = 40) =>
          Math.abs(r - tr) <= tol && Math.abs(g - tg) <= tol && Math.abs(b - tb) <= tol;
        let scanned = 0;
        let green = 0;
        let red = 0;
        let lineRed = 0;
        let lineGreen = 0;
        let gold = 0;
        let purple = 0;
        let ink = 0;
        for (const canvas of Array.from(document.querySelectorAll('canvas'))) {
          const ctx = canvas.getContext('2d');
          if (!ctx) continue;
          const { width, height } = canvas;
          if (!width || !height) continue;
          const data = ctx.getImageData(0, 0, width, height).data;
          scanned += width * height;
          for (let i = 0; i < data.length; i += 4) {
            const a = data[i + 3];
            if (a === 0) continue;
            ink += 1;
            const r = data[i];
            const g = data[i + 1];
            const b = data[i + 2];
            if (a > 250 && near(r, g, b, 76, 175, 80, 2)) green += 1;
            if (a > 250 && near(r, g, b, 255, 82, 82, 2)) red += 1;
            if (a > 250 && near(r, g, b, 232, 74, 84, 2)) lineRed += 1;
            if (a > 250 && near(r, g, b, 0, 184, 131, 2)) lineGreen += 1;
            // 逐 bar 着色探针（AC-09）：用与默认涨跌色明显不同的两种颜色计数
            if (a > 250 && near(r, g, b, 240, 185, 11, 12)) gold += 1;
            if (a > 250 && near(r, g, b, 156, 39, 176, 12)) purple += 1;
          }
        }
        return { scanned, green, red, lineRed, lineGreen, gold, purple, ink };
      },
      debug() {
        return {
          canvases: Array.from(document.querySelectorAll('canvas')).map((c) => ({
            w: c.width,
            h: c.height,
            css: `${Math.round(c.getBoundingClientRect().width)}x${Math.round(c.getBoundingClientRect().height)}`,
          })),
          root: (() => {
            const el = document.querySelector('[data-testid="bench-chart"]');
            if (!el) return null;
            const r = el.getBoundingClientRect();
            return { w: Math.round(r.width), h: Math.round(r.height), html: el.innerHTML.length };
          })(),
          chartEffect: (window as unknown as { __tpStudyDebug?: unknown }).__tpStudyDebug ?? null,
          viewStats: {
            series: view?.series.length ?? 0,
            fills: view?.fills.length ?? 0,
            markers: view?.markers.length ?? 0,
            studiesReady,
          },
        };
      },
    };
    (window as unknown as { __bench: BenchApi }).__bench = api;
    return () => {
      delete (window as unknown as { __bench?: BenchApi }).__bench;
    };
  }, [view, studiesReady]);

  return (
    <div data-testid="bench-chart" style={{ width: 1100, height: 420 }}>
      <CandleChart
        candles={candles}
        mainIndicators={[]}
        subIndicator="off"
        studies={studiesReady ? view ?? undefined : undefined}
        resetKey="bench"
      />
    </div>
  );
}

createRoot(document.getElementById('bench-root')!).render(
  <StrictMode>
    <Bench />
  </StrictMode>,
);
