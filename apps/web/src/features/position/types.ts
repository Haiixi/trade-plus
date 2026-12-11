export type Side = 'LONG' | 'SHORT';
export type StopMode = 'PRICE' | 'ZONE' | 'WITH_STOP' | 'NO_STOP';
export type Period = 'SCALP' | 'INTRADAY' | 'SWING' | 'POSITION';
export type RiskLevel = 'LOW' | 'MEDIUM' | 'HIGH';
export type PlanStatus = 'DRAFT' | 'APPROVED' | 'EXECUTED' | 'EXPIRED' | 'REJECTED';

export type CalculateBody = {
  accountPublicId: string;
  instrumentId: string;
  equity: string;
  leverage: number;
  side: Side;
  stopMode: StopMode;
  entry: string;
  stop?: string;
  zoneTop?: string;
  zoneBottom?: string;
  atr?: string;
  tickSize?: string;
  target?: string;
  period: Period;
  riskLevel?: RiskLevel;
  feeRate?: string;
  minQty?: string;
  qtyStep?: string;
  minNotional?: string;
};

export type CheckView = {
  code: string;
  pass: boolean;
  blocking: boolean;
  detail: string;
};

/**
 * 后端结构化调整建议（需求 §16.5）：针对某个未通过检查给出可一键应用的新参数值。
 * `value` 是对应表单字段（leverage / stop / target）的建议新值（数字字符串）。
 * 后端未升级时该字段缺省——前端按可选处理并降级为 suggestions 文本。
 */
export type VerdictAdjustment = {
  kind: 'LEVERAGE' | 'STOP' | 'TARGET' | string;
  check: string;
  value: string;
};

export type CalculationResult = {
  input: {
    instrumentId: string;
    equity: string;
    leverage: number;
    riskLevel: string | null;
    period: string | null;
    side: string;
    stopMode: string;
    entry: string;
    stop: string | null;
    target: string | null;
    zoneTop: string | null;
    zoneBottom: string | null;
    buffer: string;
  };
  computed: {
    riskBudget: string;
    riskPct: string;
    stopDistance: string;
    stopPct: string;
    theoreticalQty: string;
    qty: string;
    notional: string;
    margin: string;
    marginUsagePct: string;
    exposureMultiple: string;
    uCapPct: string;
    xCap: string;
    rr: string | null;
    fees: string;
    expectedProfit: string | null;
    expectedLoss: string;
    converged: boolean;
    convergeReason: string | null;
  };
  verdict: {
    allowed: boolean;
    checks: CheckView[];
    suggestions: string[];
    /** 结构化调整建议（可选：后端未升级时缺省，前端降级用 suggestions）。 */
    adjustments?: VerdictAdjustment[];
  };
};

export type Plan = {
  publicId: string;
  accountPublicId: string | null;
  instrumentId: string;
  stopMode: string;
  stopTriggerMode: string | null;
  status: PlanStatus;
  input: string;
  computed: string;
  verdict: string;
  orderPublicId: string | null;
  note: string | null;
  expiresAt: string | null;
  approvedBy: number | null;
  approvedAt: string | null;
  executionNote: string | null;
  createdAt: string;
  updatedAt: string;
  /** V43：计划来源 MANUAL（手动创建）/ SIGNAL（信号自动生成）；后端未升级时缺省。 */
  origin?: 'MANUAL' | 'SIGNAL' | string;
  /** V43：生成时的执行上下文 PAPER / LIVE。 */
  executionMode?: 'PAPER' | 'LIVE' | string;
  /** V43：来源策略 id（融合信号为 null）。 */
  strategyId?: number | null;
  /** V54：止损来源 ZONE / MANUAL / ATR；旧后端缺省。 */
  stopSource?: 'ZONE' | 'MANUAL' | 'ATR' | string | null;
  /** V54：区域止损对应的区域 public_id；非区域止损为 null。 */
  zonePublicId?: string | null;
  /** V56：生成计划时的入场权限状态快照。 */
  permissionState?: string | null;
  /** V56：生成计划时的权限仓位乘数快照。 */
  permissionSizeMultiplier?: string | null;
};

export type PlanList = { items: Plan[]; page: number; size: number };

// ---- 影子订单（需求 §15.3 Q7：假设成交的模拟仓位，只做记录与假设盈亏统计） ----

export type ShadowOrderReason =
  | 'MANUAL'
  | 'LIVE_NOT_SUPPORTED'
  | 'AUTO_REJECTED'
  | 'POSITION_PERIOD'
  | 'PLAN_REJECTED';

export type ShadowOrderStatus = 'OPEN' | 'CLOSED' | 'REPLACED';

export type ShadowOrderCloseReason = 'STOP' | 'TARGET' | 'MAX_HOLDING' | 'PLAN_EXECUTED';

export type ShadowOrder = {
  publicId: string;
  signalId: number | null;
  planId: number | null;
  instrumentId: string;
  barInterval: string;
  period: string;
  side: 'LONG' | 'SHORT' | string;
  entryPrice: string;
  stopPrice: string;
  targetPrice: string;
  quantity: string | null;
  notional: string | null;
  reason: ShadowOrderReason | string;
  reasonDetail: string | null;
  status: ShadowOrderStatus | string;
  openedAt: string;
  closePrice: string | null;
  closedAt: string | null;
  closeReason: ShadowOrderCloseReason | null | string;
  pnl: string | null;
  returnPct: string | null;
};

export type ShadowOrderSummary = {
  open: number;
  closed: number;
  wins: number;
  losses: number;
  /** 0–1 小数字符串或 null。 */
  winRate: string | null;
  totalPnl: string | null;
  /** 百分数（如 "5" 表示 +5%）。 */
  avgReturnPct: string | null;
};

export type ShadowOrderList = {
  items: ShadowOrder[];
  page: number;
  size: number;
  total: number;
  summary: ShadowOrderSummary;
};

export type LayerView = {
  layer: string;
  pct: string;
  capNotional: string;
  usedNotional: string;
  remainingNotional: string;
};

export type Allocation = {
  accountPublicId: string;
  equity: string;
  leverage: number;
  riskTier: string;
  capacity: {
    uCapPct: string;
    exposureCap: string;
    absoluteCapNotional: string;
    totalCapNotional: string;
  };
  layers: LayerView[];
  totalUsedNotional: string;
  totalRemainingNotional: string;
  locked: boolean;
  lockReason: string | null;
};

export type PrecheckResult = {
  allowed: boolean;
  orderToken: string | null;
  riskTier: string;
  checks: CheckView[];
  suggestions: string[];
};

export type ExecutionModeKind = 'MANUAL' | 'AUTO' | 'AUTO_LIMITED';

export type ExecutionMode = {
  accountPublicId: string;
  strategyId: number | null;
  instrumentId: string | null;
  mode: ExecutionModeKind;
  maxNotionalPerOrder: string | null;
  maxAutoOrdersPerDay: number;
  acknowledgedRisk: boolean;
  updatedAt: string | null;
};