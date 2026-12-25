/**
 * 交易周期 / 高周期（HTF）换算：与 runtime/python/.../analysis/trend_core.py
 * 的 core_htf_interval 保持完全一致。
 *
 * 说明：交易/订阅选择的周期是「执行周期」；趋势 + SMC 类策略内部的高周期
 * 不是固定 4h，而是按执行周期自动换算（5m 执行 → 15m HTF，1h 执行 → 4h HTF）。
 */

const HTF_TABLE: Record<string, string> = {
  '1m': '5m',
  '5m': '15m',
  '15m': '1h',
  '1h': '4h',
  '4h': '1d',
  '1d': '1w',
  '1w': '1w',
};

function intervalSeconds(raw: string): number {
  if (!raw) return 0;
  const suffix = raw.slice(-1);
  if (['m', 'h', 'H', 'd', 'D', 'w', 'W'].includes(suffix)) {
    const amountText = raw.slice(0, -1);
    if (!/^\d+$/.test(amountText)) return 0;
    const amount = Number(amountText);
    if (suffix === 'm') return amount * 60;
    if (suffix === 'h' || suffix === 'H') return amount * 3600;
    if (suffix === 'd' || suffix === 'D') return amount * 86400;
    return amount * 604800;
  }
  if (/^\d+$/.test(raw)) return Number(raw) * 60;
  return 0;
}

/** 执行周期 → 策略内部 HTF 周期；未知周期与后端一致回退到 1h。 */
export function htfIntervalFor(interval: string | null | undefined): string {
  const raw = (interval ?? '').trim();
  if (HTF_TABLE[raw]) return HTF_TABLE[raw];
  const span = intervalSeconds(raw);
  if (span <= 0) return '1h';
  const target = span * 4;
  if (target % 604800 === 0) return `${target / 604800}w`;
  if (target % 86400 === 0) return `${target / 86400}d`;
  if (target % 3600 === 0) return `${target / 3600}h`;
  return `${Math.max(1, Math.floor(target / 60))}m`;
}

/** 策略名是否属于趋势 + SMC 系列（该系列使用自动换算的 HTF）。 */
export function usesAutoHtf(strategyName: string | null | undefined): boolean {
  const compact = (strategyName ?? '').replace(/\s+/g, '').toLowerCase();
  return (
    compact.includes('趋势+smc') ||
    compact.includes('trend+smc') ||
    compact.includes('trend_smc')
  );
}

/** 策略名是否带平台组槽位后缀（MTF / HTF 模板名）。 */
export function hasTemplateTimeframeName(strategyName: string | null | undefined): boolean {
  return /(MTF|HTF)/i.test(strategyName ?? '');
}
