import type {
  AccountAuthStatus,
  AccountBalanceSource,
  AccountCategory,
  AccountMode,
  AccountStatus,
} from '../accounts/types';

export type AssetClass = 'CN_STOCK' | 'CRYPTO';

export type OrderSide = 'BUY' | 'SELL';

export type OrderStatus = 'NEW' | 'SUBMITTED' | 'FILLED' | 'CANCELLED' | 'REJECTED';

export type OrderMode = 'PAPER' | 'LIVE';

export type OrderType = 'MARKET' | 'LIMIT';

export type Position = {
  instrumentId: string;
  quantity: string;
  avgPrice: string;
  /** 以下字段来自需求 §16.4 / §16.6 的后端增强，均为可选（兼容未升级的后端）。 */
  instrumentName?: string | null;
  side?: 'LONG' | 'SHORT' | null;
  /** 现价；CANDLE = 最新收盘，AVG_PRICE = 取不到收盘、回退均价。 */
  markPrice?: string | null;
  markPriceSource?: 'CANDLE' | 'AVG_PRICE' | null;
  marketValue?: string | null;
  unrealizedPnl?: string | null;
  /** 百分比数值（如 -0.1124 表示 -0.1124%）。 */
  unrealizedPnlPct?: string | null;
  currency?: string | null;
  stopPrice?: string | null;
  targetPrice?: string | null;
  sourceFillCount?: number | null;
  firstFillAt?: string | null;
  lastFillAt?: string | null;
  /** FILLS = 由成交累积；LEGACY = 历史 / 导入数据（无成交记录）。 */
  source?: 'FILLS' | 'LEGACY' | null;
};

export type AccountSummary = {
  publicId: string;
  name: string;
  /** 账户管理阶段一起有实盘账户；旧后端恒为 PAPER。 */
  mode: AccountMode;
  assetClass: AssetClass;
  currency: string;
  cash: string;
  createdAt: string;
  /** 测试账户：可强制删除持仓、连同删除账户（需求 §16.6）。 */
  testAccount?: boolean;
  /**
   * 账户管理（阶段一）追加字段：旧接口响应在末尾追加这些键，
   * 旧后端（未升级）不返回——全部可选，缺省值见
   * features/accounts/accountFilters.ts（category 默认 OWN、status 默认 ACTIVE）。
   */
  category?: AccountCategory;
  status?: AccountStatus;
  venue?: string | null;
  balanceSource?: AccountBalanceSource;
  notes?: string | null;
  frozenAt?: string | null;
  frozenReason?: string | null;
  authStatus?: AccountAuthStatus | null;
  authVerifiedAt?: string | null;
  authError?: string | null;
  updatedAt?: string | null;
  /** 权益 = 现金 + 持仓标记市值；旧后端不返回。 */
  equity?: string | null;
  /** 可用（未分配）= 现金 − 已分配桶；旧后端不返回。 */
  available?: string | null;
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
  /** 标的名称（可选；缺失或与编码相同时界面只显示完整编码，走查 X7）。 */
  instrumentName?: string | null;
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

/** 平仓单请求：quantity / price 均可省略（默认全部持仓 / 现价）。 */
export type ClosePositionBody = {
  price?: string;
  quantity?: string;
};

/** 模拟盘操作审计（需求 §16.6：危险清理操作留痕）。 */
export type PaperAuditItem = {
  id: number;
  accountPublicId: string;
  accountName: string | null;
  /** POSITION_FORCE_DELETE / ACCOUNT_FORCE_DELETE / TEST_ACCOUNT_MARK / TEST_ACCOUNT_UNMARK。 */
  action: string;
  detail: string | null;
  createdAt: string;
};

export type PaperAuditList = {
  items: PaperAuditItem[];
  page: number;
  size: number;
  total: number;
};
