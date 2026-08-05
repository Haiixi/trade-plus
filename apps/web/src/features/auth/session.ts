const REFRESH_KEY = 'tp_refresh';
const REMEMBER_KEY = 'tp_remember';

let accessToken: string | null = null;

function refreshStore(): Storage {
  return isRememberEnabled() ? localStorage : sessionStorage;
}

export function isRememberEnabled(): boolean {
  const v = localStorage.getItem(REMEMBER_KEY);
  return v !== '0';
}

export function setRememberEnabled(remember: boolean): void {
  localStorage.setItem(REMEMBER_KEY, remember ? '1' : '0');
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY) ?? sessionStorage.getItem(REFRESH_KEY);
}

export function setSession(
  nextAccess: string,
  nextRefresh: string,
  remember: boolean = isRememberEnabled(),
): void {
  accessToken = nextAccess;
  setRememberEnabled(remember);
  localStorage.removeItem(REFRESH_KEY);
  sessionStorage.removeItem(REFRESH_KEY);
  refreshStore().setItem(REFRESH_KEY, nextRefresh);
}

export function clearSession(): void {
  accessToken = null;
  localStorage.removeItem(REFRESH_KEY);
  sessionStorage.removeItem(REFRESH_KEY);
}

export function hasRefreshSession(): boolean {
  return Boolean(getRefreshToken());
}
