import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import { enumLabel, EXEC_ENV_LABELS, STRATEGY_STATUS_LABELS, SUBSCRIPTION_STATUS_LABELS } from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { fetchInstruments } from '../../markets/api';
import type { Instrument } from '../../markets/types';
import { fetchConnections } from '../../exchange/api';
import type { Connection } from '../../exchange/types';
import { fetchBooks } from '../../books/api';
import { collectExecutingBookStrategyIds } from '../../position/shadowFormat';
import { loadTradeOptions } from '../../trades/api';
import { fetchStrategies } from '../../strategies/api';
import type {
  AssetClass,
  ExecutionMode,
  StrategyInterval,
  StrategySummary,
} from '../../strategies/types';
import {
  createSubscription,
  deleteSubscription,
  fetchSubscriptions,
  patchSubscription,
  updateSubscriptionExecution,
} from '../../subscriptions/api';
import type { StrategySubscription } from '../../subscriptions/types';
import { fetchAccounts } from '../api';
import type { AccountSummary } from '../types';

const INTERVALS: StrategyInterval[] = ['1m', '5m', '15m', '1h', '4h', '1d', '1w', '1M', '1y'];

type PaperSubscriptionsProps = {
  assetClass: AssetClass;
  prefillInstrumentId?: string | null;
};

export function PaperSubscriptions({
  assetClass,
  prefillInstrumentId,
}: PaperSubscriptionsProps) {
  const { lang, t } = useI18n();
  const [items, setItems] = useState<StrategySubscription[]>([]);
  const [strategies, setStrategies] = useState<StrategySummary[]>([]);
  const [accounts, setAccounts] = useState<AccountSummary[]>([]);
  const [connections, setConnections] = useState<Connection[]>([]);
  /** 已启用执行组合里的策略 publicId 集合（R2 反向冲突提示）；组合加载失败时保持为空 = 不显示徽标。 */
  const [bookConflictIds, setBookConflictIds] = useState<ReadonlySet<string>>(
    () => new Set<string>(),
  );
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState(false);

  // Q-13 旧入口收敛：探测交易管理后端——就绪后本面板只读（开关与执行配置在交易管理完成），
  // 旧后端（options 404 / 405）行为与升级前完全一致；探测中先显示加载态避免按钮闪烁。
  const [tradeBackend, setTradeBackend] = useState<'loading' | 'ready' | 'legacy'>('loading');
  useEffect(() => {
    let cancelled = false;
    loadTradeOptions()
      .then(() => {
        if (!cancelled) setTradeBackend('ready');
      })
      .catch(() => {
        if (!cancelled) setTradeBackend('legacy');
      });
    return () => {
      cancelled = true;
    };
  }, []);
  const readOnly = tradeBackend === 'ready';

  const [showCreate, setShowCreate] = useState(Boolean(prefillInstrumentId));
  const [createStrategyId, setCreateStrategyId] = useState('');
  const [createInterval, setCreateInterval] = useState<StrategyInterval>('1d');
  const [createError, setCreateError] = useState('');
  const [searchQ, setSearchQ] = useState(prefillInstrumentId ?? '');
  const [instrumentId, setInstrumentId] = useState(prefillInstrumentId ?? '');
  const [instrumentLabel, setInstrumentLabel] = useState('');
  const [instHits, setInstHits] = useState<Instrument[]>([]);
  const [instLoading, setInstLoading] = useState(false);

  const [execId, setExecId] = useState<string | null>(null);
  const [execMode, setExecMode] = useState<ExecutionMode>('OFF');
  const [execAccountId, setExecAccountId] = useState('');
  const [execQty, setExecQty] = useState('');
  const [execConnectionId, setExecConnectionId] = useState('');
  const [execError, setExecError] = useState<string | null>(null);
  const [execSaving, setExecSaving] = useState(false);

  const filtered = useMemo(
    () => items.filter((s) => s.assetClass === assetClass),
    [items, assetClass],
  );
  const strategiesForClass = useMemo(
    () => strategies.filter((s) => s.assetClass === assetClass),
    [strategies, assetClass],
  );
  const accountsForClass = useMemo(
    () => accounts.filter((a) => a.assetClass === assetClass),
    [accounts, assetClass],
  );
  const activeConnections = useMemo(
    () => connections.filter((c) => c.status === 'ACTIVE'),
    [connections],
  );

  const load = useCallback(async () => {
    setError(null);
    setLoading(true);
    try {
      const [subs, strats, accts] = await Promise.all([
        fetchSubscriptions(),
        fetchStrategies(),
        fetchAccounts(),
      ]);
      setItems(subs);
      setStrategies(strats);
      setAccounts(accts);
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('加载策略订阅失败');
    } finally {
      setLoading(false);
    }
  }, [lang]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (showCreate && !createStrategyId && strategiesForClass[0]) {
      setCreateStrategyId(strategiesForClass[0].publicId);
    }
  }, [showCreate, createStrategyId, strategiesForClass]);

  useEffect(() => {
    if (assetClass !== 'CRYPTO') {
      setConnections([]);
      return;
    }
    let cancelled = false;
    void fetchConnections()
      .then((rows) => {
        if (!cancelled) setConnections(rows);
      })
      .catch(() => {
        if (!cancelled) setConnections([]);
      });
    return () => {
      cancelled = true;
    };
  }, [assetClass]);

  // R2 反向冲突提示：算出「已启用执行的组合里的策略集合」；组合拉取失败时静默（不显示徽标、不报错）。
  useEffect(() => {
    let cancelled = false;
    void fetchBooks()
      .then((books) => {
        if (!cancelled) setBookConflictIds(collectExecutingBookStrategyIds(books));
      })
      .catch(() => {
        // 静默降级：拿不到组合信息就不显示 ⚠ 徽标
        if (!cancelled) setBookConflictIds(new Set<string>());
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const q = searchQ.trim();
    if (
      instrumentId &&
      instrumentLabel &&
      (q === instrumentId || instrumentLabel.startsWith(q) || q === instrumentLabel.split(' · ')[0])
    ) {
      setInstHits([]);
      return;
    }
    if (q.length < 1) {
      setInstHits([]);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      setInstLoading(true);
      void fetchInstruments({ assetClass, q, page: 0, size: 20 })
        .then((res) => {
          if (!cancelled) setInstHits(res.items);
        })
        .catch(() => {
          if (!cancelled) setInstHits([]);
        })
        .finally(() => {
          if (!cancelled) setInstLoading(false);
        });
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [searchQ, instrumentId, instrumentLabel, assetClass]);

  function openCreate() {
    setCreateStrategyId(strategiesForClass[0]?.publicId ?? '');
    setCreateInterval(assetClass === 'CRYPTO' ? '1h' : '1d');
    setSearchQ('');
    setInstrumentId('');
    setInstrumentLabel('');
    setInstHits([]);
    setCreateError('');
    setShowCreate(true);
  }

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setCreateError('');
    if (!createStrategyId) {
      setCreateError('请选择策略');
      return;
    }
    if (!instrumentId.trim()) {
      setCreateError('请搜索并选择标的');
      return;
    }
    setPending(true);
    try {
      await createSubscription({
        strategyPublicId: createStrategyId,
        instrumentId: instrumentId.trim(),
        interval: createInterval,
      });
      setShowCreate(false);
      await load();
    } catch (err) {
      if (err instanceof ApiError) setCreateError(apiErrorText(err, lang));
      else setCreateError('挂载失败');
    } finally {
      setPending(false);
    }
  }

  async function onToggle(sub: StrategySubscription) {
    setPending(true);
    setError(null);
    try {
      await patchSubscription(sub.publicId, {
        status: sub.status === 'ACTIVE' ? 'PAUSED' : 'ACTIVE',
      });
      await load();
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('更新订阅状态失败');
    } finally {
      setPending(false);
    }
  }

  async function onDelete(sub: StrategySubscription) {
    if (!window.confirm(`删除订阅「${sub.strategyName} · ${sub.instrumentId}」？`)) return;
    setPending(true);
    setError(null);
    try {
      await deleteSubscription(sub.publicId);
      if (execId === sub.publicId) setExecId(null);
      await load();
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('删除订阅失败');
    } finally {
      setPending(false);
    }
  }

  function openExec(sub: StrategySubscription) {
    setExecId(sub.publicId);
    const mode =
      sub.execution.mode === 'PAPER' || sub.execution.mode === 'LIVE'
        ? (sub.execution.mode as ExecutionMode)
        : 'OFF';
    setExecMode(mode);
    setExecAccountId(sub.execution.accountPublicId ?? '');
    setExecQty(sub.execution.qty ?? '');
    setExecConnectionId(sub.execution.connectionPublicId ?? '');
    setExecError(null);
  }

  async function onSaveExecution(e: FormEvent) {
    e.preventDefault();
    if (!execId) return;
    setExecError(null);
    if (execMode === 'PAPER' || execMode === 'LIVE') {
      if (!execAccountId) {
        setExecError('请选择账户');
        return;
      }
    }
    if (execMode === 'LIVE' && !execConnectionId) {
      setExecError('LIVE 须选择已校验 ACTIVE 的交易所连接');
      return;
    }
    setExecSaving(true);
    try {
      await updateSubscriptionExecution(
        execId,
        execMode === 'OFF'
          ? { mode: 'OFF' }
          : {
              mode: execMode,
              accountPublicId: execAccountId,
              // 空值传 undefined：后端把 qty 改为可选，缺省走风险预算自动算手数
              qty: execQty.trim() || undefined,
              ...(execMode === 'LIVE' ? { connectionPublicId: execConnectionId } : {}),
            },
      );
      await load();
    } catch (err) {
      if (err instanceof ApiError) setExecError(apiErrorText(err, lang));
      else setExecError('保存下单环境失败');
    } finally {
      setExecSaving(false);
    }
  }

  const selectedExec = filtered.find((s) => s.publicId === execId) ?? null;

  // Q-13：交易管理后端探测中先显示加载态，避免「暂停 / 执行」按钮先闪现再消失
  if (tradeBackend === 'loading') {
    return (
      <section className="panel" data-testid="subscriptions-probe-loading">
        <div className="panel-body">
          <p className="muted">{t('trades_loading')}</p>
        </div>
      </section>
    );
  }

  return (
    <section className="panel">
      <div className="panel-head">
        <div>
          <h2 className="panel-title">策略订阅</h2>
          <p className="small muted">把策略库挂到标的+周期，并配置 PAPER/LIVE 执行。</p>
        </div>
        <button type="button" className="btn btn-primary btn-sm" onClick={openCreate}>
          挂载策略
        </button>
      </div>
      <div className="panel-body">
        {/* R2：订阅执行与组合执行的分工说明（与 BooksPage 的「分工说明」面板同一视觉风格） */}
        <details className="placeholder-panel" style={{ marginBottom: 16 }}>
          <summary className="small" style={{ cursor: 'pointer', padding: '12px 16px' }}>
            {t('subs_r2_title')}
          </summary>
          <div className="panel-body" style={{ paddingTop: 0 }}>
            <p style={{ margin: '0 0 8px' }}>{t('subs_r2_body')}</p>
          </div>
        </details>
        {error ? <p className="field-error">{error}</p> : null}
        {readOnly ? (
          // Q-13：开启 / 关闭与执行配置只在交易管理完成，这里只读 + 跳转
          <div style={{ marginBottom: 16 }}>
            <p className="small muted" data-testid="subscriptions-readonly-note">
              {t('trades_legacy_readonly_note')}
            </p>
            <Link className="btn btn-sm btn-primary" to="/trades" data-testid="subscriptions-goto-trades">
              {t('trades_goto_trades')}
            </Link>
          </div>
        ) : null}
        {loading ? <p className="muted">加载中…</p> : null}
        {!loading && filtered.length === 0 ? (
          <p className="small muted">当前市场暂无订阅。先在策略页创建策略，再在此挂载。</p>
        ) : null}
        {filtered.length > 0 ? (
          <div className="table-wrap">
            <table className="data-table responsive-cards">
              <thead>
                <tr>
                  <th>策略</th>
                  <th>标的</th>
                  <th>周期</th>
                  <th>状态</th>
                  <th>执行</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((sub) => (
                  <tr key={sub.publicId}>
                    <td data-label="策略">
                      {sub.strategyName}
                      {bookConflictIds.has(sub.strategyPublicId) ? (
                        <span
                          className="badge badge-warn"
                          data-testid="subscription-book-conflict"
                          title={t('subs_conflict_title')}
                          aria-label={t('subs_conflict_title')}
                          style={{ marginLeft: 6 }}
                        >
                          ⚠
                        </span>
                      ) : null}
                    </td>
                    <td className="mono small" data-label="标的">
                      {sub.instrumentId}
                    </td>
                    <td data-label="周期">{sub.interval}</td>
                    <td data-label="状态">{enumLabel(SUBSCRIPTION_STATUS_LABELS, sub.status, lang)}</td>
                    <td data-label="执行">
                    <div className="sub-exec-cell">
                      <span>{enumLabel(EXEC_ENV_LABELS, sub.execution.mode, lang)}</span>
                      {sub.execution.allocationPublicId ? (
                        <span className="chip chip-ok">资金桶</span>
                      ) : (
                        <span className="chip chip-warn">未绑桶</span>
                      )}
                      {sub.execution.maxNotional ? (
                        <span className="muted small">子额度 {sub.execution.maxNotional}</span>
                      ) : null}
                    </div>
                  </td>
                    <td data-label="" className="card-actions">
                      {/* Q-13：旧后端保留暂停 / 恢复与执行配置；交易管理就绪后只读，开关去交易管理 */}
                      {!readOnly ? (
                        <>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            disabled={pending}
                            onClick={() => void onToggle(sub)}
                          >
                            {sub.status === 'ACTIVE' ? '暂停' : '恢复'}
                          </button>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            onClick={() => openExec(sub)}
                          >
                            执行
                          </button>
                        </>
                      ) : null}
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        disabled={pending}
                        onClick={() => void onDelete(sub)}
                      >
                        删除
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}

        {!readOnly && selectedExec ? (
          <form className="form-grid" style={{ marginTop: 16 }} onSubmit={(e) => void onSaveExecution(e)}>
            <div className="field field-span-2">
              <div className="eyebrow">
                {t('order_env')} · {selectedExec.strategyName}
              </div>
              <p className="small muted mono">
                {selectedExec.instrumentId} · {selectedExec.interval}
              </p>
            </div>
            <div className="field">
              <label htmlFor="sub-exec-mode">{t('order_env')}</label>
              <select
                id="sub-exec-mode"
                className="select"
                value={execMode}
                onChange={(e) => setExecMode(e.target.value as ExecutionMode)}
              >
                <option value="OFF">{enumLabel(EXEC_ENV_LABELS, 'OFF', lang)}</option>
                <option value="PAPER">{enumLabel(EXEC_ENV_LABELS, 'PAPER', lang)}</option>
                <option value="LIVE">{enumLabel(EXEC_ENV_LABELS, 'LIVE', lang)}</option>
              </select>
            </div>
            {(execMode === 'PAPER' || execMode === 'LIVE') && (
              <>
                <div className="field">
                  <label htmlFor="sub-exec-account">账户</label>
                  <select
                    id="sub-exec-account"
                    className="select"
                    value={execAccountId}
                    onChange={(e) => setExecAccountId(e.target.value)}
                    required
                  >
                    <option value="">选择同 assetClass 账户</option>
                    {accountsForClass.map((a) => (
                      <option key={a.publicId} value={a.publicId}>
                        {(a.name?.trim() || a.assetClass)} · {a.cash} {a.currency}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="sub-exec-qty">{t('subs_qty_label')}</label>
                  <input
                    id="sub-exec-qty"
                    className="input mono"
                    value={execQty}
                    onChange={(e) => setExecQty(e.target.value)}
                    placeholder={assetClass === 'CN_STOCK' ? '100' : '0.01'}
                  />
                  <p className="small muted" style={{ margin: '4px 0 0' }}>
                    {t('subs_qty_hint')}
                  </p>
                </div>
              </>
            )}
            {execMode === 'LIVE' && (
              <div className="field field-span-2">
                <label htmlFor="sub-exec-conn">交易所连接（须 ACTIVE）</label>
                <select
                  id="sub-exec-conn"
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
              </div>
            )}
            {execError ? (
              <p className="field-error field-span-2" role="alert">
                {execError}
              </p>
            ) : null}
            <div className="field field-span-2">
              <button type="submit" className="btn btn-sm btn-primary" disabled={execSaving || pending}>
                {execSaving ? '保存中…' : t('save_order_env')}
              </button>
            </div>
          </form>
        ) : null}
      </div>

      {showCreate ? (
        <div
          className="modal-backdrop is-open"
          role="presentation"
          onClick={() => setShowCreate(false)}
        >
          <div
            className="modal panel"
            role="dialog"
            aria-labelledby="sub-create-title"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="panel-head">
              <h2 id="sub-create-title" className="panel-title">
                挂载策略
              </h2>
            </div>
            <form className="panel-body" onSubmit={(e) => void onCreate(e)}>
              <div className="form-grid">
                <div className="field field-span-2">
                  <label htmlFor="sub-strategy">策略</label>
                  <select
                    id="sub-strategy"
                    className="select"
                    value={createStrategyId}
                    onChange={(e) => setCreateStrategyId(e.target.value)}
                    required
                  >
                    <option value="">选择同市场策略</option>
                    {strategiesForClass.map((s) => (
                      <option key={s.publicId} value={s.publicId}>
                        {s.name} · {enumLabel(STRATEGY_STATUS_LABELS, s.status, lang)}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field field-span-2">
                  <label htmlFor="sub-inst-search">搜索标的</label>
                  <div className="autocomplete">
                    <input
                      id="sub-inst-search"
                      className="input"
                      value={searchQ}
                      autoComplete="off"
                      onChange={(e) => {
                        setSearchQ(e.target.value);
                        setInstrumentId('');
                        setInstrumentLabel('');
                      }}
                      placeholder={assetClass === 'CN_STOCK' ? '代码或名称' : '交易对，如 BTC'}
                    />
                    {instLoading ? <p className="small muted">搜索中…</p> : null}
                    {!instLoading && instHits.length > 0 ? (
                      <div className="autocomplete-menu" role="listbox">
                        {instHits.map((inst) => (
                          <button
                            key={inst.instrumentId}
                            type="button"
                            role="option"
                            className="autocomplete-option"
                            onClick={() => {
                              setInstHits([]);
                              setInstrumentId(inst.instrumentId);
                              setInstrumentLabel(`${inst.symbol} · ${inst.name}`);
                              setSearchQ(inst.symbol);
                            }}
                          >
                            <strong>
                              {inst.symbol} · {inst.name}
                            </strong>
                            <span className="small muted mono">{inst.instrumentId}</span>
                          </button>
                        ))}
                      </div>
                    ) : null}
                  </div>
                  {instrumentId ? (
                    <p className="small muted" style={{ marginTop: 6 }}>
                      已选 <span className="mono">{instrumentLabel || instrumentId}</span>
                    </p>
                  ) : null}
                </div>
                <div className="field">
                  <label htmlFor="sub-interval">周期</label>
                  <select
                    id="sub-interval"
                    className="select"
                    value={createInterval}
                    onChange={(e) => setCreateInterval(e.target.value as StrategyInterval)}
                  >
                    {INTERVALS.map((iv) => (
                      <option key={iv} value={iv}>
                        {iv}
                      </option>
                    ))}
                  </select>
                </div>
                {createError ? <p className="field-error field-span-2">{createError}</p> : null}
                <div className="field field-span-2" style={{ display: 'flex', gap: 8 }}>
                  <button type="submit" className="btn btn-primary" disabled={pending}>
                    挂载
                  </button>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => setShowCreate(false)}
                    disabled={pending}
                  >
                    取消
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </section>
  );
}
