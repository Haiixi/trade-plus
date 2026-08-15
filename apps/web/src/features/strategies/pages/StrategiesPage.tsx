import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import { fetchAccounts as fetchPaperAccounts } from '../../paper/api';
import type { AccountSummary } from '../../paper/types';
import { fetchConnections } from '../../exchange/api';
import type { Connection } from '../../exchange/types';
import {
  createStrategy,
  createStrategyVersion,
  fetchSignals,
  fetchStrategies,
  fetchStrategy,
  pauseStrategy,
  resumeStrategy,
  updateStrategyExecution,
} from '../api';
import type { Instrument } from '../../markets/types';
import { BacktestPanel } from '../components/BacktestPanel';
import { ScreeningPanel } from '../components/ScreeningPanel';
import { StrategyEditor } from '../components/StrategyEditor';
import { SAMPLE_ON_BAR_SOURCE } from '../sampleSource';
import type {
  AssetClass,
  CreateStrategyBody,
  ExecutionMode,
  Signal,
  StrategyDetail,
  StrategyDialect,
  StrategyInterval,
  StrategyStatus,
  StrategySummary,
} from '../types';

type WorkspaceTab = 'about' | 'code' | 'signals' | 'backtest' | 'screening';
type Mode = 'browse' | 'create';

const INTERVALS: StrategyInterval[] = ['1d', '1w', '1M', '1y', '1h'];

function statusBadgeClass(status: StrategyStatus): string {
  if (status === 'ACTIVE') return 'badge badge-success';
  if (status === 'PAUSED') return 'badge badge-warn';
  if (status === 'ERROR') return 'badge badge-danger';
  return 'badge';
}

function payloadReason(payload: Record<string, unknown> | null): string {
  if (!payload) return '—';
  const reason = payload.reason;
  return typeof reason === 'string' ? reason : JSON.stringify(payload);
}

function emptyCreateForm(): CreateStrategyBody {
  return {
    name: '',
    assetClass: 'CRYPTO',
    instrumentId: 'BINANCE:SPOT:BTCUSDT',
    interval: '1h',
    dialect: 'PYTHON',
    sourceText: SAMPLE_ON_BAR_SOURCE,
  };
}

export function StrategiesPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const queryId = searchParams.get('id');

  const [items, setItems] = useState<StrategySummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<StrategyDetail | null>(null);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [tab, setTab] = useState<WorkspaceTab>('about');
  const [mode, setMode] = useState<Mode>('browse');
  const creatingRef = useRef(false);
  const [form, setForm] = useState<CreateStrategyBody>(emptyCreateForm);
  const [listError, setListError] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [loadingSignals, setLoadingSignals] = useState(false);
  const [pending, setPending] = useState(false);
  const [draftSource, setDraftSource] = useState('');
  const [saveError, setSaveError] = useState<string | null>(null);
  const [execMode, setExecMode] = useState<ExecutionMode>('OFF');
  const [execAccountId, setExecAccountId] = useState('');
  const [execQty, setExecQty] = useState('');
  const [execConnectionId, setExecConnectionId] = useState('');
  const [execError, setExecError] = useState<string | null>(null);
  const [execSaving, setExecSaving] = useState(false);
  const [paperAccounts, setPaperAccounts] = useState<AccountSummary[]>([]);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [mobilePane, setMobilePane] = useState<'list' | 'detail'>(queryId ? 'detail' : 'list');

  const selected = useMemo(
    () => items.find((s) => s.publicId === selectedId) ?? null,
    [items, selectedId],
  );

  const loadList = useCallback(async () => {
    setListError(null);
    setLoadingList(true);
    try {
      const list = await fetchStrategies();
      setItems(list);
      return list;
    } catch (err) {
      if (err instanceof ApiError) setListError(`${err.code}: ${err.message}`);
      else setListError('加载策略列表失败');
      return [] as StrategySummary[];
    } finally {
      setLoadingList(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const list = await loadList();
      if (cancelled || creatingRef.current) return;
      const next =
        queryId && list.some((s) => s.publicId === queryId)
          ? queryId
          : (list[0]?.publicId ?? null);
      setSelectedId(next);
    })();
    return () => {
      cancelled = true;
    };
  }, [queryId, loadList]);

  useEffect(() => {
    if (mode === 'create' || !selectedId) {
      setDetail(null);
      setDetailError(null);
      if (mode !== 'create') setMobilePane('list');
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    setDetailError(null);
    fetchStrategy(selectedId)
      .then((d) => {
        if (!cancelled) setDetail(d);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError) {
          if (err.status === 404) setDetailError('策略不存在或无权访问');
          else setDetailError(`${err.code}: ${err.message}`);
        } else setDetailError('加载策略详情失败');
      })
      .finally(() => {
        if (!cancelled) setLoadingDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, mode]);

  useEffect(() => {
    if (mode === 'create' || !selectedId || tab !== 'signals') {
      return;
    }
    let cancelled = false;
    setLoadingSignals(true);
    fetchSignals(selectedId)
      .then((rows) => {
        if (!cancelled) setSignals(rows);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError) setActionError(`${err.code}: ${err.message}`);
        else setActionError('加载信号失败');
      })
      .finally(() => {
        if (!cancelled) setLoadingSignals(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, tab, mode]);

  useEffect(() => {
    if (mode !== 'browse' || !selectedId || tab !== 'code') return;
    setSaveError(null);
  }, [selectedId, tab, mode]);

  useEffect(() => {
    if (mode !== 'browse' || !selectedId || tab !== 'code' || !detail) return;
    setDraftSource(detail.latestVersion?.sourceText ?? '');
  }, [selectedId, tab, detail?.latestVersion?.sourceText, mode]);

  useEffect(() => {
    if (!detail?.execution) {
      setExecMode('OFF');
      setExecAccountId('');
      setExecQty('');
      setExecConnectionId('');
      setExecError(null);
      return;
    }
    const ex = detail.execution;
    const mode =
      ex.mode === 'PAPER' || ex.mode === 'LIVE' ? (ex.mode as ExecutionMode) : 'OFF';
    setExecMode(mode);
    setExecAccountId(ex.accountPublicId ?? '');
    setExecQty(ex.qty ?? '');
    setExecConnectionId(ex.connectionPublicId ?? '');
    setExecError(null);
  }, [detail?.publicId, detail?.execution]);

  useEffect(() => {
    if (mode !== 'browse' || tab !== 'about' || !detail) return;
    let cancelled = false;
    Promise.all([fetchPaperAccounts(), fetchConnections()])
      .then(([rows, conns]) => {
        if (cancelled) return;
        setPaperAccounts(rows);
        setConnections(conns);
      })
      .catch(() => {
        if (cancelled) return;
        setPaperAccounts([]);
        setConnections([]);
      });
    return () => {
      cancelled = true;
    };
  }, [mode, tab, detail?.publicId]);

  const paperAccountsForStrategy = useMemo(() => {
    if (!detail) return [] as AccountSummary[];
    return paperAccounts.filter((a) => a.assetClass === detail.assetClass);
  }, [paperAccounts, detail]);

  function selectStrategy(id: string) {
    creatingRef.current = false;
    setMode('browse');
    setSelectedId(id);
    setMobilePane('detail');
    setTab('about');
    setActionError(null);
    setFormError(null);
    navigate(`/strategies?id=${encodeURIComponent(id)}`, { replace: true });
  }

  function startCreate(from?: StrategyDetail | null) {
    creatingRef.current = true;
    setMode('create');
    setSelectedId(null);
    setMobilePane('detail');
    setDetail(null);
    setTab('code');
    setActionError(null);
    setFormError(null);
    setForm({
      ...emptyCreateForm(),
      name: from ? `${from.name}-copy` : '',
      assetClass: from?.assetClass ?? 'CRYPTO',
      instrumentId: from?.instrumentId ?? 'BINANCE:SPOT:BTCUSDT',
      interval: (from?.interval as StrategyInterval) || '1h',
      dialect: (from?.latestVersion?.dialect as StrategyDialect) || 'PYTHON',
      sourceText: from?.latestVersion?.sourceText ?? SAMPLE_ON_BAR_SOURCE,
    });
    navigate('/strategies', { replace: true });
  }

  function onPickInstrument(inst: Instrument) {
    startCreate();
    setForm((f) => ({
      ...f,
      instrumentId: inst.instrumentId,
      assetClass: inst.assetClass,
    }));
  }

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    if (!form.name.trim()) {
      setFormError('请输入策略名称');
      return;
    }
    if (!form.instrumentId.trim()) {
      setFormError('请输入 instrumentId');
      return;
    }
    if (!form.sourceText.trim()) {
      setFormError('请输入策略源码');
      return;
    }
    setPending(true);
    try {
      const created = await createStrategy({
        ...form,
        name: form.name.trim(),
        instrumentId: form.instrumentId.trim(),
      });
      creatingRef.current = false;
      await loadList();
      setMode('browse');
      setSelectedId(created.publicId);
      setMobilePane('detail');
      setDetail(created);
      setTab('about');
      navigate(`/strategies?id=${encodeURIComponent(created.publicId)}`, { replace: true });
      if (created.status === 'ERROR') {
        setActionError(
          created.lastError ||
            created.latestVersion?.transpileError ||
            '策略已创建但处于 ERROR',
        );
      }
    } catch (err) {
      if (err instanceof ApiError) setFormError(`${err.code}: ${err.message}`);
      else setFormError('创建失败');
    } finally {
      setPending(false);
    }
  }

  async function onPause() {
    if (!selectedId) return;
    setPending(true);
    setActionError(null);
    try {
      const updated = await pauseStrategy(selectedId);
      setDetail(updated);
      await loadList();
    } catch (err) {
      if (err instanceof ApiError) setActionError(err.message);
      else setActionError('暂停失败');
    } finally {
      setPending(false);
    }
  }

  async function onResume() {
    if (!selectedId) return;
    setPending(true);
    setActionError(null);
    try {
      const updated = await resumeStrategy(selectedId);
      setDetail(updated);
      await loadList();
    } catch (err) {
      if (err instanceof ApiError) setActionError(err.message);
      else setActionError('恢复失败');
    } finally {
      setPending(false);
    }
  }

  async function onSaveSource() {
    if (!selectedId) return;
    setSaveError(null);
    if (!draftSource.trim()) {
      setSaveError('请输入策略源码');
      return;
    }
    setPending(true);
    try {
      const updated = await createStrategyVersion(selectedId, draftSource);
      setDetail(updated);
      setDraftSource(updated.latestVersion?.sourceText ?? draftSource);
      await loadList();
      if (updated.status === 'ERROR') {
        setSaveError(
          updated.lastError ||
            updated.latestVersion?.transpileError ||
            '保存后策略处于 ERROR',
        );
      }
    } catch (err) {
      if (err instanceof ApiError) setSaveError(`${err.code}: ${err.message}`);
      else setSaveError('保存失败');
    } finally {
      setPending(false);
    }
  }

  const activeConnections = useMemo(
    () => connections.filter((c) => c.status === 'ACTIVE'),
    [connections],
  );

  async function onSaveExecution(e: FormEvent) {
    e.preventDefault();
    if (!selectedId) return;
    setExecError(null);
    if (execMode === 'PAPER' || execMode === 'LIVE') {
      if (!execAccountId) {
        setExecError('请选择账户');
        return;
      }
      if (!execQty.trim()) {
        setExecError('请输入固定下单数量');
        return;
      }
    }
    if (execMode === 'LIVE' && !execConnectionId) {
      setExecError('LIVE 须选择已校验 ACTIVE 的交易所连接（账户页）');
      return;
    }
    setExecSaving(true);
    try {
      const updated = await updateStrategyExecution(
        selectedId,
        execMode === 'OFF'
          ? { mode: 'OFF' }
          : {
              mode: execMode,
              accountPublicId: execAccountId,
              qty: execQty.trim(),
              ...(execMode === 'LIVE' ? { connectionPublicId: execConnectionId } : {}),
            },
      );
      setDetail(updated);
    } catch (err) {
      if (err instanceof ApiError) setExecError(`${err.code}: ${err.message}`);
      else setExecError('保存执行配置失败');
    } finally {
      setExecSaving(false);
    }
  }

  const status = detail?.status ?? selected?.status;

  return (
    <AppShell activeNav="strategy" marketId="cn-stock">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">策略实验室</div>
            <h1 className="page-title">策略工作区</h1>
            <p className="page-subtitle">
              对接 P2：创建 PYTHON 策略、编辑保存源码、暂停/恢复、信号只读。
            </p>
          </div>
          <div className="page-actions">
            <button type="button" className="btn btn-primary" onClick={() => startCreate()}>
              新建策略
            </button>
          </div>
        </header>

        {listError && (
          <p className="muted" role="alert" style={{ marginBottom: 12 }}>
            {listError}
          </p>
        )}

        <div className={`strategy-layout ${mobilePane === 'detail' ? 'mobile-detail' : 'mobile-list'}`}>
          <aside className="panel panel-flat master-pane">
            <div className="panel-head">
              <h2 className="panel-title">策略列表</h2>
              <span className="badge">{loadingList ? '…' : `${items.length} 个`}</span>
            </div>
            <div className="strategy-list">
              {!loadingList && items.length === 0 && (
                <p className="small muted" style={{ padding: 12 }}>
                  暂无策略。点击「新建策略」，或检查后端与登录态。
                </p>
              )}
              {items.map((s) => (
                <button
                  key={s.publicId}
                  type="button"
                  className={`strategy-item${
                    mode === 'browse' && selectedId === s.publicId ? ' is-active' : ''
                  }`}
                  onClick={() => selectStrategy(s.publicId)}
                >
                  <strong>{s.name}</strong>
                  <span className="small muted">
                    {s.status} · {s.instrumentId} · {s.interval}
                  </span>
                </button>
              ))}
            </div>
          </aside>

          <section className="panel detail-pane">
            <button
              type="button"
              className="mobile-back"
              onClick={() => {
                if (mode === 'create') {
                  creatingRef.current = false;
                  setMode('browse');
                  setFormError(null);
                  setActionError(null);
                }
                setMobilePane('list');
              }}
            >
              ← 返回列表
            </button>
            {mode === 'create' ? (
              <>
                <div className="panel-head">
                  <div>
                    <h2 className="panel-title">新建策略</h2>
                    <div className="small muted">提交后由服务端语法校验；失败仍会落库为 ERROR。</div>
                  </div>
                </div>
                <form className="tab-panel is-active" onSubmit={(e) => void onCreate(e)}>
                  <div className="form-grid">
                    <div className="field">
                      <label htmlFor="st-name">名称</label>
                      <input
                        id="st-name"
                        className="input"
                        value={form.name}
                        onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                        maxLength={128}
                        required
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="st-asset">资产类别</label>
                      <select
                        id="st-asset"
                        className="select"
                        value={form.assetClass}
                        onChange={(e) =>
                          setForm((f) => ({ ...f, assetClass: e.target.value as AssetClass }))
                        }
                      >
                        <option value="CRYPTO">CRYPTO</option>
                        <option value="CN_STOCK">CN_STOCK</option>
                      </select>
                    </div>
                    <div className="field">
                      <label htmlFor="st-inst">instrumentId</label>
                      <input
                        id="st-inst"
                        className="input mono"
                        value={form.instrumentId}
                        onChange={(e) => setForm((f) => ({ ...f, instrumentId: e.target.value }))}
                        placeholder="BINANCE:SPOT:BTCUSDT"
                        required
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="st-iv">周期</label>
                      <select
                        id="st-iv"
                        className="select"
                        value={form.interval}
                        onChange={(e) =>
                          setForm((f) => ({
                            ...f,
                            interval: e.target.value as StrategyInterval,
                          }))
                        }
                      >
                        {INTERVALS.map((iv) => (
                          <option key={iv} value={iv}>
                            {iv}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="field">
                      <label htmlFor="st-dialect">方言</label>
                      <select
                        id="st-dialect"
                        className="select"
                        value={form.dialect}
                        onChange={(e) =>
                          setForm((f) => ({
                            ...f,
                            dialect: e.target.value as StrategyDialect,
                          }))
                        }
                      >
                        <option value="PYTHON">PYTHON</option>
                        <option value="PINE_LIKE">PINE_LIKE（预期 ERROR）</option>
                      </select>
                    </div>
                  </div>
                  <div style={{ marginTop: 16 }}>
                    <div className="eyebrow">源码</div>
                    <StrategyEditor
                      value={form.sourceText}
                      onChange={(v) => setForm((f) => ({ ...f, sourceText: v }))}
                    />
                  </div>
                  {formError && (
                    <p className="muted" role="alert" style={{ marginTop: 12 }}>
                      {formError}
                    </p>
                  )}
                  <div className="toolbar" style={{ marginTop: 16 }}>
                    <button type="submit" className="btn btn-primary" disabled={pending}>
                      {pending ? '提交中…' : '创建'}
                    </button>
                    <button
                      type="button"
                      className="btn"
                      disabled={pending}
                      onClick={() => {
                        creatingRef.current = false;
                        setMode('browse');
                        setFormError(null);
                        void loadList().then((list) => {
                          const id = list[0]?.publicId ?? null;
                          setSelectedId(id);
                          if (id) {
                            navigate(`/strategies?id=${encodeURIComponent(id)}`, {
                              replace: true,
                            });
                          }
                        });
                      }}
                    >
                      取消
                    </button>
                  </div>
                </form>
              </>
            ) : !selectedId ? (
              <div className="tab-panel is-active">
                <p className="muted">从左侧选择策略，或新建一条 PYTHON 策略。</p>
              </div>
            ) : (
              <>
                <div className="panel-head">
                  <div>
                    <h2 className="panel-title">{detail?.name ?? selected?.name ?? '…'}</h2>
                    <div className="small muted">
                      {status && <span className={statusBadgeClass(status)}>{status}</span>}{' '}
                      <span className="mono">{detail?.instrumentId ?? selected?.instrumentId}</span>{' '}
                      · {detail?.interval ?? selected?.interval}
                    </div>
                  </div>
                  <div className="toolbar-group">
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={pending || status !== 'ACTIVE'}
                      onClick={() => void onPause()}
                    >
                      暂停
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={pending || (status !== 'PAUSED' && status !== 'ERROR')}
                      onClick={() => void onResume()}
                    >
                      恢复
                    </button>
                  </div>
                </div>

                <div className="workspace-tabs" role="tablist">
                  {(
                    [
                      ['about', '说明'],
                      ['code', '代码'],
                      ['signals', '信号'],
                      ['backtest', '回测'],
                      ['screening', '选股'],
                    ] as const
                  ).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      role="tab"
                      className={`workspace-tab${tab === key ? ' is-active' : ''}`}
                      aria-selected={tab === key}
                      onClick={() => {
                        setTab(key);
                        setActionError(null);
                      }}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                {actionError && (
                  <p className="muted" role="alert" style={{ padding: '8px 16px 0' }}>
                    {actionError}
                  </p>
                )}
                {detailError && (
                  <p className="muted" role="alert" style={{ padding: '8px 16px 0' }}>
                    {detailError}
                  </p>
                )}

                {tab === 'about' && (
                  <div className="tab-panel is-active">
                    {loadingDetail && <p className="muted">加载中…</p>}
                    {detail && (
                      <div className="grid-2">
                        <div>
                          <div className="eyebrow">元数据</div>
                          <div className="snapshot-list" style={{ marginTop: 12 }}>
                            <div className="snapshot-row">
                              <span>publicId</span>
                              <span className="mono small">{detail.publicId}</span>
                            </div>
                            <div className="snapshot-row">
                              <span>assetClass</span>
                              <span>{detail.assetClass}</span>
                            </div>
                            <div className="snapshot-row">
                              <span>errorCount</span>
                              <span>{detail.errorCount}</span>
                            </div>
                            <div className="snapshot-row">
                              <span>updatedAt</span>
                              <span className="mono small">{detail.updatedAt}</span>
                            </div>
                          </div>
                          {detail.lastError && (
                            <p className="muted" style={{ marginTop: 12 }}>
                              lastError: {detail.lastError}
                            </p>
                          )}

                          <div className="eyebrow" style={{ marginTop: 28 }}>
                            执行配置
                          </div>
                          <form
                            className="form-grid"
                            style={{ marginTop: 12 }}
                            onSubmit={(e) => void onSaveExecution(e)}
                          >
                            <div className="field">
                              <label htmlFor="exec-mode">mode</label>
                              <select
                                id="exec-mode"
                                className="select"
                                value={execMode}
                                onChange={(e) => setExecMode(e.target.value as ExecutionMode)}
                              >
                                <option value="OFF">OFF</option>
                                <option value="PAPER">PAPER</option>
                                <option value="LIVE">LIVE</option>
                              </select>
                            </div>
                            {(execMode === 'PAPER' || execMode === 'LIVE') && (
                              <>
                                <div className="field">
                                  <label htmlFor="exec-account">账户</label>
                                  <select
                                    id="exec-account"
                                    className="select"
                                    value={execAccountId}
                                    onChange={(e) => setExecAccountId(e.target.value)}
                                    required
                                  >
                                    <option value="">选择同 assetClass 账户</option>
                                    {paperAccountsForStrategy.map((a) => (
                                      <option key={a.publicId} value={a.publicId}>
                                        {(a.name?.trim() || a.assetClass)} · {a.cash} {a.currency} ·{' '}
                                        {a.publicId.slice(0, 8)}…
                                      </option>
                                    ))}
                                  </select>
                                </div>
                                <div className="field">
                                  <label htmlFor="exec-qty">固定数量 qty</label>
                                  <input
                                    id="exec-qty"
                                    className="input mono"
                                    value={execQty}
                                    onChange={(e) => setExecQty(e.target.value)}
                                    placeholder={
                                      detail.assetClass === 'CN_STOCK' ? '100' : '0.01'
                                    }
                                    required
                                  />
                                </div>
                              </>
                            )}
                            {execMode === 'LIVE' && (
                              <div className="field field-span-2">
                                <label htmlFor="exec-conn">交易所连接（须 ACTIVE）</label>
                                <select
                                  id="exec-conn"
                                  className="select"
                                  value={execConnectionId}
                                  onChange={(e) => setExecConnectionId(e.target.value)}
                                  required
                                >
                                  <option value="">选择连接</option>
                                  {activeConnections.map((c) => (
                                    <option key={c.publicId} value={c.publicId}>
                                      {c.venue} · {c.network} · {c.label || c.publicId.slice(0, 8)}
                                    </option>
                                  ))}
                                </select>
                                <p className="small muted" style={{ marginTop: 6 }}>
                                  LIVE 下单默认关闭（engine 需 TRADEPULSE_LIVE_TRADING=1）。连接在账户页添加并校验。
                                </p>
                              </div>
                            )}
                            {execError && (
                              <p className="field-error field-span-2" role="alert">
                                {execError}
                              </p>
                            )}
                            <div className="field field-span-2">
                              <button
                                type="submit"
                                className="btn btn-sm btn-primary"
                                disabled={execSaving || pending}
                              >
                                {execSaving ? '保存中…' : '保存执行配置'}
                              </button>
                            </div>
                          </form>
                        </div>
                        <div className="panel panel-flat">
                          <div className="panel-head">
                            <h3 className="panel-title">最新版本</h3>
                          </div>
                          <div className="panel-body">
                            {detail.latestVersion ? (
                              <div className="snapshot-list">
                                <div className="snapshot-row">
                                  <span>versionNo</span>
                                  <span>{detail.latestVersion.versionNo}</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>dialect</span>
                                  <span>{detail.latestVersion.dialect}</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>transpile</span>
                                  <span>{detail.latestVersion.transpileStatus}</span>
                                </div>
                                {detail.latestVersion.transpileError && (
                                  <div className="snapshot-row">
                                    <span>transpileError</span>
                                    <span className="small">{detail.latestVersion.transpileError}</span>
                                  </div>
                                )}
                              </div>
                            ) : (
                              <p className="muted">无版本信息</p>
                            )}
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {tab === 'code' && (
                  <div className="tab-panel is-active">
                    <div className="toolbar" style={{ marginBottom: 12 }}>
                      <button
                        type="button"
                        className="btn btn-sm btn-primary"
                        disabled={pending || !detail}
                        onClick={() => void onSaveSource()}
                      >
                        {pending ? '保存中…' : '保存'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={pending || !detail}
                        onClick={() => startCreate(detail)}
                      >
                        以此新建
                      </button>
                    </div>
                    {saveError && (
                      <p className="muted" role="alert" style={{ marginBottom: 12 }}>
                        {saveError}
                      </p>
                    )}
                    {loadingDetail ? (
                      <p className="muted">加载中…</p>
                    ) : (
                      <StrategyEditor
                        value={draftSource || '# 无源码'}
                        onChange={setDraftSource}
                      />
                    )}
                  </div>
                )}

                {tab === 'signals' && (
                  <div className="tab-panel is-active">
                    {loadingSignals && <p className="muted">加载信号…</p>}
                    {!loadingSignals && signals.length === 0 && (
                      <p className="muted">暂无信号。ACTIVE 策略在 runner 收到 K 线后会写入。</p>
                    )}
                    {signals.length > 0 && (
                      <div className="table-wrap">
                        <table className="data-table responsive-cards">
                          <thead>
                            <tr>
                              <th>barTime</th>
                              <th>side</th>
                              <th>strength</th>
                              <th>reason</th>
                            </tr>
                          </thead>
                          <tbody>
                            {signals.map((sig) => (
                              <tr key={`${sig.barTime}-${sig.side}`}>
                                <td className="mono small" data-label="时间">
                                  {sig.barTime}
                                </td>
                                <td data-label="方向">{sig.side}</td>
                                <td className="mono" data-label="强度">
                                  {sig.strength}
                                </td>
                                <td className="small" data-label="原因">
                                  {payloadReason(sig.payload)}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}

                {tab === 'backtest' && (
                  <>
                    {loadingDetail && (
                      <div className="tab-panel is-active">
                        <p className="muted">加载中…</p>
                      </div>
                    )}
                    {!loadingDetail && detail && <BacktestPanel strategy={detail} />}
                    {!loadingDetail && !detail && (
                      <div className="tab-panel is-active">
                        <p className="muted">无法加载策略详情</p>
                      </div>
                    )}
                  </>
                )}

                {tab === 'screening' && <ScreeningPanel onPick={onPickInstrument} />}
              </>
            )}
          </section>
        </div>
      </div>
    </AppShell>
  );
}
