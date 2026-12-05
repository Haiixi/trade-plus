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
};

export type PlanList = { items: Plan[]; page: number; size: number };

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