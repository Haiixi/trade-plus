import assert from 'node:assert/strict';
import test from 'node:test';

import type { ChartStudySnapshot } from '../src/features/markets/chartStudiesApi.ts';
import { buildChartStudiesView } from '../src/features/markets/chartStudyRender.ts';

/** 最小快照：一根 bar + 一个带 style 的对象。 */
function snapshotWithObject(style: Record<string, unknown>): ChartStudySnapshot {
  return {
    schemaVersion: 2,
    sessionId: 's1',
    epoch: 'e1',
    revision: 1,
    snapshotToken: 'tok',
    streamable: false,
    asOf: '2026-11-27T00:00:00Z',
    dataAsOf: '2026-11-27T00:00:00Z',
    calendar: { id: 'crypto-24x7', version: '1', timeZone: 'UTC' },
    candles: [
      {
        openTime: '2026-11-27T00:00:00Z',
        closeTime: '2026-11-27T00:05:00Z',
        open: '100',
        high: '101',
        low: '99',
        close: '100.5',
        volume: '10',
        state: 'confirmed',
      },
    ],
    studies: [
      {
        instanceId: 's0',
        sourceRef: { kind: 'artifact', artifactId: 'a1' },
        params: {},
        series: [],
        fills: [],
        objects: [
          {
            id: 'structure:bos:bull:1',
            type: 'bos',
            status: 'confirmed',
            scope: 'swing',
            direction: 'bullish',
            label: 'BOS',
            price: { value: 100 },
            anchorTime: '2026-11-27T00:00:00Z',
            confirmTime: '2026-11-27T00:05:00Z',
            firstSeenAt: '2026-11-27T00:00:00Z',
            lastSeenAt: '2026-11-27T00:00:00Z',
            style,
          },
        ],
        events: [],
      },
    ],
  };
}

test('object style carries colour, opacity, line style and label size', () => {
  const view = buildChartStudiesView(snapshotWithObject({
    color: '#00B883',
    opacity: 0.18,
    lineStyle: 'dotted',
    labelSize: 'normal',
  }), {});
  const [object] = view.objects;
  assert.equal(object.color, '#00B883');
  assert.equal(object.opacity, 0.18);
  assert.equal(object.lineStyle, 'dotted');
  assert.equal(object.labelSize, 'normal');
});

test('object style defaults label size to small and line style to dashed', () => {
  const view = buildChartStudiesView(snapshotWithObject({}), {});
  const [object] = view.objects;
  assert.equal(object.labelSize, 'small');
  assert.equal(object.lineStyle, 'dashed');
  assert.equal(object.opacity, 0.12);
});
