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
  periodForInterval,
  periodMinRr,
  pickZoneLine,
  resolveAutoRefresh,
  signalDirection,
  zoneGeometry,
  type ZoneDragField,
} from '../src/features/markets/positionZone.ts';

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
  assert.equal(zone.rrLabel, 'R:R 2.50');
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
  assert.equal(formatRrLabel(1.5), 'R:R 1.50');
  assert.equal(formatRrLabel(null), 'R:R -');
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
  // 平盘 K 线的 TR 恒为 1（high=10.5、low=9.5、前收 10）→ ATR(14)=1 → 止损 9
  assert.equal(seed.stop, 9);
  // SWING 最小 R:R = 1.5
  assert.ok(Math.abs(seed.target - (10 + 1 * 1.5)) < 1e-9);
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
  // 无开仓事件 → 默认 LONG；最新的同向 active 块是 ob2 → 止损取块底 97
  assert.equal(seed.direction, 'LONG');
  assert.equal(seed.stop, 97);
  // INTRADAY 最小 R:R = 2.0
  assert.ok(Math.abs(seed.target - (100 + 3 * 2.0)) < 1e-9);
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
  // 止损优先本实例订单块（SHORT 取块顶 200 > 入场 150）
  assert.equal(seeds[1].stop, 200);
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
