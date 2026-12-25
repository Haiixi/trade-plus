import assert from 'node:assert/strict';
import test from 'node:test';

import { enumLabel, RISK_CHECK_LABELS } from '../src/shared/enumLabels.ts';
import { loadDict, renderItem, type ZoneDict } from './helpers/zoneI18n.ts';
import {
  checkTitleKey,
  explainSeedPricing,
  explainSizing,
  explainZoneResult,
  formatAmount,
  formatPctText,
  formatRatio,
  humanizeDetail,
  formatPrice,
  isCnStockInstrument,
  qtyUnit,
  zoneTitleRr,
  renderTemplate,
  trimNumber,
  type ExplainItem,
  type ZoneResultExplanation,
  type ZoneExplainLabels,
} from '../src/features/markets/positionZoneExplain.ts';
import {
  derivePositionZoneSeeds,
  type PositionZoneSeed,
} from '../src/features/markets/positionZone.ts';
import type {
  CalculationResult,
  CheckView,
  VerdictAdjustment,
} from '../src/features/position/types.ts';

/**
 * 「策略仓位」人话解释（需求 §16.3 计算详情 + §16.5 结果解释）的契约测试：
 * - 每个场景渲染出的中文文本不得包含检查代码（LIQ_BUFFER 等）与后端字段名；
 * - 每个数字都能对应一条公式与输入；拦截规则映射为一句人话；
 * - 后端没有 verdict.adjustments 时降级为 suggestions 文本。
 * i18n.tsx 是 TSX，node --test 不能直接 import：经 helpers/zoneI18n 从源码求值出真实词典。
 */

const dict: ZoneDict = loadDict();
const zh = (item: { key?: string; params?: Record<string, string | number>; text?: string }): string =>
  renderItem(dict, item, 'zh');
// 解释模块的 t 桩：与组件一致查 DICT
const t = (key: string): string => dict[key]?.zh ?? key;
const LABELS: ZoneExplainLabels = { sideLong: '做多', sideShort: '做空', tierLabel: '剥头皮' };

// 检查代码（SCALP 单词不算：需带下划线段）与后端字段名
const CODE_RE = /\b[A-Z]{2,}(_[A-Z0-9]+)+\b/;
const FIELD_RE = new RegExp(
  `\\b(${[
    'riskPct',
    'marginUsagePct',
    'theoreticalQty',
    'stopPct',
    'uCapPct',
    'expectedLoss',
    'expectedProfit',
    'stopDistance',
    'riskBudget',
    'convergeReason',
    'verdict',
    'computed',
  ].join('|')})\\b`,
);

function assertClean(text: string, label: string): void {
  assert.doesNotMatch(text, CODE_RE, `${label} 含检查代码`);
  assert.doesNotMatch(text, FIELD_RE, `${label} 含后端字段名`);
}

/** 渲染整份结果解释（headline + conditions + adjustments + suggestions）。 */
function renderAll(ex: ZoneResultExplanation): string {
  const parts = [zh(ex.headline)];
  for (const cond of ex.conditions) parts.push(zh(cond));
  for (const adj of ex.adjustments) parts.push(zh(adj));
  for (const s of ex.suggestions) parts.push(s);
  return parts.join('\n');
}

// ---- 夹具 ----

function handSeed(overrides: Partial<PositionZoneSeed> = {}): PositionZoneSeed {
  return {
    direction: 'LONG',
    entry: 100,
    stop: 92,
    target: 120,
    anchorTime: '2026-12-06T20:30:00Z',
    signalId: 'e1',
    signalName: '超级趋势特殊形态策略',
    studyId: 's0',
    derivation: {
      entry: { kind: 'signalClose' },
      stop: { kind: 'orderBlock', scope: 'own', top: 95, bottom: 92 },
      target: { kind: 'minRr', minRr: 2.5 },
    },
    ...overrides,
  };
}

function check(code: string, blocking: boolean, detail: string): CheckView {
  return { code, pass: false, blocking, detail };
}

function fakeResult(opts: {
  instrumentId?: string;
  equity?: string;
  allowed?: boolean;
  checks?: CheckView[];
  suggestions?: string[];
  adjustments?: VerdictAdjustment[];
  converged?: boolean;
  convergeReason?: string | null;
  rr?: string | null;
  side?: 'LONG' | 'SHORT';
  entry?: string;
  stop?: string;
  target?: string;
  computed?: Partial<CalculationResult['computed']>;
} = {}): CalculationResult {
  return {
    input: {
      // 加密标的：措辞沿用「手数」（M2 的 CN 分支由下方专项用例覆盖）
      instrumentId: opts.instrumentId ?? 'BINANCE:SWAP:ETH-USDT',
      equity: opts.equity ?? '10000',
      leverage: 2,
      riskLevel: 'MEDIUM',
      period: 'INTRADAY',
      side: opts.side ?? 'LONG',
      stopMode: 'PRICE',
      entry: opts.entry ?? '100',
      stop: opts.stop ?? '98',
      target: opts.target ?? '105',
      zoneTop: null,
      zoneBottom: null,
      buffer: '0',
    },
    computed: {
      riskBudget: '100.00',
      riskPct: '1.00',
      stopDistance: '2.00',
      stopPct: '2.00',
      theoreticalQty: '50.00000000',
      qty: '50.00000000',
      notional: '5000.00',
      margin: '2500.00',
      marginUsagePct: '25.00',
      exposureMultiple: '0.50',
      uCapPct: '50.00',
      xCap: '5000.00',
      rr: opts.rr !== undefined ? opts.rr : '2.50',
      fees: '5.00',
      expectedProfit: '250.00',
      expectedLoss: '100.00',
      converged: opts.converged ?? false,
      convergeReason: opts.convergeReason ?? null,
      ...opts.computed,
    },
    verdict: {
      allowed: opts.allowed ?? true,
      checks: opts.checks ?? [],
      suggestions: opts.suggestions ?? [],
      adjustments: opts.adjustments,
    },
  };
}

// ---- 数字格式化助手 ----

test('formatters trim zeros, group thousands and keep percentages readable', () => {
  assert.equal(trimNumber('200.000000'), '200');
  assert.equal(trimNumber('6.1700'), '6.17');
  assert.equal(trimNumber(100), '100');
  assert.equal(trimNumber(null), '—');
  assert.equal(trimNumber('abc'), '—');
  assert.equal(formatAmount(10000), '10,000');
  assert.equal(formatAmount('1234.5'), '1,234.5');
  assert.equal(formatAmount('250.00'), '250');
  assert.equal(formatAmount(-12.25), '-12.25');
  assert.equal(formatPctText('1.00'), '1%');
  assert.equal(formatPctText(40.5), '40.5%');
  // M9：盈亏比按显示精度 4 位小数再去尾零（与后端返回一致）
  assert.equal(formatRatio(2.5), '2.5');
  assert.equal(formatRatio('2.5035'), '2.5035');
  assert.equal(formatRatio('2.50'), '2.5');
  assert.equal(formatRatio(2), '2');
  assert.equal(formatRatio(null), '—');
});

test('renderTemplate fills DICT placeholders the same way as the page tf', () => {
  assert.equal(renderTemplate('入场 {a} + {b} = {c}', { a: 1, b: 2, c: 3 }), '入场 1 + 2 = 3');
  assert.equal(renderTemplate('无占位符'), '无占位符');
});

// ---- §16.3 点位定价解释 ----

test('explainSeedPricing renders entry/stop/target sentences with formatted numbers', () => {
  const pricing = explainSeedPricing(handSeed(), LABELS);
  const entryText = zh(pricing.entry);
  assert.match(entryText, /信号出现那根 K 线（12-06 20:30）/);
  assert.match(entryText, /收盘价 100/);
  assertClean(entryText, 'entry');
  const stopText = zh(pricing.stop);
  assert.match(stopText, /做多订单块的下沿 92/);
  assert.match(stopText, /策略自己给出的结构位/);
  assertClean(stopText, 'stop');
  const targetText = zh(pricing.target);
  // 修复 F3：做多公式「入场价 + 止损距离 × …」
  assert.match(targetText, /止盈 = 入场价 100 \+ 止损距离 8 × 2.5（「剥头皮」周期的最小盈亏比）= 120/);
  assertClean(targetText, 'target');
});

test('explainSeedPricing flips the formulas for SHORT (F3)', () => {
  // 做空：止盈 = 入场价 − 止损距离 × 最小盈亏比
  const pricing = explainSeedPricing(
    handSeed({
      direction: 'SHORT',
      entry: 100,
      stop: 105,
      target: 90,
      derivation: {
        entry: { kind: 'signalClose' },
        stop: { kind: 'orderBlock', scope: 'own', top: 105, bottom: 102 },
        target: { kind: 'minRr', minRr: 2.5 },
      },
    }),
    LABELS,
  );
  const targetText = zh(pricing.target);
  assert.match(targetText, /止盈 = 入场价 100 − 止损距离 5 × 2.5（「剥头皮」周期的最小盈亏比）= 90/);
  assert.doesNotMatch(targetText, /入场价 100 \+ 止损距离/);
  assertClean(targetText, 'target-short');
  // 做空 ATR 回退：入场价 + 波动
  const atr = explainSeedPricing(
    handSeed({
      direction: 'SHORT',
      derivation: { entry: { kind: 'signalClose' }, stop: { kind: 'atr', atr: 8.85 }, target: { kind: 'minRr', minRr: 2.5 } },
    }),
  );
  const atrText = zh(atr.stop);
  assert.match(atrText, /入场价 100 \+ 波动 8.85，止损定在 92/);
  assert.doesNotMatch(atrText, /± 波动/);
  assertClean(atrText, 'atr-short');
});

test('explainSeedPricing covers atr / percent / other-scope / short-side / lastClose', () => {
  // ATR 回退
  const atr = explainSeedPricing(handSeed({
    derivation: { entry: { kind: 'signalClose' }, stop: { kind: 'atr', atr: 8.85 }, target: { kind: 'minRr', minRr: 2.5 } },
  }));
  const atrText = zh(atr.stop);
  assert.match(atrText, /没找到可用的订单块/);
  // 修复 F3：做多「入场价 − 波动」
  assert.match(atrText, /入场价 100 − 波动 8.85，止损定在 92/);
  assertClean(atrText, 'atr');
  // 百分比兜底
  const pct = explainSeedPricing(handSeed({
    derivation: { entry: { kind: 'lastClose' }, stop: { kind: 'percent', pct: 0.02 }, target: { kind: 'minRr', minRr: 1.5 } },
  }));
  const pctText = zh(pct.stop);
  assert.match(pctText, /按入场价 100 预留 2% 兜底，止损定在 92/);
  const pctEntryText = zh(pct.entry);
  assert.match(pctEntryText, /没有可用信号，入场取最新收盘价 100/);
  // 借用其它策略实例的做空订单块（SHORT 止损取块顶）
  const other = explainSeedPricing(handSeed({
    direction: 'SHORT',
    stop: 105,
    derivation: {
      entry: { kind: 'signalClose' },
      stop: { kind: 'orderBlock', scope: 'other', top: 105, bottom: 102 },
      target: { kind: 'minRr', minRr: 2 },
    },
  }));
  const otherText = zh(other.stop);
  assert.match(otherText, /借用其它策略的做空订单块，止损放在其上沿 105/);
  assertClean(otherText, 'other');
  // 默认 seed（无信号）的任意实例订单块
  const anyScope = explainSeedPricing(handSeed({
    signalId: null,
    signalName: null,
    studyId: null,
    anchorTime: null,
    derivation: {
      entry: { kind: 'lastClose' },
      stop: { kind: 'orderBlock', scope: 'any', top: 95, bottom: 92 },
      target: { kind: 'minRr', minRr: 2.5 },
    },
  }));
  assert.match(zh(anyScope.stop), /图表上有一个看涨订单块，止损放在它的下沿 92/);
});

// ---- §16.3 仓位与手数解释 ----

test('explainSizing renders every number with a formula and inputs', () => {
  const { items } = explainSizing(fakeResult({ converged: true, convergeReason: 'MARGIN_CAP' }), 'USDT');
  const text = items.map((item: ExplainItem) => zh(item)).join('\n');
  // 可承受亏损 = 权益 × 单笔风险%
  assert.match(text, /最多亏 100 USDT：账户权益 10,000 USDT × 单笔风险 1%/);
  // 每份亏损 = 入场 − 止损（止损幅度）
  assert.match(text, /每一份的亏损 = 入场价 100 − 止损价 98 = 2（止损幅度 2%）/);
  // 手数 = 可承受亏损 ÷ 每份亏损（理论 = 实际 → 单句文案，R1）
  assert.match(text, /可开仓手数 = 最多亏 100 USDT ÷ 每份亏损 2 = 50。/);
  assert.doesNotMatch(text, /理论手数/);
  // 保证金顶到上限被自动降手数
  assert.match(text, /超过占用上限 50%.*降到 50/);
  // 名义价值 / 保证金 / 盈亏比 / 盈亏金额 / 手续费
  assert.match(text, /名义价值 = 手数 50 × 入场价 100 = 5,000 USDT/);
  assert.match(text, /保证金占用 = 名义价值 5,000 USDT ÷ 杠杆 2 倍 = 2,500 USDT，占权益 25%（上限 50%）/);
  assert.match(text, /盈亏比 =（止盈 105 − 入场 100）÷（入场 100 − 止损 98）= 2.5/);
  // 盈亏金额已含来回手续费（R2）
  assert.match(text, /到止盈约赚 250 USDT，到止损约亏 100 USDT（都已扣掉来回手续费 5 USDT）/);
  assert.match(text, /其中来回手续费约 5 USDT（按买入和卖出两边的成交额估算）/);
  assertClean(text, 'sizing');
});

test('explainSizing keeps a generic converged sentence for unknown reasons', () => {
  const { items } = explainSizing(fakeResult({ converged: true, convergeReason: 'SOME_NEW_RULE' }), null);
  const text = items.map((item: ExplainItem) => zh(item)).join('\n');
  assert.match(text, /已按账户约束自动把手数调整到 50/);
  assertClean(text, 'sizing-generic');
});

test('explainSizing flips the per-unit and R:R formulas for SHORT (F3)', () => {
  const { items } = explainSizing(fakeResult({ side: 'SHORT', entry: '100', stop: '102', target: '95', rr: '2.50' }), 'USDT');
  const text = items.map((item: ExplainItem) => zh(item)).join('\n');
  // 每份亏损 = 止损价 − 入场价（做空止损在入场上方）
  assert.match(text, /每一份的亏损 = 止损价 102 − 入场价 100 = 2（止损幅度 2%）/);
  assert.doesNotMatch(text, /入场价 100 − 止损价 102/);
  // 盈亏比 =（入场 − 止盈）÷（止损 − 入场）
  assert.match(text, /盈亏比 =（入场 100 − 止盈 95）÷（止损 102 − 入场 100）= 2.5/);
  assert.doesNotMatch(text, /止盈 95 − 入场 100/);
  assertClean(text, 'sizing-short');
});

// ---- humanizeDetail ----

test('humanizeDetail maps risk levels, tiers, R:R and Nx into Chinese', () => {
  assert.equal(humanizeDetail('符合MEDIUM 上限', 'zh'), '符合中风险 上限');
  assert.equal(humanizeDetail('R:R 2.50 ≥ 2.50（INTRADAY）', 'zh'), '盈亏比 2.50 ≥ 2.50（短线）');
  assert.match(humanizeDetail('杠杆 1.67x 超限', 'zh'), /杠杆 1\.67 倍 超限/);
  assert.match(humanizeDetail('风险等级 HIGH 时 SWING 上限更低', 'zh'), /风险等级 高风险 时 波段 上限更低/);
  // 英文界面原样透出
  assert.equal(humanizeDetail('R:R 2.50 ≥ 2.50（INTRADAY）', 'en'), 'R:R 2.50 ≥ 2.50（INTRADAY）');
});

// ---- §16.5 结果解释 ----

test('pass: lists trend / structure / risk conditions in plain Chinese', () => {
  const seed = handSeed();
  const ex = explainZoneResult({
    seed,
    direction: 'LONG',
    result: fakeResult({ allowed: true }),
    localRr: null,
    minRr: 2,
    hasOtherSeeds: false,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  assert.equal(ex.outcome, 'pass');
  const text = renderAll(ex);
  assert.match(text, /可以按这个方案开仓/);
  // 趋势方向：策略名 + 做多 + 信号时间
  assert.match(text, /策略「超级趋势特殊形态策略」在 12-06 20:30 给出做多信号/);
  // 结构位置：止损推导
  assert.match(text, /做多订单块的下沿 92/);
  // 风控数值
  assert.match(text, /最多亏 100（约权益的 1%）/);
  assert.match(text, /止损幅度 2%/);
  assert.match(text, /盈亏比 2.5，达到最低要求 2/);
  assert.match(text, /保证金占用 25%，在上限 50% 以内/);
  assert.match(text, /保证金 2,500 不超过权益 10,000/);
  assertClean(text, 'pass');
});

test('warned: passes but counts the non-blocking failures', () => {
  const ex = explainZoneResult({
    seed: handSeed(),
    direction: 'LONG',
    result: fakeResult({
      allowed: true,
      checks: [check('ENTRY_OUTSIDE_ZONE', false, '入场价偏离区域 2.5%')],
    }),
    localRr: null,
    minRr: 2,
    hasOtherSeeds: false,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  assert.equal(ex.outcome, 'warned');
  const text = renderAll(ex);
  assert.match(text, /可以开仓，但有 1 点需要注意/);
  // N3：ENTRY_OUTSIDE_ZONE 已有中文标题（不再落兜底文案）
  assert.match(text, /入场偏离区域/);
  assert.doesNotMatch(text, /有一项账户规则检查没有通过/);
  assert.match(text, /入场价偏离区域 2.5%/);
  assertClean(text, 'warned');
});

test('manual side is explained when the form direction differs from the seed', () => {
  const ex = explainZoneResult({
    seed: handSeed({ direction: 'SHORT' }),
    direction: 'LONG',
    result: fakeResult({ allowed: true }),
    localRr: null,
    minRr: 2,
    hasOtherSeeds: false,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  const text = renderAll(ex);
  assert.match(text, /方向是你手动选择的/);
  assert.doesNotMatch(text, /给出做多信号/);
});

// 被拦截场景（需求验收：≥ 5 种，逐条人话、无错误码）
const BLOCKED_CASES: Array<{ code: string; detail: string; headline: RegExp; detailRe: RegExp }> = [
  {
    code: 'LIQ_BUFFER',
    detail: '强平缓冲不足：强平价 99.2 与止损价 98 距离过近',
    headline: /止损放得太远：价格会先到强平价再到止损价/,
    detailRe: /强平价 99.2 与止损价 98/,
  },
  {
    code: 'RISK_TIER_MATCH',
    detail: '单笔风险 2.50% 超出 MEDIUM 上限',
    headline: /超过了当前风险等级允许的上限/,
    detailRe: /超出\s*中风险\s*上限/,
  },
  {
    code: 'RR_MIN',
    detail: 'R:R 1.20 < 2.00（INTRADAY）',
    headline: /赚得太少：盈亏比低于最低要求/,
    detailRe: /盈亏比 1.20 < 2.00（短线）/,
  },
  {
    code: 'MIN_QTY',
    detail: '理论手数 0.0001 小于最小下单量 0.01',
    headline: /仓位小于最小下单量（止损太远，能买的数量太少）/,
    detailRe: /理论手数 0.0001 小于最小下单量/,
  },
  {
    code: 'MIN_NOTIONAL',
    detail: '名义价值 3.5 小于最小下单金额 5',
    headline: /仓位金额太小，达不到最小下单金额/,
    detailRe: /名义价值 3.5 小于最小下单金额/,
  },
  {
    code: 'CASH_SUFFICIENT',
    detail: '需要保证金 12000 超过权益 10000',
    headline: /需要的保证金超过了账户权益/,
    detailRe: /需要保证金 12000 超过权益 10000/,
  },
];

for (const item of BLOCKED_CASES) {
  test(`blocked ${item.code}: plain headline, bad condition and no raw code`, () => {
    const ex = explainZoneResult({
      seed: handSeed(),
      direction: 'LONG',
      result: fakeResult({ allowed: false, checks: [check(item.code, true, item.detail)] }),
      localRr: null,
      minRr: 2,
      hasOtherSeeds: false,
      labels: LABELS,
      lang: 'zh',
      t,
    });
    assert.equal(ex.outcome, 'blocked');
    // headline 用人话（检查标题键映射）
    assert.equal(ex.headline.key, 'zone_result_blocked');
    assert.equal((ex.headline.params as Record<string, string>).reason, zh({ key: checkTitleKey(item.code) }));
    const text = renderAll(ex);
    assert.match(text, item.headline);
    assert.match(text, item.detailRe);
    // 放弃方案始终可点；没有其它来源时不给换点位
    assert.ok(ex.adjustments.some((adj) => adj.kind === 'GIVE_UP'));
    assert.ok(!ex.adjustments.some((adj) => adj.kind === 'SWITCH_SOURCE'));
    assertClean(text, `blocked-${item.code}`);
    // 拦截项置前且为 bad 语气
    assert.equal(ex.conditions[0].tone, 'bad');
    // 修复 F4：结构位说明是中性描述，不标红
    const structure = ex.conditions.find((cond) => cond.key?.startsWith('zone_explain_stop'));
    assert.ok(structure, 'blocked conditions include the structure note');
    assert.equal(structure.tone, 'ok');
  });
}

test('blocked with other seeds: switch-source adjustment is offered', () => {
  const ex = explainZoneResult({
    seed: handSeed(),
    direction: 'LONG',
    result: fakeResult({ allowed: false, checks: [check('RR_MIN', true, 'R:R 1.20 < 2.00（INTRADAY）')] }),
    localRr: null,
    minRr: 2,
    hasOtherSeeds: true,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  const kinds = ex.adjustments.map((adj) => adj.kind);
  assert.ok(kinds.includes('SWITCH_SOURCE'));
  assert.ok(kinds.includes('GIVE_UP'));
  assert.match(renderAll(ex), /换一个入场点/);
  assert.match(renderAll(ex), /放弃这个方案/);
});

test('backend adjustments map to one-click applies with formatted labels', () => {
  const ex = explainZoneResult({
    seed: handSeed(),
    direction: 'LONG',
    result: fakeResult({
      allowed: false,
      checks: [check('MARGIN_CAP', true, '保证金占用 60% 超出上限 50%')],
      adjustments: [
        { kind: 'LEVERAGE', check: 'MARGIN_CAP', value: '5' },
        { kind: 'STOP', check: 'MARGIN_CAP', value: '99.2' },
        { kind: 'TARGET', check: 'RR_MIN', value: '110' },
      ],
    }),
    localRr: null,
    minRr: 2,
    hasOtherSeeds: false,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  const leverage = ex.adjustments.find((adj) => adj.kind === 'LEVERAGE');
  const stop = ex.adjustments.find((adj) => adj.kind === 'STOP');
  const target = ex.adjustments.find((adj) => adj.kind === 'TARGET');
  assert.deepEqual(leverage?.apply, { leverage: '5' });
  assert.deepEqual(stop?.apply, { stop: '99.2' });
  assert.deepEqual(target?.apply, { target: '110' });
  const text = renderAll(ex);
  assert.match(text, /把杠杆改成 5 倍/);
  assert.match(text, /把止损收近到 99.2/);
  assert.match(text, /把止盈移到 110/);
  assertClean(text, 'adjustments');
});

test('legacy backend without adjustments falls back to suggestion texts', () => {
  const res = fakeResult({
    allowed: false,
    checks: [check('RR_MIN', true, 'R:R 1.20 < 2.00（INTRADAY）')],
    suggestions: ['建议把止损收近，使 R:R 达到 2.00（符合MEDIUM 上限）'],
  });
  // 模拟后端未升级：无 adjustments 字段
  delete (res.verdict as { adjustments?: unknown }).adjustments;
  const ex = explainZoneResult({
    seed: handSeed(),
    direction: 'LONG',
    result: res,
    localRr: null,
    minRr: 2,
    hasOtherSeeds: false,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  assert.equal(ex.adjustments.length, 1);
  assert.equal(ex.adjustments[0].kind, 'GIVE_UP');
  assert.equal(ex.suggestions.length, 1);
  assert.equal(ex.suggestions[0], '建议把止损收近，使 盈亏比 达到 2.00（符合中风险 上限）');
  assertClean(renderAll(ex), 'legacy-fallback');
});

test('local (no account): explains the zone with a local R:R verdict', () => {
  const ok = explainZoneResult({
    seed: handSeed(),
    direction: 'LONG',
    result: null,
    localRr: 2.5,
    minRr: 2,
    hasOtherSeeds: false,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  assert.equal(ok.outcome, 'local');
  const okText = renderAll(ok);
  assert.match(okText, /已按当前策略画出交易区域；还没选账户，暂时算不出手数/);
  assert.match(okText, /本地方案的盈亏比 2.5，不低于该周期档要求的 2/);
  assertClean(okText, 'local-ok');
  const low = explainZoneResult({
    seed: handSeed(),
    direction: 'LONG',
    result: null,
    localRr: 1.2,
    minRr: 2,
    hasOtherSeeds: false,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  assert.equal(low.conditions[0].tone, 'warn');
  assert.match(renderAll(low), /本地方案的盈亏比 1.2，低于该周期档要求的 2/);
});

test('explanation derives from real derived seeds end to end', () => {
  // 从 derivePositionZoneSeeds 出来的 seed 直接进 explainSeedPricing（接缝校验）
  const candles = Array.from({ length: 30 }, (_, i) => ({
    openTime: new Date(Date.UTC(2026, 11, 6, 0, i * 5)).toISOString(),
    high: String(100 + i + 1),
    low: String(100 + i - 1),
    close: String(100 + i),
  }));
  const seeds = derivePositionZoneSeeds({
    studies: {
      s0: {
        name: '超级趋势特殊形态策略',
        events: { e1: { id: 'e1', kind: 'openLong', order: 0, anchorTime: candles[20].openTime, observedAt: null, confirmedAt: null, state: 'confirmed', marker: null } },
        objects: { ob: { id: 'ob', type: 'orderBlock', direction: 'bullish', price: { top: 118, bottom: 115 }, anchorTime: candles[5].openTime, status: 'active' } },
      },
    },
    candles,
    interval: '15m',
  });
  const seed = seeds[seeds.length - 1];
  const pricing = explainSeedPricing(seed, LABELS);
  const text = [pricing.entry, pricing.stop, pricing.target].map(zh).join('\n');
  assert.match(text, /信号出现那根 K 线（12-06 01:40）的收盘价 120/);
  assert.match(text, /做多订单块下沿 115 \+ 区域缓冲 0.5 = 114.5/);
  assert.match(text, /止盈 = 入场价 120 \+ 止损距离 5.5 × 2.5（「剥头皮」周期的最小盈亏比）= 133.75/);
  assertClean(text, 'end-to-end');
});

// ---- 修复 H5：解释文本里的价格 / 距离按 6 位有效数字，手数按金额格式 ----

test('prices render at 6 significant digits in explanations (H5)', () => {
  const seed = handSeed({
    direction: 'SHORT',
    entry: 103.5276913,
    stop: 106.4854899,
    target: 96.13319479,
    derivation: {
      entry: { kind: 'signalClose' },
      stop: { kind: 'atr', atr: 2.9577986 },
      target: { kind: 'minRr', minRr: 2.5 },
    },
  });
  const p = explainSeedPricing(seed, LABELS);
  const entryText = zh(p.entry);
  assert.match(entryText, /收盘价 103.528/);
  assert.doesNotMatch(entryText, /103\.5276913/);
  // 做空 ATR：入场价 + 波动，波动同样 6 位有效数字
  const stopText = zh(p.stop);
  assert.match(stopText, /入场价 103.528 \+ 波动 2.9578/);
  const targetText = zh(p.target);
  assert.match(targetText, /止盈 = 入场价 103.528 − 止损距离 2.9578 × 2.5（「剥头皮」周期的最小盈亏比）= 96.1332/);
});

test('qty and theoretical: single sentence when equal, dual values when reduced (R1/H5)', () => {
  // 手数相同（理论 = 实际）→ 单句文案，不再把同一个数说两遍
  const sameItems = explainSizing(
    fakeResult({ computed: { theoreticalQty: '67.61783777', qty: '67.61783777' } }),
    null,
  );
  const sameQty = sameItems.items.find((item: ExplainItem) => item.key.startsWith('zone_explain_qty'));
  assert.ok(sameQty, 'qty item present');
  assert.equal(sameQty.key, 'zone_explain_qty_single');
  const sameText = zh(sameQty);
  assert.equal(sameText, '可开仓手数 = 最多亏 100 ÷ 每份亏损 2 = 67.6178。');
  assert.doesNotMatch(sameText, /理论手数/);
  // 手数不同（收敛降手数）→ 保留双值文案
  const diffItems = explainSizing(
    fakeResult({ computed: { theoreticalQty: '67.61783777', qty: '33.8089' } }),
    null,
  );
  const diffQty = diffItems.items.find((item: ExplainItem) => item.key.startsWith('zone_explain_qty'));
  assert.ok(diffQty, 'qty item present');
  assert.equal(diffQty.key, 'zone_explain_qty');
  assert.equal(zh(diffQty), '可开仓手数 = 最多亏 100 ÷ 每份亏损 2 = 67.6178（理论手数），实际按 33.8089 执行。');
});

test('pnl mentions fees as already included; fees item explains the estimate (R2)', () => {
  const { items } = explainSizing(fakeResult({ computed: { fees: '5.00' } }), 'USDT');
  const pnl = items.find((item: ExplainItem) => item.key === 'zone_explain_pnl');
  const fees = items.find((item: ExplainItem) => item.key === 'zone_explain_fees');
  assert.ok(pnl && fees);
  const pnlText = zh(pnl);
  assert.match(pnlText, /到止盈约赚 250 USDT，到止损约亏 100 USDT（都已扣掉来回手续费 5 USDT）/);
  assert.match(zh(fees), /其中来回手续费约 5 USDT（按买入和卖出两边的成交额估算）/);
});

test('long price / distance inputs keep 6 significant digits in sizing (H5)', () => {
  const { items } = explainSizing(
    fakeResult({ entry: '103.5276913', stop: '106.4854899', computed: { stopDistance: '2.9577986', stopPct: '2.8568' } }),
    null,
  );
  const text = items.map((item: ExplainItem) => zh(item)).join('\n');
  assert.match(text, /入场价 103.528 − 止损价 106.485 = 2.9578/);
  assert.doesNotMatch(text, /103\.5276913|106\.4854899|2\.9577986/);
  assertClean(text, 'sizing-h5');
});

// ---- 修复 R4：结构化建议与文字建议并列，kind 去重 ----

test('mixed blocking: structured adjustment and text suggestion both surface (R4)', () => {
  const ex = explainZoneResult({
    seed: handSeed(),
    direction: 'LONG',
    result: fakeResult({
      allowed: false,
      checks: [
        check('RR_MIN', true, 'R:R 1.20 < 2.00（INTRADAY）'),
        check('MIN_QTY', true, '理论手数 0.0001 小于最小下单量 0.01'),
      ],
      adjustments: [{ kind: 'TARGET', check: 'RR_MIN', value: '110' }],
      suggestions: ['止损放得太远：能买的数量小于最小下单量（符合MEDIUM 上限）'],
    }),
    localRr: null,
    minRr: 2,
    hasOtherSeeds: false,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  assert.equal(ex.outcome, 'blocked');
  // 结构化建议渲染成一键按钮
  const target = ex.adjustments.find((adj) => adj.kind === 'TARGET');
  assert.ok(target);
  assert.deepEqual(target.apply, { target: '110' });
  assert.match(zh(target), /把止盈移到 110/);
  // 文字建议没有被挤掉，且已人话化
  assert.equal(ex.suggestions.length, 1);
  assert.equal(ex.suggestions[0], '止损放得太远：能买的数量小于最小下单量（符合中风险 上限）');
  const text = renderAll(ex);
  assert.match(text, /把止盈移到 110/);
  assert.match(text, /能买的数量小于最小下单量/);
  assertClean(text, 'mixed-R4');
});

test('duplicate adjustment kinds keep only the first one (R4)', () => {
  const ex = explainZoneResult({
    seed: handSeed(),
    direction: 'LONG',
    result: fakeResult({
      allowed: false,
      checks: [check('LIQ_BUFFER', true, '强平价 99.2 与止损价 98 距离过近')],
      adjustments: [
        { kind: 'STOP', check: 'LIQ_BUFFER', value: '99.2' },
        { kind: 'STOP', check: 'LIQ_BUFFER', value: '99.5' },
        { kind: 'STOP', check: 'LIQ_BUFFER', value: '99.8' },
      ],
    }),
    localRr: null,
    minRr: 2,
    hasOtherSeeds: false,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  const stops = ex.adjustments.filter((adj) => adj.kind === 'STOP');
  assert.equal(stops.length, 1);
  assert.equal(stops[0].apply?.stop, '99.2');
});

test('no structured adjustments: text suggestions remain the only advice (R4 fallback)', () => {
  const res = fakeResult({
    allowed: false,
    checks: [check('MIN_NOTIONAL', true, '名义价值 3.5 小于最小下单金额 5')],
    suggestions: ['仓位金额太小，可把止损收近放大仓位'],
  });
  delete (res.verdict as { adjustments?: unknown }).adjustments;
  const ex = explainZoneResult({
    seed: handSeed(),
    direction: 'LONG',
    result: res,
    localRr: null,
    minRr: 2,
    hasOtherSeeds: false,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  // 只有 GIVE_UP / SWITCH_SOURCE 这类内置动作，没有 LEVERAGE/STOP/TARGET 按钮
  assert.ok(!ex.adjustments.some((adj) => adj.kind === 'LEVERAGE' || adj.kind === 'STOP' || adj.kind === 'TARGET'));
  assert.equal(ex.suggestions.length, 1);
  assert.match(renderAll(ex), /仓位金额太小，可把止损收近放大仓位/);
});

// ---- 修复 M2：A 股数量单位切「股 / 数量」，加密沿用「手数」，解析不了按加密 ----

test('qtyUnit / isCnStockInstrument classify by parsed market with crypto fallback', () => {
  assert.equal(qtyUnit('CN:SPOT:000019.SZ'), '股');
  assert.equal(qtyUnit('BINANCE:SWAP:ETH-USDT'), '手');
  assert.equal(qtyUnit('OKX:SWAP:BTC-USDT'), '手');
  // 解析不了（无分段结构 / 空串）按加密处理，保持现状
  assert.equal(qtyUnit('garbage'), '手');
  assert.equal(qtyUnit(''), '手');
  assert.equal(qtyUnit(null), '手');
  assert.equal(isCnStockInstrument('CN:SPOT:000019.SZ'), true);
  assert.equal(isCnStockInstrument('BINANCE:SWAP:ETH-USDT'), false);
  assert.equal(isCnStockInstrument('odd:parts'), false);
});

test('A-share sizing renders 数量/股 wording and never 手数 (M2)', () => {
  const { items } = explainSizing(
    fakeResult({ instrumentId: 'CN:SPOT:000019.SZ', computed: { theoreticalQty: '300.00000000', qty: '300.00000000' } }),
    'CNY',
  );
  const text = items.map((item: ExplainItem) => zh(item)).join('\n');
  // 每股亏损 / 可开仓数量 … 股 / 数量 … 股
  assert.match(text, /每一股的亏损 = 入场价 100 − 止损价 98 = 2（止损幅度 2%）/);
  assert.match(text, /可开仓数量 = 最多亏 100 CNY ÷ 每股亏损 2 = 300 股。/);
  assert.match(text, /名义价值 = 数量 300 股 × 入场价 100 = 5,000 CNY/);
  assert.doesNotMatch(text, /手数|每一份的亏损|可开仓手数/);
  assertClean(text, 'sizing-cn');
});

test('A-share sizing keeps the dual-value sentence after convergence reduction (M2)', () => {
  const { items } = explainSizing(
    fakeResult({
      instrumentId: 'CN:SPOT:000019.SZ',
      converged: true,
      convergeReason: 'MARGIN_CAP',
      computed: { theoreticalQty: '300.00000000', qty: '100.00000000' },
    }),
    null,
  );
  const text = items.map((item: ExplainItem) => zh(item)).join('\n');
  assert.match(text, /可开仓数量 = 最多亏 100 ÷ 每股亏损 2 = 300 股（理论数量），实际按 100 股执行。/);
  assert.match(text, /已自动把数量降到 100 股/);
  assert.doesNotMatch(text, /手数/);
});

test('crypto sizing wording stays exactly the legacy 手数 copy (M2)', () => {
  const { items } = explainSizing(
    fakeResult({ instrumentId: 'BINANCE:SWAP:ETH-USDT', computed: { theoreticalQty: '67.61783777', qty: '67.61783777' } }),
    'USDT',
  );
  const text = items.map((item: ExplainItem) => zh(item)).join('\n');
  assert.match(text, /每一份的亏损 = 入场价 100 − 止损价 98 = 2/);
  assert.match(text, /可开仓手数 = 最多亏 100 USDT ÷ 每份亏损 2 = 67.6178。/);
  assert.match(text, /名义价值 = 手数 67.6178 × 入场价 100/);
  assert.doesNotMatch(text, /股|数量（/);
});

test('unparseable instrument keeps the legacy crypto wording (M2)', () => {
  const { items } = explainSizing(
    fakeResult({ instrumentId: 'not-an-instrument-id' }),
    null,
  );
  const text = items.map((item: ExplainItem) => zh(item)).join('\n');
  assert.match(text, /可开仓手数 = 最多亏 100 ÷ 每份亏损 2 = 50。/);
  assert.doesNotMatch(text, /股/);
});

// ---- 修复 M4：整手取整把数量压成 0 时的零值说明 ----

test('A-share qty rounded to 0 renders the zero sentence, never 实际按 0 (M4)', () => {
  const { items } = explainSizing(
    fakeResult({
      instrumentId: 'CN:SPOT:000019.SZ',
      converged: true,
      convergeReason: 'MIN_QTY',
      computed: { theoreticalQty: '67.62', qty: '0.00000000' },
    }),
    null,
  );
  const qty = items.find((item: ExplainItem) => item.key.startsWith('zone_explain_qty'));
  assert.ok(qty, 'qty item present');
  assert.equal(qty.key, 'zone_explain_qty_zero_cn');
  assert.equal(
    zh(qty),
    '可开仓数量 = 最多亏 100 ÷ 每股亏损 2 = 67.62 股，但不足最小下单量（A 股一手 100 股），取整后为 0，无法开仓。',
  );
  const text = items.map((item: ExplainItem) => zh(item)).join('\n');
  assert.doesNotMatch(text, /实际按/);
  // 数量为 0 时收敛说明（「已自动把数量降到 0」）跳过不输出
  assert.doesNotMatch(text, /已自动把数量/);
  assert.doesNotMatch(text, /已自动把手数/);
});

test('crypto qty rounded to 0 renders the 手数 zero sentence (M4)', () => {
  const { items } = explainSizing(
    fakeResult({
      instrumentId: 'BINANCE:SWAP:ETH-USDT',
      computed: { theoreticalQty: '0.4', qty: '0' },
    }),
    null,
  );
  const qty = items.find((item: ExplainItem) => item.key.startsWith('zone_explain_qty'));
  assert.ok(qty, 'qty item present');
  assert.equal(qty.key, 'zone_explain_qty_zero');
  assert.equal(zh(qty), '可开仓手数 = 最多亏 100 ÷ 每份亏损 2 = 0.4，但不足最小下单量，取整后为 0，无法开仓。');
  assert.doesNotMatch(zh(qty), /实际按|股/);
});

test('non-zero qty keeps the existing single / dual sentences verbatim (M4)', () => {
  // 等值 → 单值句（R1 行为不变）
  const same = explainSizing(
    fakeResult({ computed: { theoreticalQty: '50.00000000', qty: '50.00000000' } }),
    null,
  );
  const sameQty = same.items.find((item: ExplainItem) => item.key.startsWith('zone_explain_qty'));
  assert.equal(sameQty?.key, 'zone_explain_qty_single');
  assert.equal(zh(sameQty!), '可开仓手数 = 最多亏 100 ÷ 每份亏损 2 = 50。');
  // 不等且非 0 → 双值句（R1 行为不变）
  const diff = explainSizing(
    fakeResult({ computed: { theoreticalQty: '67.61783777', qty: '33.8089' } }),
    null,
  );
  const diffQty = diff.items.find((item: ExplainItem) => item.key.startsWith('zone_explain_qty'));
  assert.equal(diffQty?.key, 'zone_explain_qty');
  assert.equal(zh(diffQty!), '可开仓手数 = 最多亏 100 ÷ 每份亏损 2 = 67.6178（理论手数），实际按 33.8089 执行。');
});

// ---- 修复 M6：预算句的百分比用「预算 ÷ 权益」口径 ----

test('budget line percent is budget ÷ equity, not the converged riskPct (M6)', () => {
  // 走查实测口径：最小下单量场景 riskBudget 60、equity 2000、后端 riskPct '0.0'
  const { items } = explainSizing(
    fakeResult({
      instrumentId: 'CN:SPOT:000019.SZ',
      equity: '2000',
      computed: { riskBudget: '60.00', riskPct: '0.0', theoreticalQty: '67.62', qty: '0' },
    }),
    'CNY',
  );
  const budget = items.find((item: ExplainItem) => item.key === 'zone_explain_budget');
  assert.ok(budget, 'budget item present');
  const text = zh(budget);
  assert.match(text, /最多亏 60 CNY：账户权益 2,000 CNY × 单笔风险 3%/);
  assert.doesNotMatch(text, /单笔风险 0%/);
  // 换算成立：2000 × 3% = 60
});

// ---- 修复 M8：标题栏盈亏比优先取后端 rr ----

test('zoneTitleRr prefers the backend rr and falls back to form-price local math (M8)', () => {
  // 有计算结果：直接用后端 rr（与面板同一个数），不做本地计算
  assert.equal(zoneTitleRr('2.5035', '100', '98', '105'), '2.5035');
  assert.equal(zoneTitleRr('2.50', '100', '98', '105'), '2.5');
  // 无结果（未选账户的本地区域）：用表单当前三价（取整后的字符串）本地计算
  assert.equal(zoneTitleRr(null, '100', '98', '105'), '2.5');
  // 都算不出 → '—'
  assert.equal(zoneTitleRr(null, '', '', ''), '—');
  assert.equal(zoneTitleRr(null, 'abc', '98', '105'), '—');
});

// ---- 修复 M10：通过的方案不出任何调整按钮 ----

test('pass outcome carries no adjustments (M10)', () => {
  const ex = explainZoneResult({
    seed: handSeed(),
    direction: 'LONG',
    result: fakeResult({ allowed: true }),
    localRr: null,
    minRr: 2,
    hasOtherSeeds: true, // 即便多策略也不给换点位 / 放弃
    labels: LABELS,
    lang: 'zh',
    t,
  });
  assert.equal(ex.outcome, 'pass');
  assert.deepEqual(ex.adjustments, []);
  assert.equal(ex.suggestions.length, 0);
});

// ---- 修复 W6e：结论 / 预算句的百分比由展示数自己除出，前端自算 2 位舍入 ----

test('conclusion risk percent divides expectedLoss by equity (W6e-1)', () => {
  // 走查实测：expectedLoss 30.81 含手续费，后端 riskPct '0.23' 是不含手续费的裸占比
  // → 旧文案「最多亏 30.81（约权益的 0.23%）」差 34%；新文案由 30.81 ÷ 9994.99 除出 0.31%
  const ex = explainZoneResult({
    seed: handSeed(),
    direction: 'LONG',
    result: fakeResult({
      equity: '9994.99',
      computed: { riskBudget: '99.95', riskPct: '0.23', expectedLoss: '30.81' },
    }),
    localRr: null,
    minRr: 2,
    hasOtherSeeds: false,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  const risk = ex.conditions.find((cond) => cond.key === 'zone_result_cond_risk');
  assert.ok(risk, 'risk condition present');
  assert.equal(zh(risk), '这笔最多亏 30.81（约权益的 0.31%）。');
});

test('self-computed percents round to 2 decimals before trimming zeros (W6e-2)', () => {
  // 99.95 ÷ 9994.99 × 100 = 1.000001001% → 2 位舍入 → '1%'
  const { items } = explainSizing(
    fakeResult({ equity: '9994.99', computed: { riskBudget: '99.95', riskPct: '0.23' } }),
    null,
  );
  const budget = items.find((item: ExplainItem) => item.key === 'zone_explain_budget');
  assert.ok(budget, 'budget item present');
  const text = zh(budget);
  assert.equal(text, '这笔最多亏 99.95：账户权益 9,994.99 × 单笔风险 1%。');
  assert.doesNotMatch(text, /1\.000001/);
});

test('budget percent uses the budget ÷ equity ratio (W6e-2 corner)', () => {
  const budget = explainSizing(
    fakeResult({ equity: '2000', computed: { riskBudget: '60.00', riskPct: '0.0' } }),
    'CNY',
  ).items.find((item: ExplainItem) => item.key === 'zone_explain_budget');
  assert.ok(budget);
  assert.equal(zh(budget), '这笔最多亏 60 CNY：账户权益 2,000 CNY × 单笔风险 3%。');
});

// ---- 修复 W11：调整按钮文字 6 位有效数字，apply 保留精确值 ----

test('adjustment button label trims to 6 digits while apply keeps the exact value (W11)', () => {
  const ex = explainZoneResult({
    seed: handSeed(),
    direction: 'LONG',
    result: fakeResult({
      allowed: false,
      checks: [check('RR_MIN', true, 'R:R 1.20 < 2.00（INTRADAY）')],
      adjustments: [
        { kind: 'TARGET', check: 'RR_MIN', value: '125.9948575' },
        { kind: 'LEVERAGE', check: 'RR_MIN', value: '4.00000000' },
      ],
    }),
    localRr: null,
    minRr: 2,
    hasOtherSeeds: false,
    labels: LABELS,
    lang: 'zh',
    t,
  });
  const target = ex.adjustments.find((adj) => adj.kind === 'TARGET');
  assert.ok(target, 'TARGET adjustment present');
  assert.equal(target.params?.value, '125.995');
  assert.deepEqual(target.apply, { target: '125.9948575' });
  assert.match(zh(target), /把止盈移到 125.995/); // 「 · 应用」后缀由 ZonePanelBody 渲染层拼接
  // apply 一律精确值（应用后输入框与重生成仍用 125.9948575）
  const leverage = ex.adjustments.find((adj) => adj.kind === 'LEVERAGE');
  assert.equal(leverage?.params?.value, '4');
  assert.deepEqual(leverage?.apply, { leverage: '4.00000000' });
});

// ---- 修复 N3：4 条检查规则补齐中文标题（与 RISK_CHECK_LABELS 一致） ----

test('the four defensive check codes get Chinese titles consistent with RISK_CHECK_LABELS (N3)', () => {
  const codes = ['ENTRY_OUTSIDE_ZONE', 'STOP_DISTANCE_DEVIATION', 'CONCENTRATION', 'CORRELATION'];
  for (const code of codes) {
    const key = checkTitleKey(code);
    assert.notEqual(key, 'zone_check_unknown', `${code} has a dedicated title key`);
    const rendered = zh({ key });
    // 与 enumLabels 的中文名一致（那边带（CODE）括注，此处去掉）
    const expected = enumLabel(RISK_CHECK_LABELS, code, 'zh').replace(/（[A-Z_]+）$/, '');
    assert.equal(rendered, expected, `${code} title matches RISK_CHECK_LABELS`);
    assert.doesNotMatch(rendered, /[A-Z]{2,}_[A-Z]/);
  }
});

// ---- 修复 N5：计算详情按钮的可用性矩阵 ----



// ---- 修复 N1：小数量的完整文案（不再出现「= 0」的自相矛盾） ----

test('small-quantity sizing keeps 6 significant digits in every sentence (N1)', () => {
  // 可整除场景：budget 100 / distance 2000 → 0.05
  const ok = explainSizing(
    fakeResult({ computed: { stopDistance: '2000', theoreticalQty: '0.05', qty: '0.05', notional: '5.00' } }),
    'USDT',
  );
  const okText = ok.items.map((item: ExplainItem) => zh(item)).join('\n');
  assert.match(okText, /可开仓手数 = 最多亏 100 USDT ÷ 每份亏损 2000 = 0.05。/);
  assert.match(okText, /名义价值 = 手数 0.05 × 入场价 100 = 5 USDT/);
  assert.doesNotMatch(okText, /= 0（|手数 0 ×/);
  // 不足最小下单量场景：theoretical 0.0005、qty 0 → 零值句展示 0.0005（不出现「= 0」）
  const zero = explainSizing(
    fakeResult({ computed: { stopDistance: '2000', theoreticalQty: '0.0005', qty: '0' } }),
    null,
  );
  const zeroText = zero.items.map((item: ExplainItem) => zh(item)).join('\n');
  assert.match(zeroText, /可开仓手数 = 最多亏 100 ÷ 每份亏损 2000 = 0.0005，但不足最小下单量/);
  assert.doesNotMatch(zeroText, /= 0。|实际按 0/);
});

test('formatPrice keeps low-price tokens in plain decimal (N1b same class)', () => {
  assert.equal(formatPrice('0.000012345'), '0.000012345');
  assert.equal(formatPrice('0.00000012'), '0.00000012');
  assert.equal(formatPrice('103.5276913'), '103.528');
});
