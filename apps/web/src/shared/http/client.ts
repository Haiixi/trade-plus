import { ApiError, type ApiErrorBody } from './errors';

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '';

type HttpAuthBindings = {
  getAccessToken: () => string | null;
  tryRefresh: () => Promise<boolean>;
};

let authBindings: HttpAuthBindings | null = null;

/** Feature modules register token/refresh hooks so shared/http stays domain-free. */
export function bindHttpAuth(bindings: HttpAuthBindings): void {
  authBindings = bindings;
}

async function parseError(res: Response): Promise<ApiError> {
  let code = 'HTTP_ERROR';
  let message = res.statusText || `HTTP ${res.status}`;
  let messageZh: string | null = null;
  try {
    const body = (await res.json()) as ApiErrorBody;
    if (body.code) code = body.code;
    if (body.message) message = body.message;
    if (body.messageZh) messageZh = body.messageZh;
  } catch {
    // keep defaults
  }
  return new ApiError(res.status, code, message, messageZh);
}

export type ApiFetchOptions = RequestInit & {
  skipAuth?: boolean;
  /** GET 请求合并：同一路径的并发请求共享一次网络往返（默认开启）。 */
  dedupe?: boolean;
};

async function requestWithAuth(
  path: string,
  options: ApiFetchOptions = {},
): Promise<Response> {
  const { skipAuth, headers, ...rest } = options;
  const url = path.startsWith('http') ? path : `${API_BASE}${path}`;

  const buildHeaders = (): Headers => {
    const h = new Headers(headers);
    // Let the browser set multipart boundary for FormData.
    if (
      !h.has('Content-Type') &&
      rest.body != null &&
      !(rest.body instanceof FormData)
    ) {
      h.set('Content-Type', 'application/json');
    }
    if (!skipAuth && authBindings) {
      const token = authBindings.getAccessToken();
      if (token) h.set('Authorization', `Bearer ${token}`);
    }
    return h;
  };

  let res = await fetch(url, { ...rest, headers: buildHeaders() });

  if (res.status === 401 && !skipAuth && authBindings) {
    const refreshed = await authBindings.tryRefresh();
    if (refreshed) {
      res = await fetch(url, { ...rest, headers: buildHeaders() });
    }
  }

  return res;
}

/** Like apiFetch but returns the raw Response (for SSE / streaming bodies). */
export async function apiFetchResponse(
  path: string,
  options: ApiFetchOptions = {},
): Promise<Response> {
  const res = await requestWithAuth(path, options);
  if (!res.ok) {
    throw await parseError(res);
  }
  return res;
}

/** apiFetchRaw 的返回：非 2xx 不抛错，body 尽力解析（解析不出为 null）。 */
export type ApiFetchRawResult<T> = {
  ok: boolean;
  status: number;
  body: T | null;
};

/**
 * 与 apiFetch 同一套鉴权 / 401 刷新逻辑（内部 requestWithAuth），但非 2xx **不抛错**：
 * 返回 { ok, status, body }，body 尽力按 JSON 解析（解析失败为 null）。
 * 用途：后端把校验失败当普通响应体返回的接口（如交易管理开启 422，
 * 响应体不是全局错误体，apiFetch 拿不到它）。
 */
export async function apiFetchRaw<T>(
  path: string,
  options: ApiFetchOptions = {},
): Promise<ApiFetchRawResult<T>> {
  const res = await requestWithAuth(path, options);
  if (res.status === 204) {
    return { ok: res.ok, status: res.status, body: null };
  }
  let body: T | null = null;
  try {
    const text = await res.text();
    if (text) body = JSON.parse(text) as T;
  } catch {
    body = null;
  }
  return { ok: res.ok, status: res.status, body };
}

async function executeApiFetch<T>(
  path: string,
  options: ApiFetchOptions = {},
): Promise<T> {
  const res = await requestWithAuth(path, options);

  if (res.status === 204) {
    return undefined as T;
  }

  if (!res.ok) {
    throw await parseError(res);
  }

  if (res.headers.get('content-length') === '0') {
    return undefined as T;
  }

  const text = await res.text();
  if (!text) return undefined as T;
  return JSON.parse(text) as T;
}

/**
 * 并发 GET 去重：多个组件/页面同时请求同一路径时只发一次网络请求。
 * 只合并「仍在飞行中」的请求，不缓存已完成的响应，因此不会读到过期数据；
 * 写操作、带 body 的请求（POST/PUT/PATCH/DELETE）永不合并。
 */
const inflightGets = new Map<string, Promise<unknown>>();

export function apiFetch<T>(
  path: string,
  options: ApiFetchOptions = {},
): Promise<T> {
  const { dedupe = true, ...init } = options;
  const method = (init.method ?? 'GET').toString().toUpperCase();
  if (!dedupe || method !== 'GET' || init.body != null) {
    return executeApiFetch<T>(path, init);
  }
  const running = inflightGets.get(path);
  if (running) return running as Promise<T>;
  const pending = executeApiFetch<T>(path, init);
  inflightGets.set(path, pending);
  const settle = () => {
    if (inflightGets.get(path) === pending) inflightGets.delete(path);
  };
  void pending.then(settle, settle);
  return pending;
}
