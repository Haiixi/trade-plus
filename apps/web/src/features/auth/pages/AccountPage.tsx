import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import {
  fetchRecomputeJob,
  importCsv,
  startRecompute,
} from '../../markets/api';
import type { AssetClass, CandleInterval, RecomputeJob } from '../../markets/types';
import { AppShell } from '../../shell/AppShell';
import { useAuth } from '../AuthContext';

export function AccountPage() {
  const { user, refreshMe, logout, logoutAll, changePassword } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [oldPassword, setOldPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [pending, setPending] = useState(false);

  const [instrumentsFile, setInstrumentsFile] = useState<File | null>(null);
  const [candlesFile, setCandlesFile] = useState<File | null>(null);
  const [importMsg, setImportMsg] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);

  const [recomputeAssetClass, setRecomputeAssetClass] = useState<AssetClass>('CN_STOCK');
  const [recomputeIntervals, setRecomputeIntervals] = useState<CandleInterval[]>(['1d']);
  const [job, setJob] = useState<RecomputeJob | null>(null);
  const [recomputeMsg, setRecomputeMsg] = useState<string | null>(null);
  const pollRef = useRef<number | null>(null);

  useEffect(() => {
    refreshMe().catch((err) => {
      if (err instanceof ApiError) {
        setError(`${err.code}: ${err.message}`);
      }
    });
  }, [refreshMe]);

  useEffect(() => {
    return () => {
      if (pollRef.current != null) window.clearInterval(pollRef.current);
    };
  }, []);

  async function onLogout() {
    setPending(true);
    try {
      await logout();
      navigate('/login', { replace: true });
    } finally {
      setPending(false);
    }
  }

  async function onLogoutAll() {
    setPending(true);
    try {
      await logoutAll();
      navigate('/login', { replace: true });
    } finally {
      setPending(false);
    }
  }

  async function onChangePassword(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setPending(true);
    try {
      await changePassword(oldPassword, newPassword);
      navigate('/login', { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(`${err.code}: ${err.message}`);
      } else {
        setError('改密失败');
      }
    } finally {
      setPending(false);
    }
  }

  async function onImport(e: FormEvent) {
    e.preventDefault();
    setImportMsg(null);
    setError(null);
    if (!instrumentsFile && !candlesFile) {
      setImportMsg('请至少选择 instruments 或 candles CSV');
      return;
    }
    setImporting(true);
    try {
      const res = await importCsv({
        instruments: instrumentsFile,
        candles: candlesFile,
      });
      setImportMsg(
        `导入成功：instruments ${res.instrumentsUpserted} · candles ${res.candlesUpserted}` +
          ` · categories ${res.categoriesUpserted} · memberships ${res.membershipsUpserted}`,
      );
      setInstrumentsFile(null);
      setCandlesFile(null);
    } catch (err) {
      if (err instanceof ApiError) setImportMsg(`${err.code}: ${err.message}`);
      else setImportMsg('导入失败');
    } finally {
      setImporting(false);
    }
  }

  function toggleInterval(iv: CandleInterval) {
    setRecomputeIntervals((prev) =>
      prev.includes(iv) ? prev.filter((x) => x !== iv) : [...prev, iv],
    );
  }

  function startPolling(jobId: string) {
    if (pollRef.current != null) window.clearInterval(pollRef.current);
    const tick = async () => {
      try {
        const next = await fetchRecomputeJob(jobId);
        setJob(next);
        if (
          next.status === 'SUCCEEDED' ||
          next.status === 'FAILED' ||
          next.status === 'CANCELLED'
        ) {
          if (pollRef.current != null) {
            window.clearInterval(pollRef.current);
            pollRef.current = null;
          }
        }
      } catch (err) {
        if (err instanceof ApiError) setRecomputeMsg(`${err.code}: ${err.message}`);
        if (pollRef.current != null) {
          window.clearInterval(pollRef.current);
          pollRef.current = null;
        }
      }
    };
    void tick();
    pollRef.current = window.setInterval(() => void tick(), 1500);
  }

  async function onRecompute(e: FormEvent) {
    e.preventDefault();
    setRecomputeMsg(null);
    setError(null);
    if (recomputeIntervals.length === 0) {
      setRecomputeMsg('请至少选择一个周期');
      return;
    }
    try {
      const { jobId } = await startRecompute({
        assetClass: recomputeAssetClass,
        intervals: recomputeIntervals,
      });
      setRecomputeMsg(`已创建任务 ${jobId}`);
      startPolling(jobId);
    } catch (err) {
      if (err instanceof ApiError) setRecomputeMsg(`${err.code}: ${err.message}`);
      else setRecomputeMsg('提交失败');
    }
  }

  return (
    <AppShell activeNav="account" marketId="cn-stock">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">账户</div>
            <h1 className="page-title">会话与安全</h1>
            <p className="page-subtitle">查看当前用户，并管理登录会话。</p>
          </div>
        </header>

        {user ? (
          <section className="placeholder-panel">
            <p>
              <strong>邮箱</strong> {user.email}
            </p>
            <p>
              <strong>publicId</strong> <span className="mono">{user.publicId}</span>
            </p>
            <p>
              <strong>角色</strong> {user.role} · <strong>状态</strong> {user.status}
            </p>
          </section>
        ) : (
          <p>加载用户…</p>
        )}

        {error ? <p className="field-error">{error}</p> : null}

        <div className="account-actions">
          <button className="btn" type="button" onClick={onLogout} disabled={pending}>
            登出
          </button>
          <button className="btn btn-danger" type="button" onClick={onLogoutAll} disabled={pending}>
            登出全部设备
          </button>
        </div>

        <form className="login-fields" style={{ maxWidth: 420, marginTop: 32 }} onSubmit={onChangePassword}>
          <h2>修改密码</h2>
          <div className="field">
            <label htmlFor="oldPassword">旧密码</label>
            <input
              className="input"
              id="oldPassword"
              type="password"
              value={oldPassword}
              onChange={(e) => setOldPassword(e.target.value)}
              required
              minLength={6}
            />
          </div>
          <div className="field">
            <label htmlFor="newPassword">新密码</label>
            <input
              className="input"
              id="newPassword"
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              required
              minLength={6}
            />
          </div>
          <button className="btn btn-primary" type="submit" disabled={pending}>
            确认改密
          </button>
        </form>

        <details className="placeholder-panel" style={{ marginTop: 40, maxWidth: 560 }}>
          <summary className="small muted" style={{ cursor: 'pointer' }}>
            数据工具（CSV 导入 / 指标重算）
          </summary>
          <form style={{ marginTop: 16 }} onSubmit={onImport}>
            <h3 style={{ margin: '0 0 8px' }}>CSV 导入</h3>
            <p className="small muted">可选上传 instruments 与/或 candles（UTF-8，首行为头）。</p>
            <div className="field">
              <label htmlFor="csv-instruments">instruments.csv</label>
              <input
                id="csv-instruments"
                type="file"
                accept=".csv,text/csv"
                onChange={(e) => setInstrumentsFile(e.target.files?.[0] ?? null)}
              />
            </div>
            <div className="field">
              <label htmlFor="csv-candles">candles.csv</label>
              <input
                id="csv-candles"
                type="file"
                accept=".csv,text/csv"
                onChange={(e) => setCandlesFile(e.target.files?.[0] ?? null)}
              />
            </div>
            {importMsg ? <p className="small">{importMsg}</p> : null}
            <button className="btn btn-sm" type="submit" disabled={importing}>
              {importing ? '导入中…' : '上传导入'}
            </button>
          </form>

          <form style={{ marginTop: 28 }} onSubmit={onRecompute}>
            <h3 style={{ margin: '0 0 8px' }}>指标重算</h3>
            <p className="small muted">提交后轮询任务进度；全站同时仅允许有限 RUNNING job。</p>
            <div className="field">
              <label htmlFor="recompute-ac">assetClass</label>
              <select
                className="select"
                id="recompute-ac"
                value={recomputeAssetClass}
                onChange={(e) => setRecomputeAssetClass(e.target.value as AssetClass)}
              >
                <option value="CN_STOCK">CN_STOCK</option>
                <option value="CRYPTO">CRYPTO</option>
              </select>
            </div>
            <div className="field">
              <span className="muted small">intervals</span>
              <div className="toolbar-group" style={{ marginTop: 8 }}>
                {(['1d', '1w', '1M', '1y'] as const).map((iv) => (
                  <label key={iv} className="check-label">
                    <input
                      type="checkbox"
                      checked={recomputeIntervals.includes(iv)}
                      onChange={() => toggleInterval(iv)}
                    />
                    {iv}
                  </label>
                ))}
              </div>
            </div>
            {recomputeMsg ? <p className="small">{recomputeMsg}</p> : null}
            {job ? (
              <p className="small mono">
                {job.jobId} · {job.status} · {job.progressDone}/{job.progressTotal}
                {job.errorMessage ? ` · ${job.errorMessage}` : ''}
              </p>
            ) : null}
            <button className="btn btn-sm" type="submit">
              开始重算
            </button>
          </form>
        </details>
      </div>
    </AppShell>
  );
}
