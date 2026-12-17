import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  SHADOW_HOLD_LABELS,
  shadowHoldReason,
  shadowReasonLabel,
} from '../src/features/position/shadowLabels.ts';

/**
 * 影子记录原因标签（R8-2 / F-09）：
 * - 后端 reason=MANUAL 也会用于账户冻结 / 交易未开启或已暂停（原因只写在 reasonDetail）；
 * - 只有 MANUAL 才按 reasonDetail 关键词拆分，其余枚举与原展示完全一致；
 * - 中文 / 英文标签均由 lang 决定。
 */

test('MANUAL + 账户已冻结 renders account-frozen hold label in zh and en', () => {
  const detail = '账户已冻结，未自动执行';
  assert.equal(shadowHoldReason('MANUAL', detail), 'ACCOUNT_FROZEN');
  assert.equal(shadowReasonLabel('MANUAL', detail, 'zh'), '账户冻结');
  assert.equal(shadowReasonLabel('MANUAL', detail, 'en'), 'Account frozen');
});

test('MANUAL + 交易未开启或已暂停 renders trade-not-running hold label in zh and en', () => {
  const detail = '交易未开启或已暂停，未自动执行';
  assert.equal(shadowHoldReason('MANUAL', detail), 'TRADE_NOT_RUNNING');
  assert.equal(shadowReasonLabel('MANUAL', detail, 'zh'), '交易未开启或已暂停');
  assert.equal(shadowReasonLabel('MANUAL', detail, 'en'), 'Trade not enabled or paused');
});

test('MANUAL without detail or with blank detail stays awaiting manual confirmation', () => {
  assert.equal(shadowHoldReason('MANUAL', null), null);
  assert.equal(shadowHoldReason('MANUAL', ''), null);
  assert.equal(shadowHoldReason('MANUAL', '   '), null);
  assert.equal(shadowReasonLabel('MANUAL', null, 'zh'), '等待人工确认');
  assert.equal(shadowReasonLabel('MANUAL', undefined, 'zh'), '等待人工确认');
  assert.equal(shadowReasonLabel('MANUAL', '', 'en'), 'Awaiting manual confirmation');
  assert.equal(shadowReasonLabel('MANUAL', '   ', 'zh'), '等待人工确认');
  assert.equal(shadowReasonLabel('MANUAL', '其他说明', 'en'), 'Awaiting manual confirmation');
});

test('AUTO_REJECTED keeps its enum label in zh and en regardless of detail', () => {
  assert.equal(shadowHoldReason('AUTO_REJECTED', '账户已冻结，未自动执行'), null);
  assert.equal(shadowReasonLabel('AUTO_REJECTED', null, 'zh'), '自动执行被拒');
  assert.equal(shadowReasonLabel('AUTO_REJECTED', '账户已冻结，未自动执行', 'zh'), '自动执行被拒');
  assert.equal(shadowReasonLabel('AUTO_REJECTED', '交易未开启或已暂停，未自动执行', 'zh'), '自动执行被拒');
  assert.equal(shadowReasonLabel('AUTO_REJECTED', '账户已冻结，未自动执行', 'en'), 'Auto-execution rejected');
});

test('hold keywords do not affect other enum reasons; unknown reasons fall back to raw code', () => {
  for (const code of ['LIVE_NOT_SUPPORTED', 'POSITION_PERIOD', 'PLAN_REJECTED']) {
    assert.equal(shadowHoldReason(code, '账户已冻结，未自动执行'), null);
  }
  assert.equal(shadowReasonLabel('PLAN_REJECTED', '账户已冻结，未自动执行', 'zh'), '计划计算未通过');
  assert.equal(shadowReasonLabel('SOMETHING_NEW', '账户已冻结，未自动执行', 'zh'), 'SOMETHING_NEW');
  assert.equal(shadowReasonLabel('SOMETHING_NEW', null, 'en'), 'SOMETHING_NEW');
  assert.equal(shadowReasonLabel(null, null, 'zh'), '');
  assert.equal(shadowReasonLabel(undefined, null, 'en'), '');
});

test('SHADOW_HOLD_LABELS entries are bilingual and non-empty', () => {
  for (const code of ['ACCOUNT_FROZEN', 'TRADE_NOT_RUNNING'] as const) {
    const entry = SHADOW_HOLD_LABELS[code];
    assert.ok(entry, `missing hold label for ${code}`);
    assert.ok(entry.zh.trim().length > 0, `${code}.zh empty`);
    assert.ok(entry.en.trim().length > 0, `${code}.en empty`);
  }
});
