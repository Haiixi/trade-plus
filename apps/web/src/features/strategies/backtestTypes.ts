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
};

export type EquityPoint = {
  ts: string;
  equity: string;
};
