export type AssetClass = 'CN_STOCK' | 'CRYPTO';

export type OrderSide = 'BUY' | 'SELL';

export type OrderStatus = 'NEW' | 'SUBMITTED' | 'FILLED' | 'CANCELLED' | 'REJECTED';

export type OrderMode = 'PAPER' | 'LIVE';

export type OrderType = 'MARKET' | 'LIMIT';

export type Position = {
  instrumentId: string;
  quantity: string;
  avgPrice: string;
};

export type AccountSummary = {
  publicId: string;
  name: string;
  mode: 'PAPER';
  assetClass: AssetClass;
  currency: string;
  cash: string;
  createdAt: string;
};

/** 账户级硬上限，仅对实盘（LIVE）单生效；金额字段 null = 不限制。 */
export type AccountRisk = {
  maxOrderValue: string | null;
  maxPositionValuePerInstrument: string | null;
  maxTotalPositionValue: string | null;
  maxOrdersPerMinute: number;
};

export type AccountDetail = AccountSummary & {
  positions: Position[];
  risk?: AccountRisk | null;
};

/** 模拟盘战绩：FILLED 订单 FIFO 配对（每笔产生平仓的 SELL 计一笔）。 */
export type AccountStats = {
  accountPublicId: string;
  /** winCount / closedTrades；无平仓交易时为 null。 */
  winRate: string | null;
  winCount: number;
  closedTrades: number;
  realizedPnl: string;
};

export type UpdateRiskBody = {
  maxOrderValue?: string | null;
  maxPositionValuePerInstrument?: string | null;
  maxTotalPositionValue?: string | null;
  maxOrdersPerMinute?: number;
};

export type CreateAccountBody = {
  assetClass: AssetClass;
  cash: string;
  name?: string;
};

export type UpdateAccountBody = {
  name: string;
};

export type Order = {
  publicId: string;
  accountPublicId: string;
  instrumentId: string;
  side: OrderSide;
  quantity: string;
  price: string;
  orderType?: OrderType;
  limitPrice?: string | null;
  status: OrderStatus;
  mode: OrderMode;
  /** 需求 §6.1 第 4 条：TRUE = 由 auto-execute（AUTO / AUTO_LIMITED）自动下单。 */
  autoExecuted: boolean;
  clientOrderId: string;
  rejectReason: string | null;
  strategyPublicId: string | null;
  createdAt: string;
  updatedAt: string;
  venueOrderId?: string | null;
  connectionPublicId?: string | null;
};

export type CreateOrderBody = {
  accountPublicId: string;
  instrumentId: string;
  side: OrderSide;
  quantity: string;
  price: string;
  orderType?: OrderType;
  limitPrice?: string;
  clientOrderId?: string;
  mode?: OrderMode;
  connectionPublicId?: string;
};
