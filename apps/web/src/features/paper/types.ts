import type {
  AccountAuthStatus,
  AccountBalanceSource,
  AccountCategory,
  AccountMode,
  AccountStatus,
} from '../accounts/types';

export type AssetClass = 'CN_STOCK' | 'CRYPTO';

export type OrderSide = 'BUY' | 'SELL';

/** 持仓 / 订单方向（模拟盘做空与杠杆，仅加密货币模拟盘）。 */
export type TradeDirection = 'LONG' | 'SHORT';

/** 开仓 / 平仓（订单是否建立新持仓）。 */
export type PositionEffect = 'OPEN' | 'CLOSE';

/** 订单来源（手动 / 计划 / 强平 / 持仓保护腿）。 */
export type OrderSource = 'MANUAL' | 'PLAN' | 'LIQUIDATION' | 'PROTECTION';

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
  /** 模拟盘做空与杠杆：杠杆倍数（1 倍即无杠杆）；旧后端不返回。 */
  leverage?: number | null;
  /** 占用保证金（金额字符串）；旧后端不返回。 */
  margin?: string | null;
  /** 强平价；1 倍多头等不适用时为 null。 */
  liquidationPrice?: string | null;
  /** 按保证金计算的浮动收益率（百分数数值，如 -12.34 表示 -12.34%）。 */
  marginReturnPct?: string | null;
  /** 持仓所属资金桶（同标的可多空并存时用于区分）；缺失 = 默认桶。 */
  allocationPublicId?: string | null;
  /** V66 D3：持仓行 id（人工平仓 / 强制删除消歧用）；旧后端不返回。 */
  positionId?: number | null;
  /** 归属交易 publicId；无归属（归属未定）为 null；旧后端不返回。 */
  tradeTaskPublicId?: string | null;
  /** 归属交易名称；无归属为 null；旧后端不返回。 */
  tradeTaskName?: string | null;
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
  /** 最近一次授权校验失败原因码；旧后端不返回。 */
  statusReason?: string | null;
  updatedAt?: string | null;
  /** 权益 = 现金 + 持仓标记市值；旧后端不返回。 */
  equity?: string | null;
  /** 可用（未分配）= 现金 − 已分配桶；旧后端不返回。 */
  available?: string | null;
  /** 账户级每边手续费率（小数字符串）；null/缺失 = 默认 0.0005。仅用于估算。 */
  feeRate?: string | null;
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
  /**
   * true = 该模拟盘账户支持做空与杠杆（加密货币账户）。
   * 旧后端不返回该字段 → 界面保持现货（买入 / 卖出）形态。
   */
  marginTrading?: boolean | null;
};

/** 模拟盘战绩：FILLED 订单 FIFO 配对（多头买入开仓、卖出平仓，空头相反；每笔产生平仓的成交计一笔）。 */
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
  /** 模拟盘做空与杠杆：方向 / 开平 / 杠杆 / 保证金 / 来源；旧后端不返回。 */
  direction?: TradeDirection | null;
  positionEffect?: PositionEffect | null;
  leverage?: number | null;
  margin?: string | null;
  orderSource?: OrderSource | null;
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
  /** 做空与杠杆：不传时后端按旧规则推断（买入开多、卖出平多）。 */
  direction?: TradeDirection;
  positionEffect?: PositionEffect;
  leverage?: number;
};

/** 平仓单请求：quantity / price 均可省略（默认全部持仓 / 现价）。 */
export type ClosePositionBody = {
  price?: string;
  quantity?: string;
  /** 持仓方向（缺省 LONG，与后端契约一致）。 */
  direction?: TradeDirection;
  /** 持仓所属资金桶（同标的多空并存时用于定位到具体持仓）。 */
  allocationPublicId?: string;
  /** V66 D3：目标持仓行 id；同标的同方向多候选（分属不同交易或归属未定）时用于消歧。 */
  positionId?: number;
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
