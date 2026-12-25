import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { apiErrorText } from '../../../shared/http/errors';
import {
  ALERT_CHANNEL_KIND_LABELS,
  ALERT_EVENT_TYPE_LABELS,
  ALERT_LEVEL_LABELS,
  ALERT_MARKET_LABELS,
  ALERT_STATUS_LABELS,
  enumLabel,
  formatLocaleDateTime,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { AppShell } from '../../shell/AppShell';
import { analysisPath, parseInstrumentId } from '../../markets/marketId';
import {
  ALERT_PAGE_SIZES,
  DEFAULT_ALERT_FILTERS,
  applyLegacyExclusive,
  buildAlertLink,
  buildQuery,
  eventsErrorText,
  factDisplayText,
  hasActiveFilters,
  humanizeAlertTitle,
  humanizeEventText,
  readFilters,
  readPagination,
  resolveTimeRange,
  toSearchParams,
  type AlertFilterMarket,
  type AlertFilters,
  type AlertTimeRange,
} from '../alertFilters';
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
  AlertFacet,
  AlertFacets,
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
  // 模拟盘做空与杠杆：强平 / 逼近强平（后端下一轮才产生事件，规则表先列出）
  'POSITION_LIQUIDATED',
  'MARGIN_WARNING',
] as const;

const LEVELS: AlertLevel[] = ['INFO', 'WARN', 'CRITICAL'];

const LEVEL_COLOR: Record<string, string> = {
  INFO: '#8fb7ff',
  WARN: '#ffd98a',
  CRITICAL: '#ff9d9d',
};

const RANGE_OPTIONS: { value: AlertTimeRange; key: 'alerts_range_all' | 'alerts_range_today' | 'alerts_range_7d' | 'alerts_range_30d' | 'alerts_range_custom' }[] = [
  { value: 'all', key: 'alerts_range_all' },
  { value: 'today', key: 'alerts_range_today' },
  { value: '7d', key: 'alerts_range_7d' },
  { value: '30d', key: 'alerts_range_30d' },
  { value: 'custom', key: 'alerts_range_custom' },
];

type EventListData = {
  items: AlertEvent[];
  total: number;
  unreadCount: number;
  facets: AlertFacets | null;
};

const EMPTY_EVENT_DATA: EventListData = { items: [], total: 0, unreadCount: 0, facets: null };

/** fetch 被取消（组件卸载 / 筛选变化）不算失败。 */
function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === 'AbortError';
}

/** facets 维度 → value → count 的查找表。 */
function facetCounts(facets: AlertFacet[] | undefined): Record<string, number> {
  const map: Record<string, number> = {};
  for (const facet of facets ?? []) map[facet.value] = facet.count;
  return map;
}

/** 标的下拉选项文案：「名称（代码）· 计数」。 */
function instrumentOptionLabel(facet: AlertFacet): string {
  const name = facet.label?.trim();
  return `${name ? `${name}（${facet.value}）` : facet.value} · ${facet.count}`;
}

/** 状态悬停提示：原码 + 投递备注（§16.7：码值不直接显示）。 */
function statusTitle(event: AlertEvent): string {
  return event.deliveryNote ? `${event.status} · ${event.deliveryNote}` : event.status;
}

/** 旧后端不支持 facets 时只保留「级别」「只看未读」两个筛选。 */
function stripLegacyFilters(filters: AlertFilters): AlertFilters {
  return { ...filters, market: '', instrumentId: '', eventType: '', q: '', range: 'all', from: '', to: '' };
}

const inputStyle: React.CSSProperties = {
  padding: '6px 8px',
  borderRadius: 6,
  border: '1px solid var(--border, #3a3a3a)',
  background: 'var(--surface, #1b1b1b)',
  color: 'inherit',
};

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 13 }}>
      <span style={{ opacity: 0.75 }}>{label}</span>
      {children}
    </label>
  );
}

export function AlertsPage() {
  const { lang, t } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();

  // ---- 筛选与分页：唯一事实来源是 URL，刷新 / 分享后保持（§16.7） ----
  const filters = useMemo(() => readFilters(searchParams), [searchParams]);
  const { page, size } = useMemo(() => readPagination(searchParams), [searchParams]);

  // ---- 事件列表数据与状态（加载 / 失败 / 空齐全，§16.0） ----
  const [eventData, setEventData] = useState<EventListData>(EMPTY_EVENT_DATA);
  const [eventsLoading, setEventsLoading] = useState(true);
  // 存原始错误对象，渲染时经 eventsErrorText 转成当前语言的人话文案
  const [eventsError, setEventsError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);
  // 旧后端不返回 facets：视为不支持新筛选，显示提示并禁用对应控件
  const [legacyBackend, setLegacyBackend] = useState(false);

  // ---- 渠道 / 规则（原功能保持不变） ----
  const [channels, setChannels] = useState<AlertChannel[]>([]);
  const [ruleDraft, setRuleDraft] = useState<Record<string, { level: AlertLevel; silence: string }>>(
    {},
  );
  const [configToken, setConfigToken] = useState(0);
  const [channelKind, setChannelKind] = useState<ChannelKind>('FEISHU_WEBHOOK');
  const [channelName, setChannelName] = useState('策略告警群');
  const [channelConfig, setChannelConfig] = useState('');
  const [appId, setAppId] = useState('');
  const [appSecret, setAppSecret] = useState('');
  const [chatId, setChatId] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // ---- 「理由」展开区：一次可展开多条 ----
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  // 搜索框：本地输入立即回显，300ms 防抖后同步进 URL 再触发请求
  const [qInput, setQInput] = useState(filters.q);
  const syncedQRef = useRef(filters.q);
  const qTimerRef = useRef<number | null>(null);

  const cancelPendingQ = useCallback(() => {
    if (qTimerRef.current != null) {
      window.clearTimeout(qTimerRef.current);
      qTimerRef.current = null;
    }
  }, []);

  useEffect(() => {
    // URL 里的 q 被其它途径改变（后退 / 清除筛选）时，把输入框拉齐
    if (filters.q !== syncedQRef.current) {
      syncedQRef.current = filters.q;
      setQInput(filters.q);
    }
  }, [filters.q]);

  useEffect(() => {
    // 卸载时清掉防抖定时器，避免 setState on unmounted
    return () => cancelPendingQ();
  }, [cancelPendingQ]);

  // ---- URL 写入：任何筛选变化都回到第 1 页；用函数式更新避免防抖闭包读到旧值 ----
  const patchFilters = useCallback(
    (patch: Partial<AlertFilters>) => {
      setSearchParams((prev) => {
        const next = { ...readFilters(prev), ...patch };
        return toSearchParams(next, 0, readPagination(prev).size);
      });
    },
    [setSearchParams],
  );

  const setPageParam = useCallback(
    (nextPage: number) => {
      setSearchParams((prev) =>
        toSearchParams(readFilters(prev), nextPage, readPagination(prev).size),
      );
    },
    [setSearchParams],
  );

  const setSizeParam = useCallback(
    (nextSize: number) => {
      setSearchParams((prev) => toSearchParams(readFilters(prev), 0, nextSize));
    },
    [setSearchParams],
  );

  const clearFilters = useCallback(() => {
    cancelPendingQ();
    syncedQRef.current = '';
    setSearchParams((prev) => toSearchParams(DEFAULT_ALERT_FILTERS, 0, readPagination(prev).size));
  }, [cancelPendingQ, setSearchParams]);

  function onQInput(value: string) {
    setQInput(value);
    cancelPendingQ();
    qTimerRef.current = window.setTimeout(() => {
      syncedQRef.current = value;
      patchFilters({ q: value });
    }, 300);
  }

  // ---- 事件列表请求：随筛选 / 分页变化，带取消防竞态 ----
  const effectiveFilters = useMemo(
    () => (legacyBackend ? stripLegacyFilters(filters) : filters),
    [filters, legacyBackend],
  );

  useEffect(() => {
    const query = buildQuery(effectiveFilters, page, size, new Date());
    if (!query) {
      // 自定义时间区间非法：不发请求，筛选区会提示怎么改
      setEventsLoading(false);
      setEventsError(null);
      setEventData(EMPTY_EVENT_DATA);
      return;
    }
    const controller = new AbortController();
    let active = true;
    setEventsLoading(true);
    setEventsError(null);
    fetchAlertEvents(query, { signal: controller.signal })
      .then((list) => {
        if (!active) return;
        setEventData({
          items: list.items ?? [],
          total: list.total ?? list.items?.length ?? 0,
          unreadCount: list.unreadCount ?? 0,
          facets: list.facets ?? null,
        });
        // 响应里没有 facets = 后端未升级
        setLegacyBackend(list.facets == null);
      })
      .catch((err) => {
        if (!active || isAbortError(err)) return;
        // 只存原始错误，文案在渲染时用 eventsErrorText 取（ApiError 用后端中文
        // 消息；网络层失败用 alerts_load_failed 三段式文案，§16.0），
        // 切换语言时提示随之更新，effect 也不依赖 t 的函数身份。
        setEventsError(err);
      })
      .finally(() => {
        if (active) setEventsLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [effectiveFilters, page, size, reloadToken]);

  // ---- 渠道 / 规则加载（与事件列表解耦，避免每次筛选都重拉） ----
  useEffect(() => {
    let active = true;
    Promise.all([fetchAlertChannels(), fetchAlertRules()])
      .then(([channelList, ruleList]) => {
        if (!active) return;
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
      })
      .catch((err) => {
        if (active) setError(apiErrorText(err, lang));
      });
    return () => {
      active = false;
    };
  }, [configToken, lang]);

  const enabledChannels = useMemo(
    () => channels.filter((channel) => channel.enabled),
    [channels],
  );

  // ---- facets 派生数据 ----
  const { items, total, unreadCount, facets } = eventData;
  const levelCounts = useMemo(() => facetCounts(facets?.levels), [facets]);
  // 「全部」的计数 = 三个级别计数之和（facets 本身已排除级别维度）
  const allLevelCount = facets?.levels
    ? facets.levels.reduce((sum, facet) => sum + facet.count, 0)
    : null;
  const marketFacets = useMemo(() => facets?.markets ?? [], [facets]);
  const typeFacets = useMemo(() => facets?.eventTypes ?? [], [facets]);
  const instrumentFacets = useMemo(() => facets?.instruments ?? [], [facets]);
  const instrumentLabels = useMemo(() => {
    const map = new Map<string, string>();
    for (const facet of instrumentFacets) {
      if (facet.label) map.set(facet.value, facet.label);
    }
    return map;
  }, [instrumentFacets]);

  const showClear = hasActiveFilters(filters);
  // 走查 F6：旧后端不支持级别 + 未读组合筛选，给两个控件加悬停说明（内联双语，避免本轮动 i18n.tsx）
  const legacyExclusiveTitle = legacyBackend
    ? lang === 'zh'
      ? '当前后端版本不支持同时按级别和未读筛选'
      : 'This backend version does not support combining level and unread filters'
    : undefined;
  const rangeInvalid =
    filters.range === 'custom' &&
    resolveTimeRange(filters.range, filters.from, filters.to, new Date()) === null;

  function toggleExpanded(publicId: string) {
    setExpanded((prev) => ({ ...prev, [publicId]: !prev[publicId] }));
  }

  /** 标的行内文案：facets 给了名称用名称，否则用短代码；完整 id 放 title。 */
  function instrumentDisplayText(instrumentId: string): string {
    return instrumentLabels.get(instrumentId) ?? (parseInstrumentId(instrumentId).symbol || instrumentId);
  }

  function instrumentPath(instrumentId: string): string {
    return analysisPath(parseInstrumentId(instrumentId).marketId, instrumentId);
  }

  async function onMarkRead(event: AlertEvent) {
    if (event.readAt) return;
    try {
      await markEventRead(event.publicId);
      setReloadToken((v) => v + 1);
    } catch (err) {
      setError(apiErrorText(err, lang));
    }
  }

  async function onMarkAll() {
    try {
      const updated = await markAllEventsRead();
      setMessage(t('alerts_mark_all_ok').replace('{n}', String(updated)));
      setReloadToken((v) => v + 1);
    } catch (err) {
      setError(apiErrorText(err, lang));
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
      setConfigToken((v) => v + 1);
    } catch (err) {
      setError(apiErrorText(err, lang));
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
      setError(apiErrorText(err, lang));
    } finally {
      setBusy(false);
    }
  }

  async function onDeleteChannel(channel: AlertChannel) {
    if (!window.confirm(`确定删除提醒渠道「${channel.name}」？渠道配置删除后不可恢复。`)) return;
    setBusy(true);
    try {
      await deleteAlertChannel(channel.publicId);
      setConfigToken((v) => v + 1);
    } catch (err) {
      setError(apiErrorText(err, lang));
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
      setConfigToken((v) => v + 1);
    } catch (err) {
      setError(apiErrorText(err, lang));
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
            未读 <strong>{unreadCount}</strong> 条 · 启用渠道 {enabledChannels.length} 个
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

        {/* ---- 事件列表（需求 §16.7：分类查询 + 全中文 + 理由详情） ---- */}
        <section className="alerts-events">
          <div className="alerts-events-head">
            <div className="alerts-events-title">{t('alerts_events_title')}</div>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => void onMarkAll()}
              disabled={busy || unreadCount === 0}
            >
              {t('alerts_mark_all_read')}
            </button>
          </div>

          <div className="alerts-filterbar">
            {legacyBackend && (
              <div className="alerts-legacy-notice" data-testid="alerts-legacy-notice">
                {t('alerts_legacy_notice')}
              </div>
            )}
            <div className="alerts-filter-row">
              <span className="alerts-filter-name">{t('alerts_filter_level')}</span>
              <div
                className="alerts-level-group"
                role="group"
                aria-label={t('alerts_filter_level')}
                title={legacyExclusiveTitle}
              >
                {(['', 'INFO', 'WARN', 'CRITICAL'] as const).map((lv) => {
                  const active = filters.level === lv;
                  const count = lv === '' ? allLevelCount : levelCounts[lv];
                  const label =
                    lv === '' ? t('alerts_filter_level_all') : enumLabel(ALERT_LEVEL_LABELS, lv, lang);
                  return (
                    <button
                      key={lv || 'all'}
                      type="button"
                      className={active ? 'btn btn-sm is-active' : 'btn btn-sm'}
                      data-testid={`alerts-filter-level-${lv || 'ALL'}`}
                      aria-pressed={active}
                      title={lv || undefined}
                      onClick={() => {
                        if (filters.level !== lv) {
                          // 旧后端下级别与只看未读互斥（走查 F6）；新后端组合筛选行为不变
                          patchFilters(legacyBackend ? applyLegacyExclusive({ level: lv }) : { level: lv });
                        }
                      }}
                    >
                      {label}
                      {count != null && <span className="alerts-facet-count">{count}</span>}
                    </button>
                  );
                })}
              </div>
              <label className="alerts-filter-check" title={legacyExclusiveTitle}>
                <input
                  type="checkbox"
                  data-testid="alerts-filter-unread"
                  checked={filters.unread}
                  title={legacyExclusiveTitle}
                  onChange={(e) => {
                    // 旧后端下勾选只看未读会清掉已选级别（走查 F6）；新后端组合筛选行为不变
                    patchFilters(
                      legacyBackend ? applyLegacyExclusive({ unread: e.target.checked }) : { unread: e.target.checked },
                    );
                  }}
                />
                {t('alerts_unread_only')}
              </label>
              {showClear && (
                <button
                  type="button"
                  className="btn btn-sm"
                  data-testid="alerts-filter-clear"
                  onClick={clearFilters}
                >
                  {t('alerts_filter_clear')}
                </button>
              )}
            </div>

            <div className="alerts-filter-row">
              <label className="alerts-filter-item">
                <span>{t('alerts_filter_market')}</span>
                <select
                  className="select"
                  data-testid="alerts-filter-market"
                  value={filters.market}
                  disabled={legacyBackend}
                  onChange={(e) => {
                    if (e.target.value !== filters.market) {
                      patchFilters({ market: e.target.value as AlertFilterMarket });
                    }
                  }}
                >
                  <option value="">{t('alerts_filter_market_all')}</option>
                  {marketFacets.map((facet) => (
                    <option key={facet.value} value={facet.value}>
                      {`${enumLabel(ALERT_MARKET_LABELS, facet.value, lang)} · ${facet.count}`}
                    </option>
                  ))}
                  {filters.market && !marketFacets.some((facet) => facet.value === filters.market) && (
                    <option value={filters.market}>
                      {enumLabel(ALERT_MARKET_LABELS, filters.market, lang)}
                    </option>
                  )}
                </select>
              </label>

              <label className="alerts-filter-item">
                <span>{t('alerts_filter_instrument')}</span>
                <select
                  className="select"
                  data-testid="alerts-filter-instrument"
                  value={filters.instrumentId}
                  disabled={legacyBackend}
                  onChange={(e) => {
                    if (e.target.value !== filters.instrumentId) {
                      patchFilters({ instrumentId: e.target.value });
                    }
                  }}
                >
                  <option value="">{t('alerts_filter_instrument_all')}</option>
                  {instrumentFacets.map((facet) => (
                    <option key={facet.value} value={facet.value} title={facet.value}>
                      {instrumentOptionLabel(facet)}
                    </option>
                  ))}
                  {filters.instrumentId &&
                    !instrumentFacets.some((facet) => facet.value === filters.instrumentId) && (
                      <option value={filters.instrumentId} title={filters.instrumentId}>
                        {filters.instrumentId}
                      </option>
                    )}
                </select>
              </label>

              <label className="alerts-filter-item">
                <span>{t('alerts_filter_type')}</span>
                <select
                  className="select"
                  data-testid="alerts-filter-type"
                  value={filters.eventType}
                  disabled={legacyBackend}
                  onChange={(e) => {
                    if (e.target.value !== filters.eventType) {
                      patchFilters({ eventType: e.target.value });
                    }
                  }}
                >
                  <option value="">{t('alerts_filter_type_all')}</option>
                  {typeFacets.map((facet) => (
                    <option key={facet.value} value={facet.value} title={facet.value}>
                      {/* 走查 X2：与市场 / 标的下拉同口径，带分面计数 */}
                      {`${enumLabel(ALERT_EVENT_TYPE_LABELS, facet.value, lang)} · ${facet.count}`}
                    </option>
                  ))}
                  {filters.eventType && !typeFacets.some((facet) => facet.value === filters.eventType) && (
                    <option value={filters.eventType} title={filters.eventType}>
                      {enumLabel(ALERT_EVENT_TYPE_LABELS, filters.eventType, lang)}
                    </option>
                  )}
                </select>
              </label>

              <label className="alerts-filter-item">
                <span>{t('alerts_filter_range')}</span>
                <select
                  className="select"
                  data-testid="alerts-filter-range"
                  value={filters.range}
                  disabled={legacyBackend}
                  onChange={(e) => {
                    const range = e.target.value as AlertTimeRange;
                    if (range === filters.range) return;
                    // 切出「自定义」时清掉残留的 from / to，保持状态干净
                    patchFilters(range === 'custom' ? { range } : { range, from: '', to: '' });
                  }}
                >
                  {RANGE_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {t(option.key)}
                    </option>
                  ))}
                </select>
              </label>

              {filters.range === 'custom' && (
                <>
                  <label className="alerts-filter-item">
                    <span>{t('alerts_filter_from')}</span>
                    <input
                      className="input"
                      type="datetime-local"
                      data-testid="alerts-filter-from"
                      value={filters.from}
                      disabled={legacyBackend}
                      onChange={(e) => patchFilters({ from: e.target.value })}
                    />
                  </label>
                  <label className="alerts-filter-item">
                    <span>{t('alerts_filter_to')}</span>
                    <input
                      className="input"
                      type="datetime-local"
                      data-testid="alerts-filter-to"
                      value={filters.to}
                      disabled={legacyBackend}
                      onChange={(e) => patchFilters({ to: e.target.value })}
                    />
                  </label>
                </>
              )}

              <input
                className="input alerts-filter-q"
                data-testid="alerts-filter-q"
                type="search"
                value={qInput}
                placeholder={t('alerts_q_placeholder')}
                aria-label={t('alerts_q_placeholder')}
                disabled={legacyBackend}
                onChange={(e) => onQInput(e.target.value)}
              />
            </div>

            {rangeInvalid && <div className="field-error">{t('alerts_range_error')}</div>}
          </div>

          {total > 0 ? (
            <div className="alerts-result-summary" data-testid="alerts-result-summary">
              {t('alerts_result_summary')
                .replace('{total}', String(total))
                .replace('{unread}', String(unreadCount))}
            </div>
          ) : null}

          {eventsError ? (
            <div className="alerts-state">
              <div className="alerts-error">{eventsErrorText(eventsError, lang, t)}</div>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setReloadToken((v) => v + 1)}
              >
                {t('alerts_retry')}
              </button>
            </div>
          ) : eventsLoading && items.length === 0 ? (
            <div className="alerts-state">{t('alerts_loading')}</div>
          ) : items.length === 0 ? (
            <div className="alerts-state">
              <span>{showClear ? t('alerts_empty_filtered') : t('alerts_empty')}</span>
              {showClear && (
                <button
                  type="button"
                  className="btn btn-sm"
                  data-testid="alerts-empty-clear"
                  onClick={clearFilters}
                >
                  {t('alerts_filter_clear')}
                </button>
              )}
            </div>
          ) : (
            <table className="data-table responsive-cards">
              <thead>
                <tr>
                  <th>{t('alerts_col_level')}</th>
                  <th>{t('alerts_col_content')}</th>
                  <th>{t('alerts_col_type')}</th>
                  <th>{t('alerts_col_status')}</th>
                  <th>{t('alerts_col_time')}</th>
                  <th>{t('alerts_col_actions')}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((event) => (
                  <Fragment key={event.publicId}>
                    <tr className="alerts-event-row" onClick={() => toggleExpanded(event.publicId)}>
                      <td data-label={t('alerts_col_level')}>
                        <span className="alerts-level" title={event.level}>
                          <span
                            className="alerts-level-dot"
                            style={{ background: LEVEL_COLOR[event.level] ?? '#8fb7ff' }}
                          />
                          {enumLabel(ALERT_LEVEL_LABELS, event.level, lang)}
                        </span>
                      </td>
                      <td data-label={t('alerts_col_content')}>
                        {/* 走查 F4：历史标题中文化，原始标题放 title 悬停 */}
                        <div className="alerts-event-title" title={event.title}>
                          {humanizeAlertTitle(event.title)}
                          {event.aggregatedCount > 1 && (
                            <span className="alerts-aggregated"> ×{event.aggregatedCount}</span>
                          )}
                        </div>
                        {/* 走查 X6：标的链接与「理由」按钮并排在同一行，不再摞三层 */}
                        <div className="alerts-content-meta">
                          {event.instrumentId && (
                            <Link
                              className="alerts-instrument-link"
                              to={instrumentPath(event.instrumentId)}
                              title={event.instrumentId}
                              onClick={(e) => e.stopPropagation()}
                            >
                              {instrumentDisplayText(event.instrumentId)}
                            </Link>
                          )}
                          <button
                            type="button"
                            className="btn btn-sm alerts-reason-btn"
                            data-testid={`alerts-reason-${event.publicId}`}
                            aria-expanded={Boolean(expanded[event.publicId])}
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleExpanded(event.publicId);
                            }}
                          >
                            {t('alerts_reason_btn')}
                          </button>
                        </div>
                      </td>
                      <td data-label={t('alerts_col_type')} title={event.eventType}>
                        {enumLabel(ALERT_EVENT_TYPE_LABELS, event.eventType, lang)}
                      </td>
                      <td data-label={t('alerts_col_status')} title={statusTitle(event)}>
                        {enumLabel(ALERT_STATUS_LABELS, event.status, lang)}
                      </td>
                      <td data-label={t('alerts_col_time')}>
                        {formatLocaleDateTime(event.createdAt, lang)}
                      </td>
                      <td className="card-actions" data-label="">
                        {!event.readAt && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={busy}
                            onClick={(e) => {
                              e.stopPropagation();
                              void onMarkRead(event);
                            }}
                          >
                            {t('alerts_mark_read')}
                          </button>
                        )}
                      </td>
                    </tr>
                    {expanded[event.publicId] && (
                      <tr className="alerts-detail-row">
                        <td colSpan={6} data-testid={`alerts-detail-${event.publicId}`}>
                          <div className="alerts-detail">
                            {event.detail ? (
                              <>
                                <div className="alerts-detail-grid">
                                  {event.detail.trigger && (
                                    <div className="alerts-detail-item">
                                      <div className="alerts-detail-label">
                                        {t('alerts_detail_trigger')}
                                      </div>
                                      <div>{event.detail.trigger}</div>
                                    </div>
                                  )}
                                  {event.detail.facts && event.detail.facts.length > 0 && (
                                    <div className="alerts-detail-item">
                                      <div className="alerts-detail-label">
                                        {t('alerts_detail_facts')}
                                      </div>
                                      <table className="alerts-facts">
                                        <tbody>
                                          {event.detail.facts.map((fact, i) => {
                                            // 时间类条目按本地时区显示（fact.time），空条目不渲染
                                            const factText = factDisplayText(fact, lang);
                                            if (!factText) return null;
                                            return (
                                              <tr key={`${fact.label}-${i}`}>
                                                <td>{fact.label}</td>
                                                <td>{factText}</td>
                                              </tr>
                                            );
                                          })}
                                        </tbody>
                                      </table>
                                    </div>
                                  )}
                                  {event.detail.source && (
                                    <div className="alerts-detail-item">
                                      <div className="alerts-detail-label">
                                        {t('alerts_detail_source')}
                                      </div>
                                      <div>{event.detail.source}</div>
                                    </div>
                                  )}
                                  {event.detail.suggestedAction && (
                                    <div className="alerts-detail-item">
                                      <div className="alerts-detail-label">
                                        {t('alerts_detail_action')}
                                      </div>
                                      <div>{event.detail.suggestedAction}</div>
                                    </div>
                                  )}
                                </div>
                                {event.detail.links && event.detail.links.length > 0 && (
                                  <div className="alerts-detail-links">
                                    {event.detail.links.map((link, i) => {
                                      const to = buildAlertLink(link, event);
                                      if (!to) return null;
                                      return (
                                        <Link
                                          key={`${link.kind}-${i}`}
                                          className="btn btn-sm"
                                          to={to}
                                          onClick={(e) => e.stopPropagation()}
                                        >
                                          {link.label || t('alerts_open_link')}
                                        </Link>
                                      );
                                    })}
                                  </div>
                                )}
                              </>
                            ) : (
                              // 旧事件 / 旧后端没有结构化详情：提示 + 原文兜底
                              <div className="alerts-detail-missing">{t('alerts_detail_missing')}</div>
                            )}
                            <div className="alerts-detail-raw">
                              <span className="alerts-detail-label">{t('alerts_detail_raw')}</span>
                              {humanizeEventText(event.body)}
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          )}

          {total > 0 ? (
            <div className="pagination alerts-pagination">
              <span className="alerts-page-info">
                {t('alerts_page_info')
                  .replace('{total}', String(total))
                  .replace('{page}', String(page + 1))
                  .replace('{pages}', String(Math.max(1, Math.ceil(total / size))))}
              </span>
              <select
                className="select"
                value={size}
                aria-label={t('alerts_page_size_aria')}
                onChange={(e) => setSizeParam(Number(e.target.value))}
              >
                {ALERT_PAGE_SIZES.map((n) => (
                  <option key={n} value={n}>
                    {t('alerts_per_page').replace('{n}', String(n))}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="btn btn-sm"
                disabled={page === 0}
                onClick={() => setPageParam(Math.max(0, page - 1))}
              >
                {t('alerts_prev_page')}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                disabled={(page + 1) * size >= total}
                onClick={() => setPageParam(page + 1)}
              >
                {t('alerts_next_page')}
              </button>
            </div>
          ) : null}
        </section>

        <section className="alerts-settings-grid">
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
                    {/* §16.7：渠道类型走标签表，原码放 title 悬停 */}
                    <td style={{ opacity: 0.75 }} title={channel.kind}>
                      {enumLabel(ALERT_CHANNEL_KIND_LABELS, channel.kind, lang)}
                    </td>
                    <td style={{ opacity: 0.6 }}>{channel.configMasked}</td>
                    <td align="right">
                      <button
                        onClick={() => void onTestChannel(channel)}
                        disabled={busy || channel.supported === false}
                        title={
                          channel.kind === 'WECOM_GROUP'
                            ? '企业微信渠道已下线，无法测试发送'
                            : channel.supported === false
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

          <details
            style={{ border: '1px solid var(--border, #333)', borderRadius: 8, padding: 12 }}
          >
            <summary style={{ cursor: 'pointer', fontSize: 13, fontWeight: 600 }}>
              通知规则（高级，默认级别即可直接用）
            </summary>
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
                      {enumLabel(ALERT_EVENT_TYPE_LABELS, type, lang)}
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
                            {enumLabel(ALERT_LEVEL_LABELS, level, lang)}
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
          </details>
        </section>
      </div>
    </AppShell>
  );
}
