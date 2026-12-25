import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiErrorText } from '../../../shared/http/errors';
import {
  ACCOUNT_CATEGORY_LABELS,
  CONNECTION_STATUS_LABELS,
  enumLabel,
  EXEC_ENV_LABELS,
  formatLocaleDateTime,
  NETWORK_LABELS,
  ORDER_DIRECTION_LABELS,
  ORDER_REJECT_REASON_LABELS,
  ORDER_STATUS_LABELS,
  ORDER_TYPE_LABELS,
  PLAN_STATUS_LABELS,
  POSITION_SIDE_LABELS,
  SIDE_LABELS,
  TRADE_LOG_EVENT_LABELS,
  TRADE_LOG_LEVEL_LABELS,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { formatAmount, formatPnl, formatPrice, formatQty, positionRowKey, toNumber } from '../../paper/positionMath';
import { hasPositionOwnershipInfo, positionOwnerLabel } from '../../paper/positionOwnership';
import {
  SHADOW_CLOSE_REASON_LABELS,
  SHADOW_SIDE_LABELS,
  SHADOW_STATUS_LABELS,
  shadowReasonLabel,
} from '../../position/shadowLabels';
import { TradeExecutionBadge } from './TradeExecutionBadge';
import { TradeStatusBadge } from './TradeStatusBadge';
import {
  createTradeBacktest,
  exportTradeCsv,
  fetchRealExecutionEligibility,
  fetchSubmitIntents,
  fetchTradeDiagnosis,
  fetchTradeDetailPage,
  fetchTradeTask,
} from '../api';
import {
  connectionStatusReasonLabel,
  executionChannelOf,
  submitIntentStateLabel,
  submitIntentStateTone,
} from '../executionFormat';
import {
  fillTemplate,
  intervalWithTier,
  netPnlText,
  pnlText,
  profitFactorText,
  tradeAmountDisplay,
  tradeWinRateText,
} from '../tradeFormat';
import { htfIntervalFor, usesAutoHtf } from '../tradeTimeframe';
import type {
  RealExecutionEligibility,
  SubmitIntent,
  TradeDetailTab,
  TradeDiagnosis,
  TradeFillItem,
  TradeLogItem,
  TradeOrderItem,
  TradePlanItem,
  TradePositionItem,
  TradeShadowItem,
  TradeSignalItem,
  TradeTaskView,
} from '../types';
import '../trades.css';

type Props = {
  publicId: string;
  /** 页面级开关成功后 +1，触发明细重新拉取头部统计。 */
  refreshToken: number;
  onBack: () => void;
  /** 开关复用页面级流程（模拟直接调用；实盘先弹确认）。 */
  onToggleTask: (task: TradeTaskView) => void;
  /** 页面级开关请求进行中（避免重复点击）。 */
  toggleBusyId: string | null;
};

type TabPageState = {
  items: unknown[];
  total: number;
  page: number;
  size: number;
  error: boolean;
};

const TAB_PAGE_SIZE = 20;

const TABS: { key: TradeDetailTab; labelKey: 'trades_tab_signals' | 'trades_tab_plans' | 'trades_tab_orders' | 'trades_tab_fills' | 'trades_tab_positions' | 'trades_tab_shadow_orders' | 'trades_tab_logs'; liveOnly?: boolean }[] = [
  { key: 'signals', labelKey: 'trades_tab_signals' },
  { key: 'plans', labelKey: 'trades_tab_plans' },
  { key: 'orders', labelKey: 'trades_tab_orders' },
  { key: 'fills', labelKey: 'trades_tab_fills' },
  { key: 'positions', labelKey: 'trades_tab_positions' },
  { key: 'shadow-orders', labelKey: 'trades_tab_shadow_orders', liveOnly: true },
  { key: 'logs', labelKey: 'trades_tab_logs' },
];

function shortId(id: string | null | undefined): string {
  if (!id) return '—';
  return id.length > 8 ? id.slice(0, 8) : id;
}

/** BigDecimal 序列化成的 number / 字符串 → 百分比文本（正数带 + 号）。 */
function pctText(raw: string | number | null | undefined): string {
  if (raw == null || raw === '') return '—';
  const n = typeof raw === 'number' ? raw : Number(raw);
  if (!Number.isFinite(n)) return '—';
  return `${n > 0 ? '+' : ''}${n}%`;
}

/**
 * 交易明细（需求 §5.8）：头部五要素 + 状态 + 开关；已实现 / 浮动 / 手续费 / 净盈亏 /
 * 胜率 / 订单数汇总；信号、计划、订单、成交、持仓、影子订单（仅实盘账户）、运行日志
 * 七个页签——首次切到才加载，分页 20，每页签有刷新按钮。
 */
export function TradeDetail({ publicId, refreshToken, onBack, onToggleTask, toggleBusyId }: Props) {
  const { lang, t } = useI18n();
  const navigate = useNavigate();
  const [view, setView] = useState<TradeTaskView | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [diagnosis, setDiagnosis] = useState<TradeDiagnosis | null>(null);
  const [diagnosisToken, setDiagnosisToken] = useState(0);
  const [backtestBusy, setBacktestBusy] = useState(false);
  const [backtestError, setBacktestError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [eligibility, setEligibility] = useState<RealExecutionEligibility | null>(null);
  const [intents, setIntents] = useState<SubmitIntent[] | null>(null);
  const [intentsError, setIntentsError] = useState(false);
  const [intentsToken, setIntentsToken] = useState(0);

  const [activeTab, setActiveTab] = useState<TradeDetailTab>('signals');
  const [tabPage, setTabPage] = useState(0);
  // 页签数据缓存：key = refreshToken:tab:page；刷新按钮删掉当前页的缓存触发重拉
  const [tabCache, setTabCache] = useState<Record<string, TabPageState>>({});
  const cacheKey = `${refreshToken}:${activeTab}:${tabPage}`;

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    fetchTradeTask(publicId)
      .then((data) => {
        if (!cancelled) setView(data);
      })
      .catch((err) => {
        if (!cancelled) setError(err);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [publicId, refreshToken]);

  // 运行诊断：旧后端没有该接口（404/405）时静默隐藏，不影响明细其它部分。
  useEffect(() => {
    let cancelled = false;
    fetchTradeDiagnosis(publicId)
      .then((data) => {
        if (!cancelled) setDiagnosis(data);
      })
      .catch(() => {
        if (!cancelled) setDiagnosis(null);
      });
    return () => {
      cancelled = true;
    };
  }, [publicId, refreshToken, diagnosisToken]);

  // 真实执行资格：REAL 交易补取 realSubmitArmed（视图未带时）用于未武装提示
  const viewPublicId = view?.publicId ?? null;
  const viewExecutionChannel = view?.executionChannel ?? null;
  useEffect(() => {
    if (!viewPublicId || viewExecutionChannel !== 'REAL') {
      setEligibility(null);
      return;
    }
    let cancelled = false;
    fetchRealExecutionEligibility({ tradeTaskPublicId: viewPublicId })
      .then((res) => {
        if (!cancelled) setEligibility(res);
      })
      .catch(() => {
        if (!cancelled) setEligibility(null);
      });
    return () => {
      cancelled = true;
    };
  }, [viewPublicId, viewExecutionChannel, refreshToken]);

  // 真实执行订单（提交意图）：客户单号 / 交易所单号 / 张数 / 均价 / 手续费 / 状态
  useEffect(() => {
    let cancelled = false;
    setIntentsError(false);
    fetchSubmitIntents(publicId)
      .then((items) => {
        if (!cancelled) setIntents(items);
      })
      .catch(() => {
        if (!cancelled) {
          setIntents([]);
          setIntentsError(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [publicId, refreshToken, intentsToken]);

  useEffect(() => {
    if (tabCache[cacheKey]) return;
    let cancelled = false;
    fetchTradeDetailPage<unknown>(publicId, activeTab, tabPage, TAB_PAGE_SIZE)
      .then((res) => {
        if (cancelled) return;
        setTabCache((prev) => ({
          ...prev,
          [cacheKey]: { items: res.items, total: res.total, page: res.page, size: res.size, error: false },
        }));
      })
      .catch(() => {
        if (cancelled) return;
        setTabCache((prev) => ({
          ...prev,
          [cacheKey]: { items: [], total: 0, page: tabPage, size: TAB_PAGE_SIZE, error: true },
        }));
      });
    return () => {
      cancelled = true;
    };
  }, [cacheKey, tabCache, publicId, activeTab, tabPage]);

  function refreshTab() {
    setTabCache((prev) => {
      const next = { ...prev };
      delete next[cacheKey];
      return next;
    });
  }

  function pickTab(tab: TradeDetailTab) {
    setActiveTab(tab);
    setTabPage(0);
  }

  /** 用当前交易参数创建回测，成功后跳到策略详情的「回测」页签查看进度。 */
  async function runBacktest() {
    if (!view?.strategyPublicId || backtestBusy) return;
    setBacktestBusy(true);
    setBacktestError(null);
    try {
      await createTradeBacktest(view.publicId);
      navigate(
        `/strategies?id=${encodeURIComponent(view.strategyPublicId)}&tab=backtest`,
      );
    } catch (err) {
      setBacktestError(apiErrorText(err, lang));
    } finally {
      setBacktestBusy(false);
    }
  }

  /** 导出当前页签的 CSV（订单 / 成交 / 运行日志）。 */
  async function runExport(type: 'orders' | 'fills' | 'logs') {
    if (!view || exporting) return;
    setExporting(true);
    setExportError(null);
    try {
      const blob = await exportTradeCsv(view.publicId, type);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `trade-${view.publicId.slice(0, 8)}-${type}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(apiErrorText(err, lang));
    } finally {
      setExporting(false);
    }
  }

  const visibleTabs = useMemo(
    () => TABS.filter((tab) => !tab.liveOnly || view?.accountMode === 'LIVE'),
    [view],
  );
  const current = tabCache[cacheKey];
  const totalPages = current && current.size > 0 ? Math.max(1, Math.ceil(current.total / current.size)) : 1;
  const exportType =
    activeTab === 'orders' || activeTab === 'fills' || activeTab === 'logs'
      ? activeTab
      : null;

  if (loading) {
    return (
      <section className="panel" data-testid="trade-detail">
        <div className="panel-head">
          <h2 className="panel-title">{t('trades_detail_title')}</h2>
        </div>
        <div className="panel-body">
          <p className="muted">{t('trades_loading')}</p>
        </div>
      </section>
    );
  }

  if (error || !view) {
    return (
      <section className="panel" data-testid="trade-detail">
        <div className="panel-head">
          <h2 className="panel-title">{t('trades_detail_title')}</h2>
        </div>
        <div className="panel-body">
          <p className="field-error" role="alert">
            {error
              ? apiErrorText(error, lang)
              : t('trades_detail_not_found')}
          </p>
          <button type="button" className="btn btn-sm" onClick={onBack}>
            {t('trades_detail_back')}
          </button>
        </div>
      </section>
    );
  }

  const switchLabel =
    view.status === 'PAUSED' && view.enabled
      ? t('trades_switch_resume')
      : view.enabled
        ? t('trades_switch_disable')
        : t('trades_switch_enable');
  const recentFlow = diagnosis?.recentFlow ?? null;
  const effectiveRealSubmitArmed =
    typeof view.realSubmitArmed === 'boolean'
      ? view.realSubmitArmed
      : eligibility?.realSubmitArmed;
  const executionConnection = view.executionConnection ?? eligibility?.connection ?? null;

  return (
    <section className="panel" data-testid="trade-detail">
      <div className="panel-head">
        <div>
          <h2 className="panel-title">{view.name || shortId(view.publicId)}</h2>
          <div className="trade-detail-head" style={{ marginTop: 8 }}>
            <TradeStatusBadge task={view} withShadowNote />
            <TradeExecutionBadge task={view} realSubmitArmed={effectiveRealSubmitArmed} />
            <dl className="trade-detail-elements">
              <div>
                <dt>{t('trades_field_account')}</dt>
                <dd>
                  {view.accountName ?? '—'}{' '}
                  <span className="trade-account-badges">
                    {view.accountCategory ? (
                      <span className="badge">
                        {enumLabel(ACCOUNT_CATEGORY_LABELS, view.accountCategory, lang)}
                      </span>
                    ) : null}
                    <span className={`badge${view.accountMode === 'LIVE' ? ' badge-warn' : ''}`}>
                      {enumLabel(EXEC_ENV_LABELS, view.accountMode === 'LIVE' ? 'LIVE' : 'PAPER', lang)}
                    </span>
                  </span>
                </dd>
              </div>
              <div>
                <dt>{t('trades_filter_strategy')}</dt>
                <dd>{view.strategyName ?? '—'}</dd>
              </div>
              <div>
                <dt>{t('trades_filter_instrument')}</dt>
                <dd className="mono">{view.instrumentId}</dd>
              </div>
              <div>
                <dt>{t('trades_field_interval')}</dt>
                <dd>
                  {intervalWithTier(view.interval, lang)}
                  {usesAutoHtf(view.strategyName) ? (
                    <span className="trade-htf-sub" title={t('trades_htf_auto_note')}>
                      {fillTemplate(t('trades_htf_short'), {
                        htf: htfIntervalFor(view.interval),
                      })}
                    </span>
                  ) : null}
                </dd>
              </div>
              <div>
                <dt>{t('trades_field_amount')}</dt>
                <dd className="mono">
                  {tradeAmountDisplay(
                    view.usedAmount,
                    view.allocatedAmount,
                    view.sharedBucket,
                    t('trades_bucket_shared_tag'),
                    t('trades_no_bucket'),
                    view.amount,
                  )}
                  {view.sharedBucket ? (
                    <span
                      className="badge"
                      title={t('trades_bucket_shared')}
                      aria-label={t('trades_bucket_shared')}
                      style={{ marginLeft: 6 }}
                    >
                      {t('trades_bucket_shared_tag')}
                    </span>
                  ) : null}
                </dd>
              </div>
              {executionChannelOf(view.executionChannel) === 'REAL' ? (
                <div>
                  <dt>{t('trades_detail_execution_connection')}</dt>
                  <dd data-testid="trade-detail-execution-connection">
                    {executionConnection
                      ? `${executionConnection.label?.trim() || executionConnection.publicId} · ${executionConnection.venue} · ${enumLabel(NETWORK_LABELS, executionConnection.network, lang)} · ${enumLabel(CONNECTION_STATUS_LABELS, executionConnection.status, lang)}${executionConnection.statusReason ? ` · ${connectionStatusReasonLabel(executionConnection.statusReason, lang)}` : ''}`
                      : t('trades_real_connection_none')}
                  </dd>
                </div>
              ) : null}
              <div>
                <dt>{t('trades_detail_created')}</dt>
                <dd>{formatLocaleDateTime(view.createdAt, lang)}</dd>
              </div>
              <div>
                <dt>{t('trades_detail_last_signal')}</dt>
                <dd>{formatLocaleDateTime(view.lastSignalAt, lang)}</dd>
              </div>
              {view.scheduledStartAt ? (
                <div>
                  <dt>{t('trades_detail_scheduled_start')}</dt>
                  <dd>{formatLocaleDateTime(view.scheduledStartAt, lang)}</dd>
                </div>
              ) : null}
              {view.expiresAt ? (
                <div>
                  <dt>{t('trades_detail_expires_at')}</dt>
                  <dd>{formatLocaleDateTime(view.expiresAt, lang)}</dd>
                </div>
              ) : null}
            </dl>
          </div>
        </div>
        <div className="panel-head-actions" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <button
            type="button"
            className="btn btn-sm"
            data-testid="trade-backtest-btn"
            disabled={backtestBusy || view.strategyStatus !== 'ACTIVE'}
            title={
              view.strategyStatus !== 'ACTIVE'
                ? t('trades_backtest_disabled_hint')
                : t('trades_backtest_hint')
            }
            onClick={() => void runBacktest()}
          >
            {backtestBusy ? t('trades_loading') : t('trades_backtest_btn')}
          </button>
          <button
            type="button"
            className={`trade-switch${view.enabled ? ' is-on' : ''}`}
            data-testid="trade-detail-switch"
            disabled={toggleBusyId === view.publicId}
            onClick={() => onToggleTask(view)}
          >
            <span className="trade-switch-knob" />
            {toggleBusyId === view.publicId ? t('trades_switch_busy') : switchLabel}
          </button>
          <button type="button" className="btn btn-sm" onClick={onBack}>
            {t('trades_detail_back')}
          </button>
        </div>
      </div>

      {backtestError ? (
        <p className="field-error small" role="alert" style={{ padding: '0 16px' }}>
          {backtestError}
        </p>
      ) : null}

      <div className="panel-body">
        <div className="metric-strip trade-detail-summary" data-testid="trade-detail-summary">
          <div className="metric">
            <div className="small muted">{t('trades_summary_realized')}</div>
            <div className="mono">{formatPnl(toNumber(view.realizedPnl))}</div>
          </div>
          <div className="metric">
            <div className="small muted">{t('trades_summary_unrealized')}</div>
            <div className="mono">{formatPnl(toNumber(view.unrealizedPnl))}</div>
          </div>
          <div className="metric">
            <div className="small muted">{t('trades_summary_fees')}</div>
            <div className="mono">{formatAmount(view.fees) ?? '—'}</div>
          </div>
          <div className="metric">
            <div className="small muted">{t('trades_summary_net')}</div>
            <div className="mono">{netPnlText(view.realizedPnl, view.unrealizedPnl, view.fees)}</div>
          </div>
          <div className="metric">
            <div className="small muted">{t('trades_summary_win_rate')}</div>
            <div className="mono">{tradeWinRateText(view.winCount, view.closedTrades)}</div>
          </div>
          <div className="metric">
            <div className="small muted">{t('trades_summary_orders')}</div>
            <div className="mono">{view.ordersCount}</div>
          </div>
          <div className="metric" title={t('trades_summary_max_drawdown_hint')}>
            <div className="small muted">{t('trades_summary_max_drawdown')}</div>
            <div className="mono">
              {view.closedTrades > 0 ? formatAmount(view.maxDrawdown ?? '0') ?? '0' : '—'}
            </div>
          </div>
          <div className="metric" title={t('trades_summary_blocked_hint')}>
            <div className="small muted">{t('trades_summary_blocked')}</div>
            <div className="mono">{view.blockedCount ?? 0}</div>
          </div>
          <div className="metric" title={t('trades_summary_profit_factor_hint')}>
            <div className="small muted">{t('trades_summary_profit_factor')}</div>
            <div className="mono">{profitFactorText(view.profitFactor)}</div>
          </div>
          <div className="metric" title={t('trades_summary_expectancy_hint')}>
            <div className="small muted">{t('trades_summary_expectancy')}</div>
            <div className="mono">
              {view.closedTrades > 0 ? pnlText(view.expectancy ?? '0') : '—'}
            </div>
          </div>
        </div>

        {diagnosis ? (
          <section
            className={`trade-diagnosis is-${diagnosis.status.toLowerCase()}`}
            data-testid="trade-diagnosis"
          >
            <div className="trade-diagnosis-head">
              <div className="trade-diagnosis-title">
                <strong>{t('trades_diagnosis_title')}</strong>
                <span className={`trade-diagnosis-status is-${diagnosis.status.toLowerCase()}`}>
                  {t(
                    diagnosis.status === 'HEALTHY'
                      ? 'trades_diagnosis_status_healthy'
                      : diagnosis.status === 'BLOCKED'
                        ? 'trades_diagnosis_status_blocked'
                        : 'trades_diagnosis_status_warning',
                  )}
                </span>
              </div>
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                onClick={() => setDiagnosisToken((n) => n + 1)}
              >
                {t('trades_refresh')}
              </button>
            </div>
            <ul className="trade-diagnosis-list">
              {diagnosis.checks.map((check) => {
                const level = check.level.toLowerCase();
                const levelKey =
                  check.level === 'OK'
                    ? 'trades_diagnosis_level_ok'
                    : check.level === 'WARN'
                      ? 'trades_diagnosis_level_warn'
                      : check.level === 'BLOCK'
                        ? 'trades_diagnosis_level_block'
                        : 'trades_diagnosis_level_info';
                return (
                  <li key={check.code} className={`trade-diagnosis-item is-${level}`}>
                    <span className="trade-diagnosis-level">{t(levelKey)}</span>
                    <div>
                      <div>{check.message}</div>
                      {check.hint ? <div className="small muted">{check.hint}</div> : null}
                      {check.at ? (
                        <div className="small muted trade-diagnosis-time">
                          {formatLocaleDateTime(check.at, lang)}
                        </div>
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ul>
            {recentFlow ? (
              <div className="trade-diagnosis-flow">
                <div className="eyebrow">{t('trades_diagnosis_flow_title')}</div>
                <ol className="trade-diagnosis-flow-list">
                  {recentFlow.signal ? (
                    <li>
                      <span className="trade-diagnosis-flow-label">
                        {t('trades_diagnosis_flow_signal')}
                      </span>
                      <div>
                        <div>
                          {recentFlow.signal.id != null ? `#${recentFlow.signal.id} · ` : ''}
                          {recentFlow.signal.side
                            ? enumLabel(SIDE_LABELS, recentFlow.signal.side, lang)
                            : '—'}
                        </div>
                        {recentFlow.signal.barTime || recentFlow.signal.createdAt ? (
                          <div className="small muted">
                            {formatLocaleDateTime(
                              recentFlow.signal.barTime ?? recentFlow.signal.createdAt,
                              lang,
                            )}
                          </div>
                        ) : null}
                      </div>
                    </li>
                  ) : null}
                  {recentFlow.plan ? (
                    <li>
                      <span className="trade-diagnosis-flow-label">
                        {t('trades_diagnosis_flow_plan')}
                      </span>
                      <div>
                        <div>
                          {enumLabel(PLAN_STATUS_LABELS, recentFlow.plan.status, lang)}
                        </div>
                        {recentFlow.plan.executionNote ? (
                          <div className="small muted">{recentFlow.plan.executionNote}</div>
                        ) : null}
                        {recentFlow.plan.createdAt ? (
                          <div className="small muted">
                            {formatLocaleDateTime(recentFlow.plan.createdAt, lang)}
                          </div>
                        ) : null}
                      </div>
                    </li>
                  ) : null}
                  {recentFlow.order ? (
                    <li>
                      <span className="trade-diagnosis-flow-label">
                        {t('trades_diagnosis_flow_order')}
                      </span>
                      <div>
                        <div>
                          {enumLabel(ORDER_STATUS_LABELS, recentFlow.order.status, lang)}
                          {' · '}
                          {enumLabel(SIDE_LABELS, recentFlow.order.side, lang)}{' '}
                          {recentFlow.order.quantity ?? '—'} @ {recentFlow.order.price ?? '—'}
                        </div>
                        {recentFlow.order.rejectReason ? (
                          <div className="small field-error">
                            {enumLabel(
                              ORDER_REJECT_REASON_LABELS,
                              recentFlow.order.rejectReason,
                              lang,
                            )}
                          </div>
                        ) : null}
                        {recentFlow.order.createdAt ? (
                          <div className="small muted">
                            {formatLocaleDateTime(recentFlow.order.createdAt, lang)}
                          </div>
                        ) : null}
                      </div>
                    </li>
                  ) : null}
                  {recentFlow.lastShadow ? (
                    <li>
                      <span className="trade-diagnosis-flow-label">
                        {t('trades_diagnosis_flow_shadow')}
                      </span>
                      <div>
                        <div>
                          {shadowReasonLabel(
                            recentFlow.lastShadow.reason,
                            recentFlow.lastShadow.reasonDetail,
                            lang,
                          )}
                        </div>
                        {recentFlow.lastShadow.reasonDetail ? (
                          <div className="small muted">
                            {recentFlow.lastShadow.reasonDetail}
                          </div>
                        ) : null}
                        {recentFlow.lastShadow.openedAt ? (
                          <div className="small muted">
                            {formatLocaleDateTime(recentFlow.lastShadow.openedAt, lang)}
                          </div>
                        ) : null}
                      </div>
                    </li>
                  ) : null}
                </ol>
              </div>
            ) : null}
          </section>
        ) : null}

        <section className="trade-intents" data-testid="trade-submit-intents">
          <div className="trade-intents-head">
            <div>
              <strong>{t('trades_intents_title')}</strong>
              <p className="small muted" style={{ margin: '2px 0 0' }}>
                {t('trades_intents_sub')}
              </p>
            </div>
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => setIntentsToken((n) => n + 1)}
            >
              {t('trades_refresh')}
            </button>
          </div>
          {intentsError ? (
            <p className="small field-error" role="alert">
              {t('trades_intents_load_failed')}
            </p>
          ) : intents == null ? (
            <p className="small muted">{t('trades_loading')}</p>
          ) : intents.length === 0 ? (
            <p className="small muted">{t('trades_intents_empty')}</p>
          ) : (
            <div className="table-wrap">
              <table className="data-table responsive-cards">
                <thead>
                  <tr>
                    <th>{t('trades_intent_col_client')}</th>
                    <th>{t('trades_intent_col_venue')}</th>
                    <th>{t('trades_intent_col_instrument')}</th>
                    <th>{t('trades_intent_col_side')}</th>
                    <th>{t('trades_intent_col_contracts')}</th>
                    <th>{t('trades_intent_col_avg')}</th>
                    <th>{t('trades_intent_col_fee')}</th>
                    <th>{t('trades_intent_col_state')}</th>
                    <th>{t('trades_intent_col_time')}</th>
                  </tr>
                </thead>
                <tbody>
                  {intents.map((intent, index) => {
                    const tone = submitIntentStateTone(intent.state);
                    return (
                      <tr key={`${intent.clientOrderId}-${index}`}>
                        <td data-label={t('trades_intent_col_client')} className="mono">
                          {intent.clientOrderId}
                        </td>
                        <td data-label={t('trades_intent_col_venue')} className="mono">
                          {intent.venueOrderId || '—'}
                        </td>
                        <td data-label={t('trades_intent_col_instrument')} className="mono">
                          {intent.instId}
                        </td>
                        <td data-label={t('trades_intent_col_side')}>
                          {intent.direction && intent.positionEffect
                            ? enumLabel(
                                ORDER_DIRECTION_LABELS,
                                `${intent.direction}:${intent.positionEffect}`,
                                lang,
                              )
                            : '—'}
                          {intent.orderType ? (
                            <span className="small muted">
                              {' · '}
                              {enumLabel(ORDER_TYPE_LABELS, intent.orderType, lang)}
                            </span>
                          ) : null}
                        </td>
                        <td data-label={t('trades_intent_col_contracts')} className="mono">
                          {formatQty(intent.contracts) ?? intent.contracts}
                          {' / '}
                          {formatQty(intent.filledContracts) ?? intent.filledContracts}
                        </td>
                        <td data-label={t('trades_intent_col_avg')} className="mono">
                          {formatPrice(intent.avgFillPx) ?? '—'}
                        </td>
                        <td data-label={t('trades_intent_col_fee')} className="mono">
                          {intent.feeTotal != null && intent.feeTotal !== ''
                            ? `${formatQty(intent.feeTotal) ?? intent.feeTotal}${intent.feeCcy ? ` ${intent.feeCcy}` : ''}`
                            : '—'}
                        </td>
                        <td data-label={t('trades_intent_col_state')}>
                          <span
                            className={`badge${tone === 'neutral' ? '' : ` badge-${tone}`}`}
                            title={intent.state}
                          >
                            {submitIntentStateLabel(intent.state, lang)}
                          </span>
                          {intent.lastReason ? (
                            <div className="small muted">
                              {enumLabel(ORDER_REJECT_REASON_LABELS, intent.lastReason, lang)}
                            </div>
                          ) : null}
                        </td>
                        <td data-label={t('trades_intent_col_time')}>
                          {formatLocaleDateTime(intent.createdAt, lang)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <div className="trade-tabs" role="tablist">
          {visibleTabs.map((tab) => (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.key}
              className={`trade-tab${activeTab === tab.key ? ' is-active' : ''}`}
              onClick={() => pickTab(tab.key)}
            >
              {t(tab.labelKey)}
            </button>
          ))}
        </div>

        <div className="trade-tab-panel" data-testid={`trade-tab-${activeTab}`}>
          <div className="trade-tab-toolbar">
            <span className="small muted">
              {current ? String(current.total) : ''}
            </span>
            <div style={{ display: 'flex', gap: 8 }}>
              {exportType ? (
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  disabled={exporting}
                  onClick={() => void runExport(exportType)}
                >
                  {exporting ? t('trades_loading') : t('trades_export_csv')}
                </button>
              ) : null}
              <button type="button" className="btn btn-sm btn-ghost" onClick={refreshTab}>
                {t('trades_refresh')}
              </button>
            </div>
          </div>
          {exportError ? (
            <p className="field-error small" role="alert">
              {exportError}
            </p>
          ) : null}
          {!current ? (
            <p className="muted small">{t('trades_loading')}</p>
          ) : current.error ? (
            <p className="field-error" role="alert">
              {t('trades_tab_load_failed')}
            </p>
          ) : current.items.length === 0 ? (
            <p className="small muted">{t('trades_tab_empty')}</p>
          ) : activeTab === 'signals' ? (
            <SignalTable items={current.items as TradeSignalItem[]} />
          ) : activeTab === 'plans' ? (
            <PlanTable items={current.items as TradePlanItem[]} />
          ) : activeTab === 'orders' ? (
            <OrderTable items={current.items as TradeOrderItem[]} />
          ) : activeTab === 'fills' ? (
            <FillTable items={current.items as TradeFillItem[]} />
          ) : activeTab === 'positions' ? (
            <PositionTable items={current.items as TradePositionItem[]} />
          ) : activeTab === 'shadow-orders' ? (
            <ShadowTable items={current.items as TradeShadowItem[]} interval={view.interval} />
          ) : (
            <LogTable items={current.items as TradeLogItem[]} />
          )}

          {current && current.total > current.size ? (
            <div className="trade-tab-pager">
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                disabled={tabPage <= 0}
                onClick={() => setTabPage((p) => Math.max(0, p - 1))}
              >
                {t('trades_page_prev')}
              </button>
              <span>
                {t('trades_page_of')
                  .replace('{page}', String(tabPage + 1))
                  .replace('{pages}', String(totalPages))}
              </span>
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                disabled={tabPage + 1 >= totalPages}
                onClick={() => setTabPage((p) => p + 1)}
              >
                {t('trades_page_next')}
              </button>
            </div>
          ) : null}
        </div>
      </div>
    </section>
  );
}

// —— 各页签表格（纯展示） ——

function SignalTable({ items }: { items: TradeSignalItem[] }) {
  const { lang, t } = useI18n();
  return (
    <div className="table-wrap">
      <table className="data-table responsive-cards">
        <thead>
          <tr>
            <th>{t('trades_sig_col_time')}</th>
            <th>{t('trades_sig_col_side')}</th>
            <th>{t('trades_sig_col_strength')}</th>
            <th>{t('trades_sig_col_reason')}</th>
            <th>{t('trades_sig_col_stop')}</th>
            <th>{t('trades_sig_col_target')}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.id}>
              <td data-label={t('trades_sig_col_time')}>{formatLocaleDateTime(item.createdAt, lang)}</td>
              <td data-label={t('trades_sig_col_side')}>{enumLabel(SIDE_LABELS, item.side, lang)}</td>
              <td data-label={t('trades_sig_col_strength')} className="mono">{item.strength ?? '—'}</td>
              <td data-label={t('trades_sig_col_reason')}>{item.reason ?? '—'}</td>
              <td data-label={t('trades_sig_col_stop')} className="mono">{formatPrice(item.stop) ?? '—'}</td>
              <td data-label={t('trades_sig_col_target')} className="mono">{formatPrice(item.target) ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PlanTable({ items }: { items: TradePlanItem[] }) {
  const { lang, t } = useI18n();
  return (
    <div className="table-wrap">
      <table className="data-table responsive-cards">
        <thead>
          <tr>
            <th>{t('trades_plan_col_time')}</th>
            <th>{t('trades_plan_col_side')}</th>
            <th>{t('trades_plan_col_entry')}</th>
            <th>{t('trades_plan_col_stop')}</th>
            <th>{t('trades_plan_col_target')}</th>
            <th>{t('trades_plan_col_qty')}</th>
            <th>{t('trades_plan_col_status')}</th>
            <th>{t('trades_plan_col_note')}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.publicId}>
              <td data-label={t('trades_plan_col_time')}>{formatLocaleDateTime(item.createdAt, lang)}</td>
              <td data-label={t('trades_plan_col_side')}>{enumLabel(SIDE_LABELS, item.side, lang)}</td>
              <td data-label={t('trades_plan_col_entry')} className="mono">{formatPrice(item.entry) ?? '—'}</td>
              <td data-label={t('trades_plan_col_stop')} className="mono">{formatPrice(item.stop) ?? '—'}</td>
              <td data-label={t('trades_plan_col_target')} className="mono">{formatPrice(item.target) ?? '—'}</td>
              <td data-label={t('trades_plan_col_qty')} className="mono">{formatQty(item.qty) ?? '—'}</td>
              <td data-label={t('trades_plan_col_status')}>{enumLabel(PLAN_STATUS_LABELS, item.status, lang)}</td>
              <td data-label={t('trades_plan_col_note')}>{item.executionNote ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function OrderTable({ items }: { items: TradeOrderItem[] }) {
  const { lang, t } = useI18n();
  return (
    <div className="table-wrap">
      <table className="data-table responsive-cards">
        <thead>
          <tr>
            <th>{t('trades_order_col_time')}</th>
            <th>{t('trades_order_col_instrument')}</th>
            <th>{t('trades_order_col_side')}</th>
            <th>{t('trades_order_col_type')}</th>
            <th>{t('trades_order_col_price')}</th>
            <th>{t('trades_order_col_qty')}</th>
            <th>{t('trades_order_col_status')}</th>
            <th>{t('trades_order_col_source')}</th>
            <th>{t('trades_order_col_reject')}</th>
            <th>{t('trades_order_col_signal')}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.publicId}>
              <td data-label={t('trades_order_col_time')}>{formatLocaleDateTime(item.createdAt, lang)}</td>
              <td data-label={t('trades_order_col_instrument')} className="mono">{item.instrumentId}</td>
              <td data-label={t('trades_order_col_side')}>{enumLabel(SIDE_LABELS, item.side, lang)}</td>
              <td data-label={t('trades_order_col_type')}>{enumLabel(ORDER_TYPE_LABELS, item.orderType, lang)}</td>
              <td data-label={t('trades_order_col_price')} className="mono">
                {item.orderType === 'LIMIT' ? formatPrice(item.limitPrice) ?? '—' : formatPrice(item.price) ?? '—'}
              </td>
              <td data-label={t('trades_order_col_qty')} className="mono">{formatQty(item.quantity) ?? '—'}</td>
              <td data-label={t('trades_order_col_status')}>{enumLabel(ORDER_STATUS_LABELS, item.status, lang)}</td>
              <td data-label={t('trades_order_col_source')}>
                {item.autoExecuted ? t('trades_order_source_auto') : t('trades_order_source_manual')}
              </td>
              <td data-label={t('trades_order_col_reject')}>
                {item.rejectReason ? enumLabel(ORDER_REJECT_REASON_LABELS, item.rejectReason, lang) : '—'}
              </td>
              <td data-label={t('trades_order_col_signal')}>
                {item.signal ? (
                  <span
                    className="mono"
                    title={formatLocaleDateTime(item.signal.barTime ?? item.signal.createdAt, lang)}
                  >
                    #{item.signal.id} · {enumLabel(SIDE_LABELS, item.signal.side, lang)}
                  </span>
                ) : (
                  '—'
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function FillTable({ items }: { items: TradeFillItem[] }) {
  const { lang, t } = useI18n();
  return (
    <div className="table-wrap">
      <table className="data-table responsive-cards">
        <thead>
          <tr>
            <th>{t('trades_fill_col_time')}</th>
            <th>{t('trades_fill_col_order')}</th>
            <th>{t('trades_fill_col_side')}</th>
            <th>{t('trades_fill_col_price')}</th>
            <th>{t('trades_fill_col_qty')}</th>
            <th>{t('trades_fill_col_fee')}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.id}>
              <td data-label={t('trades_fill_col_time')}>{formatLocaleDateTime(item.createdAt, lang)}</td>
              <td data-label={t('trades_fill_col_order')} className="mono">{shortId(item.orderPublicId)}</td>
              <td data-label={t('trades_fill_col_side')}>{enumLabel(SIDE_LABELS, item.side, lang)}</td>
              <td data-label={t('trades_fill_col_price')} className="mono">{formatPrice(item.price) ?? '—'}</td>
              <td data-label={t('trades_fill_col_qty')} className="mono">{formatQty(item.quantity) ?? '—'}</td>
              <td data-label={t('trades_fill_col_fee')} className="mono">{formatQty(item.fee) ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PositionTable({ items }: { items: TradePositionItem[] }) {
  const { lang, t } = useI18n();
  return (
    <div className="table-wrap">
      <table className="data-table responsive-cards">
        <thead>
          <tr>
            <th>{t('trades_pos_col_instrument')}</th>
            <th>{t('trades_pos_col_side')}</th>
            <th>{t('trades_pos_col_qty')}</th>
            <th>{t('trades_pos_col_avg')}</th>
            <th>{t('trades_pos_col_mark')}</th>
            <th>{t('trades_pos_col_pnl')}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={positionRowKey(item)}>
              <td data-label={t('trades_pos_col_instrument')} className="mono">
                {item.instrumentId}
                {hasPositionOwnershipInfo(item) ? (
                  <div className="small muted">{positionOwnerLabel(item, lang)}</div>
                ) : null}
              </td>
              <td data-label={t('trades_pos_col_side')}>{enumLabel(POSITION_SIDE_LABELS, item.side, lang)}</td>
              <td data-label={t('trades_pos_col_qty')} className="mono">{formatQty(item.quantity) ?? '—'}</td>
              <td data-label={t('trades_pos_col_avg')} className="mono">{formatPrice(item.avgPrice) ?? '—'}</td>
              <td data-label={t('trades_pos_col_mark')} className="mono">{formatPrice(item.markPrice) ?? '—'}</td>
              <td data-label={t('trades_pos_col_pnl')} className="mono">{formatPnl(toNumber(item.unrealizedPnl))}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ShadowTable({ items, interval }: { items: TradeShadowItem[]; interval: string }) {
  const { lang, t } = useI18n();
  return (
    <>
      <p className="small muted trade-shadow-note">
        {fillTemplate(t('trades_shadow_interval_note'), { interval })}
      </p>
      <div className="table-wrap">
        <table className="data-table responsive-cards">
          <thead>
            <tr>
              <th>{t('trades_shadow_col_opened')}</th>
              <th>{t('trades_shadow_col_interval')}</th>
              <th>{t('trades_shadow_col_side')}</th>
              <th>{t('trades_shadow_col_entry')}</th>
              <th>{t('trades_shadow_col_stop')}</th>
              <th>{t('trades_shadow_col_target')}</th>
              <th>{t('trades_shadow_col_qty')}</th>
              <th>{t('trades_shadow_col_status')}</th>
              <th>{t('trades_shadow_col_pnl')}</th>
              <th>{t('trades_shadow_col_ret')}</th>
              <th>{t('trades_shadow_col_close_reason')}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.publicId}>
                <td data-label={t('trades_shadow_col_opened')}>{formatLocaleDateTime(item.openedAt, lang)}</td>
                <td data-label={t('trades_shadow_col_interval')} className="mono">
                  {item.interval ?? interval ?? '—'}
                </td>
                <td data-label={t('trades_shadow_col_side')}>{enumLabel(SHADOW_SIDE_LABELS, item.side, lang)}</td>
                <td data-label={t('trades_shadow_col_entry')} className="mono">{formatPrice(item.entryPrice) ?? '—'}</td>
                <td data-label={t('trades_shadow_col_stop')} className="mono">{formatPrice(item.stopPrice) ?? '—'}</td>
                <td data-label={t('trades_shadow_col_target')} className="mono">{formatPrice(item.targetPrice) ?? '—'}</td>
                <td data-label={t('trades_shadow_col_qty')} className="mono">{formatQty(item.quantity) ?? '—'}</td>
                <td data-label={t('trades_shadow_col_status')}>{enumLabel(SHADOW_STATUS_LABELS, item.status, lang)}</td>
                <td data-label={t('trades_shadow_col_pnl')} className="mono">{formatPnl(toNumber(item.pnl))}</td>
                <td data-label={t('trades_shadow_col_ret')} className="mono">{pctText(item.returnPct)}</td>
                <td data-label={t('trades_shadow_col_close_reason')}>
                  {item.closeReason ? enumLabel(SHADOW_CLOSE_REASON_LABELS, item.closeReason, lang) : '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function LogTable({ items }: { items: TradeLogItem[] }) {
  const { lang, t } = useI18n();
  return (
    <div className="table-wrap">
      <table className="data-table responsive-cards">
        <thead>
          <tr>
            <th>{t('trades_log_col_time')}</th>
            <th>{t('trades_log_col_event')}</th>
            <th>{t('trades_log_col_level')}</th>
            <th>{t('trades_log_col_message')}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.id}>
              <td data-label={t('trades_log_col_time')}>{formatLocaleDateTime(item.createdAt, lang)}</td>
              <td data-label={t('trades_log_col_event')}>{enumLabel(TRADE_LOG_EVENT_LABELS, item.event, lang)}</td>
              <td data-label={t('trades_log_col_level')}>
                <span className={`badge${item.level === 'WARN' ? ' badge-warn' : ''}`}>
                  {enumLabel(TRADE_LOG_LEVEL_LABELS, item.level, lang)}
                </span>
              </td>
              <td data-label={t('trades_log_col_message')}>{item.message ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
