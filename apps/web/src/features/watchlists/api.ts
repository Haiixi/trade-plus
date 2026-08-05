import { apiFetch } from '../../shared/http';
import type { WatchlistGroup, WatchlistItem } from './types';

export async function fetchGroups(): Promise<WatchlistGroup[]> {
  const res = await apiFetch<{ items: WatchlistGroup[] }>('/api/v1/watchlists/groups');
  return res.items;
}

export async function createGroup(name: string, sortOrder?: number): Promise<WatchlistGroup> {
  return apiFetch('/api/v1/watchlists/groups', {
    method: 'POST',
    body: JSON.stringify({ name, sortOrder }),
  });
}

export async function renameGroup(
  groupId: string,
  body: { name?: string; sortOrder?: number },
): Promise<WatchlistGroup> {
  return apiFetch(`/api/v1/watchlists/groups/${encodeURIComponent(groupId)}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
}

export async function deleteGroup(groupId: string): Promise<void> {
  await apiFetch(`/api/v1/watchlists/groups/${encodeURIComponent(groupId)}`, {
    method: 'DELETE',
  });
}

export async function fetchGroupItems(groupId: string): Promise<WatchlistItem[]> {
  const res = await apiFetch<{ items: WatchlistItem[] }>(
    `/api/v1/watchlists/groups/${encodeURIComponent(groupId)}/items`,
  );
  return res.items;
}

export async function addGroupItem(groupId: string, instrumentId: string): Promise<void> {
  await apiFetch(`/api/v1/watchlists/groups/${encodeURIComponent(groupId)}/items`, {
    method: 'POST',
    body: JSON.stringify({ instrumentId }),
  });
}

export async function removeGroupItem(groupId: string, instrumentId: string): Promise<void> {
  await apiFetch(
    `/api/v1/watchlists/groups/${encodeURIComponent(groupId)}/items/${encodeURIComponent(instrumentId)}`,
    { method: 'DELETE' },
  );
}

export async function getDefaultGroup(): Promise<WatchlistGroup> {
  const groups = await fetchGroups();
  const found = groups.find((g) => g.name === '默认' || g.isDefault);
  if (!found) throw new Error('默认自选组不存在');
  return found;
}
