import type { Position } from '../paper/types';

/**
 * 交易管理（阶段二）契约类型。
 * 来源：docs/references/requirements/2026-12-09-account-trade-management-requirements.md
 * §5（交易管理）/ §6（联动）与 tradepulse-bootstrap 的
 * trade/api/TradeTaskController.java、trade/dto/**（以磁盘上的后端代码为准）。
 * 约定：金额与时间都是字符串，时间为 ISO 8601。
 */

export type TradeStatus = 'OFF' | 'RUNNING' | 'PAUSED' | 'SHADOW';

export type TradePauseReason =
  | 'ACCOUNT_FROZEN'
  | 'STRATEGY_PAUSED'
  | 'STRATEGY_ERROR'
  | 'AUTH_INVALID'
  | 'EXECUTION_OFF'
  | 'EXECUTION_MODE_OFF';

export type TradeOrigin = 'MANUAL' | 'IMPORTED';

export type TradeExecutionMode = 'AUTO' | 'MANUAL';

/** 执行通道：SHADOW 影子（不发真实订单）/ REAL 真实执行到 Deepcoin 永续。 */
export type TradeExecutionChannel = 'SHADOW' | 'REAL';

/** 交易绑定的执行连接摘要（TradeTaskView.executionConnection / 资格响应 connection）。 */
export type ExecutionConnectionSummary = {
  publicId: string;
  venue: string;
  network: string;
  label: string | null;
  status: string;
  statusReason?: string | null;
};

/** GET /api/v1/execution/eligibility 的检查项。 */
export type AdmissionCheck = {
  code: string;
  passed: boolean;
  messageZh: string | null;
};

/** GET /api/v1/execution/eligibility 响应（规格 §4.5）。 */
export type RealExecutionEligibility = {
  executionChannel: TradeExecutionChannel | string;
  realSubmitArmed: boolean;
  allowed: boolean;
  connection: ExecutionConnectionSummary | null;
  checks: AdmissionCheck[];
  blockedCodes: string[];
};

/** GET /api/v1/trade-tasks/{publicId}/submit-intents 的单条提交意图（不回传 raw_last_response）。 */
export type SubmitIntentState =
  | 'PENDING'
  | 'SENDING'
  | 'UNKNOWN'
  | 'MANUAL_REVIEW'
  | 'OPEN'
  | 'PARTIAL'
  | 'FILLED'
  | 'CANCELED'
  | 'REJECTED'
  | 'CANCEL_PENDING'
  | 'CANCEL_SENDING'
  | 'BOOKING_HELD';

export type SubmitIntent = {
  orderPublicId: string | null;
  clientOrderId: string;
  venueOrderId: string | null;
  instId: string;
  marketInstrumentId: string | null;
  direction: string | null;
  positionEffect: string | null;
  orderType: string | null;
  contracts: string;
  filledContracts: string;
  avgFillPx: string | null;
  feeTotal: string;
  feeCcy: string | null;
  realizedPnl: string;
  state: SubmitIntentState | string;
  lastReason: string | null;
  lastDetail: string | null;
  createdAt: string;
  updatedAt: string;
};

/** GET /api/v1/trade-tasks/options；404 / 405 = 后端未升级（前端降级）。 */
export type TradeOptions = {
  intervals: string[];
  defaultMaxAutoOrdersPerDay: number;
  liveTradingReady: boolean;
};

/** 交易视图（GET 列表 / 详情、POST / PATCH / enable / disable / archive 的返回体）。 */
export type TradeTaskView = {
  publicId: string;
  name: string;
  origin: TradeOrigin | string;
  archived: boolean;
  accountPublicId: string | null;
  accountName: string | null;
  /** OWN 自有 / CRYPTO 币圈 / A_SHARE（后端 Account.category）。 */
  accountCategory: string | null;
  /** PAPER 模拟 / LIVE 实盘。 */
  accountMode: string | null;
  /** ACTIVE / FROZEN。 */
  accountStatus: string | null;
  strategyPublicId: string | null;
  strategyName: string | null;
  strategyStatus: string | null;
  instrumentId: string;
  interval: string;
  executionMode: TradeExecutionMode | string;
  /** 执行通道；缺省 / null / SHADOW 一律影子。旧后端不返回。 */
  executionChannel?: TradeExecutionChannel | string | null;
  /** REAL 交易绑定的执行连接；影子为 null。旧后端不返回。 */
  executionConnection?: ExecutionConnectionSummary | null;
  /** 部署级真实提交总开关是否开启；旧后端 / 未提供时按未知处理（不显示「本轮未开启真实下单」）。 */
  realSubmitArmed?: boolean | null;
  amount: string;
  usedAmount: string;
  /** 所在资金桶金额；未建桶为 null。 */
  allocatedAmount: string | null;
  /**
   * true = 整桶型：不占独立子额度，上限就是整个资金桶（allocatedAmount）。
   * 缺省 false = 子额度型：占用 amount 的子额度。旧响应没有该字段时按 false 处理。
   */
  sharedBucket?: boolean;
  allocationPublicId: string | null;
  riskPct: string | null;
  maxNotionalPerOrder: string | null;
  maxAutoOrdersPerDay: number | null;
  enabled: boolean;
  status: TradeStatus | string;
  pauseReason: TradePauseReason | string | null;
  /** 实盘账户的连接状态；其余 null。 */
  authStatus: string | null;
  lastSignalAt: string | null;
  lastOrderAt: string | null;
  ordersCount: number;
  realizedPnl: string;
  unrealizedPnl: string;
  /** 今日已实现盈亏（按平仓时间落在今日统计），由后端 2026-12 新增。 */
  todayRealizedPnl: string;
  fees: string;
  closedTrades: number;
  winCount: number;
  /** 按已实现盈亏（平仓顺序）峰值回撤的最大值，非负金额（旧后端不返回）。 */
  maxDrawdown?: string;
  /** 被风控 / 规则拦截的未执行次数（旧后端不返回）。 */
  blockedCount?: number;
  /** 盈亏比 = 盈利总额 ÷ 亏损总额；无亏损为 "INF"，无平仓为 null（旧后端不返回）。 */
  profitFactor?: string | null;
  /** 单笔期望 = 已实现盈亏 ÷ 平仓笔数（旧后端不返回）。 */
  expectancy?: string | null;
  /** 定时开启时间（仅模拟账户自动执行）。 */
  scheduledStartAt?: string | null;
  /** 有效期结束时间，到点自动关闭。 */
  expiresAt?: string | null;
  /** 定时开启尝试时间；空表示尚未尝试。 */
  autoStartAttemptedAt?: string | null;
  notes: string | null;
  createdAt: string;
  updatedAt: string;
};

/** GET 列表的顶部汇总（按过滤后的集合统计）。 */
export type TradeTaskSummary = {
  total: number;
  running: number;
  paused: number;
  shadow: number;
  off: number;
  todayOrders: number;
  /** 已实现盈亏合计（字符串金额）。 */
  realizedPnl: string;
  /** 浮动盈亏合计。 */
  unrealizedPnl: string;
  /** 累计盈亏 = realized + unrealized。 */
  totalPnl: string;
  /** 今日已实现盈亏。 */
  todayPnl: string;
  /** 手续费合计。 */
  fees: string;
  closedTrades: number;
  winCount: number;
  /** winCount / closedTrades（0–1 的小数）；没有平仓为 null。 */
  winRate: string | null;
};

/** GET /api/v1/trade-tasks 列表响应。 */
export type TradeTaskListResponse = {
  items: TradeTaskView[];
  page: number;
  size: number;
  total: number;
  summary: TradeTaskSummary;
};

/** POST / 新建交易请求体（金额字符串；执行方式缺省 AUTO）。 */
export type CreateTradeTaskBody = {
  accountPublicId: string;
  strategyPublicId: string;
  instrumentId: string;
  interval: string;
  amount: string;
  executionMode?: TradeExecutionMode | string;
  /** 执行通道；缺省按 SHADOW 处理。 */
  executionChannel?: TradeExecutionChannel | string;
  /** REAL 时必填：该账户可用的 Deepcoin 主网有效连接 publicId。 */
  executionConnectionPublicId?: string | null;
  riskPct?: string | null;
  maxNotionalPerOrder?: string | null;
  maxAutoOrdersPerDay?: number | null;
  name?: string;
  notes?: string;
  scheduledStartAt?: string | null;
  expiresAt?: string | null;
};

/**
 * PATCH /{publicId} 请求体：只发改动的字段（后端用 Map 区分「未出现」与「显式 null」）。
 * 账户 / 策略 / 标的 / 周期仅未开启时可改（开启中后端拒绝）。
 */
export type PatchTradeTaskBody = {
  accountPublicId?: string;
  strategyPublicId?: string;
  instrumentId?: string;
  interval?: string;
  amount?: string;
  executionMode?: TradeExecutionMode | string;
  /** 执行通道；切回 SHADOW 时后端清空连接。 */
  executionChannel?: TradeExecutionChannel | string;
  /** REAL 时传连接 publicId；切回 SHADOW / 解绑时显式传 null。 */
  executionConnectionPublicId?: string | null;
  riskPct?: string | null;
  maxNotionalPerOrder?: string | null;
  maxAutoOrdersPerDay?: number | null;
  name?: string | null;
  notes?: string | null;
  scheduledStartAt?: string | null;
  expiresAt?: string | null;
};

/** 开启校验失败项：code 供程序判断，messageZh / hintZh 供展示（后端直接给文案）。 */
export type TradeEnableFailure = {
  code: string;
  messageZh: string | null;
  hintZh: string | null;
};

/**
 * 开启交易的三种结果（api.ts 的 enableTradeTask 返回判别联合）：
 * - enabled：200，ok=true，noticeZh 为后端附言（如「真实自动下单未就绪，进入影子运行」）；
 * - validation：422，ok=false，failures 逐条列出原因与改法；
 * - error：其它非 2xx（网络 / 5xx / 404 等），交由 apiErrorText 统一展示。
 */
export type EnableTradeTaskResult =
  | { kind: 'enabled'; task: TradeTaskView | null; noticeZh: string | null }
  | { kind: 'validation'; task: TradeTaskView | null; failures: TradeEnableFailure[] }
  | { kind: 'error'; status: number };

export type EnableTradeTaskBody = {
  acknowledgedRisk?: boolean;
};

/** POST /resume-by-reason 响应（Q-7 批量恢复因冻结暂停的交易）。 */
export type ResumeByReasonResponse = {
  resumed: number;
  failed: { publicId: string; failures: TradeEnableFailure[] }[];
};

export type ResumeByReasonBody = {
  accountPublicId: string;
  reason: string;
};

// —— 明细页签条目（TradeTaskDetailPageResponse { items, page, size, total }） ——

/** 信号页签（trade/dto/response/TradeTaskSignalItem.java）。 */
export type TradeSignalItem = {
  id: number;
  instrumentId: string;
  interval: string;
  side: string;
  strength: string | null;
  barTime: string | null;
  stop: string | null;
  target: string | null;
  reason: string | null;
  createdAt: string;
};

/** 计划页签（TradeTaskPlanItem.java；字段取自计划 input / computed JSON）。 */
export type TradePlanItem = {
  publicId: string;
  instrumentId: string;
  side: string | null;
  status: string | null;
  origin: string | null;
  executionMode: string | null;
  entry: string | null;
  stop: string | null;
  target: string | null;
  qty: string | null;
  executionNote: string | null;
  orderPublicId: string | null;
  createdAt: string;
};

/** 订单页签（后端沿用 paper OrderResponse 字段）。 */
export type TradeOrderItem = {
  publicId: string;
  accountPublicId: string | null;
  instrumentId: string;
  side: string;
  quantity: string;
  price: string;
  orderType: string | null;
  limitPrice: string | null;
  status: string;
  mode: string | null;
  autoExecuted: boolean;
  clientOrderId: string | null;
  rejectReason: string | null;
  strategyPublicId: string | null;
  createdAt: string;
  updatedAt: string;
  venueOrderId: string | null;
  connectionPublicId: string | null;
  /** 订单关联信号；手工单或无计划来源为 null（旧后端不返回）。 */
  signal?: {
    id: number;
    side: string;
    strength: string | null;
    barTime: string | null;
    createdAt: string | null;
  } | null;
};

/** 成交页签（TradeTaskFillItem.java）。 */
export type TradeFillItem = {
  id: number;
  orderPublicId: string | null;
  instrumentId: string | null;
  side: string | null;
  quantity: string;
  price: string;
  fee: string;
  createdAt: string;
};

/** 持仓页签（后端沿用 paper PositionResponse 字段；复用 paper/types.ts 的 Position）。 */
export type TradePositionItem = Position;

/** 影子订单页签（TradeTaskShadowItem.java）。 */
export type TradeShadowItem = {
  publicId: string;
  instrumentId: string;
  interval: string | null;
  side: string | null;
  entryPrice: string | null;
  stopPrice: string | null;
  targetPrice: string | null;
  quantity: string | null;
  notional: string | null;
  reason: string | null;
  reasonDetail: string | null;
  status: string | null;
  /** 后端 BigDecimal 可能序列化为 JSON number。 */
  pnl: string | number | null;
  returnPct: string | number | null;
  openedAt: string | null;
  closedAt: string | null;
  closeReason: string | null;
};

/** 运行日志页签（TradeTaskLogItem.java；影子记录 refType = SHADOW_ORDER）。 */
export type TradeLogItem = {
  id: number;
  event: string;
  level: string;
  message: string | null;
  refType: string | null;
  refPublicId: string | null;
  createdAt: string;
};

/** 交易明细页签的通用分页结构。 */
export type TradeDetailPage<T> = {
  items: T[];
  page: number;
  size: number;
  total: number;
};

/** 复制交易结果（POST /{publicId}/copy，需求 T11）。 */
export type CopyTradeTaskResult = {
  items: {
    instrumentId: string;
    task: TradeTaskView | null;
    errorZh: string | null;
  }[];
};

/** 批量开启结果（POST /enable-batch，需求 §5.4 / T10）。 */
export type BatchEnableTradeTasksResult = {  requested: number;
  enabled: number;
  failed: { publicId: string; failures: TradeEnableFailure[] }[];
};

/** 批量关闭结果（POST /disable-batch，需求 §5.4 / T10）。 */
export type BatchDisableTradeTasksResult = {
  requested: number;
  disabled: number;
  failed: { publicId: string; messageZh: string | null }[];
};

/** 运行诊断（GET /{publicId}/diagnosis，需求 §5.8 / T9）。 */
export type TradeDiagnosisLevel = 'OK' | 'INFO' | 'WARN' | 'BLOCK';

export type TradeDiagnosisCheck = {
  code: string;
  level: TradeDiagnosisLevel | string;
  message: string;
  hint: string | null;
  at: string | null;
};

export type TradeDiagnosis = {
  /** HEALTHY / WARNING / BLOCKED。 */
  status: 'HEALTHY' | 'WARNING' | 'BLOCKED' | string;
  checkedAt: string;
  checks: TradeDiagnosisCheck[];
  /** 最近一次执行链路（信号 → 计划 → 订单 → 最近拦截）；旧后端不返回。 */
  recentFlow?: TradeDiagnosisRecentFlow | null;
};

export type TradeDiagnosisSignalStep = {
  id: number | null;
  side: string | null;
  barTime: string | null;
  createdAt: string | null;
};

export type TradeDiagnosisPlanStep = {
  publicId: string | null;
  status: string | null;
  origin: string | null;
  executionNote: string | null;
  orderPublicId: string | null;
  createdAt: string | null;
};

export type TradeDiagnosisOrderStep = {
  publicId: string | null;
  status: string | null;
  side: string | null;
  quantity: string | null;
  price: string | null;
  rejectReason: string | null;
  createdAt: string | null;
};

export type TradeDiagnosisShadowStep = {
  reason: string | null;
  reasonDetail: string | null;
  openedAt: string | null;
};

export type TradeDiagnosisRecentFlow = {
  signal: TradeDiagnosisSignalStep | null;
  plan: TradeDiagnosisPlanStep | null;
  order: TradeDiagnosisOrderStep | null;
  lastShadow: TradeDiagnosisShadowStep | null;
};

/** 明细页签标识（shadow-orders 仅实盘账户的交易显示入口）。 */
export type TradeDetailTab =
  | 'signals'
  | 'plans'
  | 'orders'
  | 'fills'
  | 'positions'
  | 'shadow-orders'
  | 'logs';
