import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { ApiError } from '../../../shared/http';
import {
  cancelBacktest,
  createBacktest,
  fetchBacktest,
  fetchBacktestEquity,
  fetchBacktestResult,
  fetchBacktests,
} from '../backtestApi';
import type { BacktestJob, BacktestResult, EquityPoint } from '../backtestTypes';
import type { StrategyDetail } from '../types';
import { EquityChart } from './EquityChart';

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
  const defaults = defaultRange();
  const [startLocal, setStartLocal] = useState(defaults.start);
  const [endLocal, setEndLocal] = useState(defaults.end);
  const [initialCash, setInitialCash] = useState('10000');
  const [allowGaps, setAllowGaps] = useState(false);
  const [followLive, setFollowLive] = useState(false);
  const [job, setJob] = useState<BacktestJob | null>(null);
  const [history, setHistory] = useState<BacktestJob[]>([]);
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [equity, setEquity] = useState<EquityPoint[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  const canRun = strategy.status === 'ACTIVE';

  const loadHistory = useCallback(async () => {
    try {
      const all = await fetchBacktests();
      setHistory(
        all
          .filter((j) => j.strategyPublicId === strategy.publicId)
          .slice(0, 12),
      );
    } catch {
      // non-fatal
    }
  }, [strategy.publicId]);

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
            setError(`${err.code}: ${err.message}`);
          }
        }
      } else if (status !== 'RUNNING') {
        setResult(null);
        setEquity([]);
      }
    },
    [],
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
        if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      }
    };
    const id = window.setInterval(() => void tick(), 2000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [job, loadOutcome, loadHistory]);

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
      setError('仅 ACTIVE 策略可创建回测');
      return;
    }
    setPending(true);
    try {
      const created = await createBacktest({
        strategyPublicId: strategy.publicId,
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
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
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
      if (err instanceof ApiError) setError(err.message);
      else setError('取消失败');
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="tab-panel is-active">
      <div className="eyebrow">回测</div>
      <p className="small muted" style={{ marginBottom: 12 }}>
        标的/周期取自策略：{' '}
        <span className="mono">
          {strategy.instrumentId} · {strategy.interval}
        </span>
        。需本机/部署侧 backtest worker 认领任务。
      </p>

      {!canRun && (
        <p className="muted" role="status">
          当前状态 {strategy.status}，不可创建回测（需 ACTIVE）。
        </p>
      )}

      <form className="form-grid" onSubmit={(e) => void onSubmit(e)}>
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
            allowGaps（缺 bar 跳过）
          </label>
        </div>
        <div className="field" style={{ display: 'flex', alignItems: 'end' }}>
          <label className="small" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <input
              type="checkbox"
              checked={followLive}
              onChange={(e) => setFollowLive(e.target.checked)}
            />
            followLive（历史回放后增量跟踪）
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
        <p className="muted" role="alert" style={{ marginTop: 12 }}>
          {error}
        </p>
      )}

      {history.length > 0 && (
        <div style={{ marginTop: 20 }}>
          <div className="eyebrow">最近任务</div>
          <div className="strategy-list" style={{ marginTop: 8 }}>
            {history.map((h) => (
              <button
                key={h.publicId}
                type="button"
                className={`strategy-item${job?.publicId === h.publicId ? ' is-active' : ''}`}
                onClick={() => void selectJob(h)}
              >
                <strong>
                  {h.status} · {h.barCount ?? '—'} bars
                </strong>
                <span className="small muted mono">
                  {h.startTime.slice(0, 10)} → {h.endTime.slice(0, 10)}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      {job && (
        <div style={{ marginTop: 20 }}>
          <div className="snapshot-list">
            <div className="snapshot-row">
              <span>status</span>
              <span className="badge">
                {job.status}
                {job.status === 'RUNNING' && job.followLive ? ' · 增量中' : ''}
              </span>
            </div>
            <div className="snapshot-row">
              <span>followLive</span>
              <span>{job.followLive ? 'yes' : 'no'}</span>
            </div>
            <div className="snapshot-row">
              <span>publicId</span>
              <span className="mono small">{job.publicId}</span>
            </div>
            <div className="snapshot-row">
              <span>barCount</span>
              <span>{job.barCount ?? '—'}</span>
            </div>
            <div className="snapshot-row">
              <span>dataAsOf</span>
              <span className="mono small">{job.dataAsOf ?? '—'}</span>
            </div>
          </div>
          {job.errorMessage && (
            <p className="muted" style={{ marginTop: 12 }}>
              {job.errorMessage}
            </p>
          )}
        </div>
      )}

      {result && (
        <div className="metric-strip" style={{ marginTop: 16 }}>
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
            <div className="metric-value mono">{result.maxDrawdown}</div>
          </div>
          <div className="metric">
            <div className="metric-label">交易次数</div>
            <div className="metric-value">{result.tradeCount}</div>
          </div>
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
