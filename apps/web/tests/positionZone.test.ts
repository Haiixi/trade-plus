import assert from 'node:assert/strict';
import test from 'node:test';

import {
  atrFromCandles,
  buildPositionZone,
  clampDragPrice,
  defaultTarget,
  derivePositionZoneSeed,
  derivePositionZoneSeeds,
  formatRrLabel,
  formatZoneLabel,
  localRr,
  meetsMinRr,
  formatQtyDisplay,
  isManualSeed,
  manualFormSeed,
  seedDiffersFromForm,
  seedLevelsMatchForm,
  mirrorZoneSides,
  normalizeEquityField,
  recordsBaseline,
  toPlainDecimal,
  periodForInterval,
  periodMinRr,
  pickZoneLine,
  roundField,
  resolveAutoRefresh,
  resolveDirtyAfterReset,
  resolveResetTarget,
  sameZoneValues,
  signalDirection,
  zoneGeometry,
  type ZoneDirection,
  type ZoneDragField,
} from '../src/features/markets/positionZone.ts';
import { clampWindowPos } from '../src/features/markets/positionZoneWindow.ts';

test('signalDirection maps only explicit entry events', () => {
  assert.equal(signalDirection('openLong'), 'LONG');
  assert.equal(signalDirection('openShort'), 'SHORT');
  // reversalUp/Down 属「形态 进/出」组，不是明确开仓 → null
  assert.equal(signalDirection('reversalUp'), null);
  assert.equal(signalDirection('reversalDown'), null);
  // SMC 结构/缺口/平仓类事件一律 null
  assert.equal(signalDirection('chochUp'), null);
  assert.equal(signalDirection('closeLong'), null);
  assert.equal(signalDirection('unknown'), null);
});

test('resolveAutoRefresh decides regenerate / mark-stale / none', () => {
  // 没有信号 → 不动作
  assert.equal(
    resolveAutoRefresh({ autoFollow: true, dirty: false, latestSignalId: null, appliedSignalId: null }),
    'none',
  );
  // 同一信号已应用过 → 不动作
  assert.equal(
    resolveAutoRefresh({ autoFollow: true, dirty: false, latestSignalId: 'e1', appliedSignalId: 'e1' }),
    'none',
  );
  // 新信号 + 未手改 → 自动重生成
  assert.equal(
    resolveAutoRefresh({ autoFollow: true, dirty: false, latestSignalId: 'e2', appliedSignalId: 'e1' }),
    'regenerate',
  );
  // 新信号 + 手改过 → 只标记 stale（点了「更新」才覆盖）
  assert.equal(
    resolveAutoRefresh({ autoFollow: true, dirty: true, latestSignalId: 'e2', appliedSignalId: 'e1' }),
    'mark-stale',
  );
  // 关闭自动跟随 → 不动作（也不出提示条）
  assert.equal(
    resolveAutoRefresh({ autoFollow: false, dirty: false, latestSignalId: 'e2', appliedSignalId: 'e1' }),
    'none',
  );
  assert.equal(
    resolveAutoRefresh({ autoFollow: false, dirty: true, latestSignalId: 'e2', appliedSignalId: null }),
    'none',
  );
});

test('buildPositionZone lays LONG zones stop-below / target-above', () => {
  const zone = buildPositionZone({
    direction: 'LONG',
    entry: 100,
    stop: 98,
    target: 105,
    expectedLoss: 120,
    expectedProfit: 300,
    currency: 'USDT',
  });
  assert.ok(zone);
  assert.deepEqual(zone.stopZone, { top: 100, bottom: 98 });
  assert.deepEqual(zone.targetZone, { top: 105, bottom: 100 });
  assert.equal(zone.stopLabel, '止损 -2.0%（-120.00 USDT）');
  assert.equal(zone.targetLabel, '止盈 +5.0%（+300.00 USDT）');
  // 未给 rr 时本地计算 = 5/2 = 2.5
  assert.equal(zone.rrLabel, '盈亏比 2.5');
});

test('buildPositionZone flips zones for SHORT', () => {
  const zone = buildPositionZone({
    direction: 'SHORT',
    entry: 100,
    stop: 102,
    target: 95,
  });
  assert.ok(zone);
  // SHORT：止损区在入场上方、止盈区在入场下方
  assert.deepEqual(zone.stopZone, { top: 102, bottom: 100 });
  assert.deepEqual(zone.targetZone, { top: 100, bottom: 95 });
  // 止损百分比仍按亏损显示负号
  assert.equal(zone.stopLabel, '止损 -2.0%');
  assert.equal(zone.targetLabel, '止盈 +5.0%');
  // amount 为 0 也显示金额段（但为 0 时算有效数值）
  const withZero = buildPositionZone({
    direction: 'SHORT',
    entry: 100,
    stop: 102,
    target: 95,
    expectedLoss: 0.5,
    expectedProfit: 25,
    currency: 'CNY',
  });
  assert.ok(withZero);
  assert.equal(withZero.stopLabel, '止损 -2.0%（-0.50 CNY）');
});

test('buildPositionZone rejects invalid price order and non-finite inputs', () => {
  // LONG：要求 stop < entry < target
  assert.equal(buildPositionZone({ direction: 'LONG', entry: 100, stop: 101, target: 105 }), null);
  assert.equal(buildPositionZone({ direction: 'LONG', entry: 100, stop: 98, target: 99 }), null);
  assert.equal(buildPositionZone({ direction: 'LONG', entry: 100, stop: 100, target: 105 }), null);
  // SHORT：要求 target < entry < stop
  assert.equal(buildPositionZone({ direction: 'SHORT', entry: 100, stop: 99, target: 95 }), null);
  assert.equal(buildPositionZone({ direction: 'SHORT', entry: 100, stop: 102, target: 101 }), null);
  assert.equal(
    buildPositionZone({ direction: 'LONG', entry: Number.NaN, stop: 98, target: 105 }),
    null,
  );
  assert.equal(buildPositionZone({ direction: 'LONG', entry: 100, stop: -1, target: 105 }), null);
});

test('formatZoneLabel uses 1-decimal pct and 2-decimal amount with currency suffix', () => {
  assert.equal(formatZoneLabel('stop', 100, 98.85), '止损 -1.2%');
  assert.equal(formatZoneLabel('target', 100, 104.96), '止盈 +5.0%');
  assert.equal(formatZoneLabel('stop', 100, 98.85, { amount: 118.004, currency: 'USDT' }), '止损 -1.2%（-118.00 USDT）');
  assert.equal(formatZoneLabel('target', 100, 104.96, { amount: 249.8, currency: 'CNY' }), '止盈 +5.0%（+249.80 CNY）');
  // 币种缺省时不带后缀
  assert.equal(formatZoneLabel('target', 100, 104.96, { amount: 249.8 }), '止盈 +5.0%（+249.80）');
  // 自定义前缀（英文界面）
  assert.equal(
    formatZoneLabel('stop', 100, 98.85, { prefix: 'Stop' }),
    'Stop -1.2%',
  );
});

test('formatRrLabel and localRr round-trip', () => {
  assert.equal(localRr(100, 98, 105), 2.5);
  assert.equal(localRr(100, 100, 105), null);
  // M3b + M9b：画布标签中文「盈亏比」，精度与面板一致（4 位小数去尾零）；
  // 英文界面经 prefixes.rr 注入 'R:R'
  assert.equal(formatRrLabel(1.5), '盈亏比 1.5');
  assert.equal(formatRrLabel(null), '盈亏比 -');
  assert.equal(formatRrLabel(2.5035), '盈亏比 2.5035');
  assert.equal(formatRrLabel(2, 'R:R'), 'R:R 2');
});

test('defaultTarget extends the stop distance by minRr in the trade direction', () => {
  assert.equal(defaultTarget('LONG', 100, 98, 2.5), 105);
  assert.equal(defaultTarget('SHORT', 100, 102, 2.5), 95);
  assert.equal(defaultTarget('LONG', 100, 95, 1.5), 107.5);
});

test('period min R:R mirrors backend Period.java', () => {
  // 镜像 tradepulse-bootstrap Position.domain.Period.minRewardRisk
  assert.equal(periodMinRr('SCALP'), 2.5);
  assert.equal(periodMinRr('INTRADAY'), 2.0);
  assert.equal(periodMinRr('SWING'), 1.5);
  assert.equal(periodMinRr('POSITION'), 1.5);
});

test('periodForInterval maps chart intervals to period tiers', () => {
  assert.equal(periodForInterval('1m'), 'SCALP');
  assert.equal(periodForInterval('5m'), 'SCALP');
  assert.equal(periodForInterval('15m'), 'SCALP');
  assert.equal(periodForInterval('30m'), 'INTRADAY');
  assert.equal(periodForInterval('1h'), 'INTRADAY');
  assert.equal(periodForInterval('4h'), 'SWING');
  assert.equal(periodForInterval('1d'), 'SWING');
  assert.equal(periodForInterval('1w'), 'POSITION');
  assert.equal(periodForInterval('1M'), 'POSITION');
  assert.equal(periodForInterval('1y'), 'POSITION');
});

// 线性 priceToY 桩：y = (maxPrice - price) / (maxPrice - minPrice) * plotHeight
function linearPriceToY(minPrice: number, maxPrice: number, plotHeight: number) {
  const span = maxPrice - minPrice;
  return (price: number): number | null => {
    if (!Number.isFinite(price)) return null;
    return ((maxPrice - price) / span) * plotHeight;
  };
}

test('zoneGeometry maps LONG zones with linear price axis', () => {
  // 价格轴：90 → 110 映射到 0 → 200px（1px = 0.1 价格）
  const priceToY = linearPriceToY(90, 110, 200);
  const zone = buildPositionZone({ direction: 'LONG', entry: 100, stop: 98, target: 105 });
  assert.ok(zone);
  const geo = zoneGeometry(zone, priceToY, 40, 240);
  assert.equal(geo.entryY, 100);
  // 止损区：入场(100px) → 止损(120px)
  assert.deepEqual(geo.stopRect, { x: 40, y: 100, width: 200, height: 20 });
  // 止盈区：入场(100px) → 止盈(50px)
  assert.deepEqual(geo.targetRect, { x: 40, y: 50, width: 200, height: 50 });
  // 标签锚在区块外侧：止损在块底下（top 基线），止盈在块顶上（bottom 基线）
  assert.deepEqual(geo.stopLabel, { x: 46, y: 123, baseline: 'top' });
  assert.deepEqual(geo.targetLabel, { x: 46, y: 47, baseline: 'bottom' });
  // R:R 在两块合计高度的垂直中点：外缘 120（止损下缘）与 50（止盈上缘）的中点
  assert.deepEqual(geo.rr, { x: 240, y: 85, baseline: 'middle' });
});

test('zoneGeometry flips SHORT zones (stop above entry, target below)', () => {
  const priceToY = linearPriceToY(90, 110, 200);
  const zone = buildPositionZone({ direction: 'SHORT', entry: 100, stop: 102, target: 95 });
  assert.ok(zone);
  const geo = zoneGeometry(zone, priceToY, 40, 240);
  // 止损区在上方：y 80→100；止盈区在下方：y 100→150
  assert.deepEqual(geo.stopRect, { x: 40, y: 80, width: 200, height: 20 });
  assert.deepEqual(geo.targetRect, { x: 40, y: 100, width: 200, height: 50 });
  // SHORT 的标签外侧翻转：止损锚在块顶上（bottom），止盈锚在块底下（top）
  assert.deepEqual(geo.stopLabel, { x: 46, y: 77, baseline: 'bottom' });
  assert.deepEqual(geo.targetLabel, { x: 46, y: 153, baseline: 'top' });
  // R:R 中点：外缘 80（止损上缘）与 150（止盈下缘）的中点
  assert.deepEqual(geo.rr, { x: 240, y: 115, baseline: 'middle' });
});

test('zoneGeometry degrades safely when coordinates are unavailable', () => {
  const geo = zoneGeometry(
    { entry: 100, stopZone: { top: 100, bottom: 98 }, targetZone: { top: 105, bottom: 100 }, direction: 'LONG' },
    () => null,
    0,
    200,
  );
  assert.equal(geo.entryY, null);
  assert.equal(geo.stopRect, null);
  assert.equal(geo.targetRect, null);
  assert.equal(geo.stopLabel, null);
  assert.equal(geo.targetLabel, null);
  assert.equal(geo.rr, null);
  // 仅止盈价出轴：止损区照画，止盈相关块置空
  const priceToY = linearPriceToY(90, 110, 200);
  const partial = zoneGeometry(
    { entry: 100, stopZone: { top: 100, bottom: 98 }, targetZone: { top: 130, bottom: 100 }, direction: 'LONG' },
    (price) => (price > 110 ? null : priceToY(price)),
    40,
    240,
  );
  assert.ok(partial.stopRect);
  assert.equal(partial.targetRect, null);
  assert.equal(partial.targetLabel, null);
  assert.ok(partial.rr);
});

test('derivePositionZoneSeed prefers the latest entry signal and its anchor close', () => {
  const candles = Array.from({ length: 30 }, (_, i) => ({
    openTime: new Date(Date.UTC(2026, 0, 1, 0, i * 5)).toISOString(),
    high: String(100 + i * 0.2 + 0.5),
    low: String(100 + i * 0.2 - 0.5),
    close: String(100 + i * 0.2),
  }));
  const anchor = candles[20].openTime;
  const studies = {
    s0: {
      name: '超级趋势特殊形态策略',
      events: {
        e1: {
          id: 'e1',
          kind: 'openLong',
          order: 0,
          anchorTime: anchor,
          observedAt: null,
          confirmedAt: null,
          state: 'confirmed',
          marker: null,
        },
        e2: {
          id: 'e2',
          kind: 'openShort',
          order: 0,
          anchorTime: candles[10].openTime,
          observedAt: null,
          confirmedAt: null,
          state: 'confirmed',
          marker: null,
        },
        e3: {
          id: 'e3',
          kind: 'reversalDown',
          order: 0,
          anchorTime: candles[25].openTime,
          observedAt: null,
          confirmedAt: null,
          state: 'confirmed',
          marker: null,
        },
      },
    },
  };
  const seed = derivePositionZoneSeed({ studies, candles, interval: '15m' });
  assert.ok(seed);
  // 取最近的开仓信号（e1 在 20 根处，e2 更早；reversal 不算开仓）
  assert.equal(seed.direction, 'LONG');
  assert.equal(seed.anchorTime, anchor);
  // P1：信号 id 与策略名一并带出（自动刷新判「新信号」、保存计划 note 用）
  assert.equal(seed.signalId, 'e1');
  assert.equal(seed.signalName, '超级趋势特殊形态策略');
  assert.equal(seed.entry, Number(candles[20].close));
  // 没有订单块 → ATR(14) 回退，止盈 = 入场 + 距离 × SCALP 最小 R:R(2.5)
  const risk = seed.entry - seed.stop;
  assert.ok(risk > 0);
  assert.ok(Math.abs(seed.target - (seed.entry + risk * 2.5)) < 1e-9);
});

test('derivePositionZoneSeed falls back to the latest close when no signal anchors', () => {
  const candles = Array.from({ length: 40 }, (_, i) => ({
    openTime: new Date(Date.UTC(2026, 0, 1, 0, i)).toISOString(),
    high: '10.5',
    low: '9.5',
    close: '10',
  }));
  const seed = derivePositionZoneSeed({ studies: null, candles, interval: '1d' });
  assert.ok(seed);
  assert.equal(seed.direction, 'LONG');
  assert.equal(seed.anchorTime, null);
  assert.equal(seed.entry, 10);
  // 平盘 K 线的 TR 恒为 1（high=10.5、low=9.5、前收 10）→ ATR(14)=1 → 1.5×ATR 回退止损 8.5
  assert.equal(seed.stop, 8.5);
  // SWING 最小 R:R = 1.5
  assert.ok(Math.abs(seed.target - (10 + 1.5 * 1.5)) < 1e-9);
});

test('derivePositionZoneSeed uses a same-direction order block for the stop', () => {
  const candles = Array.from({ length: 20 }, (_, i) => ({
    openTime: new Date(Date.UTC(2026, 0, 1, 0, i)).toISOString(),
    high: '101',
    low: '99',
    close: '100',
  }));
  const studies = {
    s0: {
      objects: {
        ob1: {
          id: 'ob1',
          type: 'orderBlock',
          direction: 'bearish',
          price: { top: 105, bottom: 103 },
          anchorTime: candles[5].openTime,
          status: 'active',
        },
        ob2: {
          id: 'ob2',
          type: 'orderBlock',
          direction: 'bullish',
          price: { top: 99, bottom: 97 },
          anchorTime: candles[8].openTime,
          status: 'active',
        },
        ob3: {
          id: 'ob3',
          type: 'orderBlock',
          direction: 'bullish',
          price: { top: 99.5, bottom: 98.5 },
          anchorTime: candles[3].openTime,
          status: 'invalidated',
        },
      },
    },
  };
  const seed = derivePositionZoneSeed({ studies, candles, interval: '1h' });
  assert.ok(seed);
  // 无开仓事件 → 默认 LONG；最新的同向 active 块是 ob2（97–99），
  // buffer=max(0.25×ATR(14)=0.5,10%×高度=0.2)=0.5 → 止损 96.5
  assert.equal(seed.direction, 'LONG');
  assert.equal(seed.stop, 96.5);
  // INTRADAY 最小 R:R = 2.0
  assert.ok(Math.abs(seed.target - (100 + 3.5 * 2.0)) < 1e-9);
});

test('atrFromCandles computes the mean true range and rejects short series', () => {
  const flat = Array.from({ length: 20 }, (_, i) => ({
    openTime: new Date(Date.UTC(2026, 0, 1, 0, i)).toISOString(),
    high: '101',
    low: '99',
    close: '100',
  }));
  // TR = max(2, 1, 1) = 2
  assert.equal(atrFromCandles(flat), 2);
  assert.equal(atrFromCandles(flat.slice(0, 10)), null);
});

// ---- P2 拖拽调整 ----

test('pickZoneLine picks the nearest line within tolerance', () => {
  const lines = [
    { field: 'entry' as ZoneDragField, y: 100 },
    { field: 'stop' as ZoneDragField, y: 104 },
    { field: 'target' as ZoneDragField, y: 160 },
  ];
  // 多条线重叠 → 取最近
  assert.equal(pickZoneLine(lines, 103), 'stop');
  assert.equal(pickZoneLine(lines, 101.5), 'entry');
  // 恰在容差边界（距离 = 6）→ 命中
  assert.equal(pickZoneLine(lines, 94), 'entry');
  // 容差外 → null
  assert.equal(pickZoneLine(lines, 112), null);
  assert.equal(pickZoneLine(lines, 93), null);
  // 空数组
  assert.equal(pickZoneLine([], 100), null);
});

test('clampDragPrice keeps LONG stop < entry < target', () => {
  // 止损只能在入场下方：拖到入场价 → 夹到入场下方一步长；拖到 0/负数 → 回入场下方
  const stop = clampDragPrice('stop', 'LONG', 100, 95, 105, 100);
  assert.ok(stop < 100 && stop > 0, `stop=${stop}`);
  assert.ok(100 - stop > 0 && 100 - stop <= 1.1e-4, '贴着入场下沿（步长 1e-6·价格）');
  assert.equal(clampDragPrice('stop', 'LONG', 100, 95, 105, Number.NaN), 95);
  assert.equal(clampDragPrice('stop', 'LONG', 100, 95, 105, -3), 95);
  // 止盈只能在入场上方
  assert.ok(clampDragPrice('target', 'LONG', 100, 95, 105, 95) > 100);
  assert.equal(clampDragPrice('target', 'LONG', 100, 95, 105, Number.NaN), 105);
  // 入场夹在止损与止盈之间：越界夹回、非正回原值
  assert.ok(clampDragPrice('entry', 'LONG', 100, 95, 105, 90) > 95);
  assert.ok(clampDragPrice('entry', 'LONG', 100, 95, 105, 110) < 105);
  assert.equal(clampDragPrice('entry', 'LONG', 100, 95, 105, 0), 100);
  assert.equal(clampDragPrice('entry', 'LONG', 100, 95, 105, Number.NaN), 100);
  // 正常范围内拖动 → 10 位有效数字
  assert.equal(clampDragPrice('entry', 'LONG', 100, 95, 105, 101.234567890123), 101.2345679);
});

test('clampDragPrice flips bounds for SHORT', () => {
  // SHORT：target < entry < stop；止损在入场上方、止盈在入场下方
  const stop = clampDragPrice('stop', 'SHORT', 100, 105, 95, 100);
  assert.ok(stop > 100, `stop=${stop}`);
  assert.ok(clampDragPrice('target', 'SHORT', 100, 105, 95, 100) < 100);
  assert.ok(clampDragPrice('entry', 'SHORT', 100, 105, 95, 106) > 95);
  assert.ok(clampDragPrice('entry', 'SHORT', 100, 105, 95, 94.5) < 105);
  assert.equal(clampDragPrice('target', 'SHORT', 100, 105, 95, 200), 95);
  assert.equal(clampDragPrice('stop', 'SHORT', 100, 105, 95, -1), 105);
});

// ---- P2 多策略仓位区叠加 ----

function seedCandles(count: number, stepMinutes: number): Array<{ openTime: string; high: string; low: string; close: string }> {
  return Array.from({ length: count }, (_, i) => ({
    openTime: new Date(Date.UTC(2026, 0, 1, 0, i * stepMinutes)).toISOString(),
    high: String(100 + i + 1),
    low: String(100 + i - 1),
    close: String(100 + i),
  }));
}

function entryEvent(id: string, anchorTime: string, kind: 'openLong' | 'openShort') {
  return { id, kind, order: 0, anchorTime, observedAt: null, confirmedAt: null, state: 'confirmed', marker: null };
}

test('derivePositionZoneSeeds yields one seed per study with entry events', () => {
  const candles = seedCandles(60, 5);
  const studies = {
    s0: {
      name: '超级趋势特殊形态策略',
      events: { a1: entryEvent('a1', candles[40].openTime, 'openLong') },
    },
    s1: {
      name: 'SMC 结构 · Smart Money Concepts',
      events: { b1: entryEvent('b1', candles[50].openTime, 'openShort') },
      objects: {
        ob: { id: 'ob', type: 'orderBlock', direction: 'bearish', price: { top: 200, bottom: 190 }, anchorTime: candles[10].openTime, status: 'active' },
      },
    },
    s2: { events: { c1: entryEvent('c1', candles[30].openTime, 'chochUp') } },
  };
  const seeds = derivePositionZoneSeeds({ studies, candles, interval: '5m' });
  // 两个开仓 study → 两个 seed；chochUp（非开仓）不产生；按信号时间升序
  assert.equal(seeds.length, 2);
  assert.equal(seeds[0].studyId, 's0');
  assert.equal(seeds[0].direction, 'LONG');
  assert.equal(seeds[0].anchorTime, candles[40].openTime);
  assert.equal(seeds[0].signalId, 'a1');
  assert.equal(seeds[0].signalName, '超级趋势特殊形态策略');
  assert.equal(seeds[1].studyId, 's1');
  assert.equal(seeds[1].direction, 'SHORT');
  assert.equal(seeds[1].anchorTime, candles[50].openTime);
  // 入场 = 锚点 K 线收盘
  assert.equal(seeds[0].entry, Number(candles[40].close));
  // 止损优先本实例订单块（SHORT 取块顶 200 + buffer 1 = 201 > 入场 150）
  assert.equal(seeds[1].stop, 201);
  // 无订单块的实例走 ATR 回退（止损在亏损一侧）
  assert.ok(seeds[0].stop < seeds[0].entry);
  // 单 seed 薄封装取最新
  assert.equal(derivePositionZoneSeed({ studies, candles, interval: '5m' })?.studyId, 's1');
});

test('derivePositionZoneSeeds falls back to exactly one default seed without signals', () => {
  const candles = seedCandles(20, 5);
  const noSignals = derivePositionZoneSeeds({ studies: { s0: { events: {} } }, candles, interval: '5m' });
  assert.equal(noSignals.length, 1);
  assert.deepEqual(
    { d: noSignals[0].direction, a: noSignals[0].anchorTime, sid: noSignals[0].signalId, study: noSignals[0].studyId },
    { d: 'LONG', a: null, sid: null, study: null },
  );
  assert.equal(noSignals[0].entry, Number(candles[19].close));
  // 与单 seed 封装一致
  const single = derivePositionZoneSeed({ studies: null, candles, interval: '5m' });
  assert.equal(single?.entry, noSignals[0].entry);
  // 无 K 线 → 空
  assert.deepEqual(derivePositionZoneSeeds({ studies: null, candles: [], interval: '5m' }), []);
});

test('auto-refresh decision works across multiple seeds', () => {
  // 任一 study 的新信号（signalId 未应用过）→ 与单 seed 相同的决策规则
  const applied = derivePositionZoneSeeds({ studies: { s0: { events: { a1: entryEvent('a1', '2026-01-01T00:00:00Z', 'openLong') } } }, candles: seedCandles(10, 5), interval: '5m' });
  const afterNew = derivePositionZoneSeeds({ studies: {
    s0: { events: { a1: entryEvent('a1', '2026-01-01T00:00:00Z', 'openLong') } },
    s1: { events: { b1: entryEvent('b1', '2026-01-01T01:00:00Z', 'openShort') } },
  }, candles: seedCandles(10, 5), interval: '5m' });
  const beforeIds = applied.map((s) => s.signalId);
  const latest = afterNew[afterNew.length - 1];
  // 旧集合里没有新信号 id → 属于「新信号到达」
  assert.ok(!beforeIds.includes(latest.signalId));
  assert.equal(resolveAutoRefresh({ autoFollow: true, dirty: false, latestSignalId: latest.signalId, appliedSignalId: 'a1' }), 'regenerate');
  assert.equal(resolveAutoRefresh({ autoFollow: true, dirty: true, latestSignalId: latest.signalId, appliedSignalId: 'a1' }), 'mark-stale');
  // 已应用的信号不重复触发
  assert.equal(resolveAutoRefresh({ autoFollow: true, dirty: false, latestSignalId: latest.signalId, appliedSignalId: latest.signalId }), 'none');
});

// ---- §16.3 seed 推导信息（derivation） ----

test('derivePositionZoneSeeds records orderBlock scope own for the signal instance', () => {
  const candles = seedCandles(40, 5);
  const studies = {
    s0: {
      name: '超级趋势特殊形态策略',
      events: { a1: entryEvent('a1', candles[30].openTime, 'openLong') },
      objects: {
        ob: { id: 'ob', type: 'orderBlock', direction: 'bullish', price: { top: 95, bottom: 92 }, anchorTime: candles[10].openTime, status: 'active' },
      },
    },
  };
  const seeds = derivePositionZoneSeeds({ studies, candles, interval: '5m' });
  assert.equal(seeds.length, 1);
  const d = seeds[0].derivation;
  // 入场 = 锚点 K 线收盘
  assert.equal(d.entry.kind, 'signalClose');
  // 止损 = 本实例做多订单块的下沿 + buffer（max(0.25×ATR,10%×高度)=0.5）
  assert.equal(d.stop.kind, 'orderBlock');
  assert.equal(seeds[0].stop, 91.5);
  assert.deepEqual(
    { scope: (d.stop as { scope: string }).scope, top: (d.stop as { top: number }).top, bottom: (d.stop as { bottom: number }).bottom },
    { scope: 'own', top: 95, bottom: 92 },
  );
  // 止盈 = 最小 R:R（5m → SCALP 2.5）
  assert.equal(d.target.kind, 'minRr');
  assert.equal((d.target as { minRr: number }).minRr, periodMinRr('SCALP'));
});

test('derivePositionZoneSeeds marks borrowed blocks as scope other', () => {
  const candles = seedCandles(40, 5);
  const studies = {
    s0: {
      name: '超级趋势特殊形态策略',
      events: { a1: entryEvent('a1', candles[30].openTime, 'openLong') },
    },
    s1: {
      objects: {
        ob: { id: 'ob', type: 'orderBlock', direction: 'bullish', price: { top: 95, bottom: 92 }, anchorTime: candles[10].openTime, status: 'active' },
      },
    },
  };
  const seeds = derivePositionZoneSeeds({ studies, candles, interval: '5m' });
  assert.equal(seeds.length, 1);
  const d = seeds[0].derivation;
  assert.equal(d.stop.kind, 'orderBlock');
  assert.equal((d.stop as { scope: string }).scope, 'other');
  assert.equal(seeds[0].stop, 91.5);
});

test('derivePositionZoneSeeds falls back to atr with the atr value recorded', () => {
  const flat = Array.from({ length: 20 }, (_, i) => ({
    openTime: new Date(Date.UTC(2026, 0, 1, 0, i)).toISOString(),
    high: '101',
    low: '99',
    close: '100',
  }));
  const seed = derivePositionZoneSeed({ studies: null, candles: flat, interval: '1h' });
  assert.ok(seed);
  assert.equal(seed.entry, 100);
  assert.equal(seed.stop, 97);
  const d = seed.derivation;
  assert.equal(d.entry.kind, 'lastClose');
  assert.equal(d.stop.kind, 'atr');
  assert.equal((d.stop as { atr: number }).atr, 2);
});

test('derivePositionZoneSeeds falls back to a 2% band when nothing else applies', () => {
  const flat = Array.from({ length: 10 }, (_, i) => ({
    openTime: new Date(Date.UTC(2026, 0, 1, 0, i)).toISOString(),
    high: '101',
    low: '99',
    close: '100',
  }));
  const seed = derivePositionZoneSeed({ studies: null, candles: flat, interval: '1h' });
  assert.ok(seed);
  assert.equal(seed.stop, 98);
  const d = seed.derivation;
  assert.equal(d.stop.kind, 'percent');
  assert.equal((d.stop as { pct: number }).pct, 0.02);
});

test('derivePositionZoneSeeds marks entry lastClose when the anchor candle is missing', () => {
  const candles = seedCandles(30, 5);
  const studies = {
    s0: { events: { a1: entryEvent('a1', '1999-01-01T00:00:00Z', 'openLong') } },
  };
  const seeds = derivePositionZoneSeeds({ studies, candles, interval: '5m' });
  assert.equal(seeds.length, 1);
  const d = seeds[0].derivation;
  assert.equal(d.entry.kind, 'lastClose');
  // 入场对不上锚点 → 最新收盘（candles[29].close = 129）
  assert.equal(seeds[0].entry, 129);
});

test('derivePositionZoneSeeds tags default-seed blocks as scope any', () => {
  const candles = seedCandles(20, 5);
  const studies = {
    s0: {
      objects: {
        ob: { id: 'ob', type: 'orderBlock', direction: 'bullish', price: { top: 98, bottom: 95 }, anchorTime: candles[5].openTime, status: 'active' },
      },
    },
  };
  const seeds = derivePositionZoneSeeds({ studies, candles, interval: '5m' });
  assert.equal(seeds.length, 1);
  assert.equal(seeds[0].signalId, null);
  const d = seeds[0].derivation;
  assert.equal(d.entry.kind, 'lastClose');
  assert.equal(d.stop.kind, 'orderBlock');
  assert.equal((d.stop as { scope: string }).scope, 'any');
  assert.equal(seeds[0].stop, 94.5);
});

// ---- §16.2 重置目标解析 ----

test('resolveResetTarget prefers the generated baseline and compares numerically', () => {
  const baseline = { direction: 'LONG' as ZoneDirection, entry: '100', stop: '98', target: '105', leverage: '2', dirty: false };
  const drifted = resolveResetTarget({
    form: { direction: 'SHORT' as ZoneDirection, entry: '101', stop: '103.5', target: '97', leverage: '3' },
    baseline,
    seed: null,
  });
  assert.equal(drifted.source, 'generated');
  assert.equal(drifted.changed, true);
  assert.deepEqual(drifted.target, { direction: 'LONG', entry: '100', stop: '98', target: '105', leverage: '2' });
  // 表单与基线数值一致（写法不同）→ 无需重置
  const same = resolveResetTarget({
    form: { direction: 'LONG' as ZoneDirection, entry: '100.0', stop: '98.000', target: '105.00', leverage: '2.0' },
    baseline,
    seed: null,
  });
  assert.equal(same.source, 'generated');
  assert.equal(same.changed, false);
});

test('resolveResetTarget falls back to the active seed defaults with leverage 2', () => {
  const seed = { direction: 'SHORT' as ZoneDirection, entry: 90.25, stop: 92.5, target: 85.75 };
  const plan = resolveResetTarget({
    form: { direction: 'LONG' as ZoneDirection, entry: '100', stop: '98', target: '105', leverage: '5' },
    baseline: null,
    seed,
  });
  assert.equal(plan.source, 'default');
  assert.equal(plan.changed, true);
  assert.equal(plan.target.direction, 'SHORT');
  assert.equal(Number(plan.target.entry), 90.25);
  assert.equal(Number(plan.target.stop), 92.5);
  assert.equal(Number(plan.target.target), 85.75);
  assert.equal(plan.target.leverage, '2');
});

test('resolveResetTarget without a seed only restores the default leverage', () => {
  const form = { direction: 'LONG' as ZoneDirection, entry: '100', stop: '98', target: '105', leverage: '5' };
  const plan = resolveResetTarget({ form, baseline: null, seed: null });
  assert.equal(plan.source, 'default');
  assert.equal(plan.changed, true);
  assert.equal(plan.target.direction, 'LONG');
  assert.equal(plan.target.entry, '100');
  assert.equal(plan.target.leverage, '2');
  // 杠杆已是默认 → 无变化（按钮禁用）
  assert.equal(
    resolveResetTarget({ form: { ...form, leverage: '2' }, baseline: null, seed: null }).changed,
    false,
  );
});

test('sameZoneValues compares direction / prices / leverage numerically', () => {
  const base = { direction: 'LONG' as ZoneDirection, entry: '100', stop: '98', target: '105', leverage: '2' };
  assert.equal(sameZoneValues(base, { ...base, entry: '100.0', stop: '98.000', target: '105.00', leverage: '2.0' }), true);
  assert.equal(sameZoneValues(base, { ...base, direction: 'SHORT' }), false);
  assert.equal(sameZoneValues(base, { ...base, stop: '98.5' }), false);
  assert.equal(sameZoneValues(base, { ...base, leverage: '3' }), false);
});

// ---- §16.1 浮窗位置夹取 ----

test('clampWindowPos keeps the title bar reachable inside the viewport', () => {
  // 正常视口：拖出左边界 → 夹回（右缘至少留 120px 可见）
  const clamped = clampWindowPos({ x: -2000, y: 100 }, 1440, 900, 380);
  assert.equal(clamped.x, 120 - 380);
  // 拖出右边界 → 右缘留 120px
  assert.equal(clampWindowPos({ x: 5000, y: 100 }, 1440, 900, 380).x, 1440 - 120);
  // 拖到视口下方 → 标题栏仍可见（bottom 留 56px）
  assert.equal(clampWindowPos({ x: 100, y: 5000 }, 1440, 900, 380).y, 900 - 56);
  // 顶边不越界
  assert.equal(clampWindowPos({ x: 100, y: -50 }, 1440, 900, 380).y, 0);
  // 极窄视口：仍保证右缘 120px 可见（区间未倒挂时按边界夹取）
  assert.equal(clampWindowPos({ x: 50, y: 50 }, 100, 100, 380).x, 100 - 120);
  // 视口小到区间倒挂（maxX < minX）→ 兜底 8
  assert.equal(clampWindowPos({ x: 50, y: 50 }, 30, 100, 200).x, 8);
});

// ---- §16.2 修复 F1：重置后的「用户手改过」语义 ----

test('resolveDirtyAfterReset keeps dirty when a stale signal is pending', () => {
  // 基线记录时未手改，但有待处理提示条 → 保持 dirty（提示条继续有效）
  assert.equal(resolveDirtyAfterReset({ baselineDirty: false, hasStale: true }), true);
  // 无基线手改、无提示条 → 恢复自动跟随
  assert.equal(resolveDirtyAfterReset({ baselineDirty: false, hasStale: false }), false);
});

test('resolveDirtyAfterReset keeps baseline dirty regardless of stale state', () => {
  assert.equal(resolveDirtyAfterReset({ baselineDirty: true, hasStale: false }), true);
  assert.equal(resolveDirtyAfterReset({ baselineDirty: true, hasStale: true }), true);
});

// ---- 修复 H1：推导止盈取整后仍满足最小盈亏比 ----

test('defaultTarget keeps the rounded target above the min R:R (measured regressions)', () => {
  // 首例为走查实测（5 分钟图做空）：止盈浮点值经表单 10 位有效数字取整后
  // 精确盈亏比 2.49999995；M3a 起达标判断按显示精度（4 位小数）与后端同口径
  const cases: Array<[ZoneDirection, number, number, number]> = [
    ['SHORT', 103.5276913, 106.4854899, 2.5],
    ['LONG', 311.475349426, 296.78152263, 2.5],
    ['SHORT', 472.067547798, 504.265198485, 2.5],
    ['LONG', 133.930696011, 132.164971594, 2.0],
    ['SHORT', 470.896256924, 477.674572541, 2.0],
    ['LONG', 41.5567884445, 39.2760223935, 1.5],
    ['SHORT', 61.1444840431, 61.6384973279, 1.5],
  ];
  for (const [dir, entry, stop, minRr] of cases) {
    const target = defaultTarget(dir, entry, stop, minRr);
    const rr = localRr(Number(roundField(entry)), Number(roundField(stop)), target);
    assert.ok(rr != null && meetsMinRr(rr, minRr), `${dir} minRr=${minRr}: rr=${rr}`);
  }
  // 实测案例：自然取整值在 4 位小数口径下即达标，不再外移
  assert.equal(defaultTarget('SHORT', 103.5276913, 106.4854899, 2.5), 96.1331948);
});

test('defaultTarget leaves exact values untouched (no over-nudging)', () => {
  assert.equal(defaultTarget('LONG', 100, 98, 2.5), 105);
  assert.equal(defaultTarget('SHORT', 100, 102, 2.5), 95);
  assert.equal(defaultTarget('LONG', 100, 95, 1.5), 107.5);
});

test('defaultTarget property: rounded R:R never falls below minRr (2400 random cases)', () => {
  // 确定性 LCG：做多 / 做空 × 三档最小盈亏比，随机入场 / 止损
  let seed = 20261207;
  const rand = () => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed / 2147483648;
  };
  const minRrs = [2.5, 2.0, 1.5];
  for (let i = 0; i < 2400; i += 1) {
    const dir: ZoneDirection = i % 2 === 0 ? 'LONG' : 'SHORT';
    const entry = 0.5 + rand() * 1000;
    const span = 0.0005 + rand() * 0.08;
    const stop = dir === 'LONG' ? entry * (1 - span) : entry * (1 + span);
    const minRr = minRrs[i % 3];
    const target = defaultTarget(dir, entry, stop, minRr);
    const rr = localRr(Number(roundField(entry)), Number(roundField(stop)), target);
    assert.ok(rr != null && meetsMinRr(rr, minRr), `#${i} ${dir} minRr=${minRr} rr=${rr}`);
  }
});

// ---- 修复 H8：切方向时止损 / 止盈沿入场价镜像 ----

test('mirrorZoneSides flips stop/target across the entry keeping distances', () => {
  // 做多 → 做空：止损翻到入场上方、止盈翻到入场下方
  assert.deepEqual(mirrorZoneSides({ entry: '100', stop: '98', target: '105' }), { stop: '102', target: '95' });
  // 做空 → 做多
  assert.deepEqual(mirrorZoneSides({ entry: '100', stop: '102.5', target: '95' }), { stop: '97.5', target: '105' });
  // 镜像后盈亏比不变
  const m = mirrorZoneSides({ entry: '103.5276913', stop: '100.5698924', target: '110.9221886' });
  assert.ok(m);
  const rrBefore = localRr(103.5276913, 100.5698924, 110.9221886);
  const rrAfter = localRr(103.5276913, Number(m.stop), Number(m.target));
  assert.ok(rrBefore != null && rrAfter != null);
  assert.ok(Math.abs(rrBefore - rrAfter) < 1e-6, `rrBefore=${rrBefore} rrAfter=${rrAfter}`);
});

test('mirrorZoneSides returns null on missing or invalid prices', () => {
  assert.equal(mirrorZoneSides({ entry: '', stop: '98', target: '105' }), null);
  assert.equal(mirrorZoneSides({ entry: '100', stop: 'abc', target: '105' }), null);
  assert.equal(mirrorZoneSides({ entry: '100', stop: '98', target: '0' }), null);
  assert.equal(mirrorZoneSides({ entry: 'NaN-ish', stop: '98', target: '105' }), null);
});

// ---- 修复 M3a：盈亏比达标判断按显示精度（4 位小数） ----

test('meetsMinRr compares at display precision (4 decimals)', () => {
  // 走查实测：精确盈亏比 2.49999995，4 位小数四舍五入后 = 2.5 → 达标
  assert.equal(meetsMinRr(2.49999995, 2.5), true);
  assert.equal(meetsMinRr(2.5, 2.5), true);
  assert.equal(meetsMinRr(2.50004, 2.5), true);
  // 2.4999 舍入后仍是 2.4999 → 不达标
  assert.equal(meetsMinRr(2.4999, 2.5), false);
  assert.equal(meetsMinRr(1.4999, 1.5), false);
  // 下限本身也先舍入（后端若返回 2.499999 的下限，等价 2.5）
  assert.equal(meetsMinRr(2.5, 2.4999999), true);
});

test('measured case: precise string-math R:R of the produced target meets 2.5 at 4dp (M3a)', () => {
  // 走查实测的三个表单字符串（后端精确计算 = 2.49999995）：
  // 入场 103.5276913、止损 106.4854899、止盈取 defaultTarget 产出的字符串。
  // 用整数（BigInt）运算做精确比较，不依赖浮点：rr ≥ 2.49995 即 4 位小数舍入后 ≥ 2.5
  const entry = '103.5276913';
  const stop = '106.4854899';
  const target = roundField(defaultTarget('SHORT', Number(entry), Number(stop), 2.5));
  const scale = (v: string): bigint => {
    const [int, frac = ''] = v.split('.');
    return BigInt(int + (frac + '0000000000').slice(0, 10));
  };
  const reward = scale(entry) - scale(target); // 做空：入场 > 止盈
  const risk = scale(stop) - scale(entry);
  assert.ok(reward > 0n && risk > 0n, 'reward / risk positive');
  // rr = reward / risk；rr ≥ 2.49995 ⟺ reward × 100000 ≥ 249995 × risk
  assert.ok(reward * 100000n >= 249995n * risk, `precise rr ${Number(reward) / Number(risk)} below 2.49995`);
  // 目标字符串仍是表单口径（10 位有效数字）
  assert.equal(target, roundField(Number(target)));
});

// ---- 修复走查 400：权益输入去掉千分位逗号与首尾空白 ----

test('normalizeEquityField strips thousand separators and whitespace', () => {
  // 权益框被粘成显示格式「9,994.99」时，原样发送会被后端 Decimal 以 400 拒绝
  assert.equal(normalizeEquityField('9,994.99'), '9994.99');
  assert.equal(normalizeEquityField(' 10000 '), '10000');
  assert.equal(normalizeEquityField('1,000,000.5'), '1000000.5');
  // 空值原样返回（调用方回落账户 cash）
  assert.equal(normalizeEquityField(''), '');
  assert.equal(normalizeEquityField('   '), '');
  assert.equal(normalizeEquityField(',,,'), '');
});

// ---- 修复 N1：数量展示 6 位有效数字（面板 / 详情共用同一函数） ----

test('formatQtyDisplay keeps small quantities and groups 4+ digit integers', () => {
  assert.equal(formatQtyDisplay('0.0035'), '0.0035');
  assert.equal(formatQtyDisplay('0.000123456'), '0.000123456');
  assert.equal(formatQtyDisplay('123456.789'), '123,457');
  assert.equal(formatQtyDisplay('1400'), '1,400');
  assert.equal(formatQtyDisplay('33.8089'), '33.8089');
  // 整手取整成 0 显示 '0'（不再原样透出 '0.00000000'）
  assert.equal(formatQtyDisplay('0.00000000'), '0');
  assert.equal(formatQtyDisplay(null), null);
  assert.equal(formatQtyDisplay(''), null);
  // 非数字原样透出
  assert.equal(formatQtyDisplay('abc'), 'abc');
});

// ---- 修复 N2：基线记录策略收敛为一张触发表 ----

test('recordsBaseline records only explicit generations (N2)', () => {
  // 明确生成：按钮 / 自动跟随 / 应用新信号 / 切换来源
  assert.equal(recordsBaseline('button'), true);
  assert.equal(recordsBaseline('autofollow'), true);
  assert.equal(recordsBaseline('stale-update'), true);
  assert.equal(recordsBaseline('select-source'), true);
  // 改参数后的重生成：拖拽松手 / 一键调整 / 重置
  assert.equal(recordsBaseline('drag-end'), false);
  assert.equal(recordsBaseline('adjust'), false);
  assert.equal(recordsBaseline('reset'), false);
});

// ---- 修复 N5：手动点位 seed 构造 ----

test('manualFormSeed builds a no-signal seed from form values (N5)', () => {
  const seed = manualFormSeed({ direction: 'LONG', entry: '100.2842453', stop: '98.8', target: '104', minRr: 2.5 });
  assert.ok(seed);
  assert.equal(seed.direction, 'LONG');
  assert.equal(seed.entry, 100.2842453);
  assert.equal(seed.anchorTime, null);
  assert.equal(seed.signalId, null);
  assert.equal(seed.studyId, null);
  // 价格非法（空 / 非数字 / 非正）→ 构造不出
  assert.equal(manualFormSeed({ direction: 'LONG', entry: '', stop: '98.8', target: '104', minRr: 2.5 }), null);
  assert.equal(manualFormSeed({ direction: 'LONG', entry: 'abc', stop: '98.8', target: '104', minRr: 2.5 }), null);
  assert.equal(manualFormSeed({ direction: 'LONG', entry: '0', stop: '98.8', target: '104', minRr: 2.5 }), null);
});

// ---- 修复 N1b：极小数量不走指数记法 ----

test('formatQtyDisplay renders tiny quantities in plain decimal (N1b)', () => {
  // String(Number(x)) 在 |x| < 1e-6 时会给出 1.2e-7 这类指数记法，界面不允许
  assert.equal(formatQtyDisplay('0.00000012'), '0.00000012');
  assert.equal(formatQtyDisplay('0.0000009'), '0.0000009');
  assert.equal(formatQtyDisplay('0.000000123456'), '0.000000123456');
  assert.equal(toPlainDecimal(1.2e-7), '0.00000012');
  assert.equal(toPlainDecimal(0.000123456), '0.000123456');
  // 整数千分位不受影响
  assert.equal(toPlainDecimal(1200), '1200');
});

// ---- 修复 N5b：默认 seed 不是手动点位 ----

test('isManualSeed only recognises the explicit manual marker (N5b)', () => {
  const manual = manualFormSeed({ direction: 'LONG', entry: '100', stop: '98', target: '104', minRr: 2.5 });
  assert.ok(manual);
  assert.equal(manual.manual, true);
  assert.equal(isManualSeed(manual), true);
  // 默认 seed（无信号回退）：signalId / studyId 本来就是 null，但不是手动点位，
  // 详情第一段必须保留「点位怎么定」的公式解释
  const candles = Array.from({ length: 20 }, (_, i) => ({
    openTime: new Date(Date.UTC(2026, 0, 1, 0, i)).toISOString(),
    high: '101',
    low: '99',
    close: '100',
  }));
  const defaultSeed = derivePositionZoneSeeds({ studies: null, candles, interval: '5m' })[0];
  assert.equal(defaultSeed.signalId, null);
  assert.equal(defaultSeed.studyId, null);
  assert.equal(defaultSeed.manual, undefined);
  assert.equal(isManualSeed(defaultSeed), false);
  // 未设标记的普通 seed 同样不是手动点位
  assert.equal(isManualSeed({ ...defaultSeed, signalId: 'e1', studyId: 's0' }), false);
});

// ---- 修复 Q1：seed 与表单比较用「当初写进表单的值」口径 ----

test('seedDiffersFromForm compares against the rounded form values (Q1)', () => {
  // 走查实测：最新收盘 100.28424526507673 回填表单为 '100.2842453'（10 位有效数字）——
  // 旧实现拿表单值与原始浮点比，未手改也会被判成「手动改过点位」
  const seed = { entry: 100.28424526507673, stop: 98.8, target: 104 };
  assert.equal(seedDiffersFromForm(seed, { entry: '100.2842453', stop: '98.8', target: '104' }), false);
  // 用户真的改过（任一字段）→ 有差异
  assert.equal(seedDiffersFromForm(seed, { entry: '101', stop: '98.8', target: '104' }), true);
  assert.equal(seedDiffersFromForm(seed, { entry: '100.2842453', stop: '98.9', target: '104' }), true);
  assert.equal(seedDiffersFromForm(seed, { entry: '100.2842453', stop: '98.8', target: '103.9' }), true);
  // 表单被清空 / 非数字：按改过处理
  assert.equal(seedDiffersFromForm(seed, { entry: '', stop: '98.8', target: '104' }), true);
});

test('seedLevelsMatchForm keeps ZONE when only the target is adjusted', () => {
  const seed = { entry: 100, stop: 98, target: 105 };
  assert.equal(seedLevelsMatchForm(seed, { entry: '100', stop: '98' }), true);
  // 止盈被按建议调整，但入场/止损仍是区域原始点位 → 止损仍应按 ZONE 记录
  assert.equal(seedDiffersFromForm(seed, { entry: '100', stop: '98', target: '110' }), true);
  assert.equal(seedLevelsMatchForm(seed, { entry: '100', stop: '98' }), true);
  assert.equal(seedLevelsMatchForm(seed, { entry: '101', stop: '98' }), false);
  assert.equal(seedLevelsMatchForm(seed, { entry: '100', stop: '97.5' }), false);
});
