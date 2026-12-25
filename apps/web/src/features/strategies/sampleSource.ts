/** Default PYTHON sample: dual MA crossover (works with subscription mount). */
export const SAMPLE_ON_BAR_SOURCE = `def on_bar(ctx):
    bars = ctx["bars"]
    if len(bars) < 60:
        return {"side": "FLAT"}
    closes = [float(b["close"]) for b in bars]

    def sma(n):
        return sum(closes[-n:]) / n

    fast, slow = sma(10), sma(30)
    prev_fast = sum(closes[-11:-1]) / 10
    prev_slow = sum(closes[-31:-1]) / 30
    if prev_fast <= prev_slow and fast > slow:
        return {"side": "BUY", "strength": "0.7", "reason": "ma10_cross_up_ma30"}
    if prev_fast >= prev_slow and fast < slow:
        return {"side": "SELL", "strength": "0.7", "reason": "ma10_cross_down_ma30"}
    return {"side": "FLAT"}
`;

export const SAMPLE_PINE_SOURCE = `//@version=5
fast = ta.sma(close, 10)
slow = ta.sma(close, 30)
ta.crossover(fast, slow)
ta.crossunder(fast, slow)
`;

export const SAMPLE_AISCRIPT_SOURCE = `{
  "kind": "sma_cross",
  "fast": 10,
  "slow": 30
}
`;

/** 策略新建入口的模板标识：默认双均线交叉 / MACD 金叉买、死叉卖。 */
export type StrategyTemplateId = 'default' | 'macd_cross';

export const DEFAULT_STRATEGY_TEMPLATE: StrategyTemplateId = 'default';

/**
 * MACD 金叉买 / 死叉卖策略模板（PYTHON 方言，默认使用内置 MACD 12/26/9）。
 * 模板真源只保留这一份：web 新建入口与 runtime/python 的 runner 级测试都从这里取源码。
 * 引用名称使用指标页复制内置 MACD 时的默认名称「MACD 副本」；不向 ctx["indicator"] 传参，
 * 由自定义指标自身的默认参数（复制内置 MACD 后为 12/26/9）决定。
 */
export const MACD_CROSS_TEMPLATE = `"""MACD 金叉买 / 死叉卖策略模板（默认参数 12/26/9）。

使用前提：
1. 先在「指标」页把内置 MACD 复制为自定义指标，并保持名称与下方
   ctx["indicator"]("MACD 副本") 的引用一致（默认复制名就是「MACD 副本」）；
   如果改了自定义指标名称，请同步修改本策略里的引用名称。
2. 金叉买入、死叉卖出：DIF 上穿 DEA 记金叉（BUY），DIF 下穿 DEA 记死叉（SELL）。
   只使用当前已收盘 K 线及之前的数据，不读取未来 K 线，也不 import 其他模块。
3. 空仓遇到死叉时，AUTO 执行模式会自动开空。这是 F-100 交易方向约束待用户裁决的
   既有行为；当前可用规避方式是改用 MANUAL 执行模式，或忽略空仓死叉生成的草稿。
4. 信号仅在 K 线收盘后 300 秒新鲜度窗口内被计划轮询处理，且单订阅每日最多 3 条
   开仓计划（B23）；超出窗口或上限时只记影子单，不补单。止损缺省走既有 ATR 回退逻辑。
"""


def on_bar(ctx):
    pts = ctx["indicator"]("MACD 副本")
    if len(pts) < 2:
        return {"side": "FLAT"}
    prev_values = pts[-2]["values"]
    last_values = pts[-1]["values"]
    dif_prev = float(prev_values["dif"])
    dea_prev = float(prev_values["dea"])
    dif = float(last_values["dif"])
    dea = float(last_values["dea"])
    if dif_prev <= dea_prev and dif > dea:
        return {"side": "BUY", "strength": "0.6", "reason": "macd_golden_cross"}
    if dif_prev >= dea_prev and dif < dea:
        return {"side": "SELL", "strength": "0.6", "reason": "macd_dead_cross"}
    return {"side": "FLAT"}
`;


/** 平台内置形态策略复制时使用：平台源码是图表脚本（init/step），不能直接当 on_bar 策略跑。 */
export const PLATFORM_TREND_TEMPLATE = `"""趋势策略模板（由平台策略复制生成）。

平台内置策略「超级趋势特殊形态」是图表脚本（init/step），不是策略运行器要求的
on_bar(ctx) 脚本，因此复制时要换成可执行模板。这里用 ATR 通道突破给出趋势信号，
可在「代码」页继续修改参数与逻辑。
"""


def on_bar(ctx):
    bars = ctx["bars"]
    if len(bars) < 40:
        return {"side": "FLAT"}
    period = 14
    mult = 3.0
    trs = []
    for i in range(1, len(bars)):
        high = float(bars[i]["high"])
        low = float(bars[i]["low"])
        prev_close = float(bars[i - 1]["close"])
        trs.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
    atr = sum(trs[-period:]) / float(period)
    closes = [float(b["close"]) for b in bars]
    price = closes[-1]
    prev = closes[-2]
    mid = (float(bars[-1]["high"]) + float(bars[-1]["low"])) / 2.0
    upper = mid + mult * atr
    lower = mid - mult * atr
    if prev <= upper and price > upper:
        return {
            "side": "BUY",
            "strength": "0.8",
            "reason": "break_atr_upper",
            "stop": f"{price - 1.5 * atr:.8f}",
            "target": f"{price + 3.0 * atr:.8f}",
        }
    if prev >= lower and price < lower:
        return {
            "side": "SELL",
            "strength": "0.8",
            "reason": "break_atr_lower",
            "stop": f"{price + 1.5 * atr:.8f}",
            "target": f"{price - 3.0 * atr:.8f}",
        }
    return {"side": "FLAT"}
`;

export function sampleSourceForDialect(dialect: string): string {
  switch (dialect) {
    case 'PINE_SCRIPT':
    case 'PINE_LIKE':
      return SAMPLE_PINE_SOURCE;
    case 'AISCRIPT':
      return SAMPLE_AISCRIPT_SOURCE;
    default:
      return SAMPLE_ON_BAR_SOURCE;
  }
}

/**
 * 新建入口的纯函数：按方言与所选模板生成源码。
 * - 默认模板与既有 sampleSourceForDialect 完全一致（PYTHON 为双均线交叉）；
 * - 只有 PYTHON（默认）方言支持 MACD 模板；PINE/PINE_LIKE/AISCRIPT 始终返回既有示例；
 * - 切换方言时调用方直接使用 sampleSourceForDialect，从而回到既有示例并重置模板。
 */
export function strategyTemplateSource(
  dialect: string,
  template: StrategyTemplateId,
): string {
  const isPythonDialect =
    dialect !== 'PINE_SCRIPT' && dialect !== 'PINE_LIKE' && dialect !== 'AISCRIPT';
  if (template === 'macd_cross' && isPythonDialect) {
    return MACD_CROSS_TEMPLATE;
  }
  return sampleSourceForDialect(dialect);
}
