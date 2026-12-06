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
};

// ---- 交易所网络（AccountPage 连接行 / 下拉） ----
export const NETWORK_LABELS: BilingualLabels = {
  MAINNET: { zh: '主网', en: 'Mainnet' },
  TESTNET: { zh: '测试网', en: 'Testnet' },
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
