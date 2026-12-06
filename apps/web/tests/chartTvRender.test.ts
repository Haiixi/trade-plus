import assert from 'node:assert/strict';
import test from 'node:test';
import {
  CHART_DEFAULT_HEIGHT,
  CHART_DEFAULT_RIGHT_OFFSET,
  CHART_INITIAL_VISIBLE_BARS,
  CHART_LARGE_HEIGHT,
  CHART_MAX_HEIGHT,
  CHART_MIN_HEIGHT,
  CHART_MOBILE_HEIGHT,
  CHART_SUB_HEIGHT,
  clampChartHeight,
  computeFullscreenPaneHeights,
  computeInitialLogicalRange,
  computePrependedLogicalRange,
  formatBasicIndicatorTitle,
  isInsideMainPlotArea,
  isIntradayCandles,
  lineDashPattern,
  resolveNormalChartHeight,
  resolveObjectHorizontalSpan,
  resolveObjectLabelPlacement,
  shiftPriceRangeByDrag,
  toChartLineStyleCode,
} from '../src/features/markets/chartStudyRender.ts';
import {
  formatPlatformDisplayName,
  formatStudySeriesTitle,
} from '../src/features/markets/paramDisplay.ts';
import { defaultBasicIndicatorConfig } from '../src/features/markets/basicIndicatorConfig.ts';

test('isIntradayCandles decides timeVisible from the bar spacing', () => {
  const bars = (intervalMinutes: number, count = 4) =>
    Array.from({ length: count }, (_, i) => ({
      openTime: new Date(Date.UTC(2026, 11, 1, 0, i * intervalMinutes)).toISOString(),
    }));
  assert.equal(isIntradayCandles(bars(5)), true);
  assert.equal(isIntradayCandles(bars(15)), true);
  assert.equal(isIntradayCandles(bars(60)), true);
  assert.equal(isIntradayCandles(bars(4 * 60)), true);
  assert.equal(isIntradayCandles(bars(24 * 60)), false);
  assert.equal(isIntradayCandles(bars(24 * 60, 1)), false);
});

test('lineDashPattern maps solid, dashed, dotted distinctly', () => {
  assert.deepEqual(lineDashPattern('solid'), []);
  assert.deepEqual(lineDashPattern('dashed'), [5, 4]);
  assert.deepEqual(lineDashPattern('dotted'), [2, 2]);
  assert.deepEqual(lineDashPattern(undefined), [5, 4]);
});

test('toChartLineStyleCode maps basic indicator line styles to lightweight-charts codes', () => {
  assert.equal(toChartLineStyleCode('solid'), 0);
  assert.equal(toChartLineStyleCode('dotted'), 1);
  assert.equal(toChartLineStyleCode('dashed'), 2);
  assert.equal(toChartLineStyleCode(undefined), 0);
});

test('resolveObjectHorizontalSpan handles pointOnly pivots without drawing a horizontal span', () => {
  const map = new Map<number, number>([
    [1000, 120],
    [2000, 600],
  ]);
  const span = resolveObjectHorizontalSpan(
    {
      anchorSec: 1000,
      startSec: null,
      endSec: null,
      pointOnly: true,
      price: { value: 105 },
    },
    {
      firstTime: 1000,
      lastTime: 2000,
      barSpacing: 8,
      canvasWidth: 800,
      timeToX: (sec) => map.get(sec) ?? null,
    },
  );
  assert.deepEqual(span, { x1: 120, x2: 120, pointOnly: true });

  // Out of viewport pointOnly is culled
  const offscreen = resolveObjectHorizontalSpan(
    {
      anchorSec: 3000,
      startSec: null,
      endSec: null,
      pointOnly: true,
      price: { value: 105 },
    },
    {
      firstTime: 1000,
      lastTime: 2000,
      barSpacing: 8,
      canvasWidth: 800,
      timeToX: () => 950,
    },
  );
  assert.equal(offscreen, null);
});

test('resolveObjectHorizontalSpan clamps active long-spanning objects whose anchor precedes firstTime to x1=0', () => {
  const map = new Map<number, number>([
    [1000, 10],
    [2000, 620],
  ]);
  const activeOb = resolveObjectHorizontalSpan(
    {
      anchorSec: 500, // older than firstTime (1000)
      startSec: null,
      endSec: null,
      price: { top: 110, bottom: 100 },
    },
    {
      firstTime: 1000,
      lastTime: 2000,
      barSpacing: 8,
      canvasWidth: 800,
      timeToX: (sec) => map.get(sec) ?? null,
    },
  );
  assert.deepEqual(activeOb, { x1: 0, x2: 620, pointOnly: false });

  // Invalidated strictly before firstTime -> dropped
  const expiredBeforeFirst = resolveObjectHorizontalSpan(
    {
      anchorSec: 500,
      startSec: null,
      endSec: 900,
      price: { top: 110, bottom: 100 },
    },
    {
      firstTime: 1000,
      lastTime: 2000,
      barSpacing: 8,
      canvasWidth: 800,
      timeToX: (sec) => map.get(sec) ?? null,
    },
  );
  assert.equal(expiredBeforeFirst, null);

  // Invalidated at or after firstTime -> clamped to x1=0 and drawn up to endSec
  map.set(1500, 310);
  const invalidatedInside = resolveObjectHorizontalSpan(
    {
      anchorSec: 500,
      startSec: null,
      endSec: 1500,
      price: { top: 110, bottom: 100 },
    },
    {
      firstTime: 1000,
      lastTime: 2000,
      barSpacing: 8,
      canvasWidth: 800,
      timeToX: (sec) => map.get(sec) ?? null,
    },
  );
  assert.deepEqual(invalidatedInside, { x1: 0, x2: 310, pointOnly: false });
});

test('resolveObjectHorizontalSpan extends extendRight levels into right blank area', () => {
  const map = new Map<number, number>([
    [1000, 200],
    [2000, 500],
  ]);
  // Small barSpacing (3) -> uses floor of 56px past lastX
  const smallSpacing = resolveObjectHorizontalSpan(
    {
      anchorSec: 1000,
      startSec: null,
      endSec: null,
      extendRight: true,
      price: { value: 100 },
    },
    {
      firstTime: 1000,
      lastTime: 2000,
      barSpacing: 3,
      canvasWidth: 900,
      timeToX: (sec) => map.get(sec) ?? null,
    },
  );
  assert.deepEqual(smallSpacing, { x1: 200, x2: 556, pointOnly: false });

  // Larger barSpacing (10) -> uses barSpacing * 12 = 120px past lastX
  const wideSpacing = resolveObjectHorizontalSpan(
    {
      anchorSec: 1000,
      startSec: null,
      endSec: null,
      extendRight: true,
      price: { value: 100 },
    },
    {
      firstTime: 1000,
      lastTime: 2000,
      barSpacing: 10,
      canvasWidth: 900,
      timeToX: (sec) => map.get(sec) ?? null,
    },
  );
  assert.deepEqual(wideSpacing, { x1: 200, x2: 620, pointOnly: false });
});

test('resolveObjectHorizontalSpan extends active FVG bands by extendBars * barSpacing', () => {
  const map = new Map<number, number>([
    [1200, 300],
    [2000, 540],
  ]);
  const fvg = resolveObjectHorizontalSpan(
    {
      anchorSec: 1200,
      startSec: null,
      endSec: null,
      extendBars: 4,
      price: { top: 106, bottom: 103 },
    },
    {
      firstTime: 1000,
      lastTime: 2000,
      barSpacing: 9,
      canvasWidth: 900,
      timeToX: (sec) => map.get(sec) ?? null,
    },
  );
  assert.deepEqual(fvg, { x1: 300, x2: 540 + 4 * 9, pointOnly: false });

  // Invalidated FVG does not extend past endSec
  map.set(1600, 420);
  const filledFvg = resolveObjectHorizontalSpan(
    {
      anchorSec: 1200,
      startSec: null,
      endSec: 1600,
      extendBars: 4,
      price: { top: 106, bottom: 103 },
    },
    {
      firstTime: 1000,
      lastTime: 2000,
      barSpacing: 9,
      canvasWidth: 900,
      timeToX: (sec) => map.get(sec) ?? null,
    },
  );
  assert.deepEqual(filledFvg, { x1: 300, x2: 420, pointOnly: false });
});

test('shiftPriceRangeByDrag shifts visible price range proportionally with TradingView drag feel', () => {
  const start = { from: 100, to: 200 };
  // Dragging cursor down by 25% of plot height shifts price window up by +25 (candles follow hand down)
  assert.deepEqual(shiftPriceRangeByDrag(start, 100, 400), { from: 125, to: 225 });
  // Dragging cursor up shifts price window down
  assert.deepEqual(shiftPriceRangeByDrag(start, -100, 400), { from: 75, to: 175 });
  // Degenerate plotHeight returns startRange unchanged
  assert.deepEqual(shiftPriceRangeByDrag(start, 50, 0), start);
});

test('isInsideMainPlotArea excludes right price axis and bottom time axis', () => {
  assert.equal(isInsideMainPlotArea(100, 100, 800, 520), true);
  assert.equal(isInsideMainPlotArea(760, 100, 800, 520), false); // inside right price scale (64px)
  assert.equal(isInsideMainPlotArea(100, 500, 800, 520), false); // inside bottom time axis (28px)
  assert.equal(isInsideMainPlotArea(-1, 100, 800, 520), false);
});

test('chart height helpers enforce bounds, modes, and mobile defaults', () => {
  assert.equal(clampChartHeight(200), CHART_MIN_HEIGHT);
  assert.equal(clampChartHeight(1200), CHART_MAX_HEIGHT);
  assert.equal(clampChartHeight(612.4), 612);
  assert.equal(clampChartHeight(Number.NaN), CHART_DEFAULT_HEIGHT);

  assert.equal(
    resolveNormalChartHeight({ sizeMode: 'standard', customHeight: null, viewportWidth: 1280 }),
    CHART_DEFAULT_HEIGHT,
  );
  assert.equal(
    resolveNormalChartHeight({ sizeMode: 'standard', customHeight: null, viewportWidth: 420 }),
    CHART_MOBILE_HEIGHT,
  );
  assert.equal(
    resolveNormalChartHeight({ sizeMode: 'large', customHeight: null, viewportWidth: 1280 }),
    CHART_LARGE_HEIGHT,
  );
  assert.equal(
    resolveNormalChartHeight({ sizeMode: 'large', customHeight: 480, viewportWidth: 1280 }),
    480,
  );
});

test('computeFullscreenPaneHeights fills viewport with or without subchart', () => {
  const noSub = computeFullscreenPaneHeights(900, false, 8);
  assert.equal(noSub.mainHeight, 900);
  assert.equal(noSub.subHeight, CHART_SUB_HEIGHT);

  const withSub = computeFullscreenPaneHeights(900, true, 8);
  assert.equal(withSub.mainHeight + withSub.subHeight + 8, 900);
  assert.ok(withSub.mainHeight > withSub.subHeight * 2.5);
  assert.ok(withSub.subHeight >= 130);

  // Compact viewport still respects minimum floors
  const compact = computeFullscreenPaneHeights(420, true, 8);
  assert.ok(compact.mainHeight >= 240);
  assert.ok(compact.subHeight >= 130);
});

test('formatBasicIndicatorTitle formats default and customized parameters', () => {
  assert.equal(formatBasicIndicatorTitle('MA'), 'MA(5/10/20)');
  assert.equal(formatBasicIndicatorTitle('EMA'), 'EMA(5/10/20)');
  assert.equal(formatBasicIndicatorTitle('BOLL'), 'BOLL(20, 2)');
  assert.equal(formatBasicIndicatorTitle('MACD'), 'MACD(12, 26, 9)');
  assert.equal(formatBasicIndicatorTitle('KDJ'), 'KDJ(9, 3, 3)');
  assert.equal(formatBasicIndicatorTitle('RSI'), 'RSI(14)');

  const maCustom = defaultBasicIndicatorConfig('MA');
  maCustom.params = { fast: 7, mid: 25, slow: 99 };
  assert.equal(formatBasicIndicatorTitle('MA', maCustom), 'MA(7/25/99)');

  const rsiCustom = defaultBasicIndicatorConfig('RSI');
  rsiCustom.params = { period: 21 };
  assert.equal(formatBasicIndicatorTitle('RSI', rsiCustom), 'RSI(21)');
});

test('resolveObjectHorizontalSpan clamps extendRight lines inside canvasWidth - 4', () => {
  const map = new Map<number, number>([
    [1000, 400],
    [2000, 860],
  ]);
  const clamped = resolveObjectHorizontalSpan(
    {
      anchorSec: 1000,
      startSec: null,
      endSec: null,
      extendRight: true,
      price: { value: 100 },
    },
    {
      firstTime: 1000,
      lastTime: 2000,
      barSpacing: 12,
      canvasWidth: 900,
      timeToX: (sec) => map.get(sec) ?? null,
    },
  );
  assert.deepEqual(clamped, { x1: 400, x2: 896, pointOnly: false });
});

test('resolveObjectLabelPlacement prevents right-axis clipping and top-bar collision', () => {
  // Left-aligned MTF/Equilibrium label near right edge flips to right-aligned inside canvas
  const flipped = resolveObjectLabelPlacement({
    x2: 896,
    lineY: 180,
    preferredX: 900,
    preferredY: 180,
    textWidth: 64,
    canvasWidth: 900,
    preferredAlign: 'left',
    preferredBaseline: 'middle',
  });
  assert.equal(flipped.textAlign, 'right');
  assert.equal(flipped.textBaseline, 'bottom');
  assert.ok(flipped.x <= 894, `expected x <= 894, got ${flipped.x}`);
  assert.equal(flipped.y, 177);

  // Right-aligned Weak High label near right edge clamps to canvasWidth - 6
  const rightClamped = resolveObjectLabelPlacement({
    x2: 910,
    lineY: 200,
    preferredX: 910,
    preferredY: 197,
    textWidth: 52,
    canvasWidth: 900,
    preferredAlign: 'right',
    preferredBaseline: 'bottom',
  });
  assert.equal(rightClamped.textAlign, 'right');
  assert.equal(rightClamped.x, 894);
  assert.equal(rightClamped.textBaseline, 'bottom');

  // Weak High near top OHLC/button bar (y < 46) flips below its own line and stays attached:
  // the label must never jump to a fixed safe y while the line stays elsewhere.
  const topAvoid = resolveObjectLabelPlacement({
    x2: 860,
    lineY: 20,
    preferredX: 860,
    preferredY: 17,
    textWidth: 54,
    canvasWidth: 900,
    preferredAlign: 'right',
    preferredBaseline: 'bottom',
  });
  assert.equal(topAvoid.textBaseline, 'top');
  assert.ok(
    Math.abs(topAvoid.y - 20) <= 12,
    `expected label attached to lineY=20, got y=${topAvoid.y}`,
  );

  // Line already above the canvas: the label must stay with it (drawn off-canvas, clipped),
  // never clamped back into the plot as a detached floating text.
  const aboveCanvas = resolveObjectLabelPlacement({
    x2: 860,
    lineY: -30,
    preferredX: 860,
    preferredY: -33,
    textWidth: 54,
    canvasWidth: 900,
    preferredAlign: 'right',
    preferredBaseline: 'bottom',
  });
  assert.ok(aboveCanvas.y < 0, `expected label off-canvas for lineY=-30, got y=${aboveCanvas.y}`);

  // Center-aligned label near right edge stays fully inside canvas
  const centerClamped = resolveObjectLabelPlacement({
    x2: 896,
    lineY: 140,
    preferredX: 890,
    preferredY: 137,
    textWidth: 40,
    canvasWidth: 900,
    preferredAlign: 'center',
    preferredBaseline: 'bottom',
  });
  assert.equal(centerClamped.textAlign, 'center');
  assert.ok(centerClamped.x + 20 <= 894);
});

test('computeInitialLogicalRange and computePrependedLogicalRange prevent off-right initial viewports', () => {
  assert.equal(computeInitialLogicalRange(0), null);
  assert.equal(computeInitialLogicalRange(120), null);
  assert.equal(computeInitialLogicalRange(CHART_INITIAL_VISIBLE_BARS), null);

  assert.deepEqual(computeInitialLogicalRange(300), {
    from: 300 - CHART_INITIAL_VISIBLE_BARS,
    to: 299 + CHART_DEFAULT_RIGHT_OFFSET,
  });

  // Normal prepend shifts viewport smoothly
  assert.deepEqual(
    computePrependedLogicalRange({ from: 10, to: 180 }, 300, 600),
    { from: 310, to: 480 },
  );

  // Degenerate off-right range (e.g., {from: 298, to: 471} + 300 = {598, 771} on 600 bars) recovers cleanly
  assert.deepEqual(
    computePrependedLogicalRange({ from: 298, to: 471 }, 300, 600),
    { from: 440, to: 615 },
  );
});

test('formatPlatformDisplayName and formatStudySeriesTitle provide clean English labels', () => {
  assert.equal(
    formatPlatformDisplayName({ name: 'SMC 结构', builtinKey: 'SMC', isPlatform: true }, 'en'),
    'SMC Structure',
  );
  assert.equal(
    formatPlatformDisplayName({ name: 'SMC 结构', builtinKey: 'SMC', isPlatform: true }, 'zh'),
    'SMC 结构',
  );
  // META 双语名（「中文 · English」）：中文只取中文段，消除中英混排
  assert.equal(
    formatPlatformDisplayName(
      { name: 'SMC 结构 · Smart Money Concepts', builtinKey: 'SMC', isPlatform: true },
      'zh',
    ),
    'SMC 结构',
  );
  assert.equal(
    formatPlatformDisplayName(
      { name: 'SMC 结构 · Smart Money Concepts', builtinKey: 'SMC', isPlatform: true },
      'en',
    ),
    'SMC Structure',
  );
  assert.equal(
    formatPlatformDisplayName(
      { name: '超级趋势特殊形态策略', builtinKey: 'SUPERTREND_SPECIAL_PATTERNS', isPlatform: true },
      'en',
    ),
    'SuperTrend Special Patterns',
  );
  // 非平台产物 / 无双语名的名称原样返回
  assert.equal(formatPlatformDisplayName({ name: '我的 SMA' }, 'zh'), '我的 SMA');
  assert.equal(formatPlatformDisplayName({ name: '我的 SMA' }, 'en'), '我的 SMA');
  assert.equal(formatStudySeriesTitle('摆动高点 Swing High', 'en'), 'Swing High');
  assert.equal(formatStudySeriesTitle('摆动高点 Swing High', 'zh'), '摆动高点');
  assert.equal(formatStudySeriesTitle('Swing Low 摆动低点', 'en'), 'Swing Low');
  assert.equal(formatStudySeriesTitle('Swing Low 摆动低点', 'zh'), '摆动低点');
});

test('resolveObjectHorizontalSpan extends active extendRight bands (order blocks) to canvasWidth', () => {
  const map = new Map<number, number>([
    [1000, 120],
    [1400, 320],
    [1700, 480],
    [2000, 620],
  ]);
  const ctx = {
    firstTime: 1000,
    lastTime: 2000,
    barSpacing: 8,
    canvasWidth: 900,
    timeToX: (sec: number) => map.get(sec) ?? null,
  };

  // Active order block (band + extendRight + endSec=null) extends all the way to canvasWidth
  const activeOb = resolveObjectHorizontalSpan(
    {
      anchorSec: 1400,
      startSec: null,
      endSec: null,
      extendRight: true,
      price: { top: 110, bottom: 102 },
    },
    ctx,
  );
  assert.deepEqual(activeOb, { x1: 320, x2: 900, pointOnly: false });

  // Active order block anchored before firstTime clamps left to 0 and extends right to canvasWidth
  const longSpanOb = resolveObjectHorizontalSpan(
    {
      anchorSec: 500,
      startSec: null,
      endSec: null,
      extendRight: true,
      price: { top: 110, bottom: 102 },
    },
    ctx,
  );
  assert.deepEqual(longSpanOb, { x1: 0, x2: 900, pointOnly: false });

  // Mitigated/invalidated order block (endSec != null) stops at endSec even with extendRight: true
  const mitigatedOb = resolveObjectHorizontalSpan(
    {
      anchorSec: 1400,
      startSec: null,
      endSec: 1700,
      extendRight: true,
      price: { top: 110, bottom: 102 },
    },
    ctx,
  );
  assert.deepEqual(mitigatedOb, { x1: 320, x2: 480, pointOnly: false });

  // Band without extendRight (e.g. premiumZone / discountZone / equilibrium) still stops at lastTime
  const zoneBand = resolveObjectHorizontalSpan(
    {
      anchorSec: 1400,
      startSec: null,
      endSec: null,
      price: { top: 120, bottom: 112 },
    },
    ctx,
  );
  assert.deepEqual(zoneBand, { x1: 320, x2: 620, pointOnly: false });
});
