import type { BilingualLabels } from '../../shared/enumLabels';

/**
 * 影子订单枚举的双语标签（需求 §15.3 Q7 / D6 / D7）。
 * 注意：shared/enumLabels.ts 本轮归另一并行批次，本文件不改它，
 * 只复用其 `BilingualLabels` 类型与 `enumLabel` 函数（调用方 import 函数本身）。
 * 未知枚举值由 `enumLabel` 回退原码。
 */

/** 记录原因：为什么这笔仓位只做了影子记录。 */
export const SHADOW_REASON_LABELS: BilingualLabels = {
  MANUAL: { zh: '等待人工确认', en: 'Awaiting manual confirmation' },
  LIVE_NOT_SUPPORTED: { zh: '实盘暂未接通', en: 'Live trading not connected yet' },
  AUTO_REJECTED: { zh: '自动执行被拒', en: 'Auto-execution rejected' },
  POSITION_PERIOD: { zh: '长线档不自动执行', en: 'Position tier: no auto-execution' },
  PLAN_REJECTED: { zh: '计划计算未通过', en: 'Plan calculation rejected' },
};

/** 影子订单状态（REPLACED 的「计划已执行」含义由平仓原因列表达，避免同义重复）。 */
export const SHADOW_STATUS_LABELS: BilingualLabels = {
  OPEN: { zh: '持有中', en: 'Open' },
  CLOSED: { zh: '已结算', en: 'Closed' },
  REPLACED: { zh: '已替换', en: 'Replaced' },
};

/** 平仓原因。 */
export const SHADOW_CLOSE_REASON_LABELS: BilingualLabels = {
  STOP: { zh: '止损', en: 'Stop-loss' },
  TARGET: { zh: '止盈', en: 'Take-profit' },
  MAX_HOLDING: { zh: '持有到期', en: 'Max holding reached' },
  PLAN_EXECUTED: { zh: '计划已执行', en: 'Plan executed' },
};

/** 方向（影子订单里是 LONG / SHORT，与订单 BUY / SELL 的 SIDE_LABELS 不同）。 */
export const SHADOW_SIDE_LABELS: BilingualLabels = {
  LONG: { zh: '做多', en: 'Long' },
  SHORT: { zh: '做空', en: 'Short' },
};

/**
 * 周期档（影子订单的 period 字段；与仓位风控页下拉用词一致：
 * SCALP 剥头皮 / INTRADAY 短线 / SWING 波段 / POSITION 长线）。未知值回退原码。
 */
export const SHADOW_PERIOD_LABELS: BilingualLabels = {
  SCALP: { zh: '剥头皮', en: 'Scalp' },
  INTRADAY: { zh: '短线', en: 'Intraday' },
  SWING: { zh: '波段', en: 'Swing' },
  POSITION: { zh: '长线', en: 'Position' },
};
