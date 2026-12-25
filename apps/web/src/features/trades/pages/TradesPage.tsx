import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { apiErrorText } from '../../../shared/http/errors';
import {
  ACCOUNT_CATEGORY_LABELS,
  enumLabel,
  EXEC_ENV_LABELS,
  formatLocaleDateTime,
  TRADE_ORIGIN_LABELS,
  TRADE_STATUS_LABELS,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { AppShell } from '../../shell/AppShell';
import { fetchAccounts } from '../../paper/api';
import type { AccountSummary } from '../../paper/types';
import { fetchStrategies } from '../../strategies/api';
import type { StrategySummary } from '../../strategies/types';
import {
  archiveTradeTask,
  deleteTradeTask,
  disableTradeTask,
  enableTradeTask,
  fetchTradeTasks,
  loadTradeOptions,
  resumeTradeTasksByReason,
  unarchiveTradeTask,
} from '../api';
import {
  buildTradeQuery,
  DEFAULT_TRADE_FILTERS,
  hasActiveTradeFilters,
  readTradeFilters,
  readTradePagination,
  tradeFiltersToSearchParams,
  TRADE_INTERVALS,
  TRADE_PAGE_SIZES,
  type TradeFilters,
  type TradeSortDir,
  type TradeSortKey,
} from '../tradeFilters';
import {
  fillTemplate,
  grossPnlText,
  intervalWithTier,
  pnlText,
  pnlToneClass,
  tradeAmountDisplay,
  tradeWinRateText,
  TRADE_STATUS_FILTER_OPTIONS,
} from '../tradeFormat';
import { htfIntervalFor, usesAutoHtf } from '../tradeTimeframe';
import type {
  ResumeByReasonResponse,
  TradeEnableFailure,
  TradeOptions,
  TradeTaskListResponse,
  TradeTaskView,
} from '../types';
import { TradeCreateModal } from '../components/TradeCreateModal';
import { TradeCopyDialog } from '../components/TradeCopyDialog';
import { TradeDetail } from '../components/TradeDetail';
import { TradeDisableDialog } from '../components/TradeDisableDialog';
import { TradeEnableDialog } from '../components/TradeEnableDialog';
import { TradeExecutionBadge } from '../components/TradeExecutionBadge';
import { TradeStatusBadge } from '../components/TradeStatusBadge';
import { useRealSubmitArmedMap } from '../useRealSubmitArmed';
import '../trades.css';

const MODE_OPTIONS = ['', 'PAPER', 'LIVE'] as const;
const ORIGIN_OPTIONS = ['', 'MANUAL', 'IMPORTED'] as const;

/** 排序下拉：value 为「sort:dir」，空串 = 后端默认（创建时间倒序）。 */
const SORT_OPTIONS = [
  { value: '', labelKey: 'trades_sort_created' },
  { value: 'totalPnl:desc', labelKey: 'trades_sort_total_pnl_desc' },
  { value: 'totalPnl:asc', labelKey: 'trades_sort_total_pnl_asc' },
  { value: 'todayPnl:desc', labelKey: 'trades_sort_today_pnl_desc' },
  { value: 'winRate:desc', labelKey: 'trades_sort_win_rate_desc' },
  { value: 'name:asc', labelKey: 'trades_sort_name_asc' },
] as const;

/** fetch 被取消（组件卸载 / 筛选变化）不算失败。 */
function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === 'AbortError';
}

type Props = { marketId?: string };

export function TradesPage({ marketId }: Props) {
  const { lang, t } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();

  // ---- 旧后端探测（H）：404 / 405 = 整页只显示升级说明 ----
  const [probe, setProbe] = useState<'loading' | 'ready' | 'legacy'>('loading');
  const [options, setOptions] = useState<TradeOptions | null>(null);
  useEffect(() => {
    let cancelled = false;
    loadTradeOptions()
      .then((opts) => {
        if (cancelled) return;
        setOptions(opts);
        setProbe('ready');
      })
      .catch(() => {
        if (!cancelled) setProbe('legacy');
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // ---- 深链：?task=<publicId> 明细；?new=1&accountPublicId=<id> 新建预选账户；
  //      ?new=1&strategyPublicId=...&instrumentId=...&interval=...&amount=... 由回测结果预填 ----
  const taskParam = searchParams.get('task');
  const newParam = searchParams.get('new') === '1';
  const prefillStrategyId = searchParams.get('strategyPublicId') ?? '';
  const prefillInstrumentId = searchParams.get('instrumentId') ?? '';
  const prefillInterval = searchParams.get('interval') ?? '';
  const prefillAmount = searchParams.get('amount') ?? '';

  // ---- 筛选与分页：唯一事实来源是 URL（同账户 / 提醒页做法） ----
  const filters = useMemo(() => readTradeFilters(searchParams), [searchParams]);
  const { page, size } = useMemo(() => readTradePagination(searchParams), [searchParams]);

  // ---- 列表数据 ----
  const [list, setList] = useState<TradeTaskListResponse | null>(null);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);

  // ---- 筛选下拉数据源（账户 / 策略） ----
  const [accounts, setAccounts] = useState<AccountSummary[]>([]);
  const [strategies, setStrategies] = useState<StrategySummary[]>([]);
  // 交易只能使用用户自己的策略；平台模板不进入筛选下拉，避免与平台工作区混淆。
  const ownStrategies = useMemo(
    () => strategies.filter((s) => s.isPlatform !== true),
    [strategies],
  );

  // ---- 弹窗与动作状态 ----
  const [createOpen, setCreateOpen] = useState(false);
  // 移动端筛选默认收起，桌面端展开；避免首屏被 9 个筛选控件占满。
  const [filtersOpen, setFiltersOpen] = useState(() => {
    if (typeof window === 'undefined') return true;
    return window.matchMedia('(min-width: 821px)').matches;
  });
  const [editTask, setEditTask] = useState<TradeTaskView | null>(null);
  // 实盘确认（failures=null）与校验失败弹窗共用 TradeEnableDialog
  const [enableConfirmTask, setEnableConfirmTask] = useState<TradeTaskView | null>(null);
  const [enableFailureState, setEnableFailureState] = useState<{
    task: TradeTaskView;
    failures: TradeEnableFailure[];
  } | null>(null);
  const [disableTask, setDisableTask] = useState<TradeTaskView | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<TradeTaskView | null>(null);
  const [copyTask, setCopyTask] = useState<TradeTaskView | null>(null);
  const [resumeOpen, setResumeOpen] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [toggleBusyId, setToggleBusyId] = useState<string | null>(null);
  const [moreMenu, setMoreMenu] = useState<{
    task: TradeTaskView;
    top: number;
    left: number;
  } | null>(null);
  // 明细头部统计的刷新令牌：开关 / 编辑成功后 +1
  const [detailRefreshToken, setDetailRefreshToken] = useState(0);
  // REAL 交易若视图未带 realSubmitArmed，补查资格接口用于「本轮未开启真实下单」提示
  const armedByTask = useRealSubmitArmedMap(list?.items);

  // ---- 关键字防抖（同 AlertsPage） ----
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
    if (filters.q !== syncedQRef.current) {
      syncedQRef.current = filters.q;
      setQInput(filters.q);
    }
  }, [filters.q]);
  useEffect(() => cancelPendingQ, [cancelPendingQ]);

  // ---- URL 写入：任何筛选变化都回到第 1 页；task / new 深链参数由各动作单独维护 ----
  const patchFilters = useCallback(
    (patch: Partial<TradeFilters>) => {
      setSearchParams((prev) => {
        const next = { ...readTradeFilters(prev), ...patch };
        return tradeFiltersToSearchParams(next, 0, readTradePagination(prev).size);
      });
    },
    [setSearchParams],
  );

  const setPageParam = useCallback(
    (nextPage: number) => {
      setSearchParams((prev) =>
        tradeFiltersToSearchParams(readTradeFilters(prev), nextPage, readTradePagination(prev).size),
      );
    },
    [setSearchParams],
  );

  const setSizeParam = useCallback(
    (nextSize: number) => {
      setSearchParams((prev) => tradeFiltersToSearchParams(readTradeFilters(prev), 0, nextSize));
    },
    [setSearchParams],
  );

  const clearFilters = useCallback(() => {
    cancelPendingQ();
    syncedQRef.current = '';
    setSearchParams((prev) =>
      tradeFiltersToSearchParams(DEFAULT_TRADE_FILTERS, 0, readTradePagination(prev).size),
    );
  }, [cancelPendingQ, setSearchParams]);

  function onQInput(value: string) {
    setQInput(value);
    cancelPendingQ();
    qTimerRef.current = window.setTimeout(() => {
      syncedQRef.current = value;
      patchFilters({ q: value });
    }, 300);
  }

  // 排序下拉是「sort:dir」复合值；清空回到后端默认创建时间倒序。
  function onSortChange(value: string) {
    if (!value) {
      patchFilters({ sort: '', dir: 'desc' });
      return;
    }
    const [sort, dir] = value.split(':');
    patchFilters({
      sort: sort as TradeSortKey,
      dir: (dir === 'asc' ? 'asc' : 'desc') as TradeSortDir,
    });
  }

  const openMoreMenu = useCallback((task: TradeTaskView, anchor: HTMLElement) => {
    setMoreMenu((prev) => {
      if (prev?.task.publicId === task.publicId) return null;
      const rect = anchor.getBoundingClientRect();
      const width = 140;
      const items = task.enabled ? 1 : task.archived ? 4 : 3;
      const height = items * 34 + (task.enabled ? 40 : 16);
      const left = Math.max(8, Math.min(window.innerWidth - width - 8, rect.right - width));
      const top =
        rect.bottom + height + 8 > window.innerHeight
          ? Math.max(8, rect.top - height - 4)
          : rect.bottom + 4;
      return { task, top, left };
    });
  }, []);

  useEffect(() => {
    if (!moreMenu) return;
    const close = () => setMoreMenu(null);
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMoreMenu(null);
    };
    window.addEventListener('resize', close);
    window.addEventListener('keydown', onKey);
    window.addEventListener('scroll', close, true);
    return () => {
      window.removeEventListener('resize', close);
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', close, true);
    };
  }, [moreMenu]);

  // ---- 探测就绪后拉筛选数据源 ----
  useEffect(() => {
    if (probe !== 'ready') return;
    let cancelled = false;
    Promise.all([fetchAccounts(), fetchStrategies()])
      .then(([accountList, strategyList]) => {
        if (cancelled) return;
        setAccounts(accountList);
        setStrategies(strategyList);
      })
      .catch(() => {
        // 筛选下拉拉不到就留空：列表与新建仍可用（新建校验账户必选）
      });
    return () => {
      cancelled = true;
    };
  }, [probe]);

  // ---- 列表请求：随筛选 / 分页变化，带取消防竞态；明细视图不拉列表 ----
  const effectiveFilters = useMemo(
    () => (taskParam ? { ...filters, q: '' } : filters),
    [filters, taskParam],
  );
  useEffect(() => {
    if (probe !== 'ready' || taskParam) return;
    const query = buildTradeQuery(effectiveFilters, page, size);
    const controller = new AbortController();
    let active = true;
    setListLoading(true);
    setListError(null);
    fetchTradeTasks(query)
      .then((data) => {
        if (!active) return;
        setList(data);
      })
      .catch((err) => {
        if (!active || isAbortError(err)) return;
        setListError(err);
      })
      .finally(() => {
        if (active) setListLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [probe, effectiveFilters, page, size, reloadToken, taskParam]);

  // ---- 深链 ?new=1：探测就绪后打开新建弹窗（关闭时移除参数） ----
  useEffect(() => {
    if (probe === 'ready' && newParam) setCreateOpen(true);
  }, [probe, newParam]);

  function refreshAll() {
    setReloadToken((n) => n + 1);
    setDetailRefreshToken((n) => n + 1);
  }

  function closeCreate() {
    setCreateOpen(false);
    setSearchParams((prev) => {
      const params = tradeFiltersToSearchParams(
        readTradeFilters(prev),
        readTradePagination(prev).page,
        readTradePagination(prev).size,
      );
      const task = prev.get('task');
      if (task) params.set('task', task);
      return params;
    });
  }

  function openDetail(task: TradeTaskView) {
    setSearchParams((prev) => {
      const pagination = readTradePagination(prev);
      const params = tradeFiltersToSearchParams(readTradeFilters(prev), pagination.page, pagination.size);
      params.set('task', task.publicId);
      return params;
    });
  }

  function backFromDetail() {
    setSearchParams((prev) => {
      const pagination = readTradePagination(prev);
      const params = tradeFiltersToSearchParams(readTradeFilters(prev), pagination.page, pagination.size);
      if (prev.get('new') === '1') params.set('new', '1');
      return params;
    });
  }

  // ---- 开启 / 关闭（E） ----
  async function runEnable(task: TradeTaskView, acknowledgedRisk: boolean) {
    setToggleBusyId(task.publicId);
    try {
      const result = await enableTradeTask(
        task.publicId,
        acknowledgedRisk ? { acknowledgedRisk: true } : {},
      );
      if (result.kind === 'enabled') {
        setEnableConfirmTask(null);
        setEnableFailureState(null);
        setNotice(
          result.noticeZh
            ? `${t('trades_enable_ok')}：${result.noticeZh}`
            : t('trades_enable_ok'),
        );
        refreshAll();
      } else if (result.kind === 'validation') {
        setEnableConfirmTask(null);
        setEnableFailureState({ task: result.task ?? task, failures: result.failures });
      } else {
        setActionError(t('trades_enable_error_generic'));
      }
    } catch (err) {
      // 网络失败 / 请求中断：apiFetchRaw 只在传输层抛错，这里接住给界面提示（任务 FE-1）
      setActionError(apiErrorText(err, lang));
    } finally {
      setToggleBusyId(null);
    }
  }

  function onToggleTask(task: TradeTaskView) {
    if (toggleBusyId) return;
    setActionError(null);
    // 运行中 / 影子运行 → 关闭（确认文案写明持仓保留、挂单撤销）；
    // 未开启 → 开启（实盘先确认 + 风险声明）；已暂停 → 恢复（同开启接口）
    if (task.enabled && task.status !== 'PAUSED') {
      setDisableTask(task);
      return;
    }
    if (task.accountMode === 'LIVE') {
      setEnableConfirmTask(task);
      return;
    }
    void runEnable(task, false);
  }

  async function runDisable(task: TradeTaskView, closePositions = false) {
    setToggleBusyId(task.publicId);
    setDisableTask(null);
    try {
      await disableTradeTask(task.publicId, closePositions);
      setNotice(t('trades_disable_ok'));
      refreshAll();
    } catch (err) {
      setActionError(apiErrorText(err, lang));
    } finally {
      setToggleBusyId(null);
    }
  }

  async function runArchive(task: TradeTaskView) {
    setActionError(null);
    try {
      await archiveTradeTask(task.publicId);
      setNotice(t('trades_archive_ok'));
      refreshAll();
    } catch (err) {
      setActionError(apiErrorText(err, lang));
    }
  }

  async function runUnarchive(task: TradeTaskView) {
    setActionError(null);
    try {
      await unarchiveTradeTask(task.publicId);
      setNotice(t('trades_unarchive_ok'));
      refreshAll();
    } catch (err) {
      setActionError(apiErrorText(err, lang));
    }
  }

  if (probe === 'loading') {
    return (
      <AppShell activeNav="trades" marketId={marketId}>
        <section className="panel" data-testid="trades-page">
          <div className="panel-body">
            <p className="muted">{t('trades_loading')}</p>
          </div>
        </section>
      </AppShell>
    );
  }

  if (probe === 'legacy') {
    return (
      <AppShell activeNav="trades" marketId={marketId}>
        <section className="panel" data-testid="trades-page">
          <div className="panel-body">
            <p className="muted" data-testid="trades-backend-upgrade">
              {t('trades_backend_upgrade')}
            </p>
          </div>
        </section>
      </AppShell>
    );
  }

  const summary = list?.summary ?? null;
  const totalPages = list && size > 0 ? Math.max(1, Math.ceil(list.total / size)) : 1;
  const hasFilters = hasActiveTradeFilters(filters);
  const switchLabelOf = (task: TradeTaskView): string => {
    if (task.status === 'PAUSED' && task.enabled) return t('trades_switch_resume');
    return task.enabled ? t('trades_switch_disable') : t('trades_switch_enable');
  };

  return (
    <AppShell activeNav="trades" marketId={marketId}>
      <section className="panel" data-testid="trades-page">
        <div className="panel-head">
          <div>
            <h2 className="panel-title">{t('trades_page_title')}</h2>
            <p className="small muted">{t('trades_page_sub')}</p>
          </div>
          <div className="panel-head-actions" style={{ display: 'flex', gap: 8 }}>
            {summary && summary.paused > 0 ? (
              <button
                type="button"
                className="btn btn-sm"
                data-testid="trades-resume-btn"
                onClick={() => setResumeOpen(true)}
              >
                {t('trades_resume_btn')}
              </button>
            ) : null}
            <button
              type="button"
              className="btn btn-sm btn-primary"
              data-testid="trades-create-btn"
              onClick={() => setCreateOpen(true)}
            >
              {t('trades_create_btn')}
            </button>
          </div>
        </div>

        <div className="panel-body">
          {notice ? (
            <p className="small success" role="status" data-testid="trades-notice">
              {notice}
            </p>
          ) : null}
          {actionError ? (
            <p className="field-error" role="alert" data-testid="trades-action-error">
              {actionError}
            </p>
          ) : null}

          {summary ? (
            <div
              className="metric-strip trades-summary-strip"
              data-testid="trades-summary"
              style={{ marginBottom: 16 }}
            >
              <div className="metric">
                <div className="small muted">{t('trades_summary_running')}</div>
                <div className="mono">{summary.running}</div>
              </div>
              <div className="metric">
                <div className="small muted">{t('trades_summary_paused')}</div>
                <div className="mono">{summary.paused}</div>
              </div>
              <div className="metric">
                <div className="small muted">{t('trades_summary_shadow')}</div>
                <div className="mono">{summary.shadow}</div>
              </div>
              <div className="metric">
                <div className="small muted">{t('trades_summary_off')}</div>
                <div className="mono">{summary.off}</div>
              </div>
              <div className="metric">
                <div className="small muted">{t('trades_summary_today_orders')}</div>
                <div className="mono">{summary.todayOrders}</div>
              </div>
              <div className="metric">
                <div className="small muted">{t('trades_summary_today_pnl')}</div>
                <div className={`mono ${pnlToneClass(summary.todayPnl)}`}>
                  {pnlText(summary.todayPnl)}
                </div>
              </div>
              <div className="metric">
                <div className="small muted">{t('trades_summary_total_pnl')}</div>
                <div className={`mono ${pnlToneClass(summary.totalPnl)}`}>
                  {pnlText(summary.totalPnl)}
                </div>
                <div className="metric-context">
                  {fillTemplate(t('trades_summary_pnl_breakdown'), {
                    realized: pnlText(summary.realizedPnl),
                    unrealized: pnlText(summary.unrealizedPnl),
                    fees: pnlText(summary.fees),
                  })}
                </div>
              </div>
              <div className="metric">
                <div className="small muted">{t('trades_summary_win_rate')}</div>
                <div className="mono">
                  {tradeWinRateText(summary.winCount, summary.closedTrades)}
                </div>
                <div className="metric-context">
                  {fillTemplate(t('trades_summary_win_rate_context'), {
                    closed: summary.closedTrades,
                    wins: summary.winCount,
                  })}
                </div>
              </div>
            </div>
          ) : null}

          {/* 深链 ?task= → 明细视图；否则列表 */}
          {taskParam ? (
            <TradeDetail
              publicId={taskParam}
              refreshToken={detailRefreshToken}
              onBack={backFromDetail}
              onToggleTask={onToggleTask}
              toggleBusyId={toggleBusyId}
            />
          ) : (
            <>
              <div className={`trade-filters${filtersOpen ? '' : ' is-collapsed'}`}>
                <button
                  type="button"
                  className="trade-filters-toggle"
                  aria-expanded={filtersOpen}
                  onClick={() => setFiltersOpen((v) => !v)}
                >
                  <span>
                    {filtersOpen ? t('trades_filters_hide') : t('trades_filters_toggle')}
                    {hasFilters ? ` · ${t('trades_filters_active')}` : ''}
                  </span>
                  <span aria-hidden="true">{filtersOpen ? '▴' : '▾'}</span>
                </button>
                <div className="trade-toolbar trade-filter-grid">
                  <label className="trade-filter-field trade-filter-search">
                    <span className="trade-filter-label">
                      {t('trades_filter_search_placeholder')}
                    </span>
                    <input
                      className="input"
                      value={qInput}
                      placeholder={t('trades_filter_search_placeholder')}
                      aria-label={t('trades_filter_search_placeholder')}
                      onChange={(e) => onQInput(e.target.value)}
                    />
                  </label>
                  <label className="trade-filter-field">
                    <span className="trade-filter-label">{t('trades_filter_status')}</span>
                    <select
                      className="select"
                      value={filters.status}
                      aria-label={t('trades_filter_status')}
                      onChange={(e) => patchFilters({ status: e.target.value as TradeFilters['status'] })}
                    >
                      <option value="">{t('trades_filter_all')}</option>
                      {TRADE_STATUS_FILTER_OPTIONS.filter((s) => s !== '').map((s) => (
                        <option key={s} value={s}>
                          {enumLabel(TRADE_STATUS_LABELS, s, lang)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="trade-filter-field">
                    <span className="trade-filter-label">{t('trades_filter_account')}</span>
                    <select
                      className="select"
                      value={filters.accountPublicId}
                      aria-label={t('trades_filter_account')}
                      onChange={(e) => patchFilters({ accountPublicId: e.target.value })}
                    >
                      <option value="">{t('trades_filter_all')}</option>
                      {accounts.map((a) => (
                        <option key={a.publicId} value={a.publicId}>
                          {a.name?.trim() || a.publicId.slice(0, 8)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="trade-filter-field">
                    <span className="trade-filter-label">{t('trades_filter_strategy')}</span>
                    <select
                      className="select"
                      value={filters.strategyPublicId}
                      aria-label={t('trades_filter_strategy')}
                      onChange={(e) => patchFilters({ strategyPublicId: e.target.value })}
                    >
                      <option value="">{t('trades_filter_all')}</option>
                      {ownStrategies.map((s) => (
                        <option key={s.publicId} value={s.publicId}>
                          {s.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="trade-filter-field">
                    <span className="trade-filter-label">{t('trades_filter_interval')}</span>
                    <select
                      className="select"
                      value={filters.interval}
                      aria-label={t('trades_filter_interval')}
                      onChange={(e) => patchFilters({ interval: e.target.value })}
                    >
                      <option value="">{t('trades_filter_all')}</option>
                      {TRADE_INTERVALS.map((iv) => (
                        <option key={iv} value={iv}>
                          {iv}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="trade-filter-field">
                    <span className="trade-filter-label">{t('trades_filter_mode')}</span>
                    <select
                      className="select"
                      value={filters.mode}
                      aria-label={t('trades_filter_mode')}
                      onChange={(e) => patchFilters({ mode: e.target.value as TradeFilters['mode'] })}
                    >
                      <option value="">{t('trades_filter_all')}</option>
                      {MODE_OPTIONS.filter((m) => m !== '').map((m) => (
                        <option key={m} value={m}>
                          {enumLabel(EXEC_ENV_LABELS, m, lang)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="trade-filter-field">
                    <span className="trade-filter-label">{t('trades_filter_origin')}</span>
                    <select
                      className="select"
                      value={filters.origin}
                      aria-label={t('trades_filter_origin')}
                      onChange={(e) => patchFilters({ origin: e.target.value as TradeFilters['origin'] })}
                    >
                      <option value="">{t('trades_filter_all')}</option>
                      {ORIGIN_OPTIONS.filter((o) => o !== '').map((o) => (
                        <option key={o} value={o}>
                          {enumLabel(TRADE_ORIGIN_LABELS, o, lang)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="trade-filter-field">
                    <span className="trade-filter-label">{t('trades_filter_from')}</span>
                    <input
                      type="date"
                      className="input trade-date-input"
                      value={filters.from}
                      max={filters.to || undefined}
                      aria-label={t('trades_filter_from')}
                      onChange={(e) => patchFilters({ from: e.target.value })}
                    />
                  </label>
                  <label className="trade-filter-field">
                    <span className="trade-filter-label">{t('trades_filter_to')}</span>
                    <input
                      type="date"
                      className="input trade-date-input"
                      value={filters.to}
                      min={filters.from || undefined}
                      aria-label={t('trades_filter_to')}
                      onChange={(e) => patchFilters({ to: e.target.value })}
                    />
                  </label>
                  <label className="trade-filter-field">
                    <span className="trade-filter-label">{t('trades_filter_instrument')}</span>
                    <input
                      className="input"
                      value={filters.instrumentId}
                      placeholder={t('trades_filter_instrument_placeholder')}
                      aria-label={t('trades_filter_instrument')}
                      onChange={(e) => patchFilters({ instrumentId: e.target.value })}
                    />
                  </label>
                  <label className="trade-filter-field">
                    <span className="trade-filter-label">{t('trades_filter_sort')}</span>
                    <select
                      className="select"
                      value={filters.sort ? `${filters.sort}:${filters.dir}` : ''}
                      aria-label={t('trades_filter_sort')}
                      onChange={(e) => onSortChange(e.target.value)}
                    >
                      {SORT_OPTIONS.map((option) => (
                        <option key={option.value || 'created'} value={option.value}>
                          {t(option.labelKey)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="trade-filter-field">
                    <span className="trade-filter-label">{t('trades_filter_archived')}</span>
                    <select
                      className="select"
                      value={filters.archived}
                      aria-label={t('trades_filter_archived')}
                      onChange={(e) => patchFilters({ archived: e.target.value as TradeFilters['archived'] })}
                    >
                      <option value="false">{t('trades_archived_no')}</option>
                      <option value="true">{t('trades_archived_yes')}</option>
                      <option value="all">{t('trades_archived_all')}</option>
                    </select>
                  </label>
                  {hasFilters ? (
                    <div className="trade-filter-actions">
                      <button type="button" className="btn btn-sm btn-ghost" onClick={clearFilters}>
                        {t('trades_clear_filters')}
                      </button>
                    </div>
                  ) : null}
                </div>
              </div>

              {listLoading ? <p className="muted">{t('trades_loading')}</p> : null}
              {!listLoading && listError ? (
                <p className="field-error" role="alert">
                  {apiErrorText(listError, lang)}
                </p>
              ) : null}
              {!listLoading && !listError && list && list.items.length === 0 ? (
                <div className="placeholder-panel" style={{ marginTop: 16 }}>
                  <p className="small muted" style={{ marginTop: 0 }}>
                    {t('trades_empty')}
                    {hasFilters ? '，可清除筛选后重试。' : '。'}
                  </p>
                  <div className="toolbar-group">
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => setCreateOpen(true)}
                    >
                      {t('trades_create_btn')}
                    </button>
                    {hasFilters ? (
                      <button type="button" className="btn" onClick={clearFilters}>
                        {t('trades_clear_filters')}
                      </button>
                    ) : null}
                  </div>
                </div>
              ) : null}

              {!listLoading && list && list.items.length > 0 ? (
                <div className="table-wrap">
                  <table className="data-table responsive-cards trades-table">
                    <thead>
                      <tr>
                        <th>{t('trades_col_name')}</th>
                        <th>{t('trades_col_strategy')}</th>
                        <th>{t('trades_col_instrument')}</th>
                        <th>{t('trades_col_interval')}</th>
                        <th>{t('trades_col_account')}</th>
                        <th>{t('trades_col_amount')}</th>
                        <th>{t('trades_col_status')}</th>
                        <th>{t('trades_col_last_signal')}</th>
                        <th>{t('trades_col_pnl')}</th>
                        <th>{t('trades_col_win_rate')}</th>
                        <th>{t('trades_col_created')}</th>
                        <th>{t('trades_col_actions')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {list.items.map((task) => (
                        <tr
                          key={task.publicId}
                          className="trade-row-clickable"
                          onClick={() => openDetail(task)}
                        >
                          <td data-label={t('trades_col_name')}>
                            <span className="trade-name-cell">
                              <span className="trade-name-text">
                                {task.name || task.publicId.slice(0, 8)}
                              </span>
                              {task.origin === 'IMPORTED' ? (
                                <span className="badge badge-warn">
                                  {enumLabel(TRADE_ORIGIN_LABELS, 'IMPORTED', lang)}
                                </span>
                              ) : null}
                            </span>
                          </td>
                          <td data-label={t('trades_col_strategy')}>{task.strategyName ?? '—'}</td>
                          <td data-label={t('trades_col_instrument')} className="mono small">
                            {task.instrumentId}
                          </td>
                          <td data-label={t('trades_col_interval')}>
                            <span className="trade-interval-cell">
                              <span>{intervalWithTier(task.interval, lang)}</span>
                              {usesAutoHtf(task.strategyName) ? (
                                <span className="trade-htf-sub">
                                  {fillTemplate(t('trades_htf_short'), {
                                    htf: htfIntervalFor(task.interval),
                                  })}
                                </span>
                              ) : null}
                            </span>
                          </td>
                          <td data-label={t('trades_col_account')}>
                            <span className="trade-account-badges">
                              <span>{task.accountName ?? '—'}</span>
                              {task.accountCategory ? (
                                <span className="badge">
                                  {enumLabel(ACCOUNT_CATEGORY_LABELS, task.accountCategory, lang)}
                                </span>
                              ) : null}
                              <span className={`badge${task.accountMode === 'LIVE' ? ' badge-warn' : ''}`}>
                                {enumLabel(
                                  EXEC_ENV_LABELS,
                                  task.accountMode === 'LIVE' ? 'LIVE' : 'PAPER',
                                  lang,
                                )}
                              </span>
                            </span>
                          </td>
                          <td data-label={t('trades_col_amount')} className="mono small">
                            {tradeAmountDisplay(
                              task.usedAmount,
                              task.allocatedAmount,
                              task.sharedBucket,
                              t('trades_bucket_shared_tag'),
                              t('trades_no_bucket'),
                              task.amount,
                            )}
                            {task.sharedBucket ? (
                              <span
                                className="badge"
                                title={t('trades_bucket_shared')}
                                aria-label={t('trades_bucket_shared')}
                                style={{ marginLeft: 6 }}
                              >
                                {t('trades_bucket_shared_tag')}
                              </span>
                            ) : null}
                          </td>
                          <td data-label={t('trades_col_status')}>
                            <TradeStatusBadge task={task} withShadowNote />
                            <TradeExecutionBadge
                              task={task}
                              realSubmitArmed={
                                typeof task.realSubmitArmed === 'boolean'
                                  ? task.realSubmitArmed
                                  : armedByTask[task.publicId]
                              }
                            />
                          </td>
                          <td data-label={t('trades_col_last_signal')}>
                            {formatLocaleDateTime(task.lastSignalAt, lang)}
                          </td>
                          <td data-label={t('trades_col_pnl')} className="mono small">
                            {grossPnlText(task.realizedPnl, task.unrealizedPnl)}
                          </td>
                          <td data-label={t('trades_col_win_rate')} className="mono small">
                            {tradeWinRateText(task.winCount, task.closedTrades)}
                          </td>
                          <td data-label={t('trades_col_created')}>
                            {formatLocaleDateTime(task.createdAt, lang)}
                          </td>
                          <td data-label="" className="card-actions" onClick={(e) => e.stopPropagation()}>
                            <div className="trade-row-actions">
                              <button
                              type="button"
                              className={`trade-switch${task.enabled ? ' is-on' : ''}`}
                              data-testid={`trade-switch-${task.publicId}`}
                              disabled={toggleBusyId === task.publicId}
                              onClick={() => onToggleTask(task)}
                            >
                              <span className="trade-switch-knob" />
                              {toggleBusyId === task.publicId
                                ? t('trades_switch_busy')
                                : switchLabelOf(task)}
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              onClick={() => openDetail(task)}
                            >
                              {t('trades_action_detail')}
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              onClick={() => setEditTask(task)}
                            >
                              {t('trades_action_edit')}
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              aria-haspopup="menu"
                              aria-expanded={moreMenu?.task.publicId === task.publicId}
                              onClick={(e) => {
                                e.stopPropagation();
                                openMoreMenu(task, e.currentTarget);
                              }}
                            >
                              {t('trades_action_more')}
                            </button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}

              {list && list.total > 0 ? (
                <div className="trade-tab-pager">
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    disabled={page <= 0}
                    onClick={() => setPageParam(Math.max(0, page - 1))}
                  >
                    {t('trades_page_prev')}
                  </button>
                  <span>
                    {fillTemplate(t('trades_page_of'), {
                      page: page + 1,
                      pages: totalPages,
                    })}
                  </span>
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    disabled={page + 1 >= totalPages}
                    onClick={() => setPageParam(page + 1)}
                  >
                    {t('trades_page_next')}
                  </button>
                  <label className="check-label" style={{ marginLeft: 8 }}>
                    {t('trades_page_size_label')}
                    <select
                      className="select"
                      value={size}
                      onChange={(e) => setSizeParam(Number(e.target.value))}
                    >
                      {TRADE_PAGE_SIZES.map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              ) : null}
            </>
          )}
        </div>
      </section>

      {/* 新建 / 编辑共用弹窗 */}
      {createOpen ? (
        <TradeCreateModal
          options={options ?? { intervals: [], defaultMaxAutoOrdersPerDay: 3, liveTradingReady: false }}
          accounts={accounts}
          strategies={strategies}
          defaultAccountPublicId={filters.accountPublicId}
          defaultStrategyPublicId={prefillStrategyId}
          defaultInstrumentId={prefillInstrumentId}
          defaultInterval={prefillInterval}
          defaultAmount={prefillAmount}
          onClose={closeCreate}
          onSaved={(_view, created) => {
            closeCreate();
            setNotice(created ? t('trades_created_ok') : t('trades_saved_ok'));
            refreshAll();
          }}
        />
      ) : null}
      {editTask ? (
        <TradeCreateModal
          options={options ?? { intervals: [], defaultMaxAutoOrdersPerDay: 3, liveTradingReady: false }}
          accounts={accounts}
          strategies={strategies}
          task={editTask}
          onClose={() => setEditTask(null)}
          onSaved={() => {
            setEditTask(null);
            setNotice(t('trades_saved_ok'));
            refreshAll();
          }}
        />
      ) : null}

      {/* 实盘开启确认 / 校验失败弹窗 */}
      {enableConfirmTask ? (
        <TradeEnableDialog
          task={enableConfirmTask}
          failures={null}
          onClose={() => setEnableConfirmTask(null)}
          onConfirm={(ack) => void runEnable(enableConfirmTask, ack)}
          onOpenEdit={(task) => {
            setEnableConfirmTask(null);
            setEditTask(task);
          }}
        />
      ) : null}
      {enableFailureState ? (
        <TradeEnableDialog
          task={enableFailureState.task}
          failures={enableFailureState.failures}
          onClose={() => setEnableFailureState(null)}
          onConfirm={() => undefined}
          onOpenEdit={(task) => {
            setEnableFailureState(null);
            setEditTask(task);
          }}
        />
      ) : null}

      {/* 关闭确认（与账户页「关联交易」共用组件）：文案写明「已有持仓保留，未成交挂单会被撤销」 */}
      {disableTask ? (
        <TradeDisableDialog
          task={disableTask}
          pending={toggleBusyId === disableTask.publicId}
          onClose={() => setDisableTask(null)}
          onConfirm={(task, closePositions) => void runDisable(task, closePositions)}
        />
      ) : null}

      {/* 删除确认：默认不勾「同时释放资金额度」 */}
      {copyTask ? (
        <TradeCopyDialog
          task={copyTask}
          onClose={() => setCopyTask(null)}
          onCopied={(count) => {
            setNotice(fillTemplate(t('trades_copy_ok'), { count: String(count) }));
            refreshAll();
          }}
        />
      ) : null}
      {deleteTarget ? (
        <TradeDeleteDialog
          task={deleteTarget}
          onClose={() => setDeleteTarget(null)}
          onDeleted={() => {
            setDeleteTarget(null);
            setNotice(t('trades_delete_ok'));
            refreshAll();
          }}
          onError={(err) => setActionError(apiErrorText(err, lang))}
        />
      ) : null}

      {/* 批量恢复（Q-7） */}
      {resumeOpen ? (
        <ResumeModal
          accounts={accounts}
          onClose={() => setResumeOpen(false)}
          onDone={() => refreshAll()}
        />
      ) : null}

      {/* 行操作「更多」浮层：fixed 渲染避免被表格/卡片 overflow 裁剪 */}
      {moreMenu ? (
        <>
          <div className="trade-more-backdrop" onClick={() => setMoreMenu(null)} />
          <div
            className="trade-more-menu trade-more-menu--floating"
            role="menu"
            style={{ top: moreMenu.top, left: moreMenu.left }}
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              role="menuitem"
              className="btn btn-ghost btn-sm"
              onClick={() => {
                const task = moreMenu.task;
                setMoreMenu(null);
                setCopyTask(task);
              }}
            >
              {t('trades_action_copy')}
            </button>
            {!moreMenu.task.enabled ? (
              <>
                <button
                  type="button"
                  role="menuitem"
                  className="btn btn-ghost btn-sm"
                  onClick={() => {
                    const task = moreMenu.task;
                    setMoreMenu(null);
                    void runArchive(task);
                  }}
                >
                  {t('trades_action_archive')}
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="btn btn-ghost btn-sm"
                  onClick={() => {
                    const task = moreMenu.task;
                    setMoreMenu(null);
                    setDeleteTarget(task);
                  }}
                >
                  {t('trades_action_delete')}
                </button>
              </>
            ) : (
              <p className="small muted trade-more-hint">{t('trades_more_close_first')}</p>
            )}
            {moreMenu.task.archived ? (
              <button
                type="button"
                role="menuitem"
                className="btn btn-ghost btn-sm"
                onClick={() => {
                  const task = moreMenu.task;
                  setMoreMenu(null);
                  void runUnarchive(task);
                }}
              >
                {t('trades_action_unarchive')}
              </button>
            ) : null}
          </div>
        </>
      ) : null}
    </AppShell>
  );
}

// —— 删除确认弹窗（页内局部组件） ——

function TradeDeleteDialog({
  task,
  onClose,
  onDeleted,
  onError,
}: {
  task: TradeTaskView;
  onClose: () => void;
  onDeleted: () => void;
  onError: (err: unknown) => void;
}) {
  const { lang, t } = useI18n();
  const [releaseAllocation, setReleaseAllocation] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    setPending(true);
    setError(null);
    try {
      await deleteTradeTask(task.publicId, releaseAllocation);
      onDeleted();
    } catch (err) {
      setError(apiErrorText(err, lang));
      onError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="modal-backdrop is-open" role="presentation" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-labelledby="trade-delete-title"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="trade-delete-title">{t('trades_delete_title')}</h2>
        <p className="small" style={{ fontWeight: 600 }}>
          {fillTemplate(t('trades_delete_body'), {
            name: task.name || task.publicId.slice(0, 8),
          })}
        </p>
        <label className="check-label" style={{ marginTop: 12 }}>
          <input
            type="checkbox"
            checked={releaseAllocation}
            data-testid="trade-delete-release"
            onChange={(e) => setReleaseAllocation(e.target.checked)}
          />
          {t('trades_delete_release_allocation')}
        </label>
        {error ? (
          <p className="field-error" role="alert">
            {error}
          </p>
        ) : null}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={pending}>
            {t('cancel')}
          </button>
          <button
            type="button"
            className="btn btn-danger"
            disabled={pending}
            onClick={() => void submit()}
          >
            {pending ? t('trades_submitting') : t('trades_action_delete')}
          </button>
        </div>
      </div>
    </div>
  );
}

// —— 批量恢复弹窗（Q-7：账户必填，原因固定 ACCOUNT_FROZEN） ——

function ResumeModal({
  accounts,
  onClose,
  onDone,
}: {
  accounts: AccountSummary[];
  onClose: () => void;
  onDone: () => void;
}) {
  const { lang, t } = useI18n();
  const [accountId, setAccountId] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ResumeByReasonResponse | null>(null);

  async function submit() {
    if (!accountId) {
      setError(t('trades_required_account'));
      return;
    }
    setPending(true);
    setError(null);
    try {
      const res = await resumeTradeTasksByReason({
        accountPublicId: accountId,
        reason: 'ACCOUNT_FROZEN',
      });
      setResult(res);
      onDone();
    } catch (err) {
      setError(apiErrorText(err, lang));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="modal-backdrop is-open" role="presentation" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-labelledby="trade-resume-title"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="trade-resume-title">{t('trades_resume_title')}</h2>
        <p className="small muted">{t('trades_resume_body')}</p>
        {result ? (
          <div data-testid="resume-result">
            <p className="small success" role="status">
              {fillTemplate(t('trades_resume_result'), {
                resumed: result.resumed,
                failed: result.failed.length,
              })}
            </p>
            {result.failed.length > 0 ? (
              <div className="trade-failures">
                <span className="small muted">{t('trades_resume_failed_items')}</span>
                {result.failed.map((item) => (
                  <div className="trade-failure-item" key={item.publicId}>
                    <span className="mono small">{item.publicId.slice(0, 8)}</span>
                    {item.failures.map((failure, index) => (
                      <span className="small" key={`${failure.code}-${index}`}>
                        {failure.messageZh || failure.code}
                        {failure.hintZh ? ` · ${failure.hintZh}` : ''}
                      </span>
                    ))}
                  </div>
                ))}
              </div>
            ) : null}
            <div className="modal-actions">
              <button type="button" className="btn" onClick={onClose}>
                {t('confirm')}
              </button>
            </div>
          </div>
        ) : (
          <>
            <div className="field" style={{ marginTop: 12 }}>
              <label htmlFor="trade-resume-account">{t('trades_resume_account_label')}</label>
              <select
                id="trade-resume-account"
                className="select"
                value={accountId}
                onChange={(e) => setAccountId(e.target.value)}
                required
              >
                <option value="">{t('trades_account_placeholder')}</option>
                {accounts.map((a) => (
                  <option key={a.publicId} value={a.publicId}>
                    {a.name?.trim() || a.publicId.slice(0, 8)}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="trade-resume-reason">{t('trades_resume_reason_label')}</label>
              <input id="trade-resume-reason" className="input" value={t('trades_resume_reason_value')} readOnly />
            </div>
            {error ? (
              <p className="field-error" role="alert">
                {error}
              </p>
            ) : null}
            <div className="modal-actions">
              <button type="button" className="btn" onClick={onClose} disabled={pending}>
                {t('cancel')}
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={pending || !accountId}
                onClick={() => void submit()}
              >
                {pending ? t('trades_submitting') : t('trades_resume_submit')}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
