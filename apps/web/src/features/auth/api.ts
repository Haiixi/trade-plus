import { apiFetch, bindHttpAuth } from '../../shared/http';
import {
  clearSession,
  getAccessToken,
  getRefreshToken,
  setSession,
} from './session';
import type { TokenResponse, User } from './types';

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '';

async function performRefresh(): Promise<boolean> {
  const refreshToken = getRefreshToken();
  if (!refreshToken) return false;

  const res = await fetch(`${API_BASE}/api/v1/auth/refresh`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refreshToken }),
  });

  if (!res.ok) {
    clearSession();
    return false;
  }

  const data = (await res.json()) as TokenResponse;
  // 刷新期间用户已登出/换号：不要把旧会话写回去。
  if (getRefreshToken() !== refreshToken) return false;
  setSession(data.accessToken, data.refreshToken);
  return true;
}

/**
 * 服务端 refresh token 轮换并吊销旧值，并发 401 必须共用同一次刷新：
 * 否则第二个请求拿已吊销的 token 去换，失败后 clearSession 直接把人登出。
 */
let refreshInFlight: Promise<boolean> | null = null;

function refreshAccessToken(): Promise<boolean> {
  if (refreshInFlight) return refreshInFlight;
  refreshInFlight = performRefresh().finally(() => {
    refreshInFlight = null;
  });
  return refreshInFlight;
}

export async function tryRefreshSession(): Promise<boolean> {
  return refreshAccessToken();
}

bindHttpAuth({
  getAccessToken,
  tryRefresh: refreshAccessToken,
});

export async function login(
  email: string,
  password: string,
  remember = true,
): Promise<TokenResponse> {
  const data = await apiFetch<TokenResponse>('/api/v1/auth/login', {
    method: 'POST',
    skipAuth: true,
    body: JSON.stringify({ email, password }),
  });
  setSession(data.accessToken, data.refreshToken, remember);
  return data;
}

export async function register(
  email: string,
  password: string,
  remember = true,
): Promise<TokenResponse> {
  const data = await apiFetch<TokenResponse>('/api/v1/auth/register', {
    method: 'POST',
    skipAuth: true,
    body: JSON.stringify({ email, password }),
  });
  setSession(data.accessToken, data.refreshToken, remember);
  return data;
}

export async function logout(): Promise<void> {
  const refreshToken = getRefreshToken();
  try {
    await apiFetch<void>('/api/v1/auth/logout', {
      method: 'POST',
      body: JSON.stringify(refreshToken ? { refreshToken } : {}),
    });
  } finally {
    clearSession();
  }
}

export async function logoutAll(): Promise<void> {
  try {
    await apiFetch<void>('/api/v1/auth/logout-all', { method: 'POST' });
  } finally {
    clearSession();
  }
}

export async function changePassword(
  oldPassword: string,
  newPassword: string,
): Promise<void> {
  await apiFetch<void>('/api/v1/auth/change-password', {
    method: 'POST',
    body: JSON.stringify({ oldPassword, newPassword }),
  });
  clearSession();
}

export async function fetchMe(): Promise<User> {
  return apiFetch<User>('/api/v1/auth/me');
}

export async function bootstrapSession(): Promise<boolean> {
  if (getAccessToken()) return true;
  if (!getRefreshToken()) return false;
  return refreshAccessToken();
}
