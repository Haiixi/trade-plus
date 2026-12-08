import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { enumLabel } from '../src/shared/enumLabels.ts';
import {
  SHADOW_CLOSE_REASON_LABELS,
  SHADOW_PERIOD_LABELS,
  SHADOW_REASON_LABELS,
  SHADOW_SIDE_LABELS,
  SHADOW_STATUS_LABELS,
} from '../src/features/position/shadowLabels.ts';
import {
  collectExecutingBookStrategyIds,
  formatReturnPct,
  formatSignedAmount,
  formatWinRate,
  pnlTone,
  shadowTotalPages,
  truncateReasonDetail,
} from '../src/features/position/shadowFormat.ts';

/**
 * 影子订单前端契约（需求 §15.3 Q7 / D6 / D7）：
 * - 标签映射每个原因 / 状态 / 平仓原因 zh、en 非空；未知值回退原码；
 * - 汇总格式化：胜率 0–1 小数 → 百分数，null → 「—」；盈亏正负号与颜色语义；
 * - R2 反向冲突：已启用执行组合里的策略集合（未启用执行的不计入）。
 */

const I18N_PATH = fileURLToPath(new URL('../src/shared/i18n.tsx', import.meta.url));

/** 本轮新增到 DICT 的键（双语非空校验，i18n.tsx 是 TSX 无法在 node:test 里 import，读源码校验）。 */
const NEW_DICT_KEYS = [
  'shadow_title',
  'shadow_subtitle',
  'shadow_summary_open',
  'shadow_summary_closed',
  'shadow_summary_wins',
  'shadow_summary_losses',
  'shadow_summary_win_rate',
  'shadow_summary_total_pnl',
  'shadow_summary_avg_return',
  'shadow_filter_all',
  'shadow_filter_open',
  'shadow_filter_closed',
  'shadow_filter_replaced',
  'shadow_col_time',
  'shadow_col_instrument',
  'shadow_col_period',
  'shadow_col_side',
  'shadow_col_entry',
  'shadow_col_stop',
  'shadow_col_target',
  'shadow_col_qty',
  'shadow_col_reason',
  'shadow_col_status',
  'shadow_col_close_reason',
  'shadow_col_pnl',
  'shadow_col_return',
  'shadow_empty',
  'shadow_refresh',
  'shadow_prev_page',
  'shadow_next_page',
  'shadow_loading',
  'shadow_page_info',
  'plan_origin_signal',
  'plan_origin_signal_title',
  'subs_r2_title',
  'subs_r2_body',
  'subs_conflict_title',
  'subs_qty_label',
  'subs_qty_hint',
];

// ---- 标签映射 ----

for (const [name, map] of Object.entries({
  SHADOW_REASON_LABELS,
  SHADOW_STATUS_LABELS,
  SHADOW_CLOSE_REASON_LABELS,
  SHADOW_SIDE_LABELS,
  SHADOW_PERIOD_LABELS,
})) {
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

test('shadow reason labels cover all five backend reasons', () => {
  for (const code of ['MANUAL', 'LIVE_NOT_SUPPORTED', 'AUTO_REJECTED', 'POSITION_PERIOD', 'PLAN_REJECTED']) {
    assert.ok(SHADOW_REASON_LABELS[code], `missing reason label for ${code}`);
  }
  assert.equal(enumLabel(SHADOW_REASON_LABELS, 'MANUAL', 'zh'), '等待人工确认');
  assert.equal(enumLabel(SHADOW_REASON_LABELS, 'PLAN_REJECTED', 'en'), 'Plan calculation rejected');
  // 未知值回退原码
  assert.equal(enumLabel(SHADOW_REASON_LABELS, 'SOMETHING_NEW', 'zh'), 'SOMETHING_NEW');
});

test('shadow status / close-reason labels resolve and fall back to raw codes', () => {
  assert.equal(enumLabel(SHADOW_STATUS_LABELS, 'OPEN', 'zh'), '持有中');
  // REPLACED 不再带「（计划已执行）」后缀：含义由平仓原因列 PLAN_EXECUTED 表达，避免同义重复
  assert.equal(enumLabel(SHADOW_STATUS_LABELS, 'REPLACED', 'zh'), '已替换');
  assert.equal(enumLabel(SHADOW_STATUS_LABELS, 'REPLACED', 'en'), 'Replaced');
  assert.equal(enumLabel(SHADOW_STATUS_LABELS, 'FUTURE_CODE', 'en'), 'FUTURE_CODE');
  assert.equal(enumLabel(SHADOW_CLOSE_REASON_LABELS, 'STOP', 'zh'), '止损');
  assert.equal(enumLabel(SHADOW_CLOSE_REASON_LABELS, 'PLAN_EXECUTED', 'en'), 'Plan executed');
  assert.equal(enumLabel(SHADOW_CLOSE_REASON_LABELS, null, 'zh'), '');
});

test('shadow period tier labels match the PositionPage tier wording and fall back to raw codes', () => {
  // 四档 zh 用词与仓位风控页下拉（PositionPage PERIODS）一致
  assert.equal(enumLabel(SHADOW_PERIOD_LABELS, 'SCALP', 'zh'), '剥头皮');
  assert.equal(enumLabel(SHADOW_PERIOD_LABELS, 'INTRADAY', 'zh'), '短线');
  assert.equal(enumLabel(SHADOW_PERIOD_LABELS, 'SWING', 'zh'), '波段');
  assert.equal(enumLabel(SHADOW_PERIOD_LABELS, 'POSITION', 'zh'), '长线');
  assert.equal(enumLabel(SHADOW_PERIOD_LABELS, 'INTRADAY', 'en'), 'Intraday');
  assert.equal(enumLabel(SHADOW_PERIOD_LABELS, 'SCALP', 'en'), 'Scalp');
  assert.equal(enumLabel(SHADOW_PERIOD_LABELS, 'SWING', 'en'), 'Swing');
  assert.equal(enumLabel(SHADOW_PERIOD_LABELS, 'POSITION', 'en'), 'Position');
  assert.equal(enumLabel(SHADOW_PERIOD_LABELS, 'FUTURE_TIER', 'zh'), 'FUTURE_TIER');
  assert.equal(enumLabel(SHADOW_PERIOD_LABELS, null, 'en'), '');
});

// ---- 汇总格式化 ----

test('formatWinRate converts 0-1 decimals to percent and falls back to dash', () => {
  assert.equal(formatWinRate('0.5'), '50%');
  assert.equal(formatWinRate('1'), '100%');
  assert.equal(formatWinRate('0'), '0%');
  assert.equal(formatWinRate('0.333'), '33.3%');
  assert.equal(formatWinRate(null), '—');
  assert.equal(formatWinRate(undefined), '—');
  assert.equal(formatWinRate(''), '—');
  assert.equal(formatWinRate('not-a-number'), '—');
});

test('formatSignedAmount keeps sign semantics: plus for gains, minus for losses, dash for null', () => {
  assert.equal(formatSignedAmount(null), '—');
  assert.equal(formatSignedAmount(''), '—');
  assert.equal(formatSignedAmount('50'), '+50');
  assert.equal(formatSignedAmount('-12.5'), '-12.5');
  assert.equal(formatSignedAmount('0'), '0');
});

test('formatReturnPct shows dash for null and appends percent', () => {
  assert.equal(formatReturnPct(null), '—');
  assert.equal(formatReturnPct(undefined), '—');
  assert.equal(formatReturnPct('5'), '+5%');
  assert.equal(formatReturnPct('-3.2'), '-3.2%');
  assert.equal(formatReturnPct('0'), '0%');
});

test('pnlTone maps sign to win / loss / flat color semantics', () => {
  assert.equal(pnlTone('50'), 'win');
  assert.equal(pnlTone('-12.5'), 'loss');
  assert.equal(pnlTone('0'), 'flat');
  assert.equal(pnlTone(null), 'flat');
  assert.equal(pnlTone(''), 'flat');
  assert.equal(pnlTone('abc'), 'flat');
});

test('truncateReasonDetail truncates to 60 chars with ellipsis and returns null for empty', () => {
  assert.equal(truncateReasonDetail(null), null);
  assert.equal(truncateReasonDetail(''), null);
  assert.equal(truncateReasonDetail('   '), null);
  const short = '余额不足';
  assert.equal(truncateReasonDetail(short), short);
  const long = 'a'.repeat(61);
  const cut = truncateReasonDetail(long);
  assert.ok(cut);
  assert.equal(cut.length, 61); // 60 字符 + 省略号
  assert.ok(cut.endsWith('…'));
  assert.equal(truncateReasonDetail(long, 10).length, 11);
});

// ---- R2 反向冲突：已启用执行组合里的策略集合 ----

type BookLike = Parameters<typeof collectExecutingBookStrategyIds>[0][number];

function book(executionEnabled: boolean, members: string[]): BookLike {
  return {
    executionEnabled,
    members: members.map((strategyPublicId) => ({
      strategyPublicId,
      name: null,
      sortOrder: 0,
      weight: '1',
    })),
  };
}

test('collectExecutingBookStrategyIds only includes members of execution-enabled books', () => {
  const ids = collectExecutingBookStrategyIds([
    book(true, ['strat-a', 'strat-b']),
    book(false, ['strat-c']),
    book(true, []),
  ]);
  assert.ok(ids.has('strat-a'));
  assert.ok(ids.has('strat-b'));
  assert.ok(!ids.has('strat-c'), 'disabled book members must not be included');
  assert.equal(ids.size, 2);
});

test('collectExecutingBookStrategyIds handles empty and malformed input', () => {
  assert.equal(collectExecutingBookStrategyIds([]).size, 0);
  assert.equal(collectExecutingBookStrategyIds([book(true, [])]).size, 0);
});

// ---- 分页 ----

test('shadowTotalPages computes page count with a minimum of one', () => {
  assert.equal(shadowTotalPages(0, 20), 1);
  assert.equal(shadowTotalPages(1, 20), 1);
  assert.equal(shadowTotalPages(21, 20), 2);
  assert.equal(shadowTotalPages(40, 20), 2);
  assert.equal(shadowTotalPages(41, 20), 3);
  assert.equal(shadowTotalPages(5, 0), 1); // 防御：size 非法
});

// ---- DICT 新键双语非空（读 i18n.tsx 源码校验） ----

test('new DICT keys (shadow_ / plan_origin_signal* / subs_r2_*) are bilingual and non-empty', () => {
  const source = readFileSync(I18N_PATH, 'utf8');
  const start = source.indexOf('export const DICT = {');
  const end = source.indexOf('} as const;', start);
  assert.ok(start > 0 && end > start, 'DICT block found');
  const block = source.slice(start, end);
  for (const key of NEW_DICT_KEYS) {
    const re = new RegExp(
      `${key}:\\s*\\{\\s*zh:\\s*'((?:[^'\\\\]|\\\\.)*)'\\s*,\\s*en:\\s*'((?:[^'\\\\]|\\\\.)*)'\\s*,?\\s*\\}`,
    );
    const match = block.match(re);
    assert.ok(match, `DICT key ${key} not found in zh/en shape`);
    assert.ok(match[1].trim().length > 0, `DICT.${key}.zh empty`);
    assert.ok(match[2].trim().length > 0, `DICT.${key}.en empty`);
  }
});
