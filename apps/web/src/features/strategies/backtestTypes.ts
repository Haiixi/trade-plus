export type BacktestStatus =
  | 'PENDING'
  | 'RUNNING'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'CANCELLED';

export type BacktestJob = {
  publicId: string;
  strategyPublicId: string | null;
  instrumentId: string;
  interval: string;
  startTime: string;
  endTime: string;
  initialCash: string;
  allowGaps: boolean;
  followLive: boolean;
  status: BacktestStatus;
  paramsHash: string;
  dataAsOf: string | null;
  barCount: number | null;
  errorMessage: string | null;
  createdAt: string;
  updatedAt: string;
};

export type CreateBacktestBody = {
  strategyPublicId: string;
  startTime: string;
  endTime: string;
  initialCash?: string;
  allowGaps?: boolean;
  followLive?: boolean;
  instrumentId?: string;
  interval?: string;
  subscriptionPublicId?: string;
};

export type BacktestResult = {
  equity: string;
  pnl: string;
  maxDrawdown: string;
  tradeCount: number;
  winCount: number;
  closedTrades: number;
  /** winCount / closedTrades；无平仓交易时为 null。 */
  winRate: string | null;
  gaps: string[] | null;
  updatedAt: string;
  /** B41：验收指标（旧后端缺省）。 */
  signalCount?: number;
  skippedSignals?: number;
  rejectionCount?: number;
  rejectionRate?: string | null;
  averageR?: string | null;
  expectancy?: string | null;
  totalR?: string | null;
  profitFactor?: string | null;
  closedPnls?: string[] | null;
};

export type EquityPoint = {
  ts: string;
  equity: string;
};

/** B42 三组对照：纯趋势 / 纯 SMC / 趋势+SMC。 */
export type CompareBacktestBody = {
  instrumentId: string;
  interval: string;
  startTime: string;
  endTime: string;
  initialCash?: string;
  allowGaps?: boolean;
};

export type BacktestComparison = { items: BacktestJob[] };
