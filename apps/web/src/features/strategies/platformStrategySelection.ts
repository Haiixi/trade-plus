import type { StrategySummary } from './types';

const EXPERIMENTAL_KEY_SUFFIX = '_V2';
const TEMPLATE_KEYS = new Set(['TREND_SMC_MTF', 'TREND_SMC_HTF']);

type PlatformStrategyLike = Pick<StrategySummary, 'builtinKey' | 'name'> &
  Partial<Pick<StrategySummary, 'timeframeRole'>>;

/** 实验策略（例如 V2 副本）不覆盖原有平台策略的默认展示顺序。 */
export function isExperimentalPlatformStrategy(strategy: PlatformStrategyLike): boolean {
  const key = strategy.builtinKey ?? '';
  return key.endsWith(EXPERIMENTAL_KEY_SUFFIX) || strategy.name.includes('实验');
}

/** 策略组槽位模板（MTF / HTF）：内部多周期组槽位，不是固定周期的独立策略。 */
export function isSlotTemplatePlatformStrategy(strategy: PlatformStrategyLike): boolean {
  const key = strategy.builtinKey ?? '';
  return TEMPLATE_KEYS.has(key) || strategy.timeframeRole === 'MTF' || strategy.timeframeRole === 'HTF';
}

/** 研究对照基线（纯趋势 / 纯 SMC）。 */
export function isBaselinePlatformStrategy(strategy: PlatformStrategyLike): boolean {
  return (strategy.builtinKey ?? '').startsWith('PURE_');
}

/** 主展示策略：非基线、非槽位模板（含实验 V2；默认选择时再排除实验）。 */
export function isPrimaryPlatformStrategy(strategy: PlatformStrategyLike): boolean {
  return !isSlotTemplatePlatformStrategy(strategy) && !isBaselinePlatformStrategy(strategy);
}

export type PlatformStrategyKind = 'main' | 'experimental' | 'baseline' | 'template';

export function platformStrategyKind(strategy: PlatformStrategyLike): PlatformStrategyKind {
  if (isExperimentalPlatformStrategy(strategy)) return 'experimental';
  if (isSlotTemplatePlatformStrategy(strategy)) return 'template';
  if (isBaselinePlatformStrategy(strategy)) return 'baseline';
  return 'main';
}

const RANK: Record<string, number> = {
  TREND_SMC_COMBO: 10,
  SUPERTREND_SPECIAL_PATTERNS: 20,
  PURE_TREND_BASELINE: 30,
  PURE_SMC_BASELINE: 40,
  TREND_SMC_MTF: 50,
  TREND_SMC_HTF: 60,
};

function orderRank(strategy: PlatformStrategyLike): number {
  if (isExperimentalPlatformStrategy(strategy)) return 100;
  return RANK[strategy.builtinKey ?? ''] ?? 70;
}

/**
 * 平台策略展示顺序：主策略（V1 正式版 → 超级趋势）在前，其次对照基线、
 * 策略组槽位模板，实验策略（V2）始终排最后。
 */
export function orderPlatformStrategies<T extends PlatformStrategyLike>(items: readonly T[]): T[] {
  return items
    .map((item, index) => ({ item, index }))
    .sort((a, b) => orderRank(a.item) - orderRank(b.item) || a.index - b.index)
    .map(({ item }) => item);
}

export function pickPlatformStrategy<T extends PlatformStrategyLike & Pick<StrategySummary, 'publicId'>>(
  items: readonly T[],
  selectedPublicId: string | null | undefined,
): T | null {
  if (items.length === 0) return null;
  if (selectedPublicId) {
    const selected = items.find((item) => item.publicId === selectedPublicId);
    if (selected) return selected;
  }
  return (
    items.find(
      (item) => isPrimaryPlatformStrategy(item) && !isExperimentalPlatformStrategy(item),
    ) ??
    items.find((item) => !isExperimentalPlatformStrategy(item)) ??
    items[0]
  );
}
