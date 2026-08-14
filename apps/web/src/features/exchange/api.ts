import { apiFetch } from '../../shared/http';
import type { Connection, CreateConnectionBody } from './types';

export async function fetchConnections(): Promise<Connection[]> {
  const res = await apiFetch<{ items: Connection[] }>('/api/v1/exchange/connections');
  return res.items;
}

export async function createConnection(body: CreateConnectionBody): Promise<Connection> {
  return apiFetch('/api/v1/exchange/connections', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function verifyConnection(publicId: string): Promise<Connection> {
  return apiFetch(`/api/v1/exchange/connections/${encodeURIComponent(publicId)}/verify`, {
    method: 'POST',
  });
}

export async function deleteConnection(publicId: string): Promise<void> {
  await apiFetch(`/api/v1/exchange/connections/${encodeURIComponent(publicId)}`, {
    method: 'DELETE',
  });
}
