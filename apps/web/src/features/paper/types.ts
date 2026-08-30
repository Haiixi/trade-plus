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

export type AccountDetail = AccountSummary & {
  positions: Position[];
  risk?: {
    maxOrderValue: string | null;
    maxPositionValuePerInstrument: string | null;
    maxTotalPositionValue: string | null;
    maxOrdersPerMinute: number;
  } | null;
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
