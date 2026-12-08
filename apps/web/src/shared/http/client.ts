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

export async function apiFetch<T>(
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
