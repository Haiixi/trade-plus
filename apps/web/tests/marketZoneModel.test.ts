import assert from 'node:assert/strict';
import { test } from 'node:test';
import { chartPalette } from '../src/features/markets/chartTheme.ts';
import type { ChartStudiesView } from '../src/features/markets/chartStudyRender.ts';
import {
  LOCAL_ZONE_TYPES,
  effectiveZoneStatus,
  isZoneVisibleOnChart,
  lastClosedCandleOpenTime,
  mergeMarketZones,
  nextZoneExpiryMs,
  resolveZoneSource,
  sortZonesForPanel,
  splitCountdown,
  zoneCountdown,
  zoneInvalidationPrice,
  zoneToStudyObject,
} from '../src/features/markets/marketZoneModel.ts';
import type { MarketZone } from '../src/features/markets/marketZonesApi.ts';

/**
 * 后端区域模型（B10 / B36 / B38）：区域 → 图表对象、来源判定、合并、倒计时、失效价与面板排序。
 * 纯函数模块，node --experimental-strip-types 直接加载。
 */

const NOW = Date.parse('2026-12-11T12:00:00Z');

function zone(overrides: Partial<MarketZone> = {}): MarketZone {
  return {
    publicId: 'z-1',
    instrumentId: 'BINANCE:SWAP:BTC-USDT',
    interval: '15m',
    zoneType: 'ORDER_BLOCK',
    direction: 'BULL',
    top: '102',
    bottom: '100',
    anchorTime: '2026-12-11T10:00:00Z',
    confirmedAt: '2026-12-11T10:15:00Z',
    status: 'ACTIVE',
    source: 'SMC',
    strength: '0.8',
    meta: null,
    anchorIndex: 10,
    confirmIndex: 11,
    expiresAt: '2026-12-11T18:00:00Z',
    invalidatedAt: null,
    createdAt: '2026-12-11T10:15:00Z',
    updatedAt: '2026-12-11T10:15:00Z',
    ...overrides,
  };
}

function localView(): ChartStudiesView {
  return {
    series: [
      {
        instanceId: 's0',
        seriesId: 'line',
        kind: 'line',
        title: 'line',
        color: '#123456',
        width: 1,
        visible: true,
        display: true,
        data: [],
        values: new Map(),
        segments: new Map(),
      },
    ],
    fills: [],
    markers: [],
    eventsByTime: new Map(),
    objects: [
      {
        instanceId: 's0',
        id: 'ob:1',
        type: 'orderBlock',
        direction: 'bullish',
        label: 'OB',
        status: 'active',
        color: '#00B883',
        opacity: 0.2,
        lineStyle: 'solid',
        lineWidth: 1,
        labelSize: 'small',
        price: { top: 110, bottom: 100 },
        anchorSec: 100,
        startSec: null,
        endSec: null,
        display: true,
      },
      {
        instanceId: 's0',
        id: 'fvg:1',
        type: 'fvgUp',
        direction: 'bullish',
        label: 'FVG',
        status: 'active',
        color: '#00B883',
        opacity: 0.2,
        lineStyle: 'solid',
        lineWidth: 1,
        labelSize: 'small',
        price: { top: 120, bottom: 110 },
        anchorSec: 110,
        startSec: null,
        endSec: null,
        display: true,
      },
      {
        instanceId: 's0',
        id: 'swing:1',
        type: 'swingHigh',
        direction: 'bearish',
        label: 'HH',
        status: 'active',
        color: '#E84A54',
        opacity: 0.2,
        lineStyle: 'solid',
        lineWidth: 1,
        labelSize: 'small',
        price: { value: 125 },
        anchorSec: 120,
        startSec: null,
        endSec: null,
        display: true,
      },
      {
        instanceId: 's0',
        id: 'bos:1',
        type: 'bos',
        direction: 'bullish',
        label: 'BOS',
        status: 'active',
        color: '#00B883',
        opacity: 0.2,
        lineStyle: 'solid',
        lineWidth: 1,
        labelSize: 'small',
        price: { value: 105 },
        anchorSec: 130,
        startSec: null,
        endSec: null,
        display: true,
      },
      {
        instanceId: 's0',
        id: 'eq:1',
        type: 'equalHighs',
        direction: 'bearish',
        label: 'EQH',
        status: 'active',
        color: '#E84A54',
        opacity: 0.2,
        lineStyle: 'dashed',
        lineWidth: 1,
        labelSize: 'small',
        price: { value: 130 },
        anchorSec: 140,
        startSec: null,
        endSec: null,
        display: true,
      },
      {
        instanceId: 's0',
        id: 'pd:1',
        type: 'premiumZone',
        direction: 'bearish',
        label: 'PREM',
        status: 'active',
        color: '#E84A54',
        opacity: 0.2,
        lineStyle: 'dashed',
        lineWidth: 1,
        labelSize: 'small',
        price: { top: 140, bottom: 135 },
        anchorSec: 150,
        startSec: null,
        endSec: null,
        display: true,
      },
    ],
    candleColors: new Map(),
    candleColorsSig: '',
    preview: null,
  };
}

test('LOCAL_ZONE_TYPES covers the four sibling object categories', () => {
  assert.deepEqual(
    [...LOCAL_ZONE_TYPES],
    ['orderBlock', 'fvgUp', 'fvgDown', 'swingHigh', 'swingLow', 'bos', 'choch'],
  );
});

test('zoneToStudyObject maps geometry, start/end, direction and label', () => {
  const obj = zoneToStudyObject(zone(), NOW);
  assert.ok(obj);
  assert.equal(obj.instanceId, 'market-zones');
  assert.equal(obj.id, 'mz:z-1');
  assert.equal(obj.type, 'marketZone');
  assert.deepEqual(obj.price, { top: 102, bottom: 100 });
  assert.equal(obj.direction, 'bullish');
  assert.equal(obj.label, 'OB');
  assert.equal(obj.color, chartPalette.up);
  assert.equal(obj.anchorSec, Math.floor(Date.parse('2026-12-11T10:00:00Z') / 1000));
  // confirmedAt 晚于 anchorTime → 起点取确认时间
  assert.equal(obj.startSec, Math.floor(Date.parse('2026-12-11T10:15:00Z') / 1000));
  assert.equal(obj.endSec, null);
  assert.equal(obj.display, true);
});

test('zoneToStudyObject picks labels, bearish color, expiry boundary and mitigated label hiding', () => {
  const fvg = zoneToStudyObject(
    zone({ publicId: 'z-2', zoneType: 'FVG', direction: 'BEAR', status: 'MITIGATED', expiresAt: '2026-12-11T13:00:00Z' }),
    NOW,
  );
  assert.ok(fvg);
  assert.equal(fvg.label, 'FVG');
  assert.equal(fvg.direction, 'bearish');
  assert.equal(fvg.color, chartPalette.down);
  assert.equal(fvg.hideLabel, true);

  const swing = zoneToStudyObject(zone({ publicId: 'z-3', zoneType: 'SWING', direction: 'BULL', status: 'PROVISIONAL' }), NOW);
  assert.ok(swing);
  assert.equal(swing.label, 'SWING');
  assert.equal(swing.hideLabel, true);

  const structure = zoneToStudyObject(zone({ publicId: 'z-4', zoneType: 'STRUCTURE', status: 'ACTIVE' }), NOW);
  assert.ok(structure);
  assert.equal(structure.label, 'STRUCT');
  assert.equal(structure.hideLabel, undefined);

  // endSec 取 invalidatedAt
  const invalidated = zone({ publicId: 'z-5', invalidatedAt: '2026-12-11T11:00:00Z' });
  assert.equal(zoneToStudyObject(invalidated, NOW)?.endSec, Math.floor(Date.parse('2026-12-11T11:00:00Z') / 1000));
});

test('startSec only applies when confirmedAt is later than anchorTime', () => {
  const same = zoneToStudyObject(
    zone({ anchorTime: '2026-12-11T10:00:00Z', confirmedAt: '2026-12-11T10:00:00Z' }),
    NOW,
  );
  assert.ok(same);
  assert.equal(same.startSec, null);
  const earlier = zoneToStudyObject(
    zone({ anchorTime: '2026-12-11T10:00:00Z', confirmedAt: '2026-12-11T09:00:00Z' }),
    NOW,
  );
  assert.ok(earlier);
  assert.equal(earlier.startSec, null);
});

test('invalid price geometry is dropped', () => {
  assert.equal(zoneToStudyObject(zone({ top: '100', bottom: '102' }), NOW), null);
  assert.equal(zoneToStudyObject(zone({ top: '100', bottom: '100' }), NOW), null);
  assert.equal(zoneToStudyObject(zone({ top: 'NaN', bottom: '100' }), NOW), null);
  assert.equal(zoneToStudyObject(zone({ top: '102', bottom: '-1' }), NOW), null);
  assert.equal(zoneToStudyObject(zone({ top: '0', bottom: '0' }), NOW), null);
});

test('expired zones are effective EXPIRED and invisible on the chart', () => {
  const expired = zone({ publicId: 'expired-1', status: 'ACTIVE', expiresAt: '2026-12-11T11:59:59Z' });
  assert.equal(effectiveZoneStatus(expired, NOW), 'EXPIRED');
  assert.equal(isZoneVisibleOnChart(expired, NOW), false);
  assert.equal(zoneToStudyObject(expired, NOW)?.status, 'EXPIRED');

  // 等于当前时间视为已过期（临界值）
  const boundary = zone({ publicId: 'expired-2', status: 'ACTIVE', expiresAt: '2026-12-11T12:00:00Z' });
  assert.equal(effectiveZoneStatus(boundary, NOW), 'EXPIRED');
  assert.equal(isZoneVisibleOnChart(boundary, NOW), false);

  // 未过有效期 → 保持原状态
  assert.equal(isZoneVisibleOnChart(zone(), NOW), true);
  // INVALIDATED / EXPIRED 始终不在图上
  assert.equal(isZoneVisibleOnChart(zone({ status: 'INVALIDATED' }), NOW), false);
  assert.equal(isZoneVisibleOnChart(zone({ status: 'EXPIRED' }), NOW), false);
  // 无有效期视为长期有效
  assert.equal(isZoneVisibleOnChart(zone({ expiresAt: null }), NOW), true);
});

test('resolveZoneSource returns the four source states', () => {
  assert.equal(resolveZoneSource('ready', [zone()], NOW), 'backend');
  assert.equal(resolveZoneSource('loading', [datasetZone()], NOW), 'local-loading');
  assert.equal(resolveZoneSource('idle', [], NOW), 'local-loading');
  assert.equal(resolveZoneSource('ready', [], NOW), 'local-empty');
  assert.equal(
    resolveZoneSource('ready', [zone({ status: 'INVALIDATED' }), zone({ publicId: 'x', expiresAt: '2026-12-11T11:00:00Z' })], NOW),
    'local-empty',
  );
  assert.equal(resolveZoneSource('error', [zone()], NOW), 'local-error');
});

/** 一张图上可见的验证用区域（与 zone() 默认值一致）。 */
function datasetZone(): MarketZone {
  return zone();
}

test('mergeMarketZones returns the same view reference when hidden or no visible zone', () => {
  const view = localView();
  assert.equal(
    mergeMarketZones(view, [zone()], { showZones: false, localPreview: false, nowMs: NOW }),
    view,
  );
  assert.equal(
    mergeMarketZones(view, [], { showZones: true, localPreview: false, nowMs: NOW }),
    view,
  );
  assert.equal(
    mergeMarketZones(view, [zone({ status: 'INVALIDATED' })], { showZones: true, localPreview: false, nowMs: NOW }),
    view,
  );
  assert.equal(
    mergeMarketZones(view, [zone({ expiresAt: '2026-12-11T11:00:00Z' })], { showZones: true, localPreview: false, nowMs: NOW }),
    view,
  );
  // null 视图 + 不可见区域也保持 null
  assert.equal(mergeMarketZones(null, [], { showZones: true, localPreview: false, nowMs: NOW }), null);
});

test('mergeMarketZones drops local sibling objects by default and keeps the rest', () => {
  const view = localView();
  const merged = mergeMarketZones(view, [zone()], {
    showZones: true,
    localPreview: false,
    nowMs: NOW,
  });
  assert.ok(merged);
  assert.notEqual(merged, view);
  const ids = merged.objects.map((o) => o.id);
  assert.ok(ids.includes('mz:z-1'), 'backend zone is present');
  for (const removed of ['ob:1', 'fvg:1', 'swing:1', 'bos:1']) {
    assert.ok(!ids.includes(removed), `${removed} hidden by default`);
  }
  assert.ok(ids.includes('eq:1'));
  assert.ok(ids.includes('pd:1'));
  // 其余视图字段沿用原视图
  assert.equal(merged.series, view.series);
  assert.equal(merged.fills, view.fills);
  assert.equal(merged.eventsByTime, view.eventsByTime);
});

test('mergeMarketZones renders local siblings as preview when localPreview is on', () => {
  const merged = mergeMarketZones(localView(), [zone()], {
    showZones: true,
    localPreview: true,
    nowMs: NOW,
  });
  assert.ok(merged);
  const byId = new Map(merged.objects.map((o) => [o.id, o]));
  for (const id of ['ob:1', 'fvg:1', 'swing:1', 'bos:1']) {
    const obj = byId.get(id);
    assert.ok(obj, `${id} still present`);
    assert.equal(obj.preview, true);
    assert.equal(obj.hideLabel, true);
    assert.equal(obj.lineStyle, 'dotted');
    assert.equal(obj.opacity, 0.1);
  }
  // 非同类对象保持原样
  assert.equal(byId.get('eq:1')?.preview, undefined);
  assert.equal(byId.get('eq:1')?.lineStyle, 'dashed');
  assert.equal(byId.get('eq:1')?.opacity, 0.2);
  // 后端区域在前、且不是预览样式
  assert.equal(merged.objects[0].id, 'mz:z-1');
  assert.equal(merged.objects[0].preview, undefined);
});

test('mergeMarketZones orders bands before levels, backend before local, by anchor', () => {
  const merged = mergeMarketZones(localView(), [zone()], {
    showZones: true,
    localPreview: true,
    nowMs: NOW,
  });
  assert.ok(merged);
  const rank = (o: (typeof merged.objects)[number]) => ('top' in o.price ? 0 : 1);
  for (let i = 1; i < merged.objects.length; i++) {
    const prev = merged.objects[i - 1];
    const cur = merged.objects[i];
    const byBand = rank(prev) - rank(cur);
    if (byBand !== 0) {
      assert.ok(byBand < 0, 'bands come before levels');
      continue;
    }
    // 同 rank 内先后端后本地
    const prevBackend = prev.instanceId === 'market-zones' ? 0 : 1;
    const curBackend = cur.instanceId === 'market-zones' ? 0 : 1;
    assert.ok(prevBackend <= curBackend, 'backend objects come first');
    if (prevBackend === curBackend) {
      assert.ok((prev.anchorSec ?? 0) <= (cur.anchorSec ?? 0), 'anchors ascend');
    }
  }
});

test('mergeMarketZones with a null view yields a valid zone-only view', () => {
  const merged = mergeMarketZones(null, [zone()], {
    showZones: true,
    localPreview: false,
    nowMs: NOW,
  });
  assert.ok(merged);
  assert.deepEqual(merged.series, []);
  assert.deepEqual(merged.fills, []);
  assert.deepEqual(merged.markers, []);
  assert.equal(merged.eventsByTime.size, 0);
  assert.equal(merged.candleColors.size, 0);
  assert.equal(merged.candleColorsSig, '');
  assert.equal(merged.preview, null);
  assert.equal(merged.objects.length, 1);
  assert.equal(merged.objects[0].id, 'mz:z-1');
});

test('zoneCountdown handles future, expired, missing and the boundary', () => {
  assert.deepEqual(zoneCountdown(null, NOW), { kind: 'none', ms: 0 });
  assert.deepEqual(zoneCountdown(undefined, NOW), { kind: 'none', ms: 0 });
  assert.deepEqual(zoneCountdown('not-a-date', NOW), { kind: 'none', ms: 0 });

  const future = zoneCountdown('2026-12-11T12:00:10Z', NOW);
  assert.equal(future.kind, 'active');
  assert.equal(future.ms, 10_000);

  const past = zoneCountdown('2026-12-11T11:59:50Z', NOW);
  assert.equal(past.kind, 'expired');
  assert.equal(past.ms, -10_000);

  // 临界值：恰好到点按已过期
  assert.deepEqual(zoneCountdown('2026-12-11T12:00:00Z', NOW), { kind: 'expired', ms: 0 });
});

test('splitCountdown splits ms into days/hours/minutes/seconds', () => {
  assert.deepEqual(splitCountdown(0), { days: 0, hours: 0, minutes: 0, seconds: 0 });
  assert.deepEqual(splitCountdown(-5_000), { days: 0, hours: 0, minutes: 0, seconds: 0 });
  assert.deepEqual(splitCountdown(1_000), { days: 0, hours: 0, minutes: 0, seconds: 1 });
  assert.deepEqual(splitCountdown(3_723_000), { days: 0, hours: 1, minutes: 2, seconds: 3 });
  assert.deepEqual(splitCountdown(90_061_000), { days: 1, hours: 1, minutes: 1, seconds: 1 });
});

test('zoneInvalidationPrice uses bottom for bullish and top for bearish', () => {
  assert.equal(zoneInvalidationPrice(zone({ direction: 'BULL', bottom: '99.5', top: '105' })), 99.5);
  assert.equal(zoneInvalidationPrice(zone({ direction: 'BEAR', bottom: '99.5', top: '105' })), 105);
  assert.equal(zoneInvalidationPrice(zone({ direction: 'BULL', bottom: 'oops' })), null);
  assert.equal(zoneInvalidationPrice(zone({ direction: 'SIDEWAYS' })), null);
});

test('sortZonesForPanel orders by status then descending anchor', () => {
  const rows = [
    zone({ publicId: 'expired', status: 'EXPIRED', anchorTime: '2026-12-11T11:00:00Z' }),
    zone({ publicId: 'provisional', status: 'PROVISIONAL', anchorTime: '2026-12-11T09:00:00Z' }),
    zone({ publicId: 'active-old', status: 'ACTIVE', anchorTime: '2026-12-11T08:00:00Z' }),
    zone({ publicId: 'mitigated', status: 'MITIGATED', anchorTime: '2026-12-11T10:00:00Z' }),
    zone({ publicId: 'active-new', status: 'ACTIVE', anchorTime: '2026-12-11T10:30:00Z' }),
    zone({ publicId: 'invalidated', status: 'INVALIDATED', anchorTime: '2026-12-11T11:30:00Z' }),
    // 状态仍是 ACTIVE 但已过期 → 按 EXPIRED 排
    zone({ publicId: 'lapsed', status: 'ACTIVE', expiresAt: '2026-12-11T11:00:00Z', anchorTime: '2026-12-11T11:45:00Z' }),
  ];
  const sorted = sortZonesForPanel(rows, NOW).map((z) => z.publicId);
  assert.deepEqual(sorted, [
    'active-new',
    'active-old',
    'mitigated',
    'provisional',
    'invalidated',
    'lapsed',
    'expired',
  ]);
  // 不修改入参数组
  assert.equal(rows[0].publicId, 'expired');
});

test('lastClosedCandleOpenTime picks the latest bar whose interval has elapsed', () => {
  const candles = [
    { openTime: '2026-12-11T11:00:00Z' },
    { openTime: '2026-12-11T11:15:00Z' },
    { openTime: '2026-12-11T11:30:00Z' },
    { openTime: '2026-12-11T11:45:00Z' },
  ];
  // 12:00 整：11:45 那根刚收盘（15 分钟已过）→ 取它
  assert.equal(lastClosedCandleOpenTime(candles, '15m', NOW), '2026-12-11T11:45:00Z');
  // 11:50：11:45 那根尚未收盘 → 取 11:30
  assert.equal(
    lastClosedCandleOpenTime(candles, '15m', Date.parse('2026-12-11T11:50:00Z')),
    '2026-12-11T11:30:00Z',
  );
  // 都不满足 → null
  assert.equal(lastClosedCandleOpenTime(candles, '15m', Date.parse('2026-12-11T11:00:00Z')), null);
  // 空数组 / 未知周期 → null
  assert.equal(lastClosedCandleOpenTime([], '15m', NOW), null);
  assert.equal(lastClosedCandleOpenTime(candles, '7m', NOW), null);
  // 1h 周期下 11:45 未收盘 → 11:00
  assert.equal(lastClosedCandleOpenTime(candles, '1h', NOW), '2026-12-11T11:00:00Z');
});

test('nextZoneExpiryMs returns the nearest future expiry among visible zones', () => {
  const zones = [
    zone({ publicId: 'later', status: 'ACTIVE', expiresAt: '2026-12-11T18:00:00Z' }),
    zone({ publicId: 'sooner', status: 'MITIGATED', expiresAt: '2026-12-11T13:00:00Z' }),
    zone({ publicId: 'provisional', status: 'PROVISIONAL', expiresAt: '2026-12-11T14:00:00Z' }),
  ];
  assert.equal(nextZoneExpiryMs(zones, NOW), Date.parse('2026-12-11T13:00:00Z'));
});

test('nextZoneExpiryMs ignores invisible zones (invalidated / expired / lapsed)', () => {
  const zones = [
    zone({ publicId: 'invalidated', status: 'INVALIDATED', expiresAt: '2026-12-11T13:00:00Z' }),
    zone({ publicId: 'expired-status', status: 'EXPIRED', expiresAt: '2026-12-11T12:30:00Z' }),
    zone({ publicId: 'lapsed', status: 'ACTIVE', expiresAt: '2026-12-11T11:59:00Z' }),
  ];
  assert.equal(nextZoneExpiryMs(zones, NOW), null);
});

test('nextZoneExpiryMs returns null when every visible zone has no expiry', () => {
  assert.equal(nextZoneExpiryMs([], NOW), null);
  assert.equal(nextZoneExpiryMs([zone({ expiresAt: null })], NOW), null);
});

test('nextZoneExpiryMs treats an expiry equal to now as already expired', () => {
  const zones = [
    zone({ publicId: 'boundary', status: 'ACTIVE', expiresAt: '2026-12-11T12:00:00Z' }),
    zone({ publicId: 'future', status: 'ACTIVE', expiresAt: '2026-12-11T12:00:01Z' }),
  ];
  assert.equal(nextZoneExpiryMs(zones, NOW), Date.parse('2026-12-11T12:00:01Z'));
  assert.equal(nextZoneExpiryMs([zones[0]], NOW), null);
});

test('nextZoneExpiryMs handles a mixed list', () => {
  const zones = [
    zone({ publicId: 'invalidated', status: 'INVALIDATED', expiresAt: '2026-12-11T12:30:00Z' }),
    zone({ publicId: 'no-expiry', status: 'ACTIVE', expiresAt: null }),
    zone({ publicId: 'uknown-date', status: 'ACTIVE', expiresAt: 'not-a-date' }),
    zone({ publicId: 'first', status: 'ACTIVE', expiresAt: '2026-12-11T20:00:00Z' }),
    zone({ publicId: 'second', status: 'ACTIVE', expiresAt: '2026-12-11T16:30:00Z' }),
  ];
  assert.equal(nextZoneExpiryMs(zones, NOW), Date.parse('2026-12-11T16:30:00Z'));
});

