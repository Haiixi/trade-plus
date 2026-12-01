import type { ChartParamSpec } from '../markets/chartStudiesApi';

export type AssetClass = 'CN_STOCK' | 'CRYPTO';

export type StrategyInterval = '1d' | '1w' | '1M' | '1y' | '1h';

export type StrategyDialect = 'PYTHON' | 'PINE_LIKE' | 'PINE_SCRIPT' | 'AISCRIPT';

export type StrategyStatus = 'DRAFT' | 'ACTIVE' | 'PAUSED' | 'ERROR';

export type TranspileStatus = 'OK' | 'FAILED' | 'PENDING';

export type StrategyVersion = {
  versionNo: number;
  dialect: StrategyDialect | string;
  transpileStatus: TranspileStatus | string;
  transpileError: string | null;
  sourceText?: string;
  executableSource?: string | null;
  createdAt: string;
};

export type StrategySummary = {
  publicId: string;
  name: string;
  assetClass: AssetClass;
  instrumentId: string | null;
  interval: StrategyInterval | string | null;
  status: StrategyStatus;
  errorCount: number;
  lastError: string | null;
  latestVersion: StrategyVersion | null;
  createdAt: string;
  updatedAt: string;
  /** 平台内置策略（如超级趋势特殊形态策略）：只读，代码/参数来自平台库。 */
  isPlatform?: boolean;
  /** 平台内置脚本的稳定键（如 `SUPERTREND_SPECIAL_PATTERNS`）；用户自建为空。 */
  builtinKey?: string | null;
};

export type ExecutionMode = 'OFF' | 'PAPER' | 'LIVE';

export type StrategyExecution = {
  mode: ExecutionMode | string;
  accountPublicId: string | null;
  qty: string | null;
  connectionPublicId?: string | null;
};

export type UpdateStrategyExecutionBody = {
  mode: ExecutionMode;
  accountPublicId?: string | null;
  qty?: string | null;
  connectionPublicId?: string | null;
};

export type SubscriptionSummary = {
  publicId: string;
  instrumentId: string;
  interval: string;
  status: 'ACTIVE' | 'PAUSED' | string;
  execution: StrategyExecution;
};

export type StrategyDetail = StrategySummary & {
  latestVersion: (StrategyVersion & { sourceText?: string }) | null;
  execution: StrategyExecution;
  subscriptions?: SubscriptionSummary[];
  /** 平台策略的参数元数据（后端 detail 对平台内置策略返回；与 ChartParamSpec 兼容）。 */
  params?: ChartParamSpec[];
};

export type CreateStrategyBody = {
  name: string;
  assetClass: AssetClass;
  dialect: StrategyDialect;
  sourceText: string;
};

export type SignalSide = 'BUY' | 'SELL';

export type Signal = {
  publicId: string | null;
  strategyPublicId: string;
  instrumentId: string;
  interval: string;
  side: SignalSide;
  strength: string;
  barTime: string;
  payload: Record<string, unknown> | null;
  runnerId: string | null;
  createdAt: string;
};
