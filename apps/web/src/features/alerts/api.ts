import { apiFetch, type ApiFetchOptions } from '../../shared/http';
import type {
  AlertChannel,
  AlertEventList,
  AlertEventQuery,
  AlertRule,
  ChannelKind,
} from './types';

/** 事件列表：查询参数对象序列化为 query string（空值不传），支持中断请求。 */
export async function fetchAlertEvents(
  query: AlertEventQuery = {},
  options: ApiFetchOptions = {},
): Promise<AlertEventList> {
  const qs = new URLSearchParams();
  if (query.unread) qs.set('unread', 'true');
  if (query.level) qs.set('level', query.level);
  if (query.eventType) qs.set('eventType', query.eventType);
  if (query.market) qs.set('market', query.market);
  if (query.instrumentId) qs.set('instrumentId', query.instrumentId);
  if (query.from) qs.set('from', query.from);
  if (query.to) qs.set('to', query.to);
  if (query.q) qs.set('q', query.q);
  if (query.page != null) qs.set('page', String(query.page));
  if (query.size != null) qs.set('size', String(query.size));
  return apiFetch(`/api/v1/alert-events?${qs.toString()}`, options);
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
