import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  FAST_POLL_MS,
  FAST_POLL_WINDOW_MS,
  POSITION_POLL_MS,
  fastPollDeadlineFor,
  pollIntervalMs,
} from '../src/features/paper/positionMath.ts';

/**
 * 快速轮询何时结束的决策（需求 §16.4）：
 * - 下单 / 平仓后的快速窗口内且有 NEW / SUBMITTED 订单 → 每 1 秒；
 * - 窗口内但订单已全部成交 / 撤销 → 落回 3 秒常速（持仓仍随行情刷新）；
 * - 窗口过期（最长 40 秒）→ 即使还有未完成订单也回到 3 秒；
 * - 空仓且无未完成订单 → 0（暂停轮询）。
 */

const NOW = 1_000_000;
const DEADLINE = fastPollDeadlineFor(NOW);

test('fastPollDeadlineFor is now plus the 40s window', () => {
  assert.equal(DEADLINE, NOW + FAST_POLL_WINDOW_MS);
  assert.equal(FAST_POLL_WINDOW_MS, 40_000);
});

test('inside the fast window with open orders polls every second', () => {
  assert.equal(pollIntervalMs(NOW + 1, DEADLINE, true, false), FAST_POLL_MS);
  assert.equal(pollIntervalMs(NOW + 1, DEADLINE, true, true), FAST_POLL_MS);
});

test('inside the fast window without open orders drops back to the normal cadence', () => {
  // 平仓单成交后：没有未完成订单，持仓仍需每 3 秒随行情刷新
  assert.equal(pollIntervalMs(NOW + 1, DEADLINE, false, true), POSITION_POLL_MS);
  assert.equal(pollIntervalMs(NOW + 1, DEADLINE, false, false), 0);
});

test('expired fast window falls back to the normal cadence even with open orders', () => {
  assert.equal(pollIntervalMs(DEADLINE, DEADLINE, true, true), POSITION_POLL_MS);
  assert.equal(pollIntervalMs(DEADLINE + 1, DEADLINE, true, false), POSITION_POLL_MS);
});

test('no fast window and no positions stops polling', () => {
  assert.equal(pollIntervalMs(NOW, null, false, false), 0);
  // 有持仓或未完成订单时常速轮询
  assert.equal(pollIntervalMs(NOW, null, false, true), POSITION_POLL_MS);
  assert.equal(pollIntervalMs(NOW, null, true, false), POSITION_POLL_MS);
  assert.equal(POSITION_POLL_MS, 3000);
  assert.equal(FAST_POLL_MS, 1000);
});
