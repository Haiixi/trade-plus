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
