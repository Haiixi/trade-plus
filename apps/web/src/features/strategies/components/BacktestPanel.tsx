import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import { enumLabel, STRATEGY_STATUS_LABELS } from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import {
  cancelBacktest,
  createBacktest,
  createBacktestComparison,
  fetchBacktest,
  fetchBacktestEquity,
  fetchBacktestResult,
  fetchBacktests,
} from '../backtestApi';
import { formatJobStatus, formatMaxDrawdown, shortPublicId } from '../backtestUi';
import type { BacktestJob, BacktestResult, EquityPoint } from '../backtestTypes';
import type { StrategyDetail, StrategyInterval } from '../types';
import { EquityChart } from './EquityChart';

const INTERVALS: StrategyInterval[] = ['1m', '5m', '15m', '1h', '4h', '1d', '1w', '1M', '1y'];

type BacktestPanelProps = {
  strategy: StrategyDetail;
};

const TERMINAL = new Set(['SUCCEEDED', 'FAILED', 'CANCELLED']);

function toLocalInputValue(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function localInputToIso(value: string): string {
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) throw new Error('invalid datetime');
  return d.toISOString().replace(/\.\d{3}Z$/, 'Z');
}

function defaultRange(): { start: string; end: string } {
  const end = new Date();
  const start = new Date(end.getTime() - 7 * 24 * 60 * 60 * 1000);
  return { start: toLocalInputValue(start), end: toLocalInputValue(end) };
}

export function BacktestPanel({ strategy }: BacktestPanelProps) {
  const { lang, t } = useI18n();
  const navigate = useNavigate();
  const defaults = defaultRange();
  const [startLocal, setStartLocal] = useState(defaults.start);
  const [endLocal, setEndLocal] = useState(defaults.end);
  const [initialCash, setInitialCash] = useState('10000');
  const [allowGaps, setAllowGaps] = useState(false);
  const [followLive, setFollowLive] = useState(false);
  const [instrumentId, setInstrumentId] = useState(
    strategy.instrumentId ?? strategy.subscriptions?.[0]?.instrumentId ?? '',
  );
  const [interval, setInterval] = useState<StrategyInterval | string>(
    strategy.interval ?? strategy.subscriptions?.[0]?.interval ?? '1d',
  );
  const [job, setJob] = useState<BacktestJob | null>(null);
  const [history, setHistory] = useState<BacktestJob[]>([]);
  const [historyLoaded, setHistoryLoaded] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [equity, setEquity] = useState<EquityPoint[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [comparison, setComparison] = useState<
    { label: string; job: BacktestJob; result: BacktestResult | null }[]
  >([]);
  const [comparisonBusy, setComparisonBusy] = useState(false);
  const [comparisonError, setComparisonError] = useState<string | null>(null);

  const canRun = strategy.status === 'ACTIVE';

  const loadHistory = useCallback(async () => {
    try {
      const all = await fetchBacktests();
      setHistory(
        all
          .filter((j) => j.strategyPublicId === strategy.publicId)
          .slice(0, 12),
      );
      setHistoryLoaded(true);
      setHistoryError(null);
    } catch (err) {
      if (err instanceof ApiError) setHistoryError(apiErrorText(err, lang));
      else setHistoryError('加载回测历史失败');
    }
  }, [strategy.publicId, lang]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const loadOutcome = useCallback(
    async (publicId: string, status: string, live?: boolean) => {
      if (status === 'SUCCEEDED' || (status === 'RUNNING' && live)) {
        try {
          const [res, pts] = await Promise.all([
            fetchBacktestResult(publicId),
            fetchBacktestEquity(publicId),
          ]);
          setResult(res);
          setEquity(pts);
        } catch (err) {
          if (err instanceof ApiError && err.status === 404) {
            // historical still replaying
          } else if (err instanceof ApiError) {
            setError(apiErrorText(err, lang));
          }
        }
      } else if (status !== 'RUNNING') {
        setResult(null);
        setEquity([]);
      }
    },
    [lang],
  );

  useEffect(() => {
    if (!job || TERMINAL.has(job.status)) return;
    let cancelled = false;
    const tick = async () => {
      try {
        const next = await fetchBacktest(job.publicId);
        if (cancelled) return;
        setJob(next);
        if (TERMINAL.has(next.status)) {
          await loadOutcome(next.publicId, next.status, next.followLive);
          void loadHistory();
        } else if (next.status === 'RUNNING' && next.followLive) {
          await loadOutcome(next.publicId, next.status, true);
        }
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError) setError(apiErrorText(err, lang));
      }
    };
    const id = window.setInterval(() => void tick(), 2000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [job, loadOutcome, loadHistory, lang]);

  async function selectJob(j: BacktestJob) {
    setError(null);
    setJob(j);
    setResult(null);
    setEquity([]);
    if (TERMINAL.has(j.status) || (j.status === 'RUNNING' && j.followLive)) {
      await loadOutcome(j.publicId, j.status, j.followLive);
    }
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!canRun) {
      setError(
        `${t('backtest_requires_active')}${enumLabel(STRATEGY_STATUS_LABELS, strategy.status, lang)}`,
      );
      return;
    }
    if (!instrumentId.trim()) {
      setError('请输入 instrumentId');
      return;
    }
    if (!interval) {
      setError('请选择周期');
      return;
    }
    setPending(true);
    try {
      const created = await createBacktest({
        strategyPublicId: strategy.publicId,
        instrumentId: instrumentId.trim(),
        interval,
        startTime: localInputToIso(startLocal),
        endTime: localInputToIso(endLocal),
        initialCash: initialCash.trim() || '10000',
        allowGaps,
        followLive,
      });
      setJob(created);
      setResult(null);
      setEquity([]);
      void loadHistory();
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('创建回测失败');
    } finally {
      setPending(false);
    }
  }

  async function onCancel() {
    if (!job || TERMINAL.has(job.status)) return;
    setPending(true);
    setError(null);
    try {
      const updated = await cancelBacktest(job.publicId);
      setJob(updated);
      void loadHistory();
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('取消失败');
    } finally {
      setPending(false);
    }
  }

  const runComparison = async () => {
    setComparisonBusy(true);
    setComparisonError(null);
    try {
      const created = await createBacktestComparison({
        instrumentId,
        interval,
        startTime: localInputToIso(startLocal),
        endTime: localInputToIso(endLocal),
        initialCash,
        allowGaps,
      });
      const labels = ['纯趋势', '纯 SMC', '趋势 + SMC'];
      setComparison(
        (created.items ?? []).slice(0, 3).map((item, index) => ({
          label: labels[index] ?? `对照 ${index + 1}`,
          job: item,
          result: null,
        })),
      );
    } catch (err) {
      setComparisonError(
        err instanceof ApiError ? apiErrorText(err, lang) : '三组对照创建失败',
      );
    } finally {
      setComparisonBusy(false);
    }
  };

  useEffect(() => {
    if (comparison.length === 0) return;
    if (comparison.every((row) => TERMINAL.has(row.job.status))) return;
    let cancelled = false;
    const tick = async () => {
      const next = await Promise.all(
        comparison.map(async (row) => {
          try {
            const nextJob = await fetchBacktest(row.job.publicId);
            let nextResult = row.result;
            if (nextJob.status === 'SUCCEEDED') {
              nextResult = await fetchBacktestResult(nextJob.publicId).catch(() => null);
            }
            return { ...row, job: nextJob, result: nextResult };
          } catch {
            return row;
          }
        }),
      );
      if (!cancelled) setComparison(next);
    };
    const id = window.setInterval(() => void tick(), 2000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [comparison]);

  const waitingWorker =
    job != null &&
    (job.status === 'PENDING' || job.status === 'RUNNING') &&
    result == null;

  return (
    <div className="tab-panel is-active">
      <h3 className="panel-subtitle">发起回测</h3>
      <p className="small muted" style={{ marginBottom: 12 }}>
        回测须指定标的与周期（策略库不再绑定）。需本机/部署侧 backtest worker 认领任务。
      </p>

      {!canRun && (
        <p className="muted" role="status">
          {t('backtest_requires_active')}
          {enumLabel(STRATEGY_STATUS_LABELS, strategy.status, lang)}
        </p>
      )}

      <form className="form-grid" onSubmit={(e) => void onSubmit(e)}>
        <div className="field">
          <label htmlFor="bt-inst">{t('bt_label_instrument')}</label>
          <input
            id="bt-inst"
            className="input mono"
            value={instrumentId}
            onChange={(e) => setInstrumentId(e.target.value)}
            placeholder="BINANCE:SPOT:BTCUSDT"
            required
          />
        </div>
        <div className="field">
          <label htmlFor="bt-iv">周期</label>
          <select
            id="bt-iv"
            className="select"
            value={interval}
            onChange={(e) => setInterval(e.target.value)}
          >
            {INTERVALS.map((iv) => (
              <option key={iv} value={iv}>
                {iv}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="bt-start">开始</label>
          <input
            id="bt-start"
            className="input"
            type="datetime-local"
            value={startLocal}
            onChange={(e) => setStartLocal(e.target.value)}
            required
          />
        </div>
        <div className="field">
          <label htmlFor="bt-end">结束</label>
          <input
            id="bt-end"
            className="input"
            type="datetime-local"
            value={endLocal}
            onChange={(e) => setEndLocal(e.target.value)}
            required
          />
        </div>
        <div className="field">
          <label htmlFor="bt-cash">初始资金</label>
          <input
            id="bt-cash"
            className="input mono"
            value={initialCash}
            onChange={(e) => setInitialCash(e.target.value)}
          />
        </div>
        <div className="field" style={{ display: 'flex', alignItems: 'end' }}>
          <label className="small" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <input
              type="checkbox"
              checked={allowGaps}
              onChange={(e) => setAllowGaps(e.target.checked)}
            />
            允许跳过缺 bar
          </label>
        </div>
        <div className="field" style={{ display: 'flex', alignItems: 'end' }}>
          <label className="small" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <input
              type="checkbox"
              checked={followLive}
              onChange={(e) => setFollowLive(e.target.checked)}
            />
            回放后继续跟新 bar
          </label>
        </div>
        <div className="toolbar" style={{ gridColumn: '1 / -1' }}>
          <button type="submit" className="btn btn-primary" disabled={pending || !canRun}>
            {pending ? '提交中…' : '运行回测'}
          </button>
          {job && !TERMINAL.has(job.status) && (
            <button type="button" className="btn" disabled={pending} onClick={() => void onCancel()}>
              取消
            </button>
          )}
        </div>
      </form>

      {error && (
        <p className="field-error" role="alert" style={{ marginTop: 12 }}>
          {error}
        </p>
      )}

      <div
        style={{
          marginTop: 20,
          padding: 12,
          border: '1px dashed var(--border)',
          borderRadius: 8,
        }}
        data-testid="backtest-comparison"
      >
        <div className="toolbar" style={{ marginBottom: 8 }}>
          <strong style={{ fontSize: 13 }}>三组对照（B42）</strong>
          <button
            type="button"
            className="btn btn-sm"
            disabled={comparisonBusy}
            onClick={() => void runComparison()}
            data-testid="backtest-comparison-run"
          >
            {comparisonBusy ? '创建中…' : '运行三组对照'}
          </button>
        </div>
        <p className="small muted" style={{ marginTop: 0 }}>
          用当前标的、周期、区间和初始资金，分别跑纯趋势、纯 SMC、趋势 + SMC 三个平台基线。
        </p>
        {comparisonError ? (
          <p className="field-error small" role="alert">
            {comparisonError}
          </p>
        ) : null}
        {comparison.length > 0 ? (
          <table style={{ width: '100%', fontSize: 12, borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ opacity: 0.7 }}>
                <th align="left">基线</th>
                <th align="left">状态</th>
                <th align="right">信号</th>
                <th align="right">胜率</th>
                <th align="right">平均 R</th>
                <th align="right">期望值</th>
                <th align="right">拒单率</th>
                <th align="right">交易</th>
              </tr>
            </thead>
            <tbody>
              {comparison.map((row) => (
                <tr key={row.job.publicId} style={{ borderTop: '1px solid rgba(255,255,255,0.06)' }}>
                  <td>{row.label}</td>
                  <td>{formatJobStatus(row.job.status, row.job.followLive, lang)}</td>
                  <td align="right">{row.result?.signalCount ?? '—'}</td>
                  <td align="right">
                    {row.result?.winRate != null
                      ? `${(Number(row.result.winRate) * 100).toFixed(1)}%`
                      : '—'}
                  </td>
                  <td align="right">{row.result?.averageR ?? '—'}</td>
                  <td align="right">{row.result?.expectancy ?? '—'}</td>
                  <td align="right">
                    {row.result?.rejectionRate != null
                      ? `${(Number(row.result.rejectionRate) * 100).toFixed(1)}%`
                      : '—'}
                  </td>
                  <td align="right">{row.result?.tradeCount ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>

      <h3 className="panel-subtitle" style={{ marginTop: 24 }}>
        最近任务
      </h3>
      {historyError ? (
        <p className="small field-error" role="alert" style={{ marginTop: 8 }}>
          {historyError}
        </p>
      ) : historyLoaded && history.length === 0 ? (
        <p className="small muted">尚无回测，填区间后运行</p>
      ) : history.length > 0 ? (
        <div className="strategy-list" style={{ marginTop: 8 }}>
          {history.map((h) => (
            <button
              key={h.publicId}
              type="button"
              className={`strategy-item${job?.publicId === h.publicId ? ' is-active' : ''}`}
              onClick={() => void selectJob(h)}
            >
              <strong>
                {formatJobStatus(h.status, h.followLive, lang)} · {h.startTime.slice(0, 10)} →{' '}
                {h.endTime.slice(0, 10)} · {h.barCount ?? '—'} {t('unit_bars')}
              </strong>
              <span className="small muted mono">{shortPublicId(h.publicId)}</span>
            </button>
          ))}
        </div>
      ) : null}

      <h3 className="panel-subtitle" style={{ marginTop: 24 }}>
        当前结果
      </h3>
      {job && (
        <div className="snapshot-list">
          <div className="snapshot-row">
            <span>状态</span>
            <span className="badge">{formatJobStatus(job.status, job.followLive, lang)}</span>
          </div>
          <div className="snapshot-row">
            <span>增量跟踪</span>
            <span>{job.followLive ? '是' : '否'}</span>
          </div>
          <div className="snapshot-row">
            <span>任务 ID</span>
            <span className="mono small">{job.publicId}</span>
          </div>
          <div className="snapshot-row">
            <span>K 线数</span>
            <span>{job.barCount ?? '—'}</span>
          </div>
          <div className="snapshot-row">
            <span>数据截至</span>
            <span className="mono small">{job.dataAsOf ?? '—'}</span>
          </div>
        </div>
      )}
      {waitingWorker && (
        <p className="small muted" style={{ marginTop: 12 }}>
          等待 worker…
        </p>
      )}
      {job?.status === 'FAILED' && job.errorMessage && (
        <p className="field-error" role="alert" style={{ marginTop: 12 }}>
          {t('backtest_error_prefix')}
          {job.errorMessage}
        </p>
      )}

      {result && (
        <div className="metric-strip" style={{ marginTop: 16 }}>
          <div className="metric">
            <div className="metric-label">胜率</div>
            <div className="metric-value mono">
              {result.winRate != null
                ? `${(Number(result.winRate) * 100).toFixed(1)}%`
                : '—'}
            </div>
            <div className="metric-context">
              {result.closedTrades > 0
                ? `${result.winCount}/${result.closedTrades} 笔平仓`
                : '暂无平仓交易'}
            </div>
          </div>
          <div className="metric">
            <div className="metric-label">权益</div>
            <div className="metric-value mono">{result.equity}</div>
          </div>
          <div className="metric">
            <div className="metric-label">盈亏</div>
            <div className="metric-value mono">{result.pnl}</div>
          </div>
          <div className="metric">
            <div className="metric-label">最大回撤</div>
            <div className="metric-value mono">{formatMaxDrawdown(result.maxDrawdown)}</div>
          </div>
          <div className="metric">
            <div className="metric-label">交易次数</div>
            <div className="metric-value">{result.tradeCount}</div>
          </div>
          <div className="metric">
            <div className="metric-label">信号数</div>
            <div className="metric-value">{result.signalCount ?? 0}</div>
            <div className="metric-context">
              跳过 {result.skippedSignals ?? 0} · 拒单 {result.rejectionCount ?? 0}
            </div>
          </div>
          <div className="metric">
            <div className="metric-label">平均 R</div>
            <div className="metric-value mono">{result.averageR ?? '—'}</div>
            <div className="metric-context">总 R {result.totalR ?? '—'}</div>
          </div>
          <div className="metric">
            <div className="metric-label">期望值</div>
            <div className="metric-value mono">{result.expectancy ?? '—'}</div>
          </div>
          <div className="metric">
            <div className="metric-label">拒单率</div>
            <div className="metric-value mono">
              {result.rejectionRate != null
                ? `${(Number(result.rejectionRate) * 100).toFixed(1)}%`
                : '—'}
            </div>
            <div className="metric-context">
              利润因子 {result.profitFactor ?? '—'}
            </div>
          </div>
        </div>
      )}

      {result && job && (
        <div className="toolbar" style={{ marginTop: 16 }}>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              const q = new URLSearchParams({
                new: '1',
                strategyPublicId: strategy.publicId,
                instrumentId: job.instrumentId,
                interval: job.interval,
                amount: job.initialCash,
              });
              navigate(`/trades?${q.toString()}`);
            }}
          >
            用此参数建交易
          </button>
          <span className="small muted">
            交易金额默认取回测初始资金，可在新建弹窗中调整并选择账户
          </span>
        </div>
      )}

      {equity.length > 0 && (
        <div style={{ marginTop: 16 }}>
          <div className="eyebrow">权益曲线</div>
          <EquityChart points={equity} />
        </div>
      )}
    </div>
  );
}
