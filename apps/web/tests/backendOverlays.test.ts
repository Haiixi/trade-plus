import assert from 'node:assert/strict';
import test from 'node:test';
import {
  formatCountdown,
  mergeBackendOverlays,
  signalThesis,
  zoneInvalidationPrice,
  zoneRemainingMs,
  zoneToObject,
} from '../src/features/markets/backendOverlays.ts';
import type { ChartSignal } from '../src/features/markets/signalsApi.ts';
import type { ZoneView } from '../src/features/markets/zonesApi.ts';

function zone(overrides: Partial<ZoneView> = {}): ZoneView {
  return {
    publicId: 'zone-1',
    instrumentId: 'BINANCE:SPOT:ETHUSDT',
    interval: '15m',
    zoneType: 'ORDER_BLOCK',
    direction: 'BULL',
    top: '105.5',
    bottom: '100.25',
    anchorTime: '2026-01-01T00:05:00Z',
    confirmedAt: '2026-01-01T00:15:00Z',
    status: 'ACTIVE',
    source: 'SMC',
    strength: '0.8',
    meta: null,
    anchorIndex: 3,
    confirmIndex: 5,
    expiresAt: '2026-01-01T12:15:00Z',
    invalidatedAt: null,
    createdAt: '2026-01-01T00:15:00Z',
    updatedAt: '2026-01-01T00:15:00Z',
    ...overrides,
  };
}

function signal(overrides: Partial<ChartSignal> = {}): ChartSignal {
  return {
    id: 7,
    strategyPublicId: 'strat-1',
    instrumentId: 'BINANCE:SPOT:ETHUSDT',
    interval: '15m',
    side: 'BUY',
    strength: '0.8',
    barTime: '2026-01-02T03:15:00Z',
    payload: { thesis: 'HTF demand + LTF CHoCH', trend_state: 'UP' },
    runnerId: 'runner-1',
    createdAt: '2026-01-02T03:15:10Z',
    ...overrides,
  };
}

test('zone maps to a band object with lifecycle boundaries', () => {
  const obj = zoneToObject(zone());
  assert.ok(obj);
  assert.equal(obj.instanceId, 'backend-zones');
  assert.equal(obj.direction, 'bullish');
  assert.deepEqual(obj.price, { top: 105.5, bottom: 100.25 });
  assert.equal(obj.anchorSec, Date.parse('2026-01-01T00:05:00Z') / 1000);
  assert.equal(obj.startSec, Date.parse('2026-01-01T00:15:00Z') / 1000);
  assert.equal(obj.endSec, Date.parse('2026-01-01T12:15:00Z') / 1000);
  assert.match(obj.label, /ORDER BLOCK/);
});

test('zone geometry rejects inverted or non-numeric prices', () => {
  assert.equal(zoneToObject(zone({ top: '99', bottom: '100' })), null);
  assert.equal(zoneToObject(zone({ top: 'abc' })), null);
});

test('zone invalidation price follows demand/supply direction', () => {
  assert.equal(zoneInvalidationPrice(zone()), 100.25);
  assert.equal(zoneInvalidationPrice(zone({ direction: 'BEAR' })), 105.5);
  assert.equal(zoneInvalidationPrice(zone({ top: 'bad' })), null);
});

test('zone expiry countdown clamps at zero and formats days', () => {
  const now = Date.parse('2026-01-01T12:00:00Z');
  assert.equal(zoneRemainingMs(zone(), now), 15 * 60 * 1000);
  assert.equal(zoneRemainingMs(zone(), now + 60 * 60 * 1000), 0);
  assert.equal(zoneRemainingMs(zone({ expiresAt: null }), now), null);
  assert.equal(formatCountdown(15 * 60 * 1000), '00:15:00');
  assert.equal(formatCountdown(26 * 60 * 60 * 1000), '1d 02:00:00');
});

test('backend signal becomes marker plus hover event with thesis', () => {
  const merged = mergeBackendOverlays(null, [zone()], [signal()]);
  assert.equal(merged.markers.length, 1);
  assert.equal(merged.markers[0].shape, 'arrowUp');
  assert.equal(merged.markers[0].id, 'backend-signal:7');
  assert.equal(merged.objects.length, 1);
  assert.equal(merged.objects[0].id, 'zone:zone-1');
  const ts = Date.parse('2026-01-02T03:15:00Z') / 1000;
  const events = merged.eventsByTime.get(ts) ?? [];
  assert.equal(events.length, 1);
  assert.equal(events[0].kind, 'openLong');
  assert.equal(events[0].title, 'HTF demand + LTF CHoCH');
});

test('SELL signal maps to upper arrow and short thesis; merge dedupes by id', () => {
  const sell = signal({ id: 8, side: 'SELL', payload: { reason: 'supply rejection' } });
  const merged = mergeBackendOverlays(null, [], [sell, sell]);
  assert.equal(merged.markers.length, 1);
  assert.equal(merged.markers[0].position, 'aboveBar');
  assert.equal(merged.markers[0].shape, 'arrowDown');
  assert.equal(signalThesis(sell), 'supply rejection');
});

test('merge preserves local studies objects and events', () => {
  const base = {
    series: [],
    fills: [],
    markers: [],
    eventsByTime: new Map([[123, [{ id: 'local', kind: 'openLong', order: 1, anchorTime: '1970-01-01T00:02:03Z', observedAt: null, confirmedAt: null, state: 'confirmed', marker: null }]]]),
    objects: [
      {
        instanceId: 'local',
        id: 'fvg-1',
        type: 'FVG',
        direction: 'bullish' as const,
        label: 'FVG',
        status: 'active',
        color: '#fff',
        opacity: 0.1,
        lineStyle: 'dashed' as const,
        lineWidth: 1,
        labelSize: 'small' as const,
        price: { top: 2, bottom: 1 },
        anchorSec: 100,
        startSec: null,
        endSec: null,
        display: true,
      },
    ],
    candleColors: new Map<number, string>(),
    candleColorsSig: '',
    preview: null,
  };
  const merged = mergeBackendOverlays(base, [zone()], [signal()]);
  assert.equal(merged.objects.length, 2);
  assert.ok(merged.objects.some((o) => o.id === 'fvg-1'));
  assert.ok(merged.objects.some((o) => o.id === 'zone:zone-1'));
  assert.ok(merged.eventsByTime.has(123));
  assert.equal(merged.candleColorsSig, '');
});
