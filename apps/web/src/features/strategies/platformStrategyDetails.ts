/** 平台策略详情文案（按 builtinKey 区分；规则/参数元数据仍以后端为准）。 */

export type LocalizedText = { zh: string; en: string };

export type PlatformStrategyDetailCopy = {
  category: LocalizedText;
  summary: LocalizedText;
  rules: LocalizedText[];
  entry: LocalizedText;
  stopLoss: LocalizedText;
  takeProfit: LocalizedText;
  notes: LocalizedText[];
};

const DETAILS: Record<string, PlatformStrategyDetailCopy> = {
  TREND_SMC_COMBO: {
    category: { zh: 'V1 正式联动策略（基准）', en: 'V1 production combo (baseline)' },
    summary: {
      zh: '执行周期 Supertrend + 高周期 Supertrend 方向 + SMC 结构/区域联动；V1 基准版本，保持原逻辑不变。',
      en: 'Execution Supertrend + higher-timeframe Supertrend bias + SMC structure/zones. V1 baseline, unchanged.',
    },
    rules: [
      {
        zh: '执行周期 Supertrend（ATR 14，倍数 3.0）判断方向。',
        en: 'Execution-timeframe Supertrend (ATR 14, multiplier 3.0) sets the direction.',
      },
      {
        zh: '按执行周期自动换算高周期 HTF（1m→5m、5m→15m、15m→1h、1h→4h、4h→1d、1d→1w），在 HTF 上跑 Supertrend（ATR 14，3.0）得到高周期方向。',
        en: 'Derives the higher-timeframe HTF from execution (1m→5m, 5m→15m, 15m→1h, 1h→4h, 4h→1d, 1d→1w) and runs Supertrend (ATR 14, 3.0) on it for higher-timeframe bias.',
      },
      {
        zh: 'SMC 用右侧 3 根确认的交替摆动高低点；当前收盘突破摆动高点 = 看涨 BOS/CHoCH，跌破摆动低点 = 看跌 BOS/CHoCH。',
        en: 'SMC uses 3-right-bar confirmed alternating swing highs/lows; a close beyond a swing high/low is a bullish/bearish BOS or CHoCH.',
      },
      {
        zh: '执行周期趋势、HTF 趋势、结构触发三者同向才出信号；溢价/折价过滤逆势 CHoCH；数据缺口不出信号。',
        en: 'Signal requires execution trend, HTF trend and structure trigger to align; premium/discount filters counter-trend CHoCH; data gaps suppress signals.',
      },
      {
        zh: '共享区域引擎在入场后方选择最近的 OB / FVG / SWING / STRUCTURE 有效区域。',
        en: 'The shared zone engine selects the nearest valid OB / FVG / SWING / STRUCTURE zone behind entry.',
      },
    ],
    entry: {
      zh: '收盘确认突破且三项同向，按当前收盘价入场。',
      en: 'Close-confirmed break with all three aligned; entry at the confirmed close.',
    },
    stopLoss: {
      zh: '区域外沿 ∓ 缓冲；止损距离超过 8% 放弃。',
      en: 'Zone outer edge +/- buffer; skip if stop distance exceeds 8%.',
    },
    takeProfit: {
      zh: '2.5R（riskReward 可调 1–5）。',
      en: '2.5R (riskReward configurable from 1 to 5).',
    },
    notes: [
      {
        zh: '冷却 8 根 K 线；V1 不包含 V2 的 Sweep / IDM / 入场确认 / 区域接近过滤。',
        en: '8-bar cooldown; V1 does not include V2 sweep / IDM / entry confirmation / zone proximity filters.',
      },
    ],
  },
  TREND_SMC_COMBO_V2: {
    category: { zh: 'V2 实验副本（独立，不影响 V1）', en: 'V2 experimental copy (independent from V1)' },
    summary: {
      zh: '在 V1 基础上新增 Sweep、IDM、入场确认、区域接近与多目标元数据；独立版本，默认严格过滤。',
      en: 'Adds sweep, IDM, entry confirmation, zone proximity and multi-target metadata on top of V1. Independent, strict filters by default.',
    },
    rules: [
      {
        zh: '继承 V1：执行周期 + 自动换算的 HTF Supertrend 同向、SMC BOS/CHoCH、区域止损。',
        en: 'Inherits V1: execution + auto-derived HTF Supertrend alignment, SMC BOS/CHoCH, zone stop.',
      },
      {
        zh: '要求同向 BSL/SSL Sweep（requireSweep=true，向前回看 sweepLookback=12 根）。',
        en: 'Requires a matching BSL/SSL sweep (requireSweep=true, sweepLookback=12 bars).',
      },
      {
        zh: '可选 IDM 内部诱导（requireIdm=false；内部摆动右侧 2 根确认、回看 24 根）。',
        en: 'Optional IDM (requireIdm=false; internal swings confirmed 2 bars right, 24-bar lookback).',
      },
      {
        zh: 'BOS/CHoCH 后 eventMaxAge=12 根内允许回踩；入场价需接近区域（zoneProximityRatio=0.30）。',
        en: 'Retest allowed within eventMaxAge=12 bars after BOS/CHoCH; entry must be near the zone (zoneProximityRatio=0.30).',
      },
      {
        zh: '要求 Pin Bar / 吞没 / 收盘收回确认（requireConfirmation=true），entry_mode=V2_CONFIRM_CLOSE。',
        en: 'Requires pin bar / engulfing / close reclaim confirmation (requireConfirmation=true), entry_mode=V2_CONFIRM_CLOSE.',
      },
    ],
    entry: {
      zh: 'V2 确认收盘入场（V2_CONFIRM_CLOSE），信号附带 v2.sequence 序列元数据。',
      en: 'V2 confirmed-close entry (V2_CONFIRM_CLOSE); payload includes v2.sequence metadata.',
    },
    stopLoss: {
      zh: '区域外沿 ∓ 缓冲；止损距离超过 8% 放弃。',
      en: 'Zone outer edge +/- buffer; skip if stop distance exceeds 8%.',
    },
    takeProfit: {
      zh: 'TP1=1R(50%)、TP2=2.5R(30%)、TP3=3.5R(20%)；当前仅信号元数据，尚未接入分批执行，计划仍使用单 target。',
      en: 'TP1=1R(50%), TP2=2.5R(30%), TP3=3.5R(20%); currently metadata only, not split execution, plans still use single target.',
    },
    notes: [
      {
        zh: '默认严格过滤可能出现 0 信号；做 A/B 时可逐项关闭 requireSweep / requireZoneProximity / requireConfirmation。',
        en: 'Strict defaults may produce zero signals; toggle requireSweep / requireZoneProximity / requireConfirmation off for A/B tests.',
      },
      {
        zh: '独立 builtinKey，不进入 TREND_SMC 策略组，默认 execution=OFF、不自动订阅。',
        en: 'Dedicated builtinKey, not in the TREND_SMC group; execution=OFF by default with no auto-subscription.',
      },
    ],
  },
  TREND_SMC_MTF: {
    category: { zh: 'V1 多周期组 · MTF 槽位模板', en: 'V1 multi-timeframe group · MTF slot template' },
    summary: {
      zh: '与 V1 主策略共用同一份 trend_smc_combo.py，仅角色和默认周期不同。',
      en: 'Shares the same trend_smc_combo.py source as V1; differs only in role and default interval.',
    },
    rules: [
      {
        zh: '同一套趋势 + SMC 联动规则：Supertrend 执行/HTF 方向、SMC BOS/CHoCH、区域止损。',
        en: 'Same Trend + SMC rules: Supertrend execution/HTF bias, SMC BOS/CHoCH, zone stop.',
      },
      {
        zh: '策略角色 MTF，平台模板默认周期 1h，属于 TREND_SMC 策略组；实际执行周期由交易/订阅选择。',
        en: 'MTF role, platform template default interval 1h, member of the TREND_SMC group; actual execution interval comes from the trade/subscription.',
      },
      {
        zh: '平台参数元数据未单列（0 项），沿用脚本默认常量 ATR 14 / 倍数 3.0 / RR 2.5 / 冷却 8。',
        en: 'No separate parameter metadata (0 params); uses script defaults ATR 14 / multiplier 3.0 / RR 2.5 / cooldown 8.',
      },
    ],
    entry: {
      zh: '与 V1 相同：收盘确认突破且执行周期/HTF/结构三项同向。',
      en: 'Same as V1: close-confirmed break with execution, HTF and structure aligned.',
    },
    stopLoss: {
      zh: '区域外沿 ∓ 缓冲；止损距离超过 8% 放弃。',
      en: 'Zone outer edge +/- buffer; skip if stop distance exceeds 8%.',
    },
    takeProfit: {
      zh: '2.5R。',
      en: '2.5R.',
    },
    notes: [
      {
        zh: '是 V1 多周期组的槽位模板，不是独立新策略；模板默认周期不代表固定执行周期，实际按交易/订阅周期运行；平台模板默认 execution=OFF、不自动订阅。',
        en: 'A slot template for the V1 multi-timeframe group, not a new standalone strategy; the template default interval is not a fixed execution interval — actual execution uses the trade/subscription interval; platform templates run OFF by default with no auto-subscription.',
      },
    ],
  },
  TREND_SMC_HTF: {
    category: { zh: 'V1 多周期组 · HTF 槽位模板', en: 'V1 multi-timeframe group · HTF slot template' },
    summary: {
      zh: '与 V1 主策略共用同一份 trend_smc_combo.py，仅角色和默认周期不同。',
      en: 'Shares the same trend_smc_combo.py source as V1; differs only in role and default interval.',
    },
    rules: [
      {
        zh: '同一套趋势 + SMC 联动规则：Supertrend 执行/HTF 方向、SMC BOS/CHoCH、区域止损。',
        en: 'Same Trend + SMC rules: Supertrend execution/HTF bias, SMC BOS/CHoCH, zone stop.',
      },
      {
        zh: '策略角色 HTF，平台模板默认周期 4h，属于 TREND_SMC 策略组；实际执行周期由交易/订阅选择，策略内 HTF 仍按执行周期自动换算。',
        en: 'HTF role, platform template default interval 4h, member of the TREND_SMC group; actual execution interval comes from the trade/subscription, and the in-strategy HTF is still derived from execution.',
      },
      {
        zh: '平台参数元数据未单列（0 项），沿用脚本默认常量 ATR 14 / 倍数 3.0 / RR 2.5 / 冷却 8。',
        en: 'No separate parameter metadata (0 params); uses script defaults ATR 14 / multiplier 3.0 / RR 2.5 / cooldown 8.',
      },
    ],
    entry: {
      zh: '与 V1 相同：收盘确认突破且执行周期/HTF/结构三项同向。',
      en: 'Same as V1: close-confirmed break with execution, HTF and structure aligned.',
    },
    stopLoss: {
      zh: '区域外沿 ∓ 缓冲；止损距离超过 8% 放弃。',
      en: 'Zone outer edge +/- buffer; skip if stop distance exceeds 8%.',
    },
    takeProfit: {
      zh: '2.5R。',
      en: '2.5R.',
    },
    notes: [
      {
        zh: '是 V1 多周期组的槽位模板，不是独立新策略；模板默认周期不代表固定执行周期，实际按交易/订阅周期运行；平台模板默认 execution=OFF、不自动订阅。',
        en: 'A slot template for the V1 multi-timeframe group, not a new standalone strategy; the template default interval is not a fixed execution interval — actual execution uses the trade/subscription interval; platform templates run OFF by default with no auto-subscription.',
      },
    ],
  },
  PURE_TREND_BASELINE: {
    category: { zh: '研究对照基线 · 纯趋势', en: 'Research baseline · Pure Trend' },
    summary: {
      zh: '只使用执行周期 Supertrend，不读取 SMC 结构和区域，用于 B42/B44 对照实验。',
      en: 'Uses execution Supertrend only, ignoring SMC structure and zones; for B42/B44 comparison experiments.',
    },
    rules: [
      {
        zh: '执行周期 Supertrend（ATR 14，倍数 3.0）。',
        en: 'Execution-timeframe Supertrend (ATR 14, multiplier 3.0).',
      },
      {
        zh: '方向翻转时出信号，不读取 SMC 结构、区域或 HTF。',
        en: 'Signals on direction flips; does not read SMC structure, zones or HTF.',
      },
      {
        zh: '强度固定 0.6，无平台可调参数元数据。',
        en: 'Fixed strength 0.6; no exposed parameter metadata.',
      },
    ],
    entry: {
      zh: 'Supertrend 方向翻转时的收盘价。',
      en: 'Close price when Supertrend direction flips.',
    },
    stopLoss: {
      zh: '入场价 ∓ 1.5×ATR；止损距离超过 8% 放弃。',
      en: 'Entry +/- 1.5x ATR; skip if stop distance exceeds 8%.',
    },
    takeProfit: {
      zh: '2.0R。',
      en: '2.0R.',
    },
    notes: [
      {
        zh: 'B42 三组对照实验中的“纯趋势”基线，仅用于研究对比。',
        en: 'The pure-trend baseline in the B42 three-way comparison; research only.',
      },
    ],
  },
  PURE_SMC_BASELINE: {
    category: { zh: '研究对照基线 · 纯 SMC', en: 'Research baseline · Pure SMC' },
    summary: {
      zh: '只使用结构 BOS/CHoCH + 区域止损，不读取趋势方向，用于 B42/B45 对照实验。',
      en: 'Uses structure BOS/CHoCH + zone stop only, ignoring trend direction; for B42/B45 comparison experiments.',
    },
    rules: [
      {
        zh: '结构摆动高低点用右侧 3 根确认，当前收盘突破产生 BOS/CHoCH。',
        en: 'Swing highs/lows confirmed with 3 right bars; a close beyond them produces BOS/CHoCH.',
      },
      {
        zh: '只从共享区域引擎选择入场后方的有效区域并取区域止损，不读取趋势或 HTF。',
        en: 'Selects a valid zone behind entry from the shared zone engine and uses its stop; ignores trend and HTF.',
      },
      {
        zh: '数据缺口不出信号；强度固定 0.7，无平台可调参数元数据。',
        en: 'Data gaps suppress signals; fixed strength 0.7; no exposed parameter metadata.',
      },
    ],
    entry: {
      zh: '当前收盘出现 BOS/CHoCH 信号。',
      en: 'Current close produces a BOS/CHoCH signal.',
    },
    stopLoss: {
      zh: '区域外沿 ∓ buffer；止损距离超过 8% 放弃。',
      en: 'Zone outer edge +/- buffer; skip if stop distance exceeds 8%.',
    },
    takeProfit: {
      zh: '2.0R。',
      en: '2.0R.',
    },
    notes: [
      {
        zh: 'B42 三组对照实验中的“纯 SMC”基线，仅用于研究对比。',
        en: 'The pure-SMC baseline in the B42 three-way comparison; research only.',
      },
    ],
  },
  SUPERTREND_SPECIAL_PATTERNS: {
    category: { zh: '历史独立内置策略（非趋势 + SMC）', en: 'Legacy standalone built-in (not Trend + SMC)' },
    summary: {
      zh: 'Pine v5 策略的手写 Python 移植：ATR 超级趋势 + 特殊形态确认 + TD 计数与分层止盈止损。',
      en: 'Hand-written Python port of a Pine v5 strategy: ATR Supertrend + special-pattern confirmation + TD counts and layered exits.',
    },
    rules: [
      {
        zh: '固定 Wilder ATR(10) 递归与 SuperTrend 通道（factor 控制 ATR 倍数）。',
        en: 'Fixed Wilder ATR(10) recursion with SuperTrend bands (factor controls the ATR multiplier).',
      },
      {
        zh: '特殊形态确认（15 根高低点、5 根偏移）、波段跟踪（50 根）与 TD setup 9 / countdown 13。',
        en: 'Special-pattern confirmation (15-bar highs/lows, 5-bar offset), wave tracking (50 bars) and TD setup 9 / countdown 13.',
      },
      {
        zh: '与 TREND_SMC 系列无关，不进入任何策略组，作为独立平台内置项保留。',
        en: 'Unrelated to the TREND_SMC family and not in any strategy group; retained as a standalone platform built-in.',
      },
    ],
    entry: {
      zh: '特殊形态/反转信号确认后开多或开空。',
      en: 'Opens long or short after special-pattern / reversal confirmation.',
    },
    stopLoss: {
      zh: '按原 Pine 策略的四类止损/平仓条件执行，浮盈超过 other_profit_limit（默认 1.2%）后反向信号可平仓。',
      en: 'Uses the original four stop/exit conditions; after profit exceeds other_profit_limit (default 1.2%), a reversal signal can close.',
    },
    takeProfit: {
      zh: '常规止盈约 3.3×ATR，动态止盈区间 0.8%–3.6%。',
      en: 'Normal take-profit around 3.3x ATR; dynamic profit band 0.8%-3.6%.',
    },
    notes: [
      {
        zh: '5 项参数均可调；平台模板默认 execution=OFF、不自动订阅。',
        en: 'All 5 parameters are configurable; platform template runs OFF by default with no auto-subscription.',
      },
    ],
  },
};

export function platformStrategyDetailFor(
  builtinKey: string | null | undefined,
): PlatformStrategyDetailCopy | null {
  if (!builtinKey) return null;
  return DETAILS[builtinKey] ?? null;
}

export const PLATFORM_STRATEGY_DETAIL_KEYS = Object.keys(DETAILS);
