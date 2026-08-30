import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import {
  createStrategy,
  createStrategyVersion,
  fetchSignals,
  fetchStrategies,
  fetchStrategy,
  pauseStrategy,
  resumeStrategy,
} from '../api';
import type { Instrument } from '../../markets/types';
import { BacktestPanel } from '../components/BacktestPanel';
import { ScreeningPanel } from '../components/ScreeningPanel';
import { StrategyEditor } from '../components/StrategyEditor';
import { SAMPLE_ON_BAR_SOURCE, sampleSourceForDialect } from '../sampleSource';
import type {
  AssetClass,
  CreateStrategyBody,
  Signal,
  StrategyDetail,
  StrategyDialect,
  StrategyStatus,
  StrategySummary,
} from '../types';

type WorkspaceTab = 'about' | 'code' | 'signals' | 'backtest' | 'screening';
type Mode = 'browse' | 'create';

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
      dialect: (from?.latestVersion?.dialect as StrategyDialect) || 'PYTHON',
      sourceText: from?.latestVersion?.sourceText ?? SAMPLE_ON_BAR_SOURCE,
    });
    navigate('/strategies', { replace: true });
  }

  function onPickInstrument(inst: Instrument) {
    const ac = inst.assetClass === 'CN_STOCK' ? 'CN_STOCK' : 'CRYPTO';
    const q = new URLSearchParams({
      ac,
      tab: 'subscriptions',
      instrumentId: inst.instrumentId,
    });
    navigate(`/paper?${q}`);
  }

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    if (!form.name.trim()) {
      setFormError('请输入策略名称');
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

  const status = detail?.status ?? selected?.status;

  return (
    <AppShell activeNav="strategy" marketId="cn-stock">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">策略实验室</div>
            <h1 className="page-title">策略工作区</h1>
            <p className="page-subtitle">
              策略是可版本化的 on_bar 基建库。挂载标的与执行配置在模拟盘的「策略订阅」。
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
                    {s.status} · {s.assetClass}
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
                    <div className="small muted">提交后语法校验 / 方言转译；失败仍会落库为 ERROR。</div>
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
                      <label htmlFor="st-dialect">方言</label>
                      <select
                        id="st-dialect"
                        className="select"
                        value={form.dialect}
                        onChange={(e) => {
                          const dialect = e.target.value as StrategyDialect;
                          setForm((f) => ({
                            ...f,
                            dialect,
                            sourceText: sampleSourceForDialect(dialect),
                          }));
                        }}
                      >
                        <option value="PYTHON">PYTHON</option>
                        <option value="PINE_SCRIPT">PINE_SCRIPT（子集转译）</option>
                        <option value="PINE_LIKE">PINE_LIKE（同 Pine 子集）</option>
                        <option value="AISCRIPT">AISCRIPT（JSON IR）</option>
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
                      {detail?.assetClass ?? selected?.assetClass}
                      {detail?.subscriptions && detail.subscriptions.length > 0
                        ? ` · ${detail.subscriptions.length} 个订阅`
                        : ''}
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
                      ['screening', '选标的'],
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
                            运行挂载
                          </div>
                          <p className="small muted" style={{ marginTop: 12 }}>
                            标的、周期与 PAPER/LIVE 执行已迁到模拟盘订阅。
                          </p>
                          <p style={{ marginTop: 8 }}>
                            <Link
                              className="btn btn-sm btn-primary"
                              to={`/paper?ac=${encodeURIComponent(detail.assetClass)}&tab=subscriptions`}
                            >
                              在模拟盘挂载
                            </Link>
                          </p>
                          {detail.subscriptions && detail.subscriptions.length > 0 ? (
                            <div className="snapshot-list" style={{ marginTop: 12 }}>
                              {detail.subscriptions.map((sub) => (
                                <div className="snapshot-row" key={sub.publicId}>
                                  <span className="mono small">
                                    {sub.instrumentId} · {sub.interval}
                                  </span>
                                  <span>
                                    {sub.status} · {sub.execution.mode}
                                  </span>
                                </div>
                              ))}
                            </div>
                          ) : null}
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
                      <p className="muted">
                        暂无信号。请确认策略 ACTIVE、已挂模拟盘订阅，且{' '}
                        <code className="mono">strategy_runner</code> 在跑。{' '}
                        <Link to="/paper">去模拟盘订阅</Link>
                        {' · '}
                        <Link to="/tasks">看任务中心</Link>
                      </p>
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
