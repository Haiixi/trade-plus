import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  ALERT_CHANNEL_KIND_LABELS,
  ALERT_EVENT_TYPE_LABELS,
  ALERT_LEVEL_LABELS,
  ALERT_MARKET_LABELS,
  ALERT_STATUS_LABELS,
  ASSET_CLASS_LABELS,
  ASSET_CLASS_OPTION_LABELS,
  AUTO_EXEC_MODE_LABELS,
  DIALECT_LABELS,
  enumLabel,
  EXEC_ENV_LABELS,
  formatLocaleDateTime,
  FUSION_POLICY_LABELS,
  LADDER_LEVEL_LABELS,
  NETWORK_LABELS,
  optionWithCode,
  ORDER_STATUS_LABELS,
  PLAN_STATUS_LABELS,
  RISK_CHECK_LABELS,
  SIDE_LABELS,
  STRATEGY_STATUS_LABELS,
  SUBSCRIPTION_STATUS_LABELS,
  TASK_STATUS_LABELS,
  TRANSPILE_STATUS_LABELS,
  MARK_PRICE_SOURCE_LABELS,
  ORDER_DIRECTION_LABELS,
  ORDER_REJECT_REASON_LABELS,
  PAPER_AUDIT_ACTION_LABELS,
  POSITION_SIDE_LABELS,
  POSITION_SOURCE_LABELS,
  ZONE_DIRECTION_LABELS,
  ZONE_STATUS_LABELS,
  ZONE_TYPE_LABELS,
  EXECUTION_CHANNEL_LABELS,
  REAL_DISARMED_NOTE_LABELS,
  REAL_ADMISSION_REASON_LABELS,
  SUBMIT_INTENT_STATE_LABELS,
  EXECUTION_CONNECTION_REASON_LABELS,
  type BilingualLabels,
} from '../src/shared/enumLabels.ts';

/**
 * 双语枚举标签契约（需求 §15.7 D3/Q3、验收 C.4/F）：
 * - 每个映射的每条记录 zh / en 都非空（英文模式下不出现写死中文）；
 * - 未知值回退原码（技术标识兜底）；
 * - R8：PAPER/LIVE 走「模拟/实盘」，MANUAL/AUTO_LIMITED/AUTO 走「人工确认/限额自动/全自动」。
 *
 * 界面通用文案（原 enumLabels 的界面补充文案表）已并入 shared/i18n.tsx 的 DICT；i18n.tsx 是 TSX，
 * node:test 无法直接加载，其键完整性由 tsc（DictKey = keyof typeof DICT）与
 * tests/i18n.test.ts 的源码结构校验保证，这里不再重复。
 */

const ALL_MAPS: Record<string, BilingualLabels> = {
  STRATEGY_STATUS_LABELS,
  LADDER_LEVEL_LABELS,
  TRANSPILE_STATUS_LABELS,
  SUBSCRIPTION_STATUS_LABELS,
  EXEC_ENV_LABELS,
  AUTO_EXEC_MODE_LABELS,
  PLAN_STATUS_LABELS,
  SIDE_LABELS,
  ORDER_STATUS_LABELS,
  ASSET_CLASS_LABELS,
  ASSET_CLASS_OPTION_LABELS,
  TASK_STATUS_LABELS,
  ALERT_LEVEL_LABELS,
  ALERT_EVENT_TYPE_LABELS,
  ALERT_STATUS_LABELS,
  ALERT_CHANNEL_KIND_LABELS,
  ALERT_MARKET_LABELS,
  NETWORK_LABELS,
  FUSION_POLICY_LABELS,
  DIALECT_LABELS,
  RISK_CHECK_LABELS,
  POSITION_SIDE_LABELS,
  POSITION_SOURCE_LABELS,
  MARK_PRICE_SOURCE_LABELS,
  ORDER_DIRECTION_LABELS,
  ORDER_REJECT_REASON_LABELS,
  PAPER_AUDIT_ACTION_LABELS,
  ZONE_STATUS_LABELS,
  ZONE_TYPE_LABELS,
  ZONE_DIRECTION_LABELS,
  EXECUTION_CHANNEL_LABELS,
  REAL_DISARMED_NOTE_LABELS,
  REAL_ADMISSION_REASON_LABELS,
  SUBMIT_INTENT_STATE_LABELS,
  EXECUTION_CONNECTION_REASON_LABELS,
};

for (const [name, map] of Object.entries(ALL_MAPS)) {
  test(`${name}: every entry has non-empty zh and en`, () => {
    const keys = Object.keys(map);
    assert.ok(keys.length > 0, `${name} should not be empty`);
    for (const key of keys) {
      const entry = map[key];
      assert.ok(entry, `${name}.${key} missing entry`);
      assert.ok(entry.zh.trim().length > 0, `${name}.${key}.zh empty`);
      assert.ok(entry.en.trim().length > 0, `${name}.${key}.en empty`);
    }
  });
}

test('enumLabel resolves both languages and falls back to the raw value', () => {
  assert.equal(enumLabel(STRATEGY_STATUS_LABELS, 'ACTIVE', 'zh'), '运行中');
  assert.equal(enumLabel(STRATEGY_STATUS_LABELS, 'ACTIVE', 'en'), 'Active');
  assert.equal(enumLabel(LADDER_LEVEL_LABELS, 'HALTED', 'zh'), '已暂停');
  assert.equal(enumLabel(LADDER_LEVEL_LABELS, 'L2', 'en'), 'L2 Trial');
  // 未知值 / 空值回退
  assert.equal(enumLabel(STRATEGY_STATUS_LABELS, 'SOMETHING_NEW', 'zh'), 'SOMETHING_NEW');
  assert.equal(enumLabel(SIDE_LABELS, '', 'zh'), '');
  assert.equal(enumLabel(SIDE_LABELS, null, 'en'), '');
  assert.equal(enumLabel(SIDE_LABELS, undefined, 'en'), '');
});

test('R8: order environment is 模拟/实盘, auto-execution is not called 模式', () => {
  assert.equal(enumLabel(EXEC_ENV_LABELS, 'PAPER', 'zh'), '模拟');
  assert.equal(enumLabel(EXEC_ENV_LABELS, 'LIVE', 'zh'), '实盘');
  assert.equal(enumLabel(EXEC_ENV_LABELS, 'OFF', 'en'), 'Off');
  assert.equal(enumLabel(AUTO_EXEC_MODE_LABELS, 'MANUAL', 'zh'), '人工确认');
  assert.equal(enumLabel(AUTO_EXEC_MODE_LABELS, 'AUTO_LIMITED', 'zh'), '限额自动');
  assert.equal(enumLabel(AUTO_EXEC_MODE_LABELS, 'AUTO', 'zh'), '全自动');
  for (const value of Object.values(AUTO_EXEC_MODE_LABELS)) {
    assert.ok(!value.zh.includes('模式'), 'R8: auto-execution labels must not use 模式');
  }
});

test('ladder labels follow the backend LadderLevel wording', () => {
  assert.deepEqual(Object.keys(LADDER_LEVEL_LABELS), ['L0', 'L1', 'L2', 'L3', 'HALTED']);
  assert.ok(LADDER_LEVEL_LABELS.L0.zh.includes('纸面'));
  assert.ok(LADDER_LEVEL_LABELS.L1.zh.includes('孵化'));
  assert.ok(LADDER_LEVEL_LABELS.L2.zh.includes('试运行'));
  assert.ok(LADDER_LEVEL_LABELS.L3.zh.includes('生产'));
  assert.ok(LADDER_LEVEL_LABELS.HALTED.zh.includes('已暂停'));
});

test('risk check labels cover the 11 backend PositionChecks codes and keep the code visible', () => {
  const codes = [
    'LIQ_BUFFER',
    'RISK_TIER_MATCH',
    'RR_MIN',
    'MIN_QTY',
    'MIN_NOTIONAL',
    'CASH_SUFFICIENT',
    'MARGIN_CAP',
    'ENTRY_OUTSIDE_ZONE',
    'STOP_DISTANCE_DEVIATION',
    'CONCENTRATION',
    'CORRELATION',
  ];
  for (const code of codes) {
    assert.ok(RISK_CHECK_LABELS[code], `missing risk check label for ${code}`);
    assert.ok(RISK_CHECK_LABELS[code].zh.includes(code), `${code} zh should keep the code`);
    assert.ok(RISK_CHECK_LABELS[code].en.includes(code), `${code} en should keep the code`);
  }
});

test('paper audit action labels cover the 4 backend actions (需求 §16.6)', () => {
  const actions = ['POSITION_FORCE_DELETE', 'ACCOUNT_FORCE_DELETE', 'TEST_ACCOUNT_MARK', 'TEST_ACCOUNT_UNMARK'];
  for (const action of actions) {
    assert.ok(PAPER_AUDIT_ACTION_LABELS[action], `missing audit label for ${action}`);
  }
  assert.equal(enumLabel(PAPER_AUDIT_ACTION_LABELS, 'POSITION_FORCE_DELETE', 'zh'), '强制删除持仓');
});

test('optionWithCode keeps the raw code visible in both languages', () => {
  assert.equal(optionWithCode(NETWORK_LABELS, 'MAINNET', 'zh'), '主网（MAINNET）');
  assert.equal(optionWithCode(NETWORK_LABELS, 'MAINNET', 'en'), 'MAINNET (Mainnet)');
  assert.equal(enumLabel(ASSET_CLASS_OPTION_LABELS, 'CRYPTO', 'zh'), 'CRYPTO（加密货币）');
  assert.equal(enumLabel(ASSET_CLASS_OPTION_LABELS, 'CN_STOCK', 'en'), 'CN_STOCK (A-Share)');
});

test('formatLocaleDateTime localizes ISO strings and falls back to the raw text', () => {
  const zh = formatLocaleDateTime('2026-01-02T03:04:05Z', 'zh');
  const en = formatLocaleDateTime('2026-01-02T03:04:05Z', 'en');
  assert.match(zh, /2026/);
  assert.match(en, /2026/);
  assert.equal(formatLocaleDateTime('not-a-date', 'zh'), 'not-a-date');
  assert.equal(formatLocaleDateTime(null, 'zh'), '—');
  assert.equal(formatLocaleDateTime(undefined, 'en'), '—');
});

test('alert status / channel / market labels are Chinese-first (需求 §16.7)', () => {
  // 状态：INBOX_ONLY 不再显示英文原码
  assert.equal(enumLabel(ALERT_STATUS_LABELS, 'INBOX_ONLY', 'zh'), '仅站内');
  assert.equal(enumLabel(ALERT_STATUS_LABELS, 'SENT', 'zh'), '已发送');
  assert.equal(enumLabel(ALERT_STATUS_LABELS, 'FAILED', 'en'), 'Send failed');
  // 渠道：覆盖存量五类，WECOM_GROUP 标注已下线
  for (const code of ['FEISHU_WEBHOOK', 'FEISHU_APP', 'WECOM_GROUP', 'EMAIL', 'SMS']) {
    assert.ok(ALERT_CHANNEL_KIND_LABELS[code], `missing channel label for ${code}`);
  }
  assert.ok(ALERT_CHANNEL_KIND_LABELS.WECOM_GROUP.zh.includes('已下线'));
  // 市场：中文模式下不出现 CN_STOCK / CRYPTO 原码
  assert.equal(enumLabel(ALERT_MARKET_LABELS, 'CN_STOCK', 'zh'), 'A 股');
  assert.equal(enumLabel(ALERT_MARKET_LABELS, 'CRYPTO', 'zh'), '加密货币');
});
