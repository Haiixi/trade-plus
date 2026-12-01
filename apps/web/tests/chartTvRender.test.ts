import assert from 'node:assert/strict';
import test from 'node:test';
import {
  CHART_DEFAULT_HEIGHT,
  CHART_LARGE_HEIGHT,
  CHART_MAX_HEIGHT,
  CHART_MIN_HEIGHT,
  CHART_MOBILE_HEIGHT,
  CHART_SUB_HEIGHT,
  clampChartHeight,
  computeFullscreenPaneHeights,
  formatBasicIndicatorTitle,
  isInsideMainPlotArea,
  lineDashPattern,
  resolveNormalChartHeight,
  resolveObjectHorizontalSpan,
  shiftPriceRangeByDrag,
  toChartLineStyleCode,
} from '../src/features/markets/chartStudyRender.ts';
import { defaultBasicIndicatorConfig } from '../src/features/markets/basicIndicatorConfig.ts';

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
