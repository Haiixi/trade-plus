/**
 * MACD over a plain price series (分时价序列).
 * 分时数据不是 K 线（无高低价），因此副图指标只用基于收盘价的 MACD：
 * EMA12/EMA26/DIF/DEA9，DEA 以首个 DIF 值为种子，与主站 K 线口径一致的前端轻量实现。
 * 输出与输入等长，暖机段为 null。
 */
export type MacdSeries = {
  dif: (number | null)[];
  dea: (number | null)[];
  hist: (number | null)[];
};

export function ema(values: number[], period: number): (number | null)[] {
  const out: (number | null)[] = new Array(values.length).fill(null);
  if (values.length === 0 || period <= 0) return out;
  const k = 2 / (period + 1);
  let prev: number | null = null;
  for (let i = 0; i < values.length; i++) {
    prev = prev == null ? values[i] : prev + k * (values[i] - prev);
    out[i] = prev;
  }
  return out;
}

export function computeTrendMacd(
  prices: number[],
  fast = 12,
  slow = 26,
  signal = 9,
): MacdSeries {
  const n = prices.length;
  const dif: (number | null)[] = new Array(n).fill(null);
  const dea: (number | null)[] = new Array(n).fill(null);
  const hist: (number | null)[] = new Array(n).fill(null);
  if (n === 0) return { dif, dea, hist };

  const fastEma = ema(prices, fast);
  const slowEma = ema(prices, slow);

  let deaSeed: number | null = null;
  for (let i = 0; i < n; i++) {
    const f = fastEma[i];
    const s = slowEma[i];
    if (f == null || s == null) continue;
    const d = f - s;
    dif[i] = d;
    if (deaSeed == null) {
      deaSeed = d;
    } else {
      const k = 2 / (signal + 1);
      deaSeed = deaSeed + k * (d - deaSeed);
    }
    dea[i] = deaSeed;
    hist[i] = d - deaSeed;
  }
  return { dif, dea, hist };
}
