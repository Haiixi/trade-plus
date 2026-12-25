import assert from 'node:assert/strict';
import test from 'node:test';
import { WsSubscriptionTracker } from '../src/features/markets/wsSubscriptionTracker.ts';

function chartFrame(sessionId: string, afterRevision: number) {
  return { type: 'chart.subscribe' as const, sessionId, epoch: 'e1', afterRevision };
}

test('framesToSendOnOpen: candle subscriptions first, then the chart frame (stable order)', () => {
  const tracker = new WsSubscriptionTracker();
  tracker.subscribeCandle('BINANCE:SPOT:BTCUSDT', '5m');
  tracker.subscribeCandle('BINANCE:SPOT:ETHUSDT', '1d');
  tracker.setChartSubscription(chartFrame('cs1', 10));
  assert.deepEqual(tracker.framesToSendOnOpen(), [
    { action: 'subscribe', instrumentId: 'BINANCE:SPOT:BTCUSDT', interval: '5m' },
    { action: 'subscribe', instrumentId: 'BINANCE:SPOT:ETHUSDT', interval: '1d' },
    chartFrame('cs1', 10),
  ]);
});

test('re-subscribing the same instrument/interval keeps one entry', () => {
  const tracker = new WsSubscriptionTracker();
  tracker.subscribeCandle('X', '5m');
  tracker.subscribeCandle('X', '5m');
  tracker.setChartSubscription(null);
  assert.deepEqual(tracker.framesToSendOnOpen(), [
    { action: 'subscribe', instrumentId: 'X', interval: '5m' },
  ]);
});

test('unsubscribe removes the candle subscription before a reconnect', () => {
  const tracker = new WsSubscriptionTracker();
  tracker.subscribeCandle('X', '5m');
  tracker.subscribeCandle('Y', '1d');
  tracker.setChartSubscription(chartFrame('cs1', 3));
  tracker.unsubscribeCandle('X', '5m');
  assert.deepEqual(tracker.framesToSendOnOpen(), [
    { action: 'subscribe', instrumentId: 'Y', interval: '1d' },
    chartFrame('cs1', 3),
  ]);
});

test('without a chart subscription only candle frames are sent', () => {
  const tracker = new WsSubscriptionTracker();
  tracker.subscribeCandle('X', '5m');
  assert.deepEqual(tracker.framesToSendOnOpen(), [
    { action: 'subscribe', instrumentId: 'X', interval: '5m' },
  ]);
  assert.equal(tracker.chartSubscription(), null);
});

test('updating the chart frame replaces it and clear() resets everything', () => {
  const tracker = new WsSubscriptionTracker();
  tracker.subscribeCandle('X', '5m');
  tracker.setChartSubscription(chartFrame('cs1', 10));
  // 收盘增量应用后仅推进 afterRevision（同一会话，不触发退订语义由 ws 层处理）
  tracker.setChartSubscription(chartFrame('cs1', 14));
  assert.deepEqual(tracker.framesToSendOnOpen(), [
    { action: 'subscribe', instrumentId: 'X', interval: '5m' },
    chartFrame('cs1', 14),
  ]);
  tracker.clear();
  assert.deepEqual(tracker.framesToSendOnOpen(), []);
  assert.equal(tracker.chartSubscription(), null);
});
