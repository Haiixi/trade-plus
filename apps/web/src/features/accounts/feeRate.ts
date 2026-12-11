/**
 * 账户「每边手续费率」的纯函数模块（A02，仅用于估算）。
 *
 * 口径：
 * - 后端存的是小数费率（例如 "0.0005" = 0.05%），前端输入框展示百分数（"0.05"）；
 * - 百分数最多 4 位小数，换算后费率最多 6 位小数；
 * - 全部用十进制字符串移位计算，避免 0.1 * 100 之类的浮点噪声；
 * - 空值表示「未设置 / 清除」，后端回退默认 0.0005，不会实际扣费。
 *
 * 不依赖 React / DOM，可被 `node --experimental-strip-types --test` 直接加载；
 * 运行时 import 需带 `.ts` 扩展名。
 */

export type FeeRateErrorReason = 'invalid' | 'range' | 'precision';

export type FeeRateParseResult =
  | { ok: true; rate: string | null }
  | { ok: false; reason: FeeRateErrorReason };

const DECIMAL_RE = /^(-?)(\d*)(?:\.(\d*))?$/;

type DecimalParts = { negative: boolean; int: string; frac: string };

/** 拆分十进制文本；非法（空、多个小数点、指数、正号等）返回 null。 */
function splitDecimal(raw: string): DecimalParts | null {
  const match = DECIMAL_RE.exec(raw.trim());
  if (!match) return null;
  const [, sign, intRaw, fracRaw = ''] = match;
  if (!intRaw && !fracRaw) return null;
  return { negative: sign === '-', int: intRaw || '0', frac: fracRaw };
}

function stripLeadingZeros(intPart: string): string {
  return intPart.replace(/^0+(?=\d)/, '') || '0';
}

function stripTrailingZeros(fracPart: string): string {
  return fracPart.replace(/0+$/, '');
}

/** 把「整数位 + 小数位」按十进制左移（places < 0）或右移（places > 0）。 */
function shiftDecimal(intPart: string, fracPart: string, places: number): { int: string; frac: string } {
  let digits = `${intPart}${fracPart}`;
  let point = intPart.length + places;
  if (point < 0) {
    digits = `${'0'.repeat(-point)}${digits}`;
    point = 0;
  } else if (point > digits.length) {
    digits = `${digits}${'0'.repeat(point - digits.length)}`;
  }
  return {
    int: stripLeadingZeros(digits.slice(0, point) || '0'),
    frac: digits.slice(point),
  };
}

/** 判断十进制文本是否 >= 100（精确按数字位比较，不经过浮点）。 */
function isAtLeastHundred(parts: DecimalParts): boolean {
  const intNorm = parts.int.replace(/^0+/, '') || '0';
  if (intNorm.length > 3) return true;
  if (intNorm.length === 3) return intNorm >= '100';
  return false;
}

function joinDecimal(negative: boolean, intPart: string, fracPart: string): string {
  const int = stripLeadingZeros(intPart);
  const frac = stripTrailingZeros(fracPart);
  const zero = int === '0' && frac === '';
  const sign = negative && !zero ? '-' : '';
  return `${sign}${int}${frac ? `.${frac}` : ''}`;
}

/**
 * 费率 → 百分数输入框文本：`"0.0005"` → `"0.05"`，`"0.0008"` → `"0.08"`。
 * 空值 / 非法值返回空串（界面按「未设置」处理）。
 */
export function rateToPercentInput(rate: string | null | undefined): string {
  if (rate == null) return '';
  const parts = splitDecimal(rate);
  if (!parts) return '';
  const shifted = shiftDecimal(parts.int, parts.frac, 2);
  return joinDecimal(parts.negative, shifted.int, shifted.frac);
}

/**
 * 百分数输入 → 费率。
 * - 空串 / 空白：`{ ok: true, rate: null }`（清除，回到默认）；
 * - 合法：`{ ok: true, rate: "0.0005" }`（去尾零，无浮点噪声）；
 * - 非法：`invalid`（不是数字）/ `range`（< 0 或 >= 100）/ `precision`（小数位过多）。
 *
 * 小数位按「去掉尾零后的有效小数位」计算，因此 `"0.10000"` 等价于 `"0.1"` 可接受，
 * 而 `"0.12345"` 会被判为 `precision`。
 */
export function percentInputToRate(text: string): FeeRateParseResult {
  const trimmed = text.trim();
  if (!trimmed) return { ok: true, rate: null };
  const parts = splitDecimal(trimmed);
  if (!parts) return { ok: false, reason: 'invalid' };
  // 负零（-0 / -0.00）按 0 处理；其余负数属于范围错误。
  const negativeNonZero = parts.negative && /[1-9]/.test(`${parts.int}${parts.frac}`);
  if (negativeNonZero) return { ok: false, reason: 'range' };
  if (isAtLeastHundred(parts)) return { ok: false, reason: 'range' };
  if (stripTrailingZeros(parts.frac).length > 4) return { ok: false, reason: 'precision' };
  const shifted = shiftDecimal(parts.int, parts.frac, -2);
  return { ok: true, rate: joinDecimal(false, shifted.int, shifted.frac) };
}

export type FeeRateErrorKey =
  | 'account_fee_rate_invalid'
  | 'account_fee_rate_range'
  | 'account_fee_rate_precision';

/**
 * 费率规范化：把后端的任意等价写法（"0.00080"）变成标准小数串（"0.0008"）；
 * 空 / 非法值返回 null。用于「费率是否被改动」的比较。
 */
export function normalizeFeeRate(rate: string | null | undefined): string | null {
  if (rate == null) return null;
  const parts = splitDecimal(rate);
  if (!parts) return null;
  return joinDecimal(parts.negative, parts.int, parts.frac);
}

/** 校验原因 → i18n 词典 key（界面统一走 useI18n）。 */
export function feeRateErrorKey(reason: FeeRateErrorReason): FeeRateErrorKey {
  if (reason === 'invalid') return 'account_fee_rate_invalid';
  if (reason === 'range') return 'account_fee_rate_range';
  return 'account_fee_rate_precision';
}

/** 展示用费率：`"0.0008"` → `"0.08%"`；空值返回传入的默认文案。 */
export function formatFeeRate(rate: string | null | undefined, fallbackText: string): string {
  const percent = rateToPercentInput(rate);
  return percent === '' ? fallbackText : `${percent}%`;
}
