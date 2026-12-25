import { enumLabel } from '../../shared/enumLabels.ts';
import {
  EXECUTION_CHANNEL_LABELS,
  EXECUTION_CONNECTION_REASON_LABELS,
  REAL_ADMISSION_REASON_LABELS,
  REAL_DISARMED_NOTE_LABELS,
  SUBMIT_INTENT_STATE_LABELS,
  TRADE_ENABLE_FAILURE_LABELS,
} from '../../shared/enumLabels.ts';
import type { UiLang } from '../../shared/i18n';
import type { RealExecutionEligibility, TradeExecutionChannel } from './types.ts';

/**
 * 真实执行（Deepcoin USDT 永续）的纯判定 / 格式化函数（规格 §6）：
 * - 执行连接过滤：只允许 DEEPCOIN + MAINNET + ACTIVE；
 * - 执行通道徽标：NULL / SHADOW 一律显示「影子」，绝不因账户是 LIVE 显示为真实下单；
 * - 准入失败原因码 → 中文标签（覆盖 §4.3 全表，未知码回退原码）；
 * - 提交意图状态标签（未知状态不写成成功或失败）；
 * - 连接校验 statusReason → 中文说明。
 * 不依赖 DOM / React，可被 `node --experimental-strip-types --test` 直接加载。
 */

/** 执行连接的最小形状（exchange.Connection / ExecutionConnectionSummary 都满足）。 */
export type ExecutionConnectionLike = {
  publicId: string;
  venue?: string | null;
  network?: string | null;
  label?: string | null;
  status?: string | null;
  statusReason?: string | null;
};

/**
 * 判断连接为何不能用于真实执行；可用返回 null。
 * 顺序与后端 RealExecutionRouteService 一致：venue → network → active。
 */
export function executionConnectionRejectCode(
  connection: Pick<ExecutionConnectionLike, 'venue' | 'network' | 'status'>,
): string | null {
  if (connection.venue !== 'DEEPCOIN') return 'ROUTE_CONNECTION_VENUE';
  if (connection.network !== 'MAINNET') return 'ROUTE_CONNECTION_NETWORK';
  if (connection.status !== 'ACTIVE') return 'ROUTE_CONNECTION_NOT_ACTIVE';
  return null;
}

/** 是否属于该账户可用的真实执行连接（DEEPCOIN && MAINNET && ACTIVE）。 */
export function isUsableExecutionConnection(
  connection: Pick<ExecutionConnectionLike, 'venue' | 'network' | 'status'>,
): boolean {
  return executionConnectionRejectCode(connection) === null;
}

/** 只保留可用连接；保持输入顺序。 */
export function filterExecutionConnections<T extends ExecutionConnectionLike>(
  connections: readonly T[],
): T[] {
  return connections.filter((connection) => isUsableExecutionConnection(connection));
}

/** 不可用连接的中文原因（可用连接返回 null）。 */
export function executionConnectionRejectLabel(
  connection: Pick<ExecutionConnectionLike, 'venue' | 'network' | 'status'>,
  lang: UiLang,
): string | null {
  const code = executionConnectionRejectCode(connection);
  if (!code) return null;
  return enumLabel(REAL_ADMISSION_REASON_LABELS, code, lang);
}

/** 执行通道归一化：非 REAL（含 null / 空 / 未知值）一律按 SHADOW 影子处理（fail-closed）。 */
export function executionChannelOf(raw: string | null | undefined): TradeExecutionChannel {
  return raw === 'REAL' ? 'REAL' : 'SHADOW';
}

/** 执行通道徽标主文案：影子 / 真实执行 · Deepcoin 永续。 */
export function executionChannelLabel(
  rawChannel: string | null | undefined,
  lang: UiLang,
): string {
  return enumLabel(EXECUTION_CHANNEL_LABELS, executionChannelOf(rawChannel), lang);
}

/** 部署级总开关关闭时才返回「本轮未开启真实下单」；未知 / true 不显示。 */
export function realSubmitDisarmedNote(
  realSubmitArmed: boolean | null | undefined,
  lang: UiLang,
): string | null {
  return realSubmitArmed === false
    ? enumLabel(REAL_DISARMED_NOTE_LABELS, 'DISARMED', lang)
    : null;
}

/** 徽标整段文本（测试与 title 用）：主文案 +（未武装时）补充说明。 */
export function executionChannelBadgeText(
  task: {
    executionChannel?: string | null;
    realSubmitArmed?: boolean | null;
    accountMode?: string | null;
  },
  lang: UiLang,
): string {
  const channel = executionChannelOf(task.executionChannel);
  const label = executionChannelLabel(task.executionChannel, lang);
  // 影子交易本来就不真实下单，不附「本轮未开启真实下单」，避免出现「真实下单」字样
  const note = channel === 'REAL' ? realSubmitDisarmedNote(task.realSubmitArmed, lang) : null;
  return note ? `${label} · ${note}` : label;
}

/** 开启 / 准入失败项的标题：先查真实执行原因码，再查既有开启失败码，未知回退原码。 */
export function tradeEnableFailureTitle(
  code: string | null | undefined,
  lang: UiLang,
): string {
  if (!code) return '';
  if (REAL_ADMISSION_REASON_LABELS[code]) {
    return enumLabel(REAL_ADMISSION_REASON_LABELS, code, lang);
  }
  return enumLabel(TRADE_ENABLE_FAILURE_LABELS, code, lang);
}

/** 准入检查项的标题（§4.3 原因码中文标签，未知回退原码）。 */
export function admissionCheckLabel(code: string | null | undefined, lang: UiLang): string {
  if (!code) return '';
  return enumLabel(REAL_ADMISSION_REASON_LABELS, code, lang);
}

/**
 * 开启交易弹窗「确认开启」按钮是否可点击：
 * - 未勾选风险声明一律不可点击；
 * - 非 REAL（影子）只看风险声明；
 * - REAL 必须资格已加载完成、无请求错误且 eligibility.allowed === true。
 */
export function canConfirmRealEnable(args: {
  ack: boolean;
  isReal: boolean;
  eligibility: RealExecutionEligibility | null;
  loading: boolean;
  error: boolean;
}): boolean {
  if (!args.ack) return false;
  if (!args.isReal) return true;
  return !args.loading && !args.error && args.eligibility?.allowed === true;
}

/** 连接校验 statusReason 的中文说明；未知码回退原码。 */
export function connectionStatusReasonLabel(
  statusReason: string | null | undefined,
  lang: UiLang,
): string {
  if (!statusReason) return '';
  return enumLabel(EXECUTION_CONNECTION_REASON_LABELS, statusReason, lang);
}

/**
 * 从未显式返回 statusReason 的 authError 里兜底提取原因码：
 * 后端 lastError 形如 `INVALID_API_KEY: ...` 或直接是码本身；只认已知码，其余返回 null。
 */
export function extractConnectionStatusReason(
  statusReason: string | null | undefined,
  authError: string | null | undefined,
): string | null {
  if (statusReason) return statusReason;
  if (!authError) return null;
  const head = authError.split(':', 1)[0]?.trim();
  if (head && EXECUTION_CONNECTION_REASON_LABELS[head]) return head;
  if (EXECUTION_CONNECTION_REASON_LABELS[authError.trim()]) return authError.trim();
  return null;
}

/**
 * 提交意图状态标签（规格 §6）：
 * SENDING/UNKNOWN → 待核对；BOOKING_HELD → 入账暂停，待人工处理；
 * MANUAL_REVIEW → 待人工处置（UNKNOWN 超过人工处置期限后的确定性人工终态，
 * 自动对账不再推进，须人工确认未提交或绑定交易所订单）；
 * CANCEL_PENDING/CANCEL_SENDING → 撤单处理中；其它见 SUBMIT_INTENT_STATE_LABELS。
 * 未知状态显式标成「未知状态（原码）」，绝不写成成功或失败。
 */
export function submitIntentStateLabel(
  state: string | null | undefined,
  lang: UiLang,
): string {
  if (state == null || state === '') return '—';
  const entry = SUBMIT_INTENT_STATE_LABELS[state];
  if (entry) return entry[lang] || state;
  return lang === 'zh' ? `未知状态（${state}）` : `Unknown state (${state})`;
}

/**
 * 提交意图状态徽标色调：MANUAL_REVIEW 与 BOOKING_HELD 同为需人工处理的异常态
 * （danger，避免暗示成功或普通待核对）；未知状态保持中性，不暗示成功 / 失败。
 */
export function submitIntentStateTone(
  state: string | null | undefined,
): 'success' | 'danger' | 'warn' | 'neutral' {
  switch (state) {
    case 'FILLED':
      return 'success';
    case 'REJECTED':
    case 'BOOKING_HELD':
    case 'MANUAL_REVIEW':
      return 'danger';
    case 'SENDING':
    case 'UNKNOWN':
    case 'OPEN':
    case 'PARTIAL':
    case 'CANCEL_PENDING':
    case 'CANCEL_SENDING':
      return 'warn';
    default:
      return 'neutral';
  }
}
