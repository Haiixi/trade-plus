import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiErrorText } from '../../../shared/http/errors';
import { useI18n } from '../../../shared/i18n';
import { TradeDisableDialog } from './TradeDisableDialog';
import { TradeBatchDisableDialog } from './TradeBatchDisableDialog';
import { TradeBatchEnableDialog } from './TradeBatchEnableDialog';
import { TradeEnableDialog } from './TradeEnableDialog';
import { TradeExecutionBadge } from './TradeExecutionBadge';
import { TradeStatusBadge } from './TradeStatusBadge';
import { useRealSubmitArmedMap } from '../useRealSubmitArmed';
import {
  disableTradeTask,
  disableTradeTasksBatch,
  enableTradeTask,
  enableTradeTasksBatch,
  fetchTradeTasks,
  loadTradeOptions,
} from '../api';
import { fillTemplate, intervalWithTier, tradeAmountDisplay } from '../tradeFormat';
import type { TradeEnableFailure, TradeTaskView } from '../types';
import '../trades.css';

type ProbeState = 'loading' | 'ready' | 'legacy';

type Props = {
  accountPublicId: string;
  /** 账户详情刷新后同步刷新关联交易（父组件传一个会变的令牌）。 */
  refreshToken?: number;
};

/**
 * 账户详情「关联交易」区块（任务 I.4，需求 §4.5 / Q-13）：
 * - 仅在后端已升级时渲染（旧后端整块不出现，页面与升级前完全一致）；
 * - 每行：名称、策略 · 标的 · 周期、状态徽标、已用 / 额度、开启 / 关闭开关；
 * - 「查看全部」→ /trades?accountPublicId=…，「新建交易」→ /trades?new=1&accountPublicId=…。
 */
export function AccountTradesPanel({ accountPublicId, refreshToken = 0 }: Props) {
  const { lang, t } = useI18n();
  const navigate = useNavigate();
  const [probe, setProbe] = useState<ProbeState>('loading');
  const [items, setItems] = useState<TradeTaskView[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const [busyId, setBusyId] = useState<string | null>(null);
  // 实盘确认 / 校验失败弹窗
  const [confirmTask, setConfirmTask] = useState<TradeTaskView | null>(null);
  const [failureState, setFailureState] = useState<{
    task: TradeTaskView;
    failures: TradeEnableFailure[];
  } | null>(null);
  // 关闭确认弹窗（任务 FE-2：与交易管理页同一文案、同一组件）
  const [disableTask, setDisableTask] = useState<TradeTaskView | null>(null);
  // 批量关闭（T10）：关闭该账户全部开启中的交易
  const [batchOpen, setBatchOpen] = useState(false);
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchFailures, setBatchFailures] = useState<
    { publicId: string; messageZh: string | null }[]
  >([]);
  // 批量开启（T10）：开启该账户全部未开启的交易
  const [batchEnableOpen, setBatchEnableOpen] = useState(false);
  const [batchEnableBusy, setBatchEnableBusy] = useState(false);
  const [batchEnableFailures, setBatchEnableFailures] = useState<
    { publicId: string; reason: string }[]
  >([]);
  const [notice, setNotice] = useState<string | null>(null);
  const armedByTask = useRealSubmitArmedMap(items);

  // 探测：旧后端（options 404 / 405）整块不渲染，页面与升级前完全一致
  useEffect(() => {
    let cancelled = false;
    loadTradeOptions()
      .then(() => {
        if (!cancelled) setProbe('ready');
      })
      .catch(() => {
        if (!cancelled) setProbe('legacy');
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchTradeTasks({ accountPublicId, size: 20 });
      setItems(res.items);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [accountPublicId]);

  useEffect(() => {
    if (probe !== 'ready') return;
    void load();
  }, [probe, load, reloadToken, refreshToken]);

  if (probe !== 'ready') return null;

  async function runEnable(task: TradeTaskView, acknowledgedRisk: boolean) {
    setBusyId(task.publicId);
    try {
      const result = await enableTradeTask(
        task.publicId,
        acknowledgedRisk ? { acknowledgedRisk: true } : {},
      );
      if (result.kind === 'enabled') {
        setConfirmTask(null);
        setFailureState(null);
        setNotice(
          result.noticeZh ? `${t('trades_enable_ok')}：${result.noticeZh}` : t('trades_enable_ok'),
        );
        setReloadToken((n) => n + 1);
      } else if (result.kind === 'validation') {
        setConfirmTask(null);
        setFailureState({ task: result.task ?? task, failures: result.failures });
      } else {
        setError(new Error(t('trades_enable_error_generic')));
      }
    } catch (err) {
      // 网络失败 / 请求中断：apiFetchRaw 只在传输层抛错，这里接住给界面提示（任务 FE-1）
      setError(apiErrorText(err, lang));
    } finally {
      setBusyId(null);
    }
  }

  async function runDisable(task: TradeTaskView, closePositions = false) {
    setBusyId(task.publicId);
    setDisableTask(null);
    try {
      await disableTradeTask(task.publicId, closePositions);
      setNotice(t('trades_disable_ok'));
      setReloadToken((n) => n + 1);
    } catch (err) {
      setError(err);
    } finally {
      setBusyId(null);
    }
  }

  /** 批量关闭该账户全部开启中的交易；关闭失败的保持原状态并逐条提示。 */
  async function runBatchDisable(closePositions: boolean) {
    const ids = items.filter((task) => task.enabled).map((task) => task.publicId);
    if (ids.length === 0) return;
    setBatchOpen(false);
    setBatchBusy(true);
    setNotice(null);
    setError(null);
    setBatchFailures([]);
    try {
      const result = await disableTradeTasksBatch(ids, closePositions);
      setNotice(
        result.failed.length > 0
          ? fillTemplate(t('trades_batch_disable_partial'), {
              ok: String(result.disabled),
              total: String(result.requested),
              failed: String(result.failed.length),
            })
          : fillTemplate(t('trades_batch_disable_ok'), {
              count: String(result.disabled),
            }),
      );
      setBatchFailures(result.failed);
      setReloadToken((n) => n + 1);
    } catch (err) {
      setError(err);
    } finally {
      setBatchBusy(false);
    }
  }

  /** 批量开启该账户全部未开启的交易；校验未通过的保持原状态并逐条提示。 */
  async function runBatchEnable(acknowledgedRisk: boolean) {
    const ids = items.filter((task) => !task.enabled).map((task) => task.publicId);
    if (ids.length === 0) return;
    setBatchEnableOpen(false);
    setBatchEnableBusy(true);
    setNotice(null);
    setError(null);
    setBatchEnableFailures([]);
    try {
      const result = await enableTradeTasksBatch(ids, acknowledgedRisk);
      setNotice(
        result.failed.length > 0
          ? fillTemplate(t('trades_batch_enable_partial'), {
              ok: String(result.enabled),
              total: String(result.requested),
              failed: String(result.failed.length),
            })
          : fillTemplate(t('trades_batch_enable_ok'), {
              count: String(result.enabled),
            }),
      );
      setBatchEnableFailures(
        result.failed.map((item) => ({
          publicId: item.publicId,
          reason:
            item.failures
              .map((failure) => failure.messageZh)
              .filter((text): text is string => Boolean(text))
              .join('；') || t('trades_enable_error_generic'),
        })),
      );
      setReloadToken((n) => n + 1);
    } catch (err) {
      setError(err);
    } finally {
      setBatchEnableBusy(false);
    }
  }

  function onToggle(task: TradeTaskView) {
    if (busyId) return;
    // 运行中 / 影子运行 → 关闭（先确认，文案同交易管理页）；未开启 → 开启（实盘先确认）；
    // 已暂停 → 恢复（开启接口）
    if (task.enabled && task.status !== 'PAUSED') {
      setDisableTask(task);
      return;
    }
    if (task.accountMode === 'LIVE') {
      setConfirmTask(task);
      return;
    }
    void runEnable(task, false);
  }

  const accountQuery = `accountPublicId=${encodeURIComponent(accountPublicId)}`;
  const enabledCount = items.filter((task) => task.enabled).length;
  const disabledTasks = items.filter((task) => !task.enabled);
  const disabledCount = disabledTasks.length;
  const liveDisabledCount = disabledTasks.filter((task) => task.accountMode === 'LIVE').length;

  return (
    <div data-testid="account-trades-panel">
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 8,
        }}
      >
        <h3 className="panel-subtitle" style={{ margin: 0 }}>
          {t('trades_panel_title')}
        </h3>
        <div style={{ display: 'flex', gap: 8 }}>
          {disabledCount > 0 ? (
            <button
              type="button"
              className="btn btn-sm"
              disabled={batchEnableBusy}
              onClick={() => setBatchEnableOpen(true)}
            >
              {fillTemplate(t('trades_batch_enable_btn'), { count: String(disabledCount) })}
            </button>
          ) : null}
          {enabledCount > 0 ? (
            <button
              type="button"
              className="btn btn-sm btn-danger"
              disabled={batchBusy}
              onClick={() => setBatchOpen(true)}
            >
              {fillTemplate(t('trades_batch_disable_btn'), { count: String(enabledCount) })}
            </button>
          ) : null}
          <Link className="btn btn-sm btn-ghost" to={`/trades?${accountQuery}`}>
            {t('trades_panel_view_all')}
          </Link>
          <Link className="btn btn-sm btn-primary" to={`/trades?new=1&${accountQuery}`}>
            {t('trades_panel_create')}
          </Link>
        </div>
      </div>
      {notice ? (
        <p className="small success" role="status">
          {notice}
        </p>
      ) : null}
      {error ? (
        <p className="field-error" role="alert">
          {apiErrorText(error, lang)}
        </p>
      ) : null}
      {batchEnableFailures.length > 0 ? (
        <ul className="small field-error" role="alert" style={{ margin: '4px 0 8px 18px' }}>
          {batchEnableFailures.map((failure) => (
            <li key={failure.publicId}>
              {failure.publicId.slice(0, 8)}：{failure.reason}
            </li>
          ))}
        </ul>
      ) : null}
      {batchFailures.length > 0 ? (
        <ul className="small field-error" role="alert" style={{ margin: '4px 0 8px 18px' }}>
          {batchFailures.map((failure) => (
            <li key={failure.publicId}>
              {failure.publicId.slice(0, 8)}：{failure.messageZh ?? '关闭失败'}
            </li>
          ))}
        </ul>
      ) : null}
      {loading ? <p className="muted small">{t('trades_loading')}</p> : null}
      {!loading && items.length === 0 && !error ? (
        <p className="small muted">{t('trades_panel_empty')}</p>
      ) : null}
      {items.length > 0 ? (
        <div className="trade-mini-list" style={{ marginTop: 8 }}>
          {items.map((task) => (
            <div className="trade-mini-item" key={task.publicId}>
              <div style={{ display: 'grid', gap: 2, flex: '1 1 240px', minWidth: 0 }}>
                <Link
                  className="trade-mini-name"
                  to={`/trades?task=${encodeURIComponent(task.publicId)}`}
                >
                  {task.name || task.publicId.slice(0, 8)}
                </Link>
                <span className="trade-mini-meta">
                  {task.strategyName ?? '—'} · {task.instrumentId} ·{' '}
                  {intervalWithTier(task.interval, lang)}
                </span>
              </div>
              <TradeStatusBadge task={task} withShadowNote />
              <TradeExecutionBadge
                task={task}
                realSubmitArmed={
                  typeof task.realSubmitArmed === 'boolean'
                    ? task.realSubmitArmed
                    : armedByTask[task.publicId]
                }
              />
              <span className="trade-mini-amount">
                {tradeAmountDisplay(
                  task.usedAmount,
                  task.allocatedAmount,
                  task.sharedBucket,
                  t('trades_bucket_shared_tag'),
                  t('trades_no_bucket'),
                  task.amount,
                )}
              </span>
              {task.sharedBucket ? (
                <span
                  className="badge"
                  title={t('trades_bucket_shared')}
                  aria-label={t('trades_bucket_shared')}
                >
                  {t('trades_bucket_shared_tag')}
                </span>
              ) : null}
              <button
                type="button"
                className={`trade-switch${task.enabled ? ' is-on' : ''}`}
                disabled={batchBusy || batchEnableBusy || busyId === task.publicId}
                onClick={() => onToggle(task)}
              >
                <span className="trade-switch-knob" />
                {busyId === task.publicId
                  ? t('trades_switch_busy')
                  : task.status === 'PAUSED' && task.enabled
                    ? t('trades_switch_resume')
                    : task.enabled
                      ? t('trades_switch_disable')
                      : t('trades_switch_enable')}
              </button>
            </div>
          ))}
        </div>
      ) : null}

      {confirmTask ? (
        <TradeEnableDialog
          task={confirmTask}
          failures={null}
          onClose={() => setConfirmTask(null)}
          onConfirm={(ack) => void runEnable(confirmTask, ack)}
          onOpenEdit={() => setConfirmTask(null)}
        />
      ) : null}
      {disableTask ? (
        <TradeDisableDialog
          task={disableTask}
          pending={busyId === disableTask.publicId}
          onClose={() => setDisableTask(null)}
          onConfirm={(task, closePositions) => void runDisable(task, closePositions)}
        />
      ) : null}
      {batchEnableOpen ? (
        <TradeBatchEnableDialog
          count={disabledCount}
          liveCount={liveDisabledCount}
          pending={batchEnableBusy}
          onClose={() => setBatchEnableOpen(false)}
          onConfirm={(acknowledgedRisk) => void runBatchEnable(acknowledgedRisk)}
        />
      ) : null}
      {batchOpen ? (
        <TradeBatchDisableDialog
          count={enabledCount}
          pending={batchBusy}
          onClose={() => setBatchOpen(false)}
          onConfirm={(closePositions) => void runBatchDisable(closePositions)}
        />
      ) : null}
      {failureState ? (
        <TradeEnableDialog
          task={failureState.task}
          failures={failureState.failures}
          onClose={() => setFailureState(null)}
          onConfirm={() => undefined}
          onOpenEdit={(task) => {
            setFailureState(null);
            void navigate(`/trades?task=${encodeURIComponent(task.publicId)}`);
          }}
        />
      ) : null}
    </div>
  );
}
