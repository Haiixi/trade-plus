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
