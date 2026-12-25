import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import { useI18n } from '../../../shared/i18n';
import type { UiLang } from '../../../shared/i18n';
import { cancelRecompute, fetchRecomputeJobs } from '../../markets/api';
import type { RecomputeJob } from '../../markets/types';
import { AppShell } from '../../shell/AppShell';
import { cancelBacktest, fetchBacktests } from '../../strategies/backtestApi';
import type { BacktestJob } from '../../strategies/backtestTypes';
import { formatJobStatus, shortPublicId } from '../../strategies/backtestUi';

type UnifiedTask =
  | {
      kind: 'BACKTEST';
      id: string;
      status: string;
      followLive: boolean;
      createdAt: string;
      job: BacktestJob;
    }
  | {
      kind: 'RECOMPUTE';
      id: string;
      status: string;
      followLive: boolean;
      createdAt: string;
      job: RecomputeJob;
    };

const ACTIVE = new Set(['PENDING', 'RUNNING']);
const POLL_MS = 2000;

function statusLabel(t: UnifiedTask, lang: UiLang): string {
  if (t.kind === 'BACKTEST') return formatJobStatus(t.status, t.followLive, lang);
  return formatJobStatus(t.status, false, lang);
}

export function TasksPage() {
  const { lang, t } = useI18n();
  const [tasks, setTasks] = useState<UnifiedTask[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState(false);
  const [mobilePane, setMobilePane] = useState<'list' | 'detail'>('list');

  const load = useCallback(async () => {
    try {
      const [backtests, recomputes] = await Promise.all([
        fetchBacktests(),
        fetchRecomputeJobs(),
      ]);
      const unified: UnifiedTask[] = [
        ...backtests.map((j) => ({
          kind: 'BACKTEST' as const,
          id: `bt:${j.publicId}`,
          status: j.status,
          followLive: j.followLive,
          createdAt: j.createdAt,
          job: j,
        })),
        ...recomputes.map((j) => ({
          kind: 'RECOMPUTE' as const,
          id: `rc:${j.jobId}`,
          status: j.status,
          followLive: false,
          createdAt: j.createdAt,
          job: j,
        })),
      ];
      unified.sort((a, b) => b.createdAt.localeCompare(a.createdAt));
      setTasks(unified);
      setError(null);
      setSelectedId((prev) => {
        if (prev && unified.some((t) => t.id === prev)) return prev;
        return unified[0]?.id ?? null;
      });
      if (unified.length === 0) setMobilePane('list');
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('加载任务失败');
    } finally {
      setLoading(false);
    }
  }, [lang]);

  useEffect(() => {
    void load();
  }, [load]);

  const hasActive = useMemo(() => tasks.some((t) => ACTIVE.has(t.status)), [tasks]);

  useEffect(() => {
    if (!hasActive) return;
    const id = window.setInterval(() => {
      void load();
    }, POLL_MS);
    return () => window.clearInterval(id);
  }, [hasActive, load]);

  const selected = tasks.find((t) => t.id === selectedId) ?? null;

  async function onCancel(task: UnifiedTask) {
    setPending(true);
    setError(null);
    try {
      if (task.kind === 'BACKTEST') {
        await cancelBacktest(task.job.publicId);
      } else {
        await cancelRecompute(task.job.jobId);
      }
      await load();
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('取消失败');
    } finally {
      setPending(false);
    }
  }

  return (
    <AppShell activeNav="tasks">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">运行</div>
            <h1 className="page-title">任务中心</h1>
            <p className="page-subtitle">
              汇总回测与指标重算任务。活动任务每 2 秒刷新；回测与指标重算可取消。
            </p>
          </div>
          <div className="page-actions">
            <button type="button" className="btn" disabled={loading} onClick={() => void load()}>
              刷新
            </button>
          </div>
        </header>

        {error ? <p className="field-error">{error}</p> : null}

        <div className={`strategy-layout ${mobilePane === 'detail' ? 'mobile-detail' : 'mobile-list'}`}>
          <aside className="panel panel-flat master-pane">
            <div className="panel-head">
              <h2 className="panel-title">任务</h2>
              <span className="badge">{loading ? '…' : `${tasks.length} 个`}</span>
            </div>
            <div className="strategy-list">
              {!loading && tasks.length === 0 && (
                <p className="small muted" style={{ padding: 12 }}>
                  暂无任务。{' '}
                  <Link to="/strategies">去策略回测</Link>
                  {' · '}
                  <Link to="/account">账户重算指标</Link>
                </p>
              )}
              {tasks.map((task) => (
                <button
                  key={task.id}
                  type="button"
                  className={`strategy-item${selectedId === task.id ? ' is-active' : ''}`}
                  onClick={() => {
                    setSelectedId(task.id);
                    setMobilePane('detail');
                  }}
                >
                  <strong>
                    {t(task.kind === 'BACKTEST' ? 'task_kind_backtest' : 'task_kind_recompute')} ·{' '}
                    {statusLabel(task, lang)}
                  </strong>
                  <span className="small muted">
                    {new Date(task.createdAt).toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US')} ·{' '}
                    {shortPublicId(task.id.replace(/^(bt:|rc:)/, ''))}
                  </span>
                </button>
              ))}
            </div>
          </aside>

          <section className="panel detail-pane">
            <button type="button" className="mobile-back" onClick={() => setMobilePane('list')}>
              ← 返回列表
            </button>
            {!selected ? (
              <div className="panel-body">
                <p className="muted">选择左侧任务查看详情。</p>
              </div>
            ) : selected.kind === 'BACKTEST' ? (
              <>
                <div className="panel-head">
                  <div>
                    <h2 className="panel-title">回测 · {statusLabel(selected, lang)}</h2>
                    <div className="small muted mono">{selected.job.publicId}</div>
                  </div>
                  <div className="panel-actions" style={{ display: 'flex', gap: 8 }}>
                    {ACTIVE.has(selected.status) ? (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={pending}
                        onClick={() => void onCancel(selected)}
                      >
                        取消
                      </button>
                    ) : null}
                    {selected.job.strategyPublicId ? (
                      <Link
                        className="btn btn-sm"
                        to={`/strategies?id=${encodeURIComponent(selected.job.strategyPublicId)}`}
                      >
                        打开策略工作区
                      </Link>
                    ) : null}
                  </div>
                </div>
                <div className="panel-body">
                  <div className="snapshot-list">
                    <div className="snapshot-row">
                      <span>标的</span>
                      <span className="mono small">{selected.job.instrumentId}</span>
                    </div>
                    <div className="snapshot-row">
                      <span>周期</span>
                      <span>{selected.job.interval}</span>
                    </div>
                    <div className="snapshot-row">
                      <span>区间</span>
                      <span className="mono small">
                        {selected.job.startTime.slice(0, 10)} → {selected.job.endTime.slice(0, 10)}
                      </span>
                    </div>
                    <div className="snapshot-row">
                      <span>bars</span>
                      <span>{selected.job.barCount ?? '—'}</span>
                    </div>
                    <div className="snapshot-row">
                      <span>followLive</span>
                      <span>{selected.job.followLive ? '是' : '否'}</span>
                    </div>
                  </div>
                  {selected.job.errorMessage ? (
                    <p className="field-error" style={{ marginTop: 12 }}>
                      {selected.job.errorMessage}
                    </p>
                  ) : null}
                </div>
              </>
            ) : (
              <>
                <div className="panel-head">
                  <div>
                    <h2 className="panel-title">指标重算 · {statusLabel(selected, lang)}</h2>
                    <div className="small muted mono">{selected.job.jobId}</div>
                  </div>
                  <div className="panel-actions" style={{ display: 'flex', gap: 8 }}>
                    {ACTIVE.has(selected.status) ? (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={pending}
                        onClick={() => void onCancel(selected)}
                      >
                        取消
                      </button>
                    ) : null}
                  </div>
                </div>
                <div className="panel-body">
                  <div className="snapshot-list">
                    <div className="snapshot-row">
                      <span>进度</span>
                      <span>
                        {selected.job.progressDone}/{selected.job.progressTotal}
                      </span>
                    </div>
                    <div className="snapshot-row">
                      <span>开始</span>
                      <span className="mono small">{selected.job.startedAt ?? '—'}</span>
                    </div>
                    <div className="snapshot-row">
                      <span>结束</span>
                      <span className="mono small">{selected.job.finishedAt ?? '—'}</span>
                    </div>
                  </div>
                  {selected.job.errorMessage ? (
                    <p className="field-error" style={{ marginTop: 12 }}>
                      {selected.job.errorMessage}
                    </p>
                  ) : null}
                  <p className="small muted" style={{ marginTop: 16 }}>
                    发起重算请到账户页。运行中的重算可在此取消。
                  </p>
                </div>
              </>
            )}
          </section>
        </div>
      </div>
    </AppShell>
  );
}
