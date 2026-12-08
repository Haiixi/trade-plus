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
 * 界面统一的报错取词入口（需求 §15.7 / 验收 E、§16.0 第 1 条）：
 * - 中文模式优先后端 `messageZh`，否则回退 `message`；英文模式用 `message`；
 * - 不在界面上拼 `CODE: message`（错误码是技术标识，需要时放 `title` 悬浮）；
 * - 非 `ApiError` 回退 `Error.message` / `String(err)`；
 * - 网络层失败（fetch 抛 `TypeError`）统一换成双语人话，不在中文界面出现
 *   「Failed to fetch」这类英文技术文案。
 * 后端双语报错由后端批次负责，前端不做英文报错的假翻译。
 *
 * 浏览器对 fetch 网络失败抛出的 TypeError 措辞（2026-12 实测口径）：
 * - Chrome：  "Failed to fetch"
 * - Firefox： "NetworkError when attempting to fetch resource."
 * - Safari：  "Load failed"
 * 统一用 /fetch|network|load failed/i 识别。AbortError 是 DOMException（不是
 * TypeError），走原样返回分支，调用方自行过滤取消。
 */
const NETWORK_FAILURE_TEXT: Record<UiLang, string> = {
  zh: '网络连接失败，请检查网络后重试',
  en: 'Network request failed — check your connection and try again',
};

const NETWORK_FAILURE_MESSAGE_RE = /fetch|network|load failed/i;

/**
 * 旧后端没有的接口返回 404 / 405（走查 F1：界面出现英文「Not Found」）。
 * 新后端的业务 404 都带 messageZh（守卫测试保证），不会命中这条兜底。
 */
const UNSUPPORTED_ACTION_TEXT: Record<UiLang, string> = {
  zh: '服务端还不支持这个操作：后端需要升级到最新版本后再试',
  en: 'The server does not support this action yet — the backend needs to be upgraded',
};

/**
 * 走查 W7：浏览器 → Vite 代理 → 后端的拓扑下，后端下线时代理回 500 纯文本，
 * parseError 解析不出 JSON，得到没有 messageZh 的 ApiError(500, 'HTTP_ERROR',
 * 'Internal Server Error')——fetch 的 TypeError 兜底走不到（请求已到代理）。
 * 中文模式下 5xx 且无 messageZh 统一给人话；英文模式保持 message 不变；
 * 带 messageZh 的仍显示后端的中文原因。
 */
const SERVER_UNAVAILABLE_TEXT_ZH = '服务暂时不可用，请稍后重试（后端可能正在重启）';

export function apiErrorText(err: unknown, lang: UiLang): string {
  if (err instanceof ApiError) {
    if ((err.status === 404 || err.status === 405) && !err.messageZh) {
      return UNSUPPORTED_ACTION_TEXT[lang];
    }
    if (lang === 'zh' && err.status >= 500 && !err.messageZh) {
      return SERVER_UNAVAILABLE_TEXT_ZH;
    }
    return lang === 'zh' ? err.messageZh || err.message : err.message;
  }
  if (err instanceof TypeError && NETWORK_FAILURE_MESSAGE_RE.test(err.message)) {
    return NETWORK_FAILURE_TEXT[lang];
  }
  if (err instanceof Error) return err.message;
  return String(err);
}
