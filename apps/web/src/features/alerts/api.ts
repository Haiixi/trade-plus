import { apiFetch } from '../../shared/http';
import type { AlertChannel, AlertEventList, AlertRule, ChannelKind } from './types';

export async function fetchAlertEvents(
  unreadOnly = false,
  page = 0,
  size = 20,
): Promise<AlertEventList> {
  const qs = new URLSearchParams({
    unread: unreadOnly ? 'true' : 'false',
    page: String(page),
    size: String(size),
  });
  return apiFetch(`/api/v1/alert-events?${qs.toString()}`);
}

export async function markEventRead(publicId: string): Promise<void> {
  await apiFetch(`/api/v1/alert-events/${encodeURIComponent(publicId)}/read`, { method: 'POST' });
}

export async function markAllEventsRead(): Promise<number> {
  const res = await apiFetch<{ updated: number }>('/api/v1/alert-events/read-all', {
    method: 'POST',
  });
  return res.updated;
}

export async function fetchAlertChannels(): Promise<AlertChannel[]> {
  return apiFetch('/api/v1/alert-channels');
}

export type ChannelBody = { kind: ChannelKind; name: string; config: string; enabled?: boolean };

export async function createAlertChannel(body: ChannelBody): Promise<AlertChannel> {
  return apiFetch('/api/v1/alert-channels', { method: 'POST', body: JSON.stringify(body) });
}

export async function deleteAlertChannel(publicId: string): Promise<void> {
  await apiFetch(`/api/v1/alert-channels/${encodeURIComponent(publicId)}`, { method: 'DELETE' });
}

export async function testAlertChannel(publicId: string): Promise<string> {
  const res = await apiFetch<{ status: string }>(
    `/api/v1/alert-channels/${encodeURIComponent(publicId)}/test`,
    { method: 'POST', body: JSON.stringify({ text: 'TradePulse 渠道测试' }) },
  );
  return res.status;
}

export async function fetchAlertRules(): Promise<AlertRule[]> {
  return apiFetch('/api/v1/alert-rules');
}

export type RuleItem = {
  eventType: string;
  level: string;
  channelPublicIds: string[];
  silenceSeconds: number;
  aggregateSeconds: number;
  enabled: boolean;
};

export async function saveAlertRules(rules: RuleItem[]): Promise<AlertRule[]> {
  return apiFetch('/api/v1/alert-rules', {
    method: 'PUT',
    body: JSON.stringify({ rules }),
  });
}
