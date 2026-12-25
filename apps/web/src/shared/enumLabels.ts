import type { Bilingual, UiLang } from './i18n';

/**
 * 双语枚举标签统一出口（需求 §15.7 D3/Q3、验收 C.4、术语去重 R8）：
 * - `BilingualLabels`：key 为后端枚举原码，值必须同时给 zh / en；
 * - `enumLabel(map, value, lang)`：未知值回退原码（技术标识兜底）；
 * - `optionWithCode(map, value, lang)`：下拉选项用「中文（CODE）」/「CODE (English)」；
 * - `formatLocaleDateTime(iso, lang)`：ISO 时间按语言本地化（zh-CN / en-US）。
 *
 * 界面通用文案统一放在 shared/i18n.tsx 的 DICT（useI18n().t 取值），
 * 本文件只保留枚举标签表。
 *
 * 技术标识保留原码：周期（5m/1h）、payload.reason、品牌名（Binance / OKX / 飞书）、UUID。
 */

export type BilingualLabels = Record<string, Bilingual>;

/** 未知值原样返回；命中时按语言取值。 */
export function enumLabel(
  map: BilingualLabels,
  value: string | null | undefined,
  lang: UiLang,
): string {
  if (value == null || value === '') return value ?? '';
  const entry = map[value];
  if (!entry) return value;
  return entry[lang] || value;
}

/** 下拉选项：中文「中文（CODE）」、英文「CODE (English)」，代码始终可见。 */
export function optionWithCode(
  map: BilingualLabels,
  value: string,
  lang: UiLang,
): string {
  const label = enumLabel(map, value, lang);
  return lang === 'zh' ? `${label}（${value}）` : `${value} (${label})`;
}

/** ISO 时间按语言本地化；解析失败回退原文，空值回退「—」。 */
export function formatLocaleDateTime(iso: string | null | undefined, lang: UiLang): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US');
}

// ---- 策略状态（features/strategies/types.ts StrategyStatus） ----
export const STRATEGY_STATUS_LABELS: BilingualLabels = {
  DRAFT: { zh: '草稿', en: 'Draft' },
  ACTIVE: { zh: '运行中', en: 'Active' },
  PAUSED: { zh: '已暂停', en: 'Paused' },
  ERROR: { zh: '错误', en: 'Error' },
};

// ---- 策略阶梯等级（与后端 LadderLevel.label() 口径一致：纸面/孵化/试运行/生产/已暂停） ----
export const LADDER_LEVEL_LABELS: BilingualLabels = {
  L0: { zh: 'L0 纸面', en: 'L0 Paper' },
  L1: { zh: 'L1 孵化', en: 'L1 Incubation' },
  L2: { zh: 'L2 试运行', en: 'L2 Trial' },
  L3: { zh: 'L3 生产', en: 'L3 Production' },
  HALTED: { zh: '已暂停', en: 'Halted' },
};

// ---- 转译状态（StrategyVersion.transpileStatus） ----
export const TRANSPILE_STATUS_LABELS: BilingualLabels = {
  OK: { zh: '成功', en: 'OK' },
  FAILED: { zh: '失败', en: 'Failed' },
  PENDING: { zh: '待转译', en: 'Pending' },
};

// ---- 策略订阅状态（SubscriptionSummary.status） ----
export const SUBSCRIPTION_STATUS_LABELS: BilingualLabels = {
  ACTIVE: { zh: '启用', en: 'Active' },
  PAUSED: { zh: '暂停', en: 'Paused' },
};

// ---- 执行配置 / 下单环境（OFF / PAPER / LIVE；R8：PAPER/LIVE 统一叫「模拟 / 实盘」） ----
export const EXEC_ENV_LABELS: BilingualLabels = {
  OFF: { zh: '关闭', en: 'Off' },
  PAPER: { zh: '模拟', en: 'Paper' },
  LIVE: { zh: '实盘', en: 'Live' },
};

// ---- 计划自动执行方式（PositionPage ExecutionModeKind；R8：不再叫「模式」） ----
export const AUTO_EXEC_MODE_LABELS: BilingualLabels = {
  MANUAL: { zh: '人工确认', en: 'Manual' },
  AUTO_LIMITED: { zh: '限额自动', en: 'Auto (capped)' },
  AUTO: { zh: '全自动', en: 'Fully auto' },
};

// ---- 仓位计划状态（position/types.ts PlanStatus） ----
export const PLAN_STATUS_LABELS: BilingualLabels = {
  DRAFT: { zh: '草稿', en: 'Draft' },
  APPROVED: { zh: '已批准', en: 'Approved' },
  EXECUTED: { zh: '已执行', en: 'Executed' },
  EXPIRED: { zh: '已过期', en: 'Expired' },
  REJECTED: { zh: '已拒绝', en: 'Rejected' },
};

// ---- 信号 / 订单方向（BUY / SELL） ----
export const SIDE_LABELS: BilingualLabels = {
  BUY: { zh: '买入', en: 'Buy' },
  SELL: { zh: '卖出', en: 'Sell' },
};

// ---- 订单状态（paper/types.ts OrderStatus） ----
export const ORDER_STATUS_LABELS: BilingualLabels = {
  NEW: { zh: '已创建', en: 'New' },
  SUBMITTED: { zh: '已提交', en: 'Submitted' },
  FILLED: { zh: '已成交', en: 'Filled' },
  REJECTED: { zh: '已拒绝', en: 'Rejected' },
  CANCELLED: { zh: '已撤销', en: 'Cancelled' },
};

// ---- 订单类型（paper OrderType；交易明细订单页签用） ----
export const ORDER_TYPE_LABELS: BilingualLabels = {
  MARKET: { zh: '市价', en: 'Market' },
  LIMIT: { zh: '限价', en: 'Limit' },
};

// ---- 交易状态（TradeTaskView.status；开关 × 运行状况合成的界面标签） ----
export const TRADE_STATUS_LABELS: BilingualLabels = {
  OFF: { zh: '未开启', en: 'Off' },
  RUNNING: { zh: '运行中', en: 'Running' },
  PAUSED: { zh: '已暂停', en: 'Paused' },
  SHADOW: { zh: '影子运行', en: 'Shadow' },
};

// ---- 交易暂停原因（TradeTaskView.pauseReason，仅 PAUSED） ----
export const TRADE_PAUSE_REASON_LABELS: BilingualLabels = {
  ACCOUNT_FROZEN: { zh: '账户冻结', en: 'Account frozen' },
  STRATEGY_PAUSED: { zh: '策略已暂停', en: 'Strategy paused' },
  STRATEGY_ERROR: { zh: '策略出错', en: 'Strategy error' },
  AUTH_INVALID: { zh: '授权失效', en: 'Authorization invalid' },
  EXECUTION_OFF: { zh: '执行配置已关闭', en: 'Execution off' },
  EXECUTION_MODE_OFF: { zh: '自动执行已关闭', en: 'Auto-execution off' },
};

// ---- 交易来源（TradeTaskView.origin；存量懒迁移标记「导入」） ----
export const TRADE_ORIGIN_LABELS: BilingualLabels = {
  MANUAL: { zh: '手动创建', en: 'Manual' },
  IMPORTED: { zh: '存量导入', en: 'Imported' },
};

// ---- 交易执行方式（TradeTaskView.executionMode） ----
export const TRADE_EXECUTION_MODE_LABELS: BilingualLabels = {
  AUTO: { zh: '自动执行', en: 'Auto' },
  MANUAL: { zh: '人工确认', en: 'Manual confirm' },
};

// ---- 交易执行通道（TradeTaskView.executionChannel；NULL/SHADOW 一律影子） ----
export const EXECUTION_CHANNEL_LABELS: BilingualLabels = {
  SHADOW: { zh: '影子', en: 'Shadow' },
  REAL: { zh: '真实执行 · Deepcoin 永续', en: 'Real execution · Deepcoin perpetual' },
};

// ---- 真实提交总开关关闭提示（只在 realSubmitArmed === false 时显示） ----
export const REAL_DISARMED_NOTE_LABELS: BilingualLabels = {
  DISARMED: { zh: '本轮未开启真实下单', en: 'Real order submission is off in this round' },
};

// ---- 真实执行准入原因码（RealExecutionAdmissionService；未知码由 enumLabel 回退原码） ----
export const REAL_ADMISSION_REASON_LABELS: BilingualLabels = {
  // 通过码（checks[].passed === true，语义与后端 messageZh 一致）
  REAL_SUBMIT_ARMED: { zh: '部署级真实提交开关已开启', en: 'Real submit switch armed' },
  TASK_REAL: { zh: '交易已声明真实执行意图', en: 'Trade is declared real-execution' },
  TASK_ENABLED: { zh: '交易已开启', en: 'Trade enabled' },
  TASK_NOT_ARCHIVED: { zh: '交易未归档', en: 'Trade not archived' },
  ROUTE_CONNECTION_OK: { zh: '执行连接可用', en: 'Execution connection ready' },
  ACCOUNT_NOT_FROZEN: { zh: '账户未冻结', en: 'Account not frozen' },
  ACCOUNT_LIVE: { zh: '账户为 LIVE 加密账户', en: 'Account is a live crypto account' },
  RISK_STATE_OK: { zh: '未熔断且不在冷静期', en: 'No kill switch or cooldown' },
  RISK_LIMITS_OK: { zh: '既有风控限额校验通过', en: 'Existing risk limits passed' },
  STRATEGY_OK: { zh: '策略可用且与账户市场一致', en: 'Strategy available and market matches' },
  SUBSCRIPTION_OK: { zh: '订阅与执行配置一致', en: 'Subscription matches execution config' },
  INSTRUMENT_MAPPED: { zh: '标的已映射到 Deepcoin 永续合约', en: 'Instrument mapped to Deepcoin perpetual' },
  INSTRUMENT_SPEC_OK: { zh: '合约规格有效', en: 'Instrument spec valid' },
  LEVERAGE_RANGE_OK: { zh: '杠杆在允许范围内', en: 'Leverage within allowed range' },
  LEVERAGE_OK: { zh: '交易所杠杆与持仓模式校验通过', en: 'Leverage and position mode verified' },
  ORDER_COMBO_OK: { zh: '订单组合受支持', en: 'Order combo supported' },
  SIZE_OK: { zh: '换算张数在允许范围内', en: 'Size within allowed limits' },
  PRICE_OK: { zh: '参考价可用', en: 'Reference price available' },
  MARGIN_OK: { zh: '估算所需保证金不超过可用余额', en: 'Estimated margin within available balance' },
  BUCKET_BUDGET_OK: { zh: '资金桶预算充足', en: 'Bucket budget sufficient' },
  D3_OK: { zh: '同合约无其它交易占用', en: 'No other trade occupies the instrument' },
  UNKNOWN_ORDERS_CLEAR: { zh: '本交易无待核对意图', en: 'No unknown orders pending' },
  VENUE_POSITIONS_OK: { zh: '交易所持仓可完全归属本交易', en: 'Venue positions attributed to this trade' },
  VENUE_PENDING_ORDERS_OK: { zh: '交易所未成交订单均可归属本地意图', en: 'Venue pending orders attributable to local intents' },
  POSITION_OWNED: { zh: '本交易本地持仓可用', en: 'Local position owned by this trade' },
  VENUE_POSITION_SUFFICIENT: { zh: '交易所可平持仓充足', en: 'Venue closeable position sufficient' },
  // 失败码
  REAL_SUBMIT_DISARMED: { zh: '本轮未开启真实下单', en: 'Real submit disabled' },
  TASK_NOT_REAL: { zh: '交易未设为真实执行', en: 'Trade is not real-execution' },
  TASK_DISABLED: { zh: '交易未开启或已暂停', en: 'Trade disabled or paused' },
  TASK_ARCHIVED: { zh: '交易已归档', en: 'Trade archived' },
  ROUTE_CONNECTION_MISSING: { zh: '缺少执行连接', en: 'Execution connection missing' },
  ROUTE_CONNECTION_NOT_OWNED: { zh: '执行连接不属于当前用户', en: 'Connection not owned' },
  ROUTE_CONNECTION_ACCOUNT_MISMATCH: { zh: '执行连接与交易账户不一致', en: 'Connection account mismatch' },
  ROUTE_CONNECTION_VENUE: { zh: '执行连接不是 Deepcoin', en: 'Connection venue unsupported' },
  ROUTE_CONNECTION_NETWORK: { zh: '执行连接不是主网', en: 'Connection network unsupported' },
  ROUTE_CONNECTION_NOT_ACTIVE: { zh: '执行连接未生效', en: 'Connection not active' },
  ACCOUNT_FROZEN: { zh: '账户已冻结', en: 'Account frozen' },
  ACCOUNT_NOT_LIVE: { zh: '账户不是实盘加密账户', en: 'Account is not a live crypto account' },
  RISK_KILL_SWITCH: { zh: '风控熔断已开启', en: 'Risk kill switch active' },
  RISK_COOLDOWN: { zh: '风控冷却中', en: 'Risk cooldown active' },
  RISK_LIMIT_BREACH: { zh: '触及风控限额', en: 'Risk limit breached' },
  STRATEGY_MISMATCH: { zh: '策略不可用于真实执行', en: 'Strategy mismatch' },
  SUBSCRIPTION_MISMATCH: { zh: '订阅与交易不一致', en: 'Subscription mismatch' },
  INSTRUMENT_NOT_MAPPED: { zh: '标的不支持 Deepcoin 映射', en: 'Instrument not mapped' },
  VENUE_READ_FAILED: { zh: '交易所只读查询失败', en: 'Venue read failed' },
  INSTRUMENT_SPEC_INVALID: { zh: '合约规格无效或不可用', en: 'Instrument spec invalid' },
  LEVERAGE_OUT_OF_RANGE: { zh: '杠杆超出 1–10 倍', en: 'Leverage out of range' },
  LEVERAGE_MISMATCH: { zh: '交易所杠杆设置不一致', en: 'Leverage mismatch' },
  ORDER_COMBO_UNSUPPORTED: { zh: '不支持的买卖 / 开平组合', en: 'Order combo unsupported' },
  SIZE_BELOW_MIN: { zh: '张数低于最小下单量', en: 'Size below minimum' },
  SIZE_ABOVE_MAX: { zh: '张数超过最大下单量', en: 'Size above maximum' },
  PRICE_MISSING: { zh: '缺少参考价格', en: 'Price missing' },
  PRICE_STALE: { zh: '参考价格已过期', en: 'Price stale' },
  MARGIN_INSUFFICIENT: { zh: '可用保证金不足', en: 'Margin insufficient' },
  BUCKET_BUDGET_EXCEEDED: { zh: '超出资金桶预算', en: 'Bucket budget exceeded' },
  D3_TRADE_OCCUPIED: { zh: '同合约已有其它交易占用', en: 'Another trade occupies the instrument' },
  UNKNOWN_ORDER_PENDING: { zh: '存在待核对的真实执行订单', en: 'Unknown order pending' },
  VENUE_POSITION_UNATTRIBUTED: { zh: '交易所持仓无法归属本交易', en: 'Venue position unattributed' },
  VENUE_ORDER_UNATTRIBUTED: { zh: '交易所挂单无法归属本交易', en: 'Venue order unattributed' },
  POSITION_NOT_OWNED: { zh: '本地没有可平的本交易持仓', en: 'Position not owned' },
  VENUE_POSITION_INSUFFICIENT: { zh: '交易所可平持仓不足', en: 'Venue position insufficient' },
  // 真实执行短期授权 / 许可消费与引擎拒绝码（R22 O-4）
  INTENT_MISSING: { zh: '真实执行提交意图不存在', en: 'Submit intent missing' },
  INTENT_NOT_PENDING: { zh: '提交意图状态不是待提交', en: 'Submit intent is not pending' },
  ADMISSION_CONTEXT_MISSING: { zh: '准入上下文缺失', en: 'Admission context missing' },
  ADMISSION_ISSUE_BUSY: { zh: '授权签发繁忙，请稍后重试', en: 'Permit issue busy, retry shortly' },
  ADMISSION_PERMIT_MISSING: { zh: '短期授权缺失，请重新发起', en: 'Admission permit missing' },
  ADMISSION_PERMIT_INVALID: { zh: '短期授权无效，请重新发起', en: 'Admission permit invalid' },
  ADMISSION_PERMIT_REVOKED: { zh: '短期授权已撤销，请重新发起', en: 'Admission permit revoked' },
  ADMISSION_PERMIT_CONSUMED: { zh: '短期授权已使用', en: 'Admission permit already used' },
  ADMISSION_PERMIT_EXPIRED: { zh: '短期授权已过期，请重新发起', en: 'Admission permit expired' },
  ADMISSION_CONSUME_BUSY: { zh: '门禁行锁忙，请稍后重试', en: 'Admission busy, retry shortly' },
  ADMISSION_CONSUME_UNAVAILABLE: { zh: '短期授权服务暂不可用', en: 'Admission permit service unavailable' },
  PERMIT_CONSUMED_NOT_SENT: { zh: '授权已消费但订单未发送', en: 'Permit consumed but order not sent' },
  POSITION_ALLOCATION_CHANGED: { zh: '分仓配置已变化，请重新发起', en: 'Position allocation changed, re-initiate' },
  ORDERS_PER_DAY_CHANGED: { zh: '当日下单次数已变化，请重新发起', en: 'Daily order count changed, re-initiate' },
  // 第 23 轮（R23-2）：提交阶段 / 人工处置原因码
  SUBMIT_IN_FLIGHT: { zh: '正在确认外部提交结果', en: 'Submit in flight' },
  SUBMIT_NOT_STARTED: { zh: '未开始外部提交，已本地拒绝', en: 'Submit never started; rejected locally' },
  SUBMIT_UNCERTAIN_MANUAL_REVIEW: { zh: '提交结果不明，转人工处置', en: 'Submit outcome uncertain; manual review required' },
  MANUAL_REVIEW_NOT_SUBMITTED: { zh: '人工确认未提交', en: 'Manually confirmed not submitted' },
};

// ---- 真实执行提交意图状态（order_submit_intents.state；未知码不写成成功或失败） ----
export const SUBMIT_INTENT_STATE_LABELS: BilingualLabels = {
  PENDING: { zh: '待提交', en: 'Pending submit' },
  SENDING: { zh: '待核对', en: 'Pending confirmation' },
  UNKNOWN: { zh: '待核对', en: 'Pending confirmation' },
  MANUAL_REVIEW: { zh: '待人工处置', en: 'Manual review required' },
  OPEN: { zh: '已受理未成交', en: 'Accepted, unfilled' },
  PARTIAL: { zh: '部分成交', en: 'Partially filled' },
  FILLED: { zh: '全部成交', en: 'Filled' },
  CANCELED: { zh: '已撤单', en: 'Canceled' },
  REJECTED: { zh: '已拒绝', en: 'Rejected' },
  CANCEL_PENDING: { zh: '撤单处理中', en: 'Cancel pending' },
  CANCEL_SENDING: { zh: '撤单处理中', en: 'Cancel pending' },
  BOOKING_HELD: { zh: '入账暂停，待人工处理', en: 'Booking on hold — manual review' },
};

// ---- 交易所连接校验失败原因（statusReason） ----
export const EXECUTION_CONNECTION_REASON_LABELS: BilingualLabels = {
  INVALID_API_KEY: { zh: 'API Key 无效', en: 'Invalid API key' },
  INVALID_SECRET: { zh: 'API Secret 无效', en: 'Invalid API secret' },
  INVALID_PASSPHRASE: { zh: 'Passphrase 错误', en: 'Invalid passphrase' },
  KEY_ENV_MISMATCH: { zh: 'API Key 与环境不匹配', en: 'Key environment mismatch' },
  PERMISSION_DENIED: { zh: '权限不足', en: 'Permission denied' },
  API_FROZEN: { zh: 'API 已被冻结', en: 'API frozen' },
  TIMESTAMP_REJECTED: { zh: '时间戳被拒绝', en: 'Timestamp rejected' },
  IP_NOT_ALLOWED: { zh: 'IP 不在白名单', en: 'IP not allowed' },
  NETWORK_UNREACHABLE: { zh: '网络不可达', en: 'Network unreachable' },
  VENUE_NETWORK_UNSUPPORTED: { zh: '交易所不支持该网络', en: 'Venue network unsupported' },
  CREDENTIALS_INCOMPLETE: { zh: '凭据不完整', en: 'Credentials incomplete' },
  VENUE_REJECTED: { zh: '交易所拒绝', en: 'Venue rejected' },
};

// ---- 交易运行日志事件（TradeTaskLogItem.event） ----
export const TRADE_LOG_EVENT_LABELS: BilingualLabels = {
  CREATED: { zh: '创建', en: 'Created' },
  ENABLED: { zh: '开启', en: 'Enabled' },
  DISABLED: { zh: '关闭', en: 'Disabled' },
  RESUMED: { zh: '恢复', en: 'Resumed' },
  SUSPENDED: { zh: '暂停', en: 'Suspended' },
  UPDATED: { zh: '编辑', en: 'Updated' },
  ARCHIVED: { zh: '归档', en: 'Archived' },
  UNARCHIVED: { zh: '取消归档', en: 'Unarchived' },
  IMPORTED: { zh: '存量导入', en: 'Imported' },
  SCHEDULED_START: { zh: '定时开启', en: 'Scheduled start' },
  SCHEDULED_EXPIRED: { zh: '到期关闭', en: 'Expired' },
};

// ---- 交易运行日志等级 ----
export const TRADE_LOG_LEVEL_LABELS: BilingualLabels = {
  INFO: { zh: '提示', en: 'Info' },
  WARN: { zh: '警告', en: 'Warn' },
};

// ---- 开启校验失败项（EnableTradeTaskResponse.Failure.code）的短标题 ----
export const TRADE_ENABLE_FAILURE_LABELS: BilingualLabels = {
  ACCOUNT_FROZEN: { zh: '账户已冻结', en: 'Account frozen' },
  ACCOUNT_CIRCUIT_BREAKER: { zh: '账户熔断中', en: 'Circuit breaker active' },
  AUTH_REQUIRED: { zh: '缺少授权', en: 'Authorization missing' },
  AUTH_INVALID: { zh: '授权已失效', en: 'Authorization invalid' },
  STRATEGY_UNAVAILABLE: { zh: '策略不可用', en: 'Strategy unavailable' },
  ASSET_CLASS_MISMATCH: { zh: '市场不匹配', en: 'Market mismatch' },
  NO_CANDLE_DATA: { zh: '缺少 K 线数据', en: 'No candle data' },
  AMOUNT_EXCEEDS_BUCKET: { zh: '金额超出资金桶', en: 'Amount exceeds bucket' },
  ALLOCATION_OVER_BUDGET: { zh: '分配超出可用金额', en: 'Allocation over budget' },
  RISK_ACK_REQUIRED: { zh: '需要勾选风险声明', en: 'Risk acknowledgment required' },
};

// ---- 资产类别（行内展示用短名） ----
export const ASSET_CLASS_LABELS: BilingualLabels = {
  CN_STOCK: { zh: 'A 股', en: 'A-Share' },
  CRYPTO: { zh: '加密货币', en: 'Crypto' },
};

// ---- 资产类别（下拉选项用，代码可见） ----
export const ASSET_CLASS_OPTION_LABELS: BilingualLabels = {
  CN_STOCK: { zh: 'CN_STOCK（A 股）', en: 'CN_STOCK (A-Share)' },
  CRYPTO: { zh: 'CRYPTO（加密货币）', en: 'CRYPTO (Crypto)' },
};

// ---- 任务状态（回测 / 指标重算等 job 通用） ----
export const TASK_STATUS_LABELS: BilingualLabels = {
  PENDING: { zh: '排队中', en: 'Queued' },
  RUNNING: { zh: '运行中', en: 'Running' },
  SUCCEEDED: { zh: '已完成', en: 'Succeeded' },
  FAILED: { zh: '失败', en: 'Failed' },
  CANCELLED: { zh: '已取消', en: 'Cancelled' },
};

// ---- 告警等级 ----
export const ALERT_LEVEL_LABELS: BilingualLabels = {
  INFO: { zh: '提示', en: 'Info' },
  WARN: { zh: '警告', en: 'Warn' },
  CRITICAL: { zh: '严重', en: 'Critical' },
};

// ---- 告警事件类型（AlertsPage 原中文映射的双语化） ----
export const ALERT_EVENT_TYPE_LABELS: BilingualLabels = {
  SIGNAL_CREATED: { zh: '信号创建', en: 'Signal created' },
  ORDER_FILLED: { zh: '订单成交', en: 'Order filled' },
  ORDER_REJECTED: { zh: '订单被拒', en: 'Order rejected' },
  RISK_LIMIT_BREACH: { zh: '风控限额触发', en: 'Risk limit breach' },
  DRAWDOWN_ALERT: { zh: '日亏损/回撤告警', en: 'Drawdown alert' },
  RISK_LEVEL_CHANGED: { zh: '风险等级变化', en: 'Risk level changed' },
  SL_TP_TRIGGERED: { zh: '止损/止盈触发', en: 'SL/TP triggered' },
  DAILY_REPORT: { zh: '每日报告', en: 'Daily report' },
  LIQUIDITY_GATE_TRIGGERED: { zh: '流动性闸门触发', en: 'Liquidity gate triggered' },
  LADDER_PROMOTED: { zh: '策略阶梯晋级', en: 'Ladder promoted' },
  LADDER_DEMOTED: { zh: '策略阶梯降级', en: 'Ladder demoted' },
  PERMISSION_CHANGED: { zh: '入场权限变化', en: 'Permission changed' },
  DIRECTION_VETOED: { zh: '方向被权限拦截', en: 'Direction vetoed' },
  REVERSAL_WATCH: { zh: '权限转向观察', en: 'Reversal watch' },
  MTF_CONFLICT: { zh: '多周期冲突', en: 'MTF conflict' },
  // 模拟盘做空与杠杆（后端下一轮才产生事件，标签先就绪）
  POSITION_LIQUIDATED: { zh: '已强平', en: 'Liquidated' },
  MARGIN_WARNING: { zh: '逼近强平', en: 'Margin warning' },
};

// ---- 交易所网络（AccountPage 连接行 / 下拉） ----
export const NETWORK_LABELS: BilingualLabels = {
  MAINNET: { zh: '主网', en: 'Mainnet' },
  TESTNET: { zh: '测试网', en: 'Testnet' },
};

// ---- 交易所连接状态（features/exchange/types.ts ConnectionStatus；新建账户「复用已有连接」列表也用它） ----
export const CONNECTION_STATUS_LABELS: BilingualLabels = {
  PENDING: { zh: '待校验', en: 'Pending' },
  ACTIVE: { zh: '有效', en: 'Active' },
  INVALID: { zh: '已失效', en: 'Invalid' },
  REVOKED: { zh: '已吊销', en: 'Revoked' },
};

// ---- 组合融合策略（中文在前、代码在括号里） ----
export const FUSION_POLICY_LABELS: BilingualLabels = {
  PRIORITY: { zh: '优先级（PRIORITY）', en: 'Priority (PRIORITY)' },
  WEIGHT: { zh: '加权（WEIGHT）', en: 'Weight (WEIGHT)' },
  VOTE: { zh: '投票（VOTE）', en: 'Vote (VOTE)' },
  SAME_DIRECTION_SUM: { zh: '同向共振（SAME_DIRECTION_SUM）', en: 'Same-direction sum (SAME_DIRECTION_SUM)' },
  CONFLICT_DROP: { zh: '冲突丢弃（CONFLICT_DROP）', en: 'Conflict drop (CONFLICT_DROP)' },
};

// ---- 策略方言（代码 + 已知说明） ----
export const DIALECT_LABELS: BilingualLabels = {
  PYTHON: { zh: 'PYTHON', en: 'PYTHON' },
  PINE_SCRIPT: { zh: 'PINE_SCRIPT（Pine 子集转译）', en: 'PINE_SCRIPT (Pine subset transpile)' },
  PINE_LIKE: { zh: 'PINE_LIKE（同 Pine 子集）', en: 'PINE_LIKE (Pine subset)' },
  AISCRIPT: { zh: 'AISCRIPT（JSON IR）', en: 'AISCRIPT (JSON IR)' },
};

// ---- 仓位风控检查项（中文名 + 代码；与后端 PositionChecks 的 11 项一一对应） ----
export const RISK_CHECK_LABELS: BilingualLabels = {
  LIQ_BUFFER: { zh: '强平缓冲（LIQ_BUFFER）', en: 'Liquidation buffer (LIQ_BUFFER)' },
  RISK_TIER_MATCH: { zh: '风险等级匹配（RISK_TIER_MATCH）', en: 'Risk tier match (RISK_TIER_MATCH)' },
  RR_MIN: { zh: '盈亏比下限（RR_MIN）', en: 'Min R:R (RR_MIN)' },
  MIN_QTY: { zh: '最小手数（MIN_QTY）', en: 'Min qty (MIN_QTY)' },
  MIN_NOTIONAL: { zh: '最小名义（MIN_NOTIONAL）', en: 'Min notional (MIN_NOTIONAL)' },
  CASH_SUFFICIENT: { zh: '现金充足（CASH_SUFFICIENT）', en: 'Cash sufficient (CASH_SUFFICIENT)' },
  MARGIN_CAP: { zh: '保证金上限（MARGIN_CAP）', en: 'Margin cap (MARGIN_CAP)' },
  ENTRY_OUTSIDE_ZONE: { zh: '入场偏离区域（ENTRY_OUTSIDE_ZONE）', en: 'Entry outside zone (ENTRY_OUTSIDE_ZONE)' },
  STOP_DISTANCE_DEVIATION: { zh: '止损距离偏离（STOP_DISTANCE_DEVIATION）', en: 'Stop distance deviation (STOP_DISTANCE_DEVIATION)' },
  CONCENTRATION: { zh: '单标的集中度（CONCENTRATION）', en: 'Concentration (CONCENTRATION)' },
  CORRELATION: { zh: '相关性（CORRELATION）', en: 'Correlation (CORRELATION)' },
};

// ---- 风险等级（features/position/types.ts RiskLevel；文案与 PositionPage 表单一致） ----
export const RISK_LEVEL_LABELS: BilingualLabels = {
  LOW: { zh: '低风险', en: 'Low risk' },
  MEDIUM: { zh: '中风险', en: 'Medium risk' },
  HIGH: { zh: '高风险', en: 'High risk' },
};

// ---- 周期档（features/position/types.ts Period；文案与 i18n 的 zone_tier_* 一致） ----
export const PERIOD_TIER_LABELS: BilingualLabels = {
  SCALP: { zh: '剥头皮', en: 'Scalp' },
  INTRADAY: { zh: '短线', en: 'Intraday' },
  SWING: { zh: '波段', en: 'Swing' },
  POSITION: { zh: '长线', en: 'Position' },
};

// ---- 持仓方向（paper Position.side；与下单方向 BUY/SELL 区分） ----
export const POSITION_SIDE_LABELS: BilingualLabels = {
  LONG: { zh: '做多', en: 'Long' },
  SHORT: { zh: '做空', en: 'Short' },
};

/**
 * 订单方向 × 开平（模拟盘做空与杠杆：订单列表「方向」列）。
 * 键为 `${direction}:${positionEffect}`；新后端两项都有值时才显示这四种组合。
 */
export const ORDER_DIRECTION_LABELS: BilingualLabels = {
  'LONG:OPEN': { zh: '开多', en: 'Open long' },
  'LONG:CLOSE': { zh: '平多', en: 'Close long' },
  'SHORT:OPEN': { zh: '开空', en: 'Open short' },
  'SHORT:CLOSE': { zh: '平空', en: 'Close short' },
};

// ---- 持仓来源（需求 §16.6：页面上能查到持仓来源） ----
export const POSITION_SOURCE_LABELS: BilingualLabels = {
  FILLS: { zh: '成交累积', en: 'Fills' },
  LEGACY: { zh: '历史数据', en: 'History' },
};

// ---- 现价来源（CANDLE = 最新收盘；AVG_PRICE = 回退均价） ----
export const MARK_PRICE_SOURCE_LABELS: BilingualLabels = {
  CANDLE: { zh: '最新收盘', en: 'Latest close' },
  AVG_PRICE: { zh: '均价代填', en: 'Avg price' },
};

/**
 * 订单拒绝原因（需求 §16.6 B6：界面不直接显示英文拒绝原因）。
 * 已知值收集自 runtime/python/tradepulse_runtime/execution_engine/
 * （matching.py / engine.py / risk.py / reconcile.py 的 VENUE_ 前缀）与真实执行
 * 准入/短期授权码（原码及 ADMISSION_DENIED:<code> 前缀；提交意图 last_reason 也复用本表）；
 * 未知值由 enumLabel 回退原码，码值放 title 悬浮。
 */
export const ORDER_REJECT_REASON_LABELS: BilingualLabels = {
  // 真实执行准入/许可码：订单拒绝原因可能带 ADMISSION_DENIED: 前缀，意图 last_reason 为原码。
  ...REAL_ADMISSION_REASON_LABELS,
  ...Object.fromEntries(
    Object.entries(REAL_ADMISSION_REASON_LABELS).map(
      ([code, label]): [string, Bilingual] => [`ADMISSION_DENIED:${code}`, label],
    ),
  ),
  'insufficient cash': { zh: '现金不足', en: 'Insufficient cash' },
  'insufficient position': { zh: '持仓不足', en: 'Insufficient position' },
  'quantity must be positive': { zh: '数量必须大于 0', en: 'Quantity must be positive' },
  'price must be positive': { zh: '价格必须大于 0', en: 'Price must be positive' },
  'limit_price is required': { zh: '限价单缺少限价', en: 'Limit price is required' },
  LIMIT_LIVE_NOT_ENABLED: { zh: '实盘限额交易未启用', en: 'Live limit trading not enabled' },
  LIVE_TRADING_DISABLED: { zh: '实盘交易未开启', en: 'Live trading disabled' },
  LIVE_SPOT_ONLY: { zh: '实盘仅支持现货', en: 'Live supports spot only' },
  'missing connection_id': { zh: '缺少交易所连接', en: 'Missing connection id' },
  'connection secrets not found': { zh: '找不到交易所连接密钥', en: 'Connection secrets not found' },
  OKX_PASSPHRASE_MISSING: { zh: '缺少 OKX 口令（passphrase）', en: 'OKX passphrase missing' },
  MAINNET_NOT_ALLOWED: { zh: '不允许连接主网', en: 'Mainnet not allowed' },
  RISK_MAX_ORDER_VALUE: { zh: '超过单笔名义限额', en: 'Max order value exceeded' },
  RISK_MAX_ORDERS_PER_MINUTE: { zh: '超过每分钟下单笔数限额', en: 'Max orders per minute exceeded' },
  RISK_MAX_POSITION_VALUE_PER_INSTRUMENT: {
    zh: '超过单标的仓位限额',
    en: 'Max position value per instrument exceeded',
  },
  RISK_MAX_TOTAL_POSITION_VALUE: { zh: '超过总仓位限额', en: 'Max total position value exceeded' },
  // 模拟盘做空与杠杆（接口按原文返回这些原因）
  'insufficient margin': { zh: '保证金不足', en: 'Insufficient margin' },
  'position leverage mismatch': { zh: '持仓杠杆不一致', en: 'Position leverage mismatch' },
  'short not supported': { zh: '不支持做空', en: 'Short not supported' },
  'invalid leverage': { zh: '杠杆无效', en: 'Invalid leverage' },
  'side does not match direction': { zh: '方向与买卖方向不一致', en: 'Side does not match direction' },
};

// ---- 模拟盘操作审计（需求 §16.6 B5：action 的中英文标签；账户管理新动作见下方追加） ----
export const PAPER_AUDIT_ACTION_LABELS: BilingualLabels = {
  POSITION_FORCE_DELETE: { zh: '强制删除持仓', en: 'Position force-deleted' },
  ACCOUNT_FORCE_DELETE: { zh: '连同持仓删除账户', en: 'Account deleted with positions' },
  TEST_ACCOUNT_MARK: { zh: '标记为测试账户', en: 'Marked as test account' },
  TEST_ACCOUNT_UNMARK: { zh: '取消测试标记', en: 'Test mark removed' },
  // 账户管理（阶段一）新增动作；未知动作由 enumLabel 回退原值
  FREEZE: { zh: '冻结账户', en: 'Account frozen' },
  UNFREEZE: { zh: '解冻账户', en: 'Account unfrozen' },
  CASH_DEPOSIT: { zh: '入金', en: 'Deposit' },
  CASH_WITHDRAW: { zh: '出金', en: 'Withdrawal' },
  CASH_RESET: { zh: '余额重置', en: 'Balance reset' },
  AUTH_UPDATE: { zh: '更新授权', en: 'Authorization updated' },
};

// ---- 账户类别（账户管理阶段一：自有 / 币圈 / A 股） ----
export const ACCOUNT_CATEGORY_LABELS: BilingualLabels = {
  OWN: { zh: '自有账户', en: 'Own account' },
  CRYPTO: { zh: '币圈账户', en: 'Exchange account' },
  A_SHARE: { zh: 'A 股账户', en: 'A-Share account' },
};

// ---- 账户状态（正常 / 冻结） ----
export const ACCOUNT_STATUS_LABELS: BilingualLabels = {
  ACTIVE: { zh: '正常', en: 'Active' },
  FROZEN: { zh: '已冻结', en: 'Frozen' },
};

// ---- 实盘账户授权状态（沿用连接状态值 PENDING / ACTIVE / INVALID） ----
export const ACCOUNT_AUTH_STATUS_LABELS: BilingualLabels = {
  UNCONFIGURED: { zh: '未配置', en: 'Not set up' },
  PENDING: { zh: '待校验', en: 'Pending' },
  ACTIVE: { zh: '有效', en: 'Active' },
  INVALID: { zh: '已失效', en: 'Invalid' },
};

// ---- 账户余额来源（实盘余额以交易所为准，取不到时手动录入） ----
export const ACCOUNT_BALANCE_SOURCE_LABELS: BilingualLabels = {
  SYSTEM: { zh: '系统', en: 'System' },
  MANUAL: { zh: '手动录入', en: 'Manual' },
  EXCHANGE: { zh: '交易所', en: 'Exchange' },
};

// ---- 资金流水类型（OPENING = 期初，INITIAL = 初始资金） ----
export const CASH_LEDGER_TYPE_LABELS: BilingualLabels = {
  OPENING: { zh: '期初', en: 'Opening' },
  INITIAL: { zh: '初始资金', en: 'Initial' },
  DEPOSIT: { zh: '入金', en: 'Deposit' },
  WITHDRAW: { zh: '出金', en: 'Withdrawal' },
  RESET: { zh: '重置', en: 'Reset' },
};

// ---- 提醒状态（需求 §16.7：状态中文化，原码只放 title 悬停提示） ----
export const ALERT_STATUS_LABELS: BilingualLabels = {
  PENDING: { zh: '待发送', en: 'Pending' },
  SENT: { zh: '已发送', en: 'Sent' },
  PARTIAL: { zh: '部分发送', en: 'Partially sent' },
  FAILED: { zh: '发送失败', en: 'Send failed' },
  INBOX_ONLY: { zh: '仅站内', en: 'Inbox only' },
  SILENCED: { zh: '已静默', en: 'Silenced' },
};

// ---- 提醒渠道类型（需求 §16.7：渠道中文化；WECOM_GROUP 已下线，EMAIL / SMS 暂无投递实现） ----
export const ALERT_CHANNEL_KIND_LABELS: BilingualLabels = {
  FEISHU_WEBHOOK: { zh: '飞书自定义机器人', en: 'Feishu webhook bot' },
  FEISHU_APP: { zh: '飞书自建应用', en: 'Feishu custom app' },
  WECOM_GROUP: { zh: '企业微信机器人（已下线）', en: 'WeCom bot (retired)' },
  EMAIL: { zh: '邮件（暂无投递实现）', en: 'Email (no delivery yet)' },
  SMS: { zh: '短信（暂无投递实现）', en: 'SMS (no delivery yet)' },
};

// ---- 提醒市场筛选（CN_STOCK / CRYPTO；与 ASSET_CLASS_LABELS 口径一致） ----
export const ALERT_MARKET_LABELS: BilingualLabels = {
  CN_STOCK: { zh: 'A 股', en: 'A-Share' },
  CRYPTO: { zh: '加密货币', en: 'Crypto' },
};

// ---- 后端区域状态（ZoneService.STATUSES；面板逐行展示） ----
export const ZONE_STATUS_LABELS: BilingualLabels = {
  PROVISIONAL: { zh: '待确认', en: 'Provisional' },
  ACTIVE: { zh: '有效', en: 'Active' },
  MITIGATED: { zh: '已回踩', en: 'Mitigated' },
  INVALIDATED: { zh: '已失效', en: 'Invalidated' },
  EXPIRED: { zh: '已过期', en: 'Expired' },
};

// ---- 后端区域类型（ZoneService.ZONE_TYPES） ----
export const ZONE_TYPE_LABELS: BilingualLabels = {
  ORDER_BLOCK: { zh: '订单块', en: 'Order block' },
  FVG: { zh: '缺口', en: 'FVG' },
  SWING: { zh: '摆动点', en: 'Swing' },
  STRUCTURE: { zh: '结构', en: 'Structure' },
};

// ---- 后端区域方向（ZoneService.DIRECTIONS） ----
export const ZONE_DIRECTION_LABELS: BilingualLabels = {
  BULL: { zh: '看涨', en: 'Bullish' },
  BEAR: { zh: '看跌', en: 'Bearish' },
};
