import { apiFetch, bindHttpAuth } from '../../shared/http';
import {
  clearSession,
  getAccessToken,
  getRefreshToken,
  setSession,
} from './session';
import type { TokenResponse, User } from './types';

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '';

async function refreshAccessToken(): Promise<boolean> {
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
  setSession(data.accessToken, data.refreshToken);
  return true;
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
