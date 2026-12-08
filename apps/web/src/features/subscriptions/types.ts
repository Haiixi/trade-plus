import type { AssetClass, ExecutionMode, StrategyExecution, StrategyInterval } from '../strategies/types';

export type SubscriptionStatus = 'ACTIVE' | 'PAUSED';

export type StrategySubscription = {
  publicId: string;
  strategyPublicId: string;
  strategyName: string;
  assetClass: AssetClass;
  instrumentId: string;
  interval: string;
  status: SubscriptionStatus | string;
  execution: StrategyExecution;
  createdAt: string;
  updatedAt: string;
};

export type CreateSubscriptionBody = {
  strategyPublicId: string;
  instrumentId: string;
  interval: StrategyInterval | string;
};

export type PatchSubscriptionBody = {
  status?: SubscriptionStatus;
  mode?: ExecutionMode;
  accountPublicId?: string | null;
  qty?: string | null;
  connectionPublicId?: string | null;
};

export type UpdateSubscriptionExecutionBody = {
  mode: ExecutionMode;
  accountPublicId?: string | null;
  allocationPublicId?: string | null;
  maxNotional?: string | null;
  qty?: string | null;
  connectionPublicId?: string | null;
};
