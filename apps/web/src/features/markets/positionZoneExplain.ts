// 注意：本模块要能被 node --experimental-strip-types 直接加载，运行时 import 必须带 .ts 扩展名
import { enumLabel, PERIOD_TIER_LABELS, RISK_LEVEL_LABELS } from '../../shared/enumLabels.ts';
import type { UiLang } from '../../shared/i18n';
import type { CalculationResult, CheckView } from '../position/types';
import { parseInstrumentId } from './marketId.ts';
import { formatQtyDisplay, localRr, meetsMinRr, toPlainDecimal, trimRatio, type PositionZoneSeed, type ZoneDirection } from './positionZone.ts';

/**
 * 「策略仓位」的人话解释（需求 §16.3 计算详情 + §16.5 结果解释）：
 * 纯函数模块——不依赖 DOM / 图表库，node --experimental-strip-types --test 直接加载。
 * 输出结构化条目 `{ key, params }`（key 是 i18n DICT 键、params 是已格式化的数字/字符串），
 * 由组件用 t() + renderTemplate 渲染；这样中文文案只存在于 DICT（zh + en 各一份），
 * 本模块与单测都不写死用户可见文案。i18n.tsx 是 TSX，运行时不能从这里 import。
 */

export type ExplainParams = Record<string, string | number>;

/** 结构化解释条目：key 是 DICT 键，params 填充模板占位符 {name}。 */
export type ExplainItem = {
  key: string;
  params?: ExplainParams;
};

/** 解释模块需要的界面词（组件用 t() 预先取出传入，保持 DICT 单一来源）。 */
export type ZoneExplainLabels = {
  sideLong: string;
  sideShort: string;
  /** 周期档显示名（zone_tier_*）；缺省时止盈说明退化为不带档位名的版本。 */
  tierLabel?: string;
};

export type ZoneResultTone = 'ok' | 'warn' | 'bad';

/**
 * 结果解释的条件条目。绝大多数是 DICT 模板（key + params）；少数直接携带
 * 已人话化好的后端 detail 句子（text），由渲染端二选一。
 */
export type ZoneCondition = {
  tone: ZoneResultTone;
  key?: string;
  params?: ExplainParams;
  text?: string;
};

export type ZoneAdjustmentKind = 'LEVERAGE' | 'STOP' | 'TARGET' | 'SWITCH_SOURCE' | 'GIVE_UP';

export type ZoneAdjustment = {
  kind: ZoneAdjustmentKind;
  /** 调整按钮文案的 DICT 键。 */
  key: string;
  params?: ExplainParams;
  /** 可一键应用的表单补丁（SWITCH_SOURCE / GIVE_UP 没有）。 */
  apply?: Partial<{ leverage: string; stop: string; target: string }>;
};

export type ZoneResultOutcome = 'pass' | 'warned' | 'blocked' | 'local';

export type ZoneResultExplanation = {
  outcome: ZoneResultOutcome;
  headline: ExplainItem;
  /** 按 趋势方向 → 结构位置 → 风控数值 排序（被拦截时拦截项置前）。 */
  conditions: ZoneCondition[];
  adjustments: ZoneAdjustment[];
  /**
   * 降级文案：后端没有结构化 adjustments 时，把 verdict.suggestions 逐条人话化后放在
   * 「可以这样调整」下（纯文字，不给一键按钮）。
   */
  suggestions: string[];
};

const DASH = '—';

// ---- 数字格式化助手 ----

/** 去多余 0（'200.000000' → '200'、'6.1700' → '6.17'）；非有限 / 空值 → '—'。 */
export function trimNumber(value: number | string | null | undefined): string {
  if (value == null || value === '') return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  return String(Number(n.toPrecision(10)));
}

/**
 * 价格 / 波动 / 距离类数值按 6 位有效数字显示（修复 H5：103.5276913 → '103.528'；
 * 低价币保留有效数字 0.0000123456 → '0.0000123456'）。输入框里仍是精确值。
 */
export function formatPrice(value: number | string | null | undefined): string {
  if (value == null || value === '') return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  // toPlainDecimal：低价币价格（|x| < 1e-6）不走指数记法，与 N1b 同类修复
  return toPlainDecimal(Number(n.toPrecision(6)));
}

/** 千分位分组（只处理整数部分，保留负号与小数）。 */
function groupThousands(s: string): string {
  const neg = s.startsWith('-');
  const body = neg ? s.slice(1) : s;
  const dot = body.indexOf('.');
  const int = dot >= 0 ? body.slice(0, dot) : body;
  const frac = dot >= 0 ? body.slice(dot) : '';
  const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return `${neg ? '-' : ''}${grouped}${frac}`;
}

/** 金额：两位小数去尾零 + 千分位（10000 → '10,000'、1234.5 → '1,234.5'）。 */
export function formatAmount(value: number | string | null | undefined): string {
  if (value == null || value === '') return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  return groupThousands(n.toFixed(2).replace(/\.0+$|(\.\d*?)0+$/, '$1'));
}

/** 百分数：数值本身已是百分数（'1.00' → '1%'、'40.50' → '40.5%'）。 */
export function formatPctText(value: number | string | null | undefined): string {
  const trimmed = trimNumber(value);
  return trimmed === DASH ? trimmed : `${trimmed}%`;
}

/** 盈亏比等比值：4 位小数去尾零（修复 M9/M9b），与画布标签共用 positionZone.trimRatio。 */
export function formatRatio(value: number | string | null | undefined): string {
  const text = trimRatio(value);
  return text === '' ? DASH : text;
}

/** ISO 时间串 → 面板短文案（MM-DD HH:mm）。 */
export function formatSeedTime(iso: string | null | undefined): string {
  if (!iso) return DASH;
  return iso.slice(5, 16).replace('T', ' ');
}

/**
 * 模板填充：把 DICT 模板里的 {name} 占位符换成 params 的值
 * （与 MarketAnalysisPage 的 tf 同一约定：lib 为 ES2020，用 split/join 全量替换）。
 */
export function renderTemplate(tpl: string, params?: ExplainParams): string {
  if (!params) return tpl;
  return Object.entries(params).reduce(
    (acc, [name, value]) => acc.split(`{${name}}`).join(String(value)),
    tpl,
  );
}

// ---- §16.3 点位定价解释 ----

export type SeedPricing = {
  entry: ExplainItem;
  stop: ExplainItem;
  target: ExplainItem;
};

/**
 * 入场 / 止损 / 止盈各自「怎么定的」三句话（seed.derivation 必带，缺分支不可能）。
 * 订单块按方向取解释侧：LONG 用块底、SHORT 用块顶（与推导取值一致）。
 */
export function explainSeedPricing(
  seed: PositionZoneSeed,
  labels?: ZoneExplainLabels,
): SeedPricing {
  const price = (v: number): string => formatPrice(v);
  const long = seed.direction === 'LONG';
  const entry: ExplainItem =
    seed.derivation.entry.kind === 'signalClose'
      ? { key: 'zone_explain_entry_signal', params: { time: formatSeedTime(seed.anchorTime), price: price(seed.entry) } }
      : { key: 'zone_explain_entry_last', params: { price: price(seed.entry) } };

  const d = seed.derivation.stop;
  let stop: ExplainItem;
  if (d.kind === 'orderBlock') {
    const edge = long ? d.bottom : d.top;
    const buffer = d.buffer ?? Math.max(0, Math.abs(edge - seed.stop));
    if (buffer > 0) {
      stop = {
        key: long ? 'zone_explain_stop_ob_buffered_long' : 'zone_explain_stop_ob_buffered_short',
        params: {
          edge: price(edge),
          buffer: price(buffer),
          stop: price(seed.stop),
        },
      };
    } else {
      const suffix = long ? 'long' : 'short';
      stop = {
        key: `zone_explain_stop_ob_${d.scope}_${suffix}`,
        params: { price: price(edge) },
      };
    }
  } else if (d.kind === 'atr') {
    // 方向分开表述：做多「入场价 − 波动」、做空「入场价 + 波动」（修复 F3）
    stop = {
      key: long ? 'zone_explain_stop_atr_long' : 'zone_explain_stop_atr_short',
      params: { entry: price(seed.entry), atr: price(d.atr), stop: price(seed.stop) },
    };
  } else {
    stop = {
      key: 'zone_explain_stop_pct',
      params: { entry: price(seed.entry), pct: formatPctText(d.pct * 100), stop: price(seed.stop) },
    };
  }

  const risk = price(Math.abs(seed.entry - seed.stop));
  const minRr = formatRatio(seed.derivation.target.minRr);
  // 方向分开表述：做多「入场价 + …」、做空「入场价 − …」（修复 F3）
  const target: ExplainItem = labels?.tierLabel
    ? { key: long ? 'zone_explain_target_minrr_long' : 'zone_explain_target_minrr_short', params: { entry: price(seed.entry), risk, minRr, tier: labels.tierLabel, target: price(seed.target) } }
    : { key: long ? 'zone_explain_target_minrr_plain_long' : 'zone_explain_target_minrr_plain_short', params: { entry: price(seed.entry), risk, minRr, target: price(seed.target) } };

  return { entry, stop, target };
}

// ---- §16.3 仓位与手数解释 ----

/**
 * 「X（约权益的 Y%）」里的百分比：Y = 部分 ÷ 权益 × 100，由展示的那个数自己除出来，
 * 保证「权益 × 百分比 = X」恒成立（修复 W6e-1：expectedLoss 含来回手续费而后端
 * riskPct 不含，两者相除不自洽——实测 30.81 vs 权益 × 0.23% 差 34%）。
 * 前端自算的百分数先四舍五入到 2 位小数再去尾零（修复 W6e-2，与后端 Decimals.pct
 * 的 2 位口径一致：1.000001001% → '1%'、0.30826% → '0.31%'）；equity 无效才兜底
 * 后端返回值（原样显示，如 '0.23%'）。
 */
function pctOfEquity(
  part: string | null | undefined,
  equity: string | null | undefined,
  fallback: string | null | undefined,
): string {
  const partN = Number(part);
  const eq = Number(equity);
  if (Number.isFinite(partN) && Number.isFinite(eq) && eq > 0) {
    return formatPctText(Number(((partN / eq) * 100).toFixed(2)));
  }
  return formatPctText(fallback);
}

/**
 * 数量单位判定（修复 M2）：A 股后端返回的 qty 是「股数」，界面必须写「股」，
 * 写成「手数」会差 100 倍；加密等其它市场沿用「手」。标的 id 为空或分段不完整
 * （解析不了）时按加密货币处理，保持现状。
 */
export function isCnStockInstrument(instrumentId: string | null | undefined): boolean {
  if (!instrumentId) return false;
  if (instrumentId.split(':').length < 3) return false;
  return parseInstrumentId(instrumentId).assetClass === 'CN_STOCK';
}

/** 数量单位词：A 股 → 「股」，其它（含解析不了）→ 「手」。 */
export function qtyUnit(instrumentId: string | null | undefined): string {
  return isCnStockInstrument(instrumentId) ? '股' : '手';
}

/**
 * 一次计算结果的逐步公式解释：每个数字都对应一条公式与输入
 * （可承受亏损 → 每份亏损 → 手数 → 名义 → 保证金 → 盈亏比 → 盈亏金额 → 手续费）。
 * A 股标的的「手数/每份」措辞整体切换为「数量/每股」（M2，键名 *_cn 后缀）。
 */
export function explainSizing(
  res: CalculationResult,
  currency: string | null,
): { items: ExplainItem[] } {
  const c = res.computed;
  // 公式按方向选键：做多「入场 − 止损」、做空「止损 − 入场」（修复 F3）
  const long = res.input.side !== 'SHORT';
  // A 股标的：数量单位措辞切到 *_cn 词条（修复 M2）
  const cn = isCnStockInstrument(res.input.instrumentId);
  const suffix = currency ? ` ${currency}` : '';
  const amount = (v: string | null | undefined): string =>
    v == null || v === '' ? DASH : `${formatAmount(v)}${suffix}`;
  // 价格 / 距离 6 位有效数字；金额（预算 / 名义 / 保证金 / 盈亏）按金额格式（H5）；
  // 数量类与面板共用 formatQtyDisplay（修复 N1：6 位有效数字，小数量不再显示成 0）
  const entry = formatPrice(res.input.entry);
  const stop = formatPrice(res.input.stop);
  const distance = formatPrice(c.stopDistance);
  const qty = formatQtyDisplay(c.qty) ?? DASH;
  const theoretical = formatQtyDisplay(c.theoreticalQty) ?? DASH;

  // 理论手数与实际手数一致（最常见）时用单句文案，避免同一个数说两遍（R1）；
  // 不同（被收敛降过手数）才用双值文案解释差在哪。A 股切 *_cn 词条（M2）。
  // 整手取整把数量压成 0 时（M4）改用零值句——「实际按 0 股执行」读起来像要下 0 股的单
  const qtyIsZero = c.qty != null && c.qty !== '' && Number.isFinite(Number(c.qty)) && Number(c.qty) === 0;
  const qtyItem: ExplainItem = qtyIsZero
    ? { key: cn ? 'zone_explain_qty_zero_cn' : 'zone_explain_qty_zero', params: { budget: amount(c.riskBudget), distance, theoretical } }
    : qty === theoretical
      ? { key: cn ? 'zone_explain_qty_single_cn' : 'zone_explain_qty_single', params: { budget: amount(c.riskBudget), distance, qty } }
      : { key: cn ? 'zone_explain_qty_cn' : 'zone_explain_qty', params: { budget: amount(c.riskBudget), distance, theoretical, qty } };

  const items: ExplainItem[] = [
    {
      key: 'zone_explain_budget',
      // 百分比 = 预算 ÷ 权益（修复 M6）：后端 riskPct 是收敛后实际数量的风险占比，
      // 数量被收敛降过（甚至为 0）时两者不一致，「权益 × 百分比 = 最多亏」必须用预算口径
      params: { budget: amount(c.riskBudget), equity: amount(res.input.equity), riskPct: pctOfEquity(c.riskBudget, res.input.equity, c.riskPct) },
    },
    {
      key: cn
        ? long ? 'zone_explain_per_unit_long_cn' : 'zone_explain_per_unit_short_cn'
        : long ? 'zone_explain_per_unit_long' : 'zone_explain_per_unit_short',
      params: { entry, stop, distance, stopPct: formatPctText(c.stopPct) },
    },
    qtyItem,
  ];
  // 收敛说明：保证金顶到上限被自动降手数（convergeReason=MARGIN_CAP）或其它账户约束；
  // 数量为 0 时「已自动把手数降到 0」读不通（M4），跳过不输出
  if (c.converged && !qtyIsZero) {
    items.push(
      c.convergeReason === 'MARGIN_CAP'
        ? { key: cn ? 'zone_explain_converged_cn' : 'zone_explain_converged', params: { cap: formatPctText(c.uCapPct), qty } }
        : { key: cn ? 'zone_explain_converged_generic_cn' : 'zone_explain_converged_generic', params: { qty } },
    );
  }
  items.push(
    { key: cn ? 'zone_explain_notional_cn' : 'zone_explain_notional', params: { qty, entry, notional: amount(c.notional) } },
    {
      key: 'zone_explain_margin',
      params: {
        notional: amount(c.notional),
        leverage: trimNumber(res.input.leverage),
        margin: amount(c.margin),
        usage: formatPctText(c.marginUsagePct),
        cap: formatPctText(c.uCapPct),
      },
    },
  );
  if (c.rr != null) {
    items.push({
      key: long ? 'zone_explain_rr_calc_long' : 'zone_explain_rr_calc_short',
      params: { target: formatPrice(res.input.target), entry, stop, rr: formatRatio(c.rr) },
    });
  }
  items.push(
    // 盈亏金额都已含来回手续费（后端口径：盈利 = 手数 × 盈利距离 − 费用、
    // 亏损 = 手数 × 止损距离 + 费用），在句内一并说明，避免用户自己另加减一次（R2）
    { key: 'zone_explain_pnl', params: { profit: amount(c.expectedProfit), loss: amount(c.expectedLoss), fees: amount(c.fees) } },
    { key: 'zone_explain_fees', params: { fees: amount(c.fees) } },
  );
  return { items };
}

// ---- §16.3 拦截规则 → 人话 ----

/** 检查 code → DICT 人话标题键（未知 code 兜底「有一项账户规则检查没有通过」）。 */
const CHECK_TITLE_KEYS: Record<string, string> = {
  LIQ_BUFFER: 'zone_check_liq_buffer',
  RISK_TIER_MATCH: 'zone_check_risk_tier_match',
  RR_MIN: 'zone_check_rr_min',
  MIN_QTY: 'zone_check_min_qty',
  MIN_NOTIONAL: 'zone_check_min_notional',
  CASH_SUFFICIENT: 'zone_check_cash_sufficient',
  MARGIN_CAP: 'zone_check_margin_cap',
  // 防御性补齐（修复 N3）：当前浮窗固定 stopMode=PRICE 不带 ATR，这 4 条暂时走不到；
  // 中文措辞与 shared/enumLabels.ts 的 RISK_CHECK_LABELS 保持一致
  ENTRY_OUTSIDE_ZONE: 'zone_check_entry_outside_zone',
  STOP_DISTANCE_DEVIATION: 'zone_check_stop_distance_deviation',
  CONCENTRATION: 'zone_check_concentration',
  CORRELATION: 'zone_check_correlation',
};

export function checkTitleKey(code: string): string {
  return CHECK_TITLE_KEYS[code] ?? 'zone_check_unknown';
}

/**
 * 后端 detail 句子的人话化：把夹在中文句子里的原始记号换成中文标签——
 * 风险等级 LOW/MEDIUM/HIGH、周期档 SCALP/INTRADAY/SWING/POSITION、`R:R`、`1.67x`。
 * 中文模式才替换；后端句子本身是中文，英文界面原样透出。
 */
export function humanizeDetail(detail: string, lang: UiLang): string {
  if (lang !== 'zh') return detail;
  return detail
    .replace(/\b(LOW|MEDIUM|HIGH)\b/g, (code) => enumLabel(RISK_LEVEL_LABELS, code, 'zh'))
    .replace(/\b(SCALP|INTRADAY|SWING|POSITION)\b/g, (code) => enumLabel(PERIOD_TIER_LABELS, code, 'zh'))
    .replace(/\bR:R\b/g, '盈亏比')
    .replace(/(\d+(?:\.\d+)?)x(?![\w.])/g, '$1 倍');
}

/** 一条未通过检查的解释条目：人话标题 + 人话化后的后端补充句。 */
function checkConditions(ch: CheckView, lang: UiLang): ZoneCondition[] {
  const tone: ZoneResultTone = ch.blocking ? 'bad' : 'warn';
  const out: ZoneCondition[] = [{ tone, key: checkTitleKey(ch.code) }];
  const detail = ch.detail ? humanizeDetail(ch.detail, lang) : '';
  if (detail) out.push({ tone, text: detail });
  return out;
}

// ---- §16.5 生成结果解释 ----

/**
 * 「按当前策略生成」后的结论解释：
 * - local：没选账户（result 为 null）只画了本地区域；
 * - pass / warned / blocked：按 verdict 与检查项判定；
 * - conditions 按 趋势方向 → 结构位置 → 风控数值 排序，被拦截时拦截项置前；
 * - adjustments：后端结构化建议（可选）→ 换点位（多策略）→ 放弃；
 *   后端未升级时降级为 suggestions 文本。
 * `t` 由组件注入（DICT 单一来源），单测用词典桩。
 */
export function explainZoneResult(input: {
  seed: PositionZoneSeed | null;
  direction: ZoneDirection;
  result: CalculationResult | null;
  /** 未选账户时本地区域的 R:R（null = 算不出来）。 */
  localRr: number | null;
  minRr: number;
  hasOtherSeeds: boolean;
  labels?: ZoneExplainLabels;
  lang: UiLang;
  t: (key: string) => string;
}): ZoneResultExplanation {
  const { seed, direction, result, localRr, minRr, hasOtherSeeds, labels, lang, t } = input;

  // 调整动作骨架：多策略 → 换一个入场点；始终 → 放弃这个方案
  let adjustments: ZoneAdjustment[] = [];
  if (hasOtherSeeds) adjustments.push({ kind: 'SWITCH_SOURCE', key: 'zone_adjust_switch' });
  adjustments.push({ kind: 'GIVE_UP', key: 'zone_adjust_give_up' });

  // local：只画了本地区域，算不了手数；给出本地盈亏比是否达标的判断
  if (result == null) {
    // 本地盈亏比达标判断与后端同口径（4 位小数，修复 M3a）：避免「显示 2.5 却说低于 2.5」
    const rrOk = localRr != null && meetsMinRr(localRr, minRr);
    return {
      outcome: 'local',
      headline: { key: 'zone_result_local' },
      conditions: [
        {
          tone: rrOk ? 'ok' : 'warn',
          key: rrOk ? 'zone_result_local_rr_ok' : 'zone_result_local_rr_low',
          params: { rr: localRr != null ? formatRatio(localRr) : DASH, min: formatRatio(minRr) },
        },
      ],
      adjustments,
      suggestions: [],
    };
  }

  const c = result.computed;
  const amount = (v: string | null | undefined): string =>
    v == null || v === '' ? DASH : formatAmount(v);
  const verdict = result.verdict;
  const blocking = verdict.checks.filter((ch) => !ch.pass && ch.blocking);
  const warnedChecks = verdict.checks.filter((ch) => !ch.pass && !ch.blocking);
  const blocked = verdict.allowed === false;

  // 条件条目：趋势方向 → 结构位置 → 风控数值
  const directionCondition: ZoneCondition =
    seed && seed.signalName && seed.direction === direction
      ? {
          tone: 'ok',
          key: seed.direction === 'LONG' ? 'zone_result_cond_strategy_long' : 'zone_result_cond_strategy_short',
          params: { name: seed.signalName, time: formatSeedTime(seed.anchorTime) },
        }
      : { tone: 'ok', key: 'zone_result_cond_manual_side' };
  const structure = seed ? explainSeedPricing(seed, labels).stop : null;
  const riskConditions: ZoneCondition[] = blocked
    ? []
    : [
        // 百分比由同一个数除出来（expectedLoss ÷ 权益，修复 W6e-1）；equity 无效兜底后端 riskPct
        { tone: 'ok', key: 'zone_result_cond_risk', params: { loss: amount(c.expectedLoss), riskPct: pctOfEquity(c.expectedLoss, result.input.equity, c.riskPct) } },
        { tone: 'ok', key: 'zone_result_cond_stop_pct', params: { stopPct: formatPctText(c.stopPct) } },
        ...(c.rr != null
          ? [{ tone: 'ok', key: 'zone_result_cond_rr', params: { rr: formatRatio(c.rr), min: formatRatio(minRr) } } as ZoneCondition]
          : []),
        { tone: 'ok', key: 'zone_result_cond_margin', params: { usage: formatPctText(c.marginUsagePct), cap: formatPctText(c.uCapPct) } },
        { tone: 'ok', key: 'zone_result_cond_cash', params: { margin: amount(c.margin), equity: amount(result.input.equity) } },
      ];
  const checkItems: ZoneCondition[] = [
    ...blocking.flatMap((ch) => checkConditions(ch, lang)),
    ...warnedChecks.flatMap((ch) => checkConditions(ch, lang)),
  ];

  // 被拦截时拦截项置前（先说卡点，再给上下文）；通过时按趋势 → 结构 → 风控。
  // 结构位说明是中性描述，两个分支都用 ok 语气——红色只留给真正的拦截项（修复 F4）
  const conditions: ZoneCondition[] = blocked
    ? [...checkItems, directionCondition, ...(structure ? [{ tone: 'ok' as ZoneResultTone, key: structure.key, params: structure.params }] : [])]
    : [directionCondition, ...(structure ? [{ tone: 'ok' as ZoneResultTone, key: structure.key, params: structure.params }] : []), ...riskConditions, ...checkItems];

  let headline: ExplainItem;
  let outcome: ZoneResultOutcome;
  if (blocked) {
    outcome = 'blocked';
    const firstBlocking = blocking[0] ?? warnedChecks[0] ?? null;
    headline = {
      key: 'zone_result_blocked',
      params: { reason: firstBlocking ? t(checkTitleKey(firstBlocking.code)) : t('zone_check_unknown') },
    };
  } else if (warnedChecks.length > 0) {
    outcome = 'warned';
    headline = { key: 'zone_result_warned', params: { count: warnedChecks.length } };
  } else {
    outcome = 'pass';
    headline = { key: 'zone_result_pass' };
  }

  // 通过的方案没有需要调整的东西，不出任何调整按钮（修复 M10）；提醒 / 拦截照旧
  if (outcome === 'pass') {
    return { outcome, headline, conditions, adjustments: [], suggestions: [] };
  }

  // 后端结构化建议（可选）：LEVERAGE / STOP / TARGET → 一键应用（修复 R4）。
  // 与文字建议并列而非互斥：后端约定「每个未通过检查二选一」，无法数值化的检查
  // （MIN_QTY / MIN_NOTIONAL 等）只出现在 suggestions 里，不能被结构化建议挤掉。
  const suggestions: string[] =
    verdict.suggestions.length > 0 ? verdict.suggestions.map((s) => humanizeDetail(s, lang)) : [];
  const structured = verdict.adjustments;
  if (structured && structured.length > 0) {
    const mapped: ZoneAdjustment[] = [];
    const seenKinds = new Set<string>();
    for (const adj of structured) {
      // 同一 kind 只保留第一条（按钮以 kind 为 key；后端约定每种最多一条，前端防御）
      if (seenKinds.has(adj.kind)) continue;
      seenKinds.add(adj.kind);
      if (adj.kind === 'LEVERAGE') {
        mapped.push({ kind: 'LEVERAGE', key: 'zone_adjust_leverage', params: { value: formatPrice(adj.value) }, apply: { leverage: adj.value } });
      } else if (adj.kind === 'STOP') {
        mapped.push({ kind: 'STOP', key: 'zone_adjust_stop', params: { value: formatPrice(adj.value) }, apply: { stop: adj.value } });
      } else if (adj.kind === 'TARGET') {
        mapped.push({ kind: 'TARGET', key: 'zone_adjust_target', params: { value: formatPrice(adj.value) }, apply: { target: adj.value } });
      }
    }
    adjustments = [...mapped, ...adjustments];
  }

  return { outcome, headline, conditions, adjustments, suggestions };
}

/**
 * 浮窗标题栏的盈亏比文本（修复 M8）：有计算结果时直接用后端返回的 rr
 * （与面板 / 结论同一个数，避免标题自算出另一个值）；无结果（未选账户的
 * 本地区域）才用表单当前三个价格（取整后的字符串）做本地计算。都算不出 → '—'。
 */
export function zoneTitleRr(
  calcRr: string | null | undefined,
  formEntry: string,
  formStop: string,
  formTarget: string,
): string {
  if (calcRr != null && calcRr !== '') return formatRatio(calcRr);
  return formatRatio(localRr(Number(formEntry), Number(formStop), Number(formTarget)));
}
