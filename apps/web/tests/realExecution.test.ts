import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  EXECUTION_CHANNEL_LABELS,
  EXECUTION_CONNECTION_REASON_LABELS,
  ORDER_REJECT_REASON_LABELS,
  REAL_ADMISSION_REASON_LABELS,
  REAL_DISARMED_NOTE_LABELS,
  SUBMIT_INTENT_STATE_LABELS,
  enumLabel,
} from '../src/shared/enumLabels.ts';
import {
  admissionCheckLabel,
  canConfirmRealEnable,
  connectionStatusReasonLabel,
  extractConnectionStatusReason,
  executionChannelBadgeText,
  executionChannelLabel,
  executionChannelOf,
  executionConnectionRejectCode,
  executionConnectionRejectLabel,
  filterExecutionConnections,
  isUsableExecutionConnection,
  realSubmitDisarmedNote,
  submitIntentStateLabel,
  submitIntentStateTone,
  tradeEnableFailureTitle,
} from '../src/features/trades/executionFormat.ts';

/**
 * 真实执行（Deepcoin USDT 永续）Web 纯函数契约（规格 §6 / §4.3）：
 * - 连接过滤：仅 DEEPCOIN + MAINNET + ACTIVE；其余给出原因码；
 * - 准入原因码标签覆盖 §4.3 全表，未知码回退原码；
 * - 执行通道徽标：LIVE + SHADOW 绝不出现「真实下单」；REAL + 未武装出现「本轮未开启真实下单」；
 * - 提交意图状态标签全覆盖，未知状态不写成成功 / 失败；
 * - 连接 statusReason 文案覆盖。
 */

const ALL_ADMISSION_CODES = [
  'REAL_SUBMIT_DISARMED',
  'TASK_NOT_REAL',
  'TASK_DISABLED',
  'TASK_ARCHIVED',
  'ROUTE_CONNECTION_MISSING',
  'ROUTE_CONNECTION_NOT_OWNED',
  'ROUTE_CONNECTION_ACCOUNT_MISMATCH',
  'ROUTE_CONNECTION_VENUE',
  'ROUTE_CONNECTION_NETWORK',
  'ROUTE_CONNECTION_NOT_ACTIVE',
  'ACCOUNT_FROZEN',
  'ACCOUNT_NOT_LIVE',
  'RISK_KILL_SWITCH',
  'RISK_COOLDOWN',
  'RISK_LIMIT_BREACH',
  'STRATEGY_MISMATCH',
  'SUBSCRIPTION_MISMATCH',
  'INSTRUMENT_NOT_MAPPED',
  'VENUE_READ_FAILED',
  'INSTRUMENT_SPEC_INVALID',
  'LEVERAGE_OUT_OF_RANGE',
  'LEVERAGE_MISMATCH',
  'ORDER_COMBO_UNSUPPORTED',
  'SIZE_BELOW_MIN',
  'SIZE_ABOVE_MAX',
  'PRICE_MISSING',
  'PRICE_STALE',
  'MARGIN_INSUFFICIENT',
  'BUCKET_BUDGET_EXCEEDED',
  'D3_TRADE_OCCUPIED',
  'UNKNOWN_ORDER_PENDING',
  'VENUE_POSITION_UNATTRIBUTED',
  'VENUE_ORDER_UNATTRIBUTED',
  'POSITION_NOT_OWNED',
  'VENUE_POSITION_INSUFFICIENT',
  // R22 O-4：短期授权 / 许可消费 / 引擎拒绝码
  'INTENT_MISSING',
  'INTENT_NOT_PENDING',
  'ADMISSION_CONTEXT_MISSING',
  'ADMISSION_ISSUE_BUSY',
  'ADMISSION_PERMIT_MISSING',
  'ADMISSION_PERMIT_INVALID',
  'ADMISSION_PERMIT_REVOKED',
  'ADMISSION_PERMIT_CONSUMED',
  'ADMISSION_PERMIT_EXPIRED',
  'ADMISSION_CONSUME_BUSY',
  'ADMISSION_CONSUME_UNAVAILABLE',
  'PERMIT_CONSUMED_NOT_SENT',
  'POSITION_ALLOCATION_CHANGED',
  'ORDERS_PER_DAY_CHANGED',
  // R23：提交阶段 / 人工处置码
  'SUBMIT_IN_FLIGHT',
  'SUBMIT_NOT_STARTED',
  'SUBMIT_UNCERTAIN_MANUAL_REVIEW',
  'MANUAL_REVIEW_NOT_SUBMITTED',
] as const;

const ALL_PERMIT_REASON_CODES = [
  'INTENT_MISSING',
  'INTENT_NOT_PENDING',
  'ADMISSION_CONTEXT_MISSING',
  'ADMISSION_ISSUE_BUSY',
  'ADMISSION_PERMIT_MISSING',
  'ADMISSION_PERMIT_INVALID',
  'ADMISSION_PERMIT_REVOKED',
  'ADMISSION_PERMIT_CONSUMED',
  'ADMISSION_PERMIT_EXPIRED',
  'ADMISSION_CONSUME_BUSY',
  'ADMISSION_CONSUME_UNAVAILABLE',
  'PERMIT_CONSUMED_NOT_SENT',
  'POSITION_ALLOCATION_CHANGED',
  'ORDERS_PER_DAY_CHANGED',
  'SUBMIT_IN_FLIGHT',
  'SUBMIT_NOT_STARTED',
  'SUBMIT_UNCERTAIN_MANUAL_REVIEW',
  'MANUAL_REVIEW_NOT_SUBMITTED',
] as const;

const ALL_ADMISSION_PASS_CODES = [
  'REAL_SUBMIT_ARMED',
  'TASK_REAL',
  'TASK_ENABLED',
  'TASK_NOT_ARCHIVED',
  'ROUTE_CONNECTION_OK',
  'ACCOUNT_NOT_FROZEN',
  'ACCOUNT_LIVE',
  'RISK_STATE_OK',
  'RISK_LIMITS_OK',
  'STRATEGY_OK',
  'SUBSCRIPTION_OK',
  'INSTRUMENT_MAPPED',
  'INSTRUMENT_SPEC_OK',
  'LEVERAGE_RANGE_OK',
  'LEVERAGE_OK',
  'ORDER_COMBO_OK',
  'SIZE_OK',
  'PRICE_OK',
  'MARGIN_OK',
  'BUCKET_BUDGET_OK',
  'D3_OK',
  'UNKNOWN_ORDERS_CLEAR',
  'VENUE_POSITIONS_OK',
  'VENUE_PENDING_ORDERS_OK',
  'POSITION_OWNED',
  'VENUE_POSITION_SUFFICIENT',
] as const;

const ALL_CONNECTION_REASON_CODES = [
  'INVALID_API_KEY',
  'INVALID_SECRET',
  'INVALID_PASSPHRASE',
  'KEY_ENV_MISMATCH',
  'PERMISSION_DENIED',
  'API_FROZEN',
  'TIMESTAMP_REJECTED',
  'IP_NOT_ALLOWED',
  'NETWORK_UNREACHABLE',
  'VENUE_NETWORK_UNSUPPORTED',
  'CREDENTIALS_INCOMPLETE',
  'VENUE_REJECTED',
] as const;

const ALL_INTENT_STATES = [
  'PENDING',
  'SENDING',
  'UNKNOWN',
  'MANUAL_REVIEW',
  'OPEN',
  'PARTIAL',
  'FILLED',
  'CANCELED',
  'REJECTED',
  'CANCEL_PENDING',
  'CANCEL_SENDING',
  'BOOKING_HELD',
] as const;

test('connection filter keeps only DEEPCOIN + MAINNET + ACTIVE and explains the rest', () => {
  const connections = [
    { publicId: 'ok', venue: 'DEEPCOIN', network: 'MAINNET', status: 'ACTIVE' },
    { publicId: 'testnet', venue: 'DEEPCOIN', network: 'TESTNET', status: 'ACTIVE' },
    { publicId: 'pending', venue: 'DEEPCOIN', network: 'MAINNET', status: 'PENDING' },
    { publicId: 'invalid', venue: 'DEEPCOIN', network: 'MAINNET', status: 'INVALID' },
    { publicId: 'binance', venue: 'BINANCE', network: 'MAINNET', status: 'ACTIVE' },
    { publicId: 'okx', venue: 'OKX', network: 'MAINNET', status: 'ACTIVE' },
  ];
  assert.deepEqual(
    filterExecutionConnections(connections).map((c) => c.publicId),
    ['ok'],
  );
  assert.equal(isUsableExecutionConnection(connections[0]), true);
  assert.equal(isUsableExecutionConnection(connections[1]), false);

  assert.equal(executionConnectionRejectCode(connections[0]), null);
  assert.equal(executionConnectionRejectCode(connections[1]), 'ROUTE_CONNECTION_NETWORK');
  assert.equal(executionConnectionRejectCode(connections[2]), 'ROUTE_CONNECTION_NOT_ACTIVE');
  assert.equal(executionConnectionRejectCode(connections[3]), 'ROUTE_CONNECTION_NOT_ACTIVE');
  assert.equal(executionConnectionRejectCode(connections[4]), 'ROUTE_CONNECTION_VENUE');

  assert.equal(executionConnectionRejectLabel(connections[1], 'zh'), '执行连接不是主网');
  assert.equal(executionConnectionRejectLabel(connections[2], 'zh'), '执行连接未生效');
  assert.equal(executionConnectionRejectLabel(connections[4], 'zh'), '执行连接不是 Deepcoin');
  assert.equal(executionConnectionRejectLabel(connections[0], 'zh'), null);
});

test('REAL_ADMISSION_REASON_LABELS covers every §4.3 code with Chinese text and falls back raw', () => {
  for (const code of ALL_ADMISSION_CODES) {
    const entry = REAL_ADMISSION_REASON_LABELS[code];
    assert.ok(entry, `missing label for ${code}`);
    assert.ok(entry.zh.trim().length > 0, `empty zh for ${code}`);
    assert.ok(entry.en.trim().length > 0, `empty en for ${code}`);
    assert.notEqual(entry.zh, code, `${code} should have Chinese label`);
    assert.equal(admissionCheckLabel(code, 'zh'), entry.zh);
  }
  // 未知码回退原码
  assert.equal(enumLabel(REAL_ADMISSION_REASON_LABELS, 'SOME_NEW_CODE', 'zh'), 'SOME_NEW_CODE');
  assert.equal(admissionCheckLabel('SOME_NEW_CODE', 'zh'), 'SOME_NEW_CODE');
  assert.equal(tradeEnableFailureTitle('SOME_NEW_CODE', 'zh'), 'SOME_NEW_CODE');
  // 既有开启失败码仍可用
  assert.equal(tradeEnableFailureTitle('ACCOUNT_FROZEN', 'zh'), '账户已冻结');
  // 准入码优先于开启失败码（两者交集如 ACCOUNT_FROZEN 文案以准入表为准，二者同义）
  assert.equal(tradeEnableFailureTitle('REAL_SUBMIT_DISARMED', 'zh'), '本轮未开启真实下单');
});

test('ORDER_REJECT_REASON_LABELS maps every permit / reject code including ADMISSION_DENIED prefix', () => {
  for (const code of ALL_PERMIT_REASON_CODES) {
    const entry = ORDER_REJECT_REASON_LABELS[code];
    assert.ok(entry, `missing order reject label for ${code}`);
    assert.ok(entry.zh.trim().length > 0, `empty zh for ${code}`);
    assert.ok(entry.en.trim().length > 0, `empty en for ${code}`);
    assert.notEqual(entry.zh, code, `${code} should have Chinese label`);
    assert.equal(enumLabel(ORDER_REJECT_REASON_LABELS, code, 'zh'), entry.zh);
    assert.equal(enumLabel(ORDER_REJECT_REASON_LABELS, code, 'en'), entry.en);
    const denied = `ADMISSION_DENIED:${code}`;
    assert.equal(enumLabel(ORDER_REJECT_REASON_LABELS, denied, 'zh'), entry.zh);
    assert.equal(enumLabel(ORDER_REJECT_REASON_LABELS, denied, 'en'), entry.en);
  }
  assert.equal(enumLabel(ORDER_REJECT_REASON_LABELS, 'ADMISSION_PERMIT_EXPIRED', 'zh'), '短期授权已过期，请重新发起');
  assert.equal(
    enumLabel(ORDER_REJECT_REASON_LABELS, 'ADMISSION_DENIED:INTENT_NOT_PENDING', 'zh'),
    '提交意图状态不是待提交',
  );
  assert.equal(enumLabel(ORDER_REJECT_REASON_LABELS, 'ADMISSION_CONSUME_UNAVAILABLE', 'zh'), '短期授权服务暂不可用');
  assert.equal(enumLabel(ORDER_REJECT_REASON_LABELS, 'PERMIT_CONSUMED_NOT_SENT', 'zh'), '授权已消费但订单未发送');
  assert.equal(enumLabel(ORDER_REJECT_REASON_LABELS, 'SUBMIT_IN_FLIGHT', 'zh'), '正在确认外部提交结果');
  assert.equal(enumLabel(ORDER_REJECT_REASON_LABELS, 'SUBMIT_IN_FLIGHT', 'en'), 'Submit in flight');
  assert.equal(enumLabel(ORDER_REJECT_REASON_LABELS, 'SUBMIT_NOT_STARTED', 'zh'), '未开始外部提交，已本地拒绝');
  assert.equal(
    enumLabel(ORDER_REJECT_REASON_LABELS, 'SUBMIT_UNCERTAIN_MANUAL_REVIEW', 'zh'),
    '提交结果不明，转人工处置',
  );
  assert.equal(enumLabel(ORDER_REJECT_REASON_LABELS, 'MANUAL_REVIEW_NOT_SUBMITTED', 'zh'), '人工确认未提交');
});

test('REAL_ADMISSION_REASON_LABELS maps every backend pass code in zh and en', () => {
  for (const code of ALL_ADMISSION_PASS_CODES) {
    const entry = REAL_ADMISSION_REASON_LABELS[code];
    assert.ok(entry, `missing pass label for ${code}`);
    assert.ok(entry.zh.trim().length > 0, `empty zh for ${code}`);
    assert.ok(entry.en.trim().length > 0, `empty en for ${code}`);
    assert.notEqual(entry.zh, code, `${code} should have Chinese label`);
    assert.equal(admissionCheckLabel(code, 'zh'), entry.zh);
    assert.equal(admissionCheckLabel(code, 'en'), entry.en);
  }
  // 既有失败码文案保持不变
  assert.equal(admissionCheckLabel('REAL_SUBMIT_DISARMED', 'zh'), '本轮未开启真实下单');
  assert.equal(admissionCheckLabel('D3_TRADE_OCCUPIED', 'en'), 'Another trade occupies the instrument');
});

function eligibilityWithAllowed(allowed: boolean) {
  return {
    executionChannel: 'REAL',
    realSubmitArmed: true,
    allowed,
    connection: null,
    checks: [],
    blockedCodes: allowed ? [] : ['SOME_CODE'],
  };
}

test('canConfirmRealEnable requires ack and gates REAL on loaded allowed eligibility', () => {
  const allowed = eligibilityWithAllowed(true);
  const blocked = eligibilityWithAllowed(false);

  // 未勾选风险声明：任何情况都不可确认
  for (const isReal of [false, true]) {
    for (const eligibility of [null, allowed, blocked]) {
      for (const loading of [false, true]) {
        for (const error of [false, true]) {
          assert.equal(
            canConfirmRealEnable({ ack: false, isReal, eligibility, loading, error }),
            false,
            `ack=false must be disabled (isReal=${isReal}, loading=${loading}, error=${error})`,
          );
        }
      }
    }
  }

  // 非 REAL（影子）：勾选后即可确认，不受资格加载影响
  assert.equal(
    canConfirmRealEnable({ ack: true, isReal: false, eligibility: null, loading: true, error: true }),
    true,
  );

  // REAL：loading / error / null / allowed=false 都不可确认
  assert.equal(
    canConfirmRealEnable({ ack: true, isReal: true, eligibility: allowed, loading: true, error: false }),
    false,
  );
  assert.equal(
    canConfirmRealEnable({ ack: true, isReal: true, eligibility: allowed, loading: false, error: true }),
    false,
  );
  assert.equal(
    canConfirmRealEnable({ ack: true, isReal: true, eligibility: null, loading: false, error: false }),
    false,
  );
  assert.equal(
    canConfirmRealEnable({ ack: true, isReal: true, eligibility: blocked, loading: false, error: false }),
    false,
  );
  // REAL：勾选 + 加载完成 + 无错误 + allowed=true 才可确认
  assert.equal(
    canConfirmRealEnable({ ack: true, isReal: true, eligibility: allowed, loading: false, error: false }),
    true,
  );
});

test('execution channel badge: LIVE+SHADOW is shadow and never claims real orders', () => {
  // 字段为空 / null / SHADOW 一律影子，与账户是不是 LIVE 无关
  assert.equal(executionChannelOf(null), 'SHADOW');
  assert.equal(executionChannelOf(undefined), 'SHADOW');
  assert.equal(executionChannelOf('SHADOW'), 'SHADOW');
  assert.equal(executionChannelOf('REAL'), 'REAL');
  assert.equal(executionChannelOf('WEIRD'), 'SHADOW');

  assert.equal(executionChannelLabel(null, 'zh'), '影子');
  assert.equal(executionChannelLabel('SHADOW', 'zh'), '影子');
  assert.equal(executionChannelLabel('SHADOW', 'en'), 'Shadow');
  assert.equal(executionChannelLabel('REAL', 'zh'), '真实执行 · Deepcoin 永续');

  const liveShadow = { accountMode: 'LIVE', executionChannel: 'SHADOW', realSubmitArmed: false };
  const shadowText = executionChannelBadgeText(liveShadow, 'zh');
  assert.equal(shadowText, '影子');
  assert.ok(!shadowText.includes('真实下单'), 'LIVE+SHADOW must not mention 真实下单');

  const missingChannel = executionChannelBadgeText({ accountMode: 'LIVE' }, 'zh');
  assert.equal(missingChannel, '影子');
  assert.ok(!missingChannel.includes('真实下单'));

  // 只有 REAL 才显示真实执行；总开关关闭时必须出现「本轮未开启真实下单」
  assert.equal(executionChannelBadgeText({ executionChannel: 'REAL', realSubmitArmed: true }, 'zh'), '真实执行 · Deepcoin 永续');
  const realDisarmed = executionChannelBadgeText(
    { accountMode: 'LIVE', executionChannel: 'REAL', realSubmitArmed: false },
    'zh',
  );
  assert.ok(realDisarmed.includes('真实执行 · Deepcoin 永续'));
  assert.ok(realDisarmed.includes('本轮未开启真实下单'));
  assert.equal(realSubmitDisarmedNote(false, 'zh'), '本轮未开启真实下单');
  assert.equal(realSubmitDisarmedNote(true, 'zh'), null);
  assert.equal(realSubmitDisarmedNote(undefined, 'zh'), null);
  assert.equal(enumLabel(REAL_DISARMED_NOTE_LABELS, 'DISARMED', 'zh'), '本轮未开启真实下单');
  assert.ok(EXECUTION_CHANNEL_LABELS.SHADOW.zh === '影子');
  assert.ok(EXECUTION_CHANNEL_LABELS.REAL.zh.includes('Deepcoin 永续'));
});

test('submit intent state labels cover all states honestly; unknown never maps to success/failure', () => {
  for (const state of ALL_INTENT_STATES) {
    const entry = SUBMIT_INTENT_STATE_LABELS[state];
    assert.ok(entry, `missing intent state label for ${state}`);
    assert.ok(entry.zh.trim().length > 0);
    assert.ok(entry.en.trim().length > 0);
    assert.equal(submitIntentStateLabel(state, 'zh'), entry.zh);
  }
  assert.equal(submitIntentStateLabel('PENDING', 'zh'), '待提交');
  assert.equal(submitIntentStateLabel('SENDING', 'zh'), '待核对');
  assert.equal(submitIntentStateLabel('UNKNOWN', 'zh'), '待核对');
  assert.equal(submitIntentStateLabel('OPEN', 'zh'), '已受理未成交');
  assert.equal(submitIntentStateLabel('PARTIAL', 'zh'), '部分成交');
  assert.equal(submitIntentStateLabel('FILLED', 'zh'), '全部成交');
  assert.equal(submitIntentStateLabel('CANCELED', 'zh'), '已撤单');
  assert.equal(submitIntentStateLabel('REJECTED', 'zh'), '已拒绝');
  assert.equal(submitIntentStateLabel('CANCEL_PENDING', 'zh'), '撤单处理中');
  assert.equal(submitIntentStateLabel('CANCEL_SENDING', 'zh'), '撤单处理中');
  assert.equal(submitIntentStateLabel('BOOKING_HELD', 'zh'), '入账暂停，待人工处理');
  assert.equal(submitIntentStateLabel('MANUAL_REVIEW', 'zh'), '待人工处置');
  assert.equal(submitIntentStateLabel('MANUAL_REVIEW', 'en'), 'Manual review required');

  // 未知状态：保留原码、不写成成功或失败
  const unknown = submitIntentStateLabel('NEW_WEIRD_STATE', 'zh');
  assert.ok(unknown.includes('NEW_WEIRD_STATE'));
  assert.ok(!/成功|失败/.test(unknown));
  assert.ok(!['全部成交', '已拒绝', '已撤单'].includes(unknown));
  assert.equal(submitIntentStateLabel('NEW_WEIRD_STATE', 'en'), 'Unknown state (NEW_WEIRD_STATE)');
  assert.equal(submitIntentStateLabel(null, 'zh'), '—');

  assert.equal(submitIntentStateTone('FILLED'), 'success');
  assert.equal(submitIntentStateTone('REJECTED'), 'danger');
  assert.equal(submitIntentStateTone('BOOKING_HELD'), 'danger');
  assert.equal(submitIntentStateTone('MANUAL_REVIEW'), 'danger');
  assert.equal(submitIntentStateTone('SENDING'), 'warn');
  assert.equal(submitIntentStateTone('UNKNOWN'), 'warn');
  assert.equal(submitIntentStateTone('CANCEL_PENDING'), 'warn');
  assert.equal(submitIntentStateTone('NEW_WEIRD_STATE'), 'neutral');
});

test('connection statusReason labels cover every Deepcoin failure code and fall back raw', () => {
  for (const code of ALL_CONNECTION_REASON_CODES) {
    const entry = EXECUTION_CONNECTION_REASON_LABELS[code];
    assert.ok(entry, `missing statusReason label for ${code}`);
    assert.ok(entry.zh.trim().length > 0, `empty zh for ${code}`);
    assert.ok(entry.en.trim().length > 0, `empty en for ${code}`);
    assert.notEqual(entry.zh, code, `${code} should have Chinese label`);
    assert.equal(connectionStatusReasonLabel(code, 'zh'), entry.zh);
  }
  assert.equal(connectionStatusReasonLabel('UNKNOWN_REASON', 'zh'), 'UNKNOWN_REASON');
  assert.equal(connectionStatusReasonLabel(null, 'zh'), '');
  assert.equal(connectionStatusReasonLabel(undefined, 'zh'), '');
});

test('extractConnectionStatusReason parses fallback authError prefixes safely', () => {
  assert.equal(extractConnectionStatusReason('INVALID_API_KEY', null), 'INVALID_API_KEY');
  assert.equal(extractConnectionStatusReason(null, 'INVALID_SECRET: bad secret'), 'INVALID_SECRET');
  assert.equal(
    extractConnectionStatusReason(undefined, 'NETWORK_UNREACHABLE: connect timed out'),
    'NETWORK_UNREACHABLE',
  );
  assert.equal(extractConnectionStatusReason(null, 'CREDENTIALS_INCOMPLETE'), 'CREDENTIALS_INCOMPLETE');
  assert.equal(extractConnectionStatusReason(null, 'some free text'), null);
  assert.equal(extractConnectionStatusReason(null, null), null);
});
