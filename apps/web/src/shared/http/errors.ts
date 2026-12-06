import type { UiLang } from '../i18n';

export type ApiErrorBody = {
  code?: string;
  message?: string;
  /** 后端可选中文消息（需求 §15.7：后端批次下发）；缺省时中文模式回退 message。 */
  messageZh?: string;
};

export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly messageZh: string | null;

  constructor(status: number, code: string, message: string, messageZh?: string | null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.messageZh = messageZh ?? null;
  }
}

/**
 * 界面统一的报错取词入口（需求 §15.7 / 验收 E）：
 * - 中文模式优先后端 `messageZh`，否则回退 `message`；英文模式用 `message`；
 * - 不在界面上拼 `CODE: message`（错误码是技术标识，需要时放 `title` 悬浮）；
 * - 非 `ApiError` 回退 `Error.message` / `String(err)`。
 * 后端双语报错由后端批次负责，前端不做英文报错的假翻译。
 */
export function apiErrorText(err: unknown, lang: UiLang): string {
  if (err instanceof ApiError) {
    return lang === 'zh' ? err.messageZh || err.message : err.message;
  }
  if (err instanceof Error) return err.message;
  return String(err);
}
