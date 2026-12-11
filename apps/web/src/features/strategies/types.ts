import type { ChartParamSpec } from '../markets/chartStudiesApi';

export type AssetClass = 'CN_STOCK' | 'CRYPTO';

export type StrategyInterval = '1m' | '5m' | '15m' | '1h' | '4h' | '1d' | '1w' | '1M' | '1y';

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
  /** B34：策略角色 TREND / STRUCTURE / TREND_STRUCTURE。 */
  strategyRole?: string | null;
  /** B35：多周期策略组。 */
  strategyGroup?: string | null;
  /** B35：组内周期角色 EXECUTION / MTF / HTF。 */
  timeframeRole?: string | null;
  /** 平台内置脚本的稳定键（如 `SUPERTREND_SPECIAL_PATTERNS`）；用户自建为空。 */
  builtinKey?: string | null;
  /** 策略额度阶梯等级（需求 §6.2）；后端对无状态行 / 平台策略返回 L0。 */
  ladderLevel?: LadderLevel | string;
};

/** 策略额度阶梯等级：L0 纸面 / L1 孵化 / L2 试运行 / L3 生产 / HALTED 暂停实盘。 */
export type LadderLevel = 'L0' | 'L1' | 'L2' | 'L3' | 'HALTED';

/** 当前阶段限额（下单账户权益的百分比）；exposurePct 为 null 表示按账户风险等级（L3）。 */
export type LadderLimits = {
  orderNotionalPct: number | null;
  ordersPerDay: number | null;
  exposurePct: number | null;
  dailyLossPct: number | null;
};

/** 距下一级进度；requiredTrades / requiredDays 为 null 表示已是最高级（L3）。 */
export type LadderProgress = {
  closedTrades: number;
  requiredTrades: number | null;
  stageDays: number;
  requiredDays: number | null;
  meanReturnPct: number;
  tStat: number;
  sharpe: number;
  drawdownPct: number | null;
  rejectionRate: number;
  consecutiveLosses: number;
  todayRealizedPnl: number;
  promotable: boolean;
  unmet: string[];
};

export type LadderEvent = {
  fromLevel: string;
  toLevel: string;
  reason: string;
  createdAt: string;
};

/** GET /api/v1/strategies/{publicId}/ladder 响应。 */
export type LadderState = {
  level: LadderLevel | string;
  enteredAt: string;
  attempts: number;
  blocks: number;
  consecutiveDemotions: number;
  confirmedBy: number | null;
  confirmedAt: string | null;
  note: string | null;
  limits: LadderLimits;
  progress: LadderProgress;
  events: LadderEvent[];
};

export type ExecutionMode = 'OFF' | 'PAPER' | 'LIVE';

export type StrategyExecution = {
  mode: ExecutionMode | string;
  accountPublicId: string | null;
  qty: string | null;
  connectionPublicId?: string | null;
  allocationPublicId?: string | null;
  maxNotional?: string | null;
};

export type UpdateStrategyExecutionBody = {
  mode: ExecutionMode;
  accountPublicId?: string | null;
  allocationPublicId?: string | null;
  qty?: string | null;
  maxNotional?: string | null;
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
  /** B34/B35：可选角色与多周期绑定。 */
  strategyRole?: 'TREND' | 'STRUCTURE' | 'TREND_STRUCTURE';
  strategyGroup?: string;
  timeframeRole?: 'EXECUTION' | 'MTF' | 'HTF';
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
