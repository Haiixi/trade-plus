import { useCallback, useEffect, useMemo, useState } from 'react';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import {
  createAlertChannel,
  deleteAlertChannel,
  fetchAlertChannels,
  fetchAlertEvents,
  fetchAlertRules,
  markAllEventsRead,
  markEventRead,
  saveAlertRules,
  testAlertChannel,
  type RuleItem,
} from '../api';
import type {
  AlertChannel,
  AlertEvent,
  AlertLevel,
  ChannelKind,
} from '../types';

const EVENT_TYPES = [
  'SIGNAL_CREATED',
  'ORDER_FILLED',
  'ORDER_REJECTED',
  'RISK_LIMIT_BREACH',
  'DRAWDOWN_ALERT',
  'RISK_LEVEL_CHANGED',
  'SL_TP_TRIGGERED',
  'DAILY_REPORT',
  'LIQUIDITY_GATE_TRIGGERED',
  'LADDER_PROMOTED',
  'LADDER_DEMOTED',
] as const;

// 事件类型中文名；不在映射里的类型显示英文原名
const EVENT_TYPE_LABEL: Record<string, string> = {
  SIGNAL_CREATED: '信号创建',
  ORDER_FILLED: '订单成交',
  ORDER_REJECTED: '订单被拒',
  RISK_LIMIT_BREACH: '风控限额触发',
  DRAWDOWN_ALERT: '日亏损/回撤告警',
  RISK_LEVEL_CHANGED: '风险等级变化',
  SL_TP_TRIGGERED: '止损/止盈触发',
  DAILY_REPORT: '每日报告',
  LIQUIDITY_GATE_TRIGGERED: '流动性闸门触发',
  LADDER_PROMOTED: '策略阶梯晋级',
  LADDER_DEMOTED: '策略阶梯降级',
};

function eventTypeLabel(eventType: string): string {
  return EVENT_TYPE_LABEL[eventType] ?? eventType;
}

const LEVELS: AlertLevel[] = ['INFO', 'WARN', 'CRITICAL'];

const LEVEL_COLOR: Record<string, string> = {
  INFO: '#8fb7ff',
  WARN: '#ffd98a',
  CRITICAL: '#ff9d9d',
};

// 列表里展示的中文类型名；EMAIL / SMS 等存量类型不在其中，显示为「<kind>（暂无投递实现）」
const KIND_LABEL: Record<string, string> = {
  FEISHU_WEBHOOK: '飞书自定义机器人',
  FEISHU_APP: '飞书自建应用',
  WECOM_GROUP: '企业微信机器人',
};

function channelKindLabel(channel: AlertChannel): string {
  if (channel.supported === false) {
    return `${channel.kind}（暂无投递实现）`;
  }
  return KIND_LABEL[channel.kind] ?? channel.kind;
}

const inputStyle: React.CSSProperties = {
  padding: '6px 8px',
  borderRadius: 6,
  border: '1px solid var(--border, #3a3a3a)',
  background: 'var(--surface, #1b1b1b)',
  color: 'inherit',
};

function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  return err instanceof Error ? err.message : String(err);
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 13 }}>
      <span style={{ opacity: 0.75 }}>{label}</span>
      {children}
    </label>
  );
}

export function AlertsPage() {
  const [events, setEvents] = useState<AlertEvent[]>([]);
  const [unread, setUnread] = useState(0);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(20);
  const [total, setTotal] = useState(0);
  const [channels, setChannels] = useState<AlertChannel[]>([]);
  const [ruleDraft, setRuleDraft] = useState<Record<string, { level: AlertLevel; silence: string }>>(
    {},
  );
  const [channelKind, setChannelKind] = useState<ChannelKind>('FEISHU_WEBHOOK');
  const [channelName, setChannelName] = useState('策略告警群');
  const [channelConfig, setChannelConfig] = useState('');
  const [appId, setAppId] = useState('');
  const [appSecret, setAppSecret] = useState('');
  const [chatId, setChatId] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [eventList, channelList, ruleList] = await Promise.all([
        fetchAlertEvents(unreadOnly, page, pageSize),
        fetchAlertChannels(),
        fetchAlertRules(),
      ]);
      setEvents(eventList.items);
      setUnread(eventList.unreadCount);
      setTotal(eventList.total ?? eventList.items.length);
      setChannels(channelList);
      const draft: Record<string, { level: AlertLevel; silence: string }> = {};
      for (const type of EVENT_TYPES) {
        const found = ruleList.find((rule) => rule.eventType === type);
        draft[type] = {
          level: (found?.level ?? 'WARN') as AlertLevel,
          silence: String(found?.silenceSeconds ?? 300),
        };
      }
      setRuleDraft(draft);
    } catch (err) {
      setError(errorText(err));
    }
  }, [unreadOnly, page, pageSize]);

  useEffect(() => {
    void load();
  }, [load]);

  const enabledChannels = useMemo(
    () => channels.filter((channel) => channel.enabled),
    [channels],
  );

  async function onMarkRead(event: AlertEvent) {
    if (event.readAt) return;
    try {
      await markEventRead(event.publicId);
      await load();
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function onMarkAll() {
    try {
      const updated = await markAllEventsRead();
      setMessage(`已标记 ${updated} 条为已读`);
      await load();
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function onCreateChannel() {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const config =
        channelKind === 'FEISHU_APP'
          ? JSON.stringify({
              appId: appId.trim(),
              appSecret: appSecret.trim(),
              chatId: chatId.trim(),
            })
          : channelConfig.trim();
      await createAlertChannel({
        kind: channelKind,
        name: channelName.trim(),
        config,
      });
      setChannelConfig('');
      setAppId('');
      setAppSecret('');
      setChatId('');
      setMessage('渠道已创建');
      await load();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function onTestChannel(channel: AlertChannel) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const status = await testAlertChannel(channel.publicId);
      setMessage(`测试发送：${status}`);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function onDeleteChannel(channel: AlertChannel) {
    setBusy(true);
    try {
      await deleteAlertChannel(channel.publicId);
      await load();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function onSaveRules() {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const payload: RuleItem[] = EVENT_TYPES.map((type) => ({
        eventType: type,
        level: ruleDraft[type]?.level ?? 'WARN',
        channelPublicIds: [],
        silenceSeconds: Number(ruleDraft[type]?.silence ?? 300) || 0,
        aggregateSeconds: 0,
        enabled: true,
      }));
      await saveAlertRules(payload);
      setMessage('规则已保存');
      await load();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell activeNav="alerts">
      <div style={{ padding: 24, display: 'flex', flexDirection: 'column', gap: 16 }}>
        <header style={{ display: 'flex', alignItems: 'baseline', gap: 12 }}>
          <h1 style={{ margin: 0, fontSize: 20 }}>提醒中心</h1>
          <span style={{ fontSize: 13, opacity: 0.75 }}>
            未读 <strong>{unread}</strong> 条 · 启用渠道 {enabledChannels.length} 个
          </span>
        </header>

        {error && (
          <div style={{ padding: 10, borderRadius: 6, background: '#4a1f1f', color: '#ffd9d9' }}>
            {error}
          </div>
        )}
        {message && (
          <div style={{ padding: 10, borderRadius: 6, background: '#1f3a28', color: '#d9ffe3' }}>
            {message}
          </div>
        )}

        <section style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 13 }}>
            <input
              type="checkbox"
              checked={unreadOnly}
              onChange={(event) => {
                setUnreadOnly(event.target.checked);
                setPage(0);
              }}
            />
            只看未读
          </label>
          <button onClick={() => void onMarkAll()} disabled={busy} style={{ padding: '6px 12px' }}>
            全部标记已读
          </button>
        </section>

        <section style={{ border: '1px solid var(--border, #333)', borderRadius: 8, padding: 12 }}>
          <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>事件</div>
          {events.length === 0 ? (
            <div style={{ fontSize: 12, opacity: 0.7 }}>暂无提醒</div>
          ) : (
            <table style={{ width: '100%', fontSize: 12, borderCollapse: 'collapse' }}>
              <thead>
                <tr style={{ opacity: 0.7 }}>
                  <th align="left">级别</th>
                  <th align="left">标题</th>
                  <th align="left">类型</th>
                  <th align="left">状态</th>
                  <th align="right">时间</th>
                  <th align="right">操作</th>
                </tr>
              </thead>
              <tbody>
                {events.map((event) => (
                  <tr
                    key={event.publicId}
                    style={{
                      borderTop: '1px solid rgba(255,255,255,0.06)',
                      opacity: event.readAt ? 0.55 : 1,
                    }}
                  >
                    <td style={{ padding: '6px 0', color: LEVEL_COLOR[event.level] }}>
                      {event.level}
                    </td>
                    <td>
                      {event.title}
                      {event.aggregatedCount > 1 && (
                        <span style={{ opacity: 0.7 }}> ×{event.aggregatedCount}</span>
                      )}
                    </td>
                    <td style={{ opacity: 0.8 }}>{eventTypeLabel(event.eventType)}</td>
                    <td style={{ opacity: 0.8 }}>{event.status}</td>
                    <td align="right" style={{ opacity: 0.75 }}>
                      {event.createdAt?.replace('T', ' ').slice(5, 16)}
                    </td>
                    <td align="right">
                      {!event.readAt && (
                        <button onClick={() => void onMarkRead(event)} disabled={busy}>
                          已读
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div
            className="pagination"
            style={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: 8, padding: '8px 0' }}
          >
            <span style={{ fontSize: 12, opacity: 0.75 }}>
              共 {total} 条 · 第 {total === 0 ? 0 : page + 1} /{' '}
              {Math.max(1, Math.ceil(total / pageSize))} 页
            </span>
            <select
              value={pageSize}
              onChange={(event) => {
                setPageSize(Number(event.target.value));
                setPage(0);
              }}
              style={inputStyle}
              aria-label="每页条数"
            >
              {[20, 50, 100].map((n) => (
                <option key={n} value={n}>
                  每页 {n} 条
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-sm"
              disabled={page === 0}
              onClick={() => setPage((prev) => Math.max(0, prev - 1))}
            >
              上一页
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={(page + 1) * pageSize >= total}
              onClick={() => setPage((prev) => prev + 1)}
            >
              下一页
            </button>
          </div>
        </section>

        <section style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
          <div style={{ border: '1px solid var(--border, #333)', borderRadius: 8, padding: 12 }}>
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>渠道</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'flex-end' }}>
              <Field label="类型">
                <select
                  value={channelKind}
                  onChange={(event) => setChannelKind(event.target.value as ChannelKind)}
                  style={inputStyle}
                >
                  <option value="FEISHU_WEBHOOK">飞书自定义机器人</option>
                  <option value="FEISHU_APP">飞书自建应用（可发图）</option>
                  <option value="WECOM_GROUP">企业微信机器人（可选）</option>
                </select>
              </Field>
              <Field label="名称">
                <input
                  value={channelName}
                  onChange={(event) => setChannelName(event.target.value)}
                  style={inputStyle}
                />
              </Field>
            </div>
            {channelKind === 'FEISHU_APP' ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 8 }}>
                <Field label="App ID">
                  <input value={appId} onChange={(event) => setAppId(event.target.value)} placeholder="cli_xxx" style={inputStyle} />
                </Field>
                <Field label="App Secret">
                  <input
                    type="password"
                    value={appSecret}
                    onChange={(event) => setAppSecret(event.target.value)}
                    style={inputStyle}
                  />
                </Field>
                <Field label="群 chat_id">
                  <input value={chatId} onChange={(event) => setChatId(event.target.value)} placeholder="oc_xxx" style={inputStyle} />
                </Field>
              </div>
            ) : (
              <div style={{ marginTop: 8 }}>
                <Field label="Webhook 地址">
                  <input
                    value={channelConfig}
                    onChange={(event) => setChannelConfig(event.target.value)}
                    placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
                    style={inputStyle}
                  />
                </Field>
              </div>
            )}
            <button
              onClick={() => void onCreateChannel()}
              disabled={
                busy ||
                (channelKind === 'FEISHU_APP'
                  ? !appId.trim() || !appSecret.trim() || !chatId.trim()
                  : !channelConfig.trim())
              }
              style={{ marginTop: 8, padding: '6px 12px' }}
            >
              添加渠道
            </button>

            <table style={{ width: '100%', marginTop: 10, fontSize: 12, borderCollapse: 'collapse' }}>
              <tbody>
                {channels.map((channel) => (
                  <tr key={channel.publicId} style={{ borderTop: '1px solid rgba(255,255,255,0.06)' }}>
                    <td style={{ padding: '4px 0' }}>{channel.name}</td>
                    <td style={{ opacity: 0.75 }}>{channelKindLabel(channel)}</td>
                    <td style={{ opacity: 0.6 }}>{channel.configMasked}</td>
                    <td align="right">
                      <button
                        onClick={() => void onTestChannel(channel)}
                        disabled={busy || channel.supported === false}
                        title={
                          channel.supported === false
                            ? '该渠道类型暂无投递实现，无法测试发送'
                            : undefined
                        }
                        style={{ marginRight: 6 }}
                      >
                        测试
                      </button>
                      <button onClick={() => void onDeleteChannel(channel)} disabled={busy}>
                        删除
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div style={{ border: '1px solid var(--border, #333)', borderRadius: 8, padding: 12 }}>
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>规则</div>
            <table style={{ width: '100%', fontSize: 12, borderCollapse: 'collapse' }}>
              <thead>
                <tr style={{ opacity: 0.7 }}>
                  <th align="left">事件</th>
                  <th align="left">级别</th>
                  <th align="right">静默（秒）</th>
                </tr>
              </thead>
              <tbody>
                {EVENT_TYPES.map((type) => (
                  <tr key={type} style={{ borderTop: '1px solid rgba(255,255,255,0.06)' }}>
                    <td style={{ padding: '4px 0' }} title={type}>
                      {eventTypeLabel(type)}
                    </td>
                    <td>
                      <select
                        value={ruleDraft[type]?.level ?? 'WARN'}
                        onChange={(event) =>
                          setRuleDraft((prev) => ({
                            ...prev,
                            [type]: {
                              level: event.target.value as AlertLevel,
                              silence: prev[type]?.silence ?? '300',
                            },
                          }))
                        }
                        style={inputStyle}
                      >
                        {LEVELS.map((level) => (
                          <option key={level} value={level}>
                            {level}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td align="right">
                      <input
                        value={ruleDraft[type]?.silence ?? '300'}
                        onChange={(event) =>
                          setRuleDraft((prev) => ({
                            ...prev,
                            [type]: {
                              level: prev[type]?.level ?? 'WARN',
                              silence: event.target.value,
                            },
                          }))
                        }
                        style={{ ...inputStyle, width: 72, textAlign: 'right' }}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <button
              onClick={() => void onSaveRules()}
              disabled={busy}
              style={{ marginTop: 8, padding: '6px 12px' }}
            >
              保存规则
            </button>
            <div style={{ marginTop: 8, fontSize: 11, opacity: 0.65 }}>
              渠道为空表示发送到所有启用渠道；规则保存后立即生效。
            </div>
          </div>
        </section>
      </div>
    </AppShell>
  );
}
