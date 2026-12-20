/**
 * 账户管理（阶段一）契约类型。
 * 来源：docs/references/requirements/2026-12-09-account-trade-management-requirements.md
 * §2（账户模型）/ §3（交易所授权）/ §4（功能需求）与主会话下发的接口契约。
 * 约定：金额与时间都是字符串，时间为 ISO 8601；密钥永不回显（请求体发出后前端清空）。
 */

export type AccountCategory = 'OWN' | 'CRYPTO' | 'A_SHARE';

export type AccountMode = 'PAPER' | 'LIVE';

export type AccountStatus = 'ACTIVE' | 'FROZEN';

export type AccountAuthStatus = 'UNCONFIGURED' | 'PENDING' | 'ACTIVE' | 'INVALID';

export type AccountBalanceSource = 'SYSTEM' | 'MANUAL' | 'EXCHANGE';

export type AccountNetwork = 'MAINNET' | 'TESTNET';

/** 资金调整类型（POST /accounts/{id}/cash）。实盘账户只允许 RESET。 */
export type CashMovementType = 'DEPOSIT' | 'WITHDRAW' | 'RESET';

/** 资金流水条目类型（GET /accounts/{id}/cash-ledger）。 */
export type CashLedgerEntryType = 'OPENING' | 'INITIAL' | 'DEPOSIT' | 'WITHDRAW' | 'RESET';

/** 新版账户视图（GET/POST /api/v1/accounts）。 */
export type AccountView = {
  publicId: string;
  name: string;
  category: AccountCategory;
  mode: AccountMode;
  status: AccountStatus;
  assetClass: 'CN_STOCK' | 'CRYPTO';
  currency: string;
  cash: string;
  venue: string | null;
  balanceSource: AccountBalanceSource;
  notes: string;
  testAccount: boolean;
  frozenAt: string | null;
  frozenReason: string | null;
  authStatus: AccountAuthStatus | null;
  authVerifiedAt: string | null;
  authError: string | null;
  /** 最近一次校验失败原因码（如 INVALID_API_KEY / NETWORK_UNREACHABLE）；旧后端不返回。 */
  statusReason?: string | null;
  /** 最近一次校验是否成功（校验接口响应；旧后端不返回）。 */
  verified?: boolean | null;
  allocatedAmount: string;
  /** 账户级每边手续费率（小数字符串，如 "0.0008"）；null = 使用默认 0.0005。仅用于估算。 */
  feeRate?: string | null;
  createdAt: string;
  updatedAt: string;
};

/** GET /api/v1/accounts/options 的交易所条目。 */
export type VenueOption = {
  venue: string;
  nameZh: string;
  nameEn: string;
  requiresPassphrase: boolean;
  verifySupported: boolean;
  docUrl: string | null;
  helpUrl: string | null;
};

/** GET /api/v1/accounts/options；404 = 后端未升级（前端降级）。 */
export type AccountOptions = {
  venues: VenueOption[];
  egressIps: string[];
  defaultPaperCash: string;
  aShareOpen: boolean;
  liveTradingReady: boolean;
};

export type AccountAuthorizationInput = {
  apiKey: string;
  apiSecret: string;
  passphrase?: string;
};

/** POST /api/v1/accounts 请求体（按类别/模式分支字段）。 */
export type CreateAccountBody = {
  category: AccountCategory;
  mode?: AccountMode;
  assetClass?: 'CN_STOCK' | 'CRYPTO';
  name: string;
  cash: string;
  venue?: string;
  notes?: string;
  network?: AccountNetwork;
  authorization?: AccountAuthorizationInput;
  connectionPublicId?: string;
  /** 可选：每边手续费率（小数字符串，0 ≤ feeRate < 1）；省略 = 使用默认。 */
  feeRate?: string;
};

/** PATCH /api/v1/accounts/{publicId}；冻结中也可用。 */
export type PatchAccountBody = {
  name?: string;
  notes?: string;
  /** 字符串 = 设置；null = 清除回默认；不出现 = 不修改。 */
  feeRate?: string | null;
};

export type FreezeAccountBody = {
  reason?: string;
  cancelOpenOrders?: boolean;
};

/** 冻结响应：AccountView + 撤单统计（liveOpenOrders>0 时提示去交易所手动撤）。 */
export type FreezeAccountResult = AccountView & {
  cancelledOrders: number;
  liveOpenOrders: number;
};

export type CashOperationBody = {
  type: CashMovementType;
  amount: string;
  note?: string;
};

export type CashLedgerEntry = {
  id: number | string;
  type: CashLedgerEntryType;
  amount: string;
  balanceAfter: string;
  note: string | null;
  createdAt: string;
};

export type CashLedgerPage = {
  items: CashLedgerEntry[];
  page: number;
  size: number;
  total: number;
};

/** PUT /api/v1/accounts/{publicId}/authorization：重新录入后状态变 PENDING。 */
export type UpdateAuthorizationBody = {
  apiKey: string;
  apiSecret: string;
  passphrase?: string;
  network?: AccountNetwork;
};

/**
 * 组件共用的最小账户信息形状。
 * paper 的 AccountDetail（旧接口 + 末尾追加的新字段）与新后端 AccountView 都满足该形状，
 * 组件因此不关心数据来自哪个接口。
 */
export type AccountCore = {
  publicId: string;
  name: string;
  mode: AccountMode;
  cash: string;
  currency: string;
  category?: AccountCategory | null;
  status?: AccountStatus | null;
  venue?: string | null;
  balanceSource?: AccountBalanceSource | null;
  notes?: string | null;
  testAccount?: boolean;
  frozenAt?: string | null;
  frozenReason?: string | null;
  authStatus?: AccountAuthStatus | null;
  authVerifiedAt?: string | null;
  authError?: string | null;
  statusReason?: string | null;
  verified?: boolean | null;
};
