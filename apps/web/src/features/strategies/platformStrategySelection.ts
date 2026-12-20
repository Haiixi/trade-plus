import type { StrategySummary } from './types';

const EXPERIMENTAL_KEY_SUFFIX = '_V2';

type PlatformStrategyLike = Pick<StrategySummary, 'builtinKey' | 'name'>;

/** 实验策略（例如 V2 副本）不覆盖原有平台策略的默认展示顺序。 */
export function isExperimentalPlatformStrategy(strategy: PlatformStrategyLike): boolean {
  const key = strategy.builtinKey ?? '';
  return key.endsWith(EXPERIMENTAL_KEY_SUFFIX) || strategy.name.includes('实验');
}

export function orderPlatformStrategies<T extends PlatformStrategyLike>(items: readonly T[]): T[] {
  const stable: T[] = [];
  const experimental: T[] = [];
  for (const item of items) {
    if (isExperimentalPlatformStrategy(item)) experimental.push(item);
    else stable.push(item);
  }
  return [...stable, ...experimental];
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
  return items.find((item) => !isExperimentalPlatformStrategy(item)) ?? items[0];
}
