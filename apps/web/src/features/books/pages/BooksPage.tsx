import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import {
  ASSET_CLASS_LABELS,
  enumLabel,
  EXEC_ENV_LABELS,
  FUSION_POLICY_LABELS,
  SIDE_LABELS,
  STRATEGY_STATUS_LABELS,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { fetchStrategies } from '../../strategies/api';
import type { StrategySummary } from '../../strategies/types';
import { AppShell } from '../../shell/AppShell';
import { fetchConnections } from '../../exchange/api';
import type { Connection } from '../../exchange/types';
import { fetchAccounts } from '../../paper/api';
import type { AccountSummary } from '../../paper/types';
import { createBook, deleteBook, fetchBookSignals, fetchBooks, removeBookMember, replaceBookMembers, updateBook } from '../api';
import type { AssetClass, BookDetail, BookMember, ExecutionMode, FusionPolicy } from '../types';
import type { BookSignal } from '../api';
import { fetchSubscriptions } from '../../subscriptions/api';

const POLICIES: FusionPolicy[] = ['PRIORITY', 'WEIGHT', 'VOTE', 'SAME_DIRECTION_SUM', 'CONFLICT_DROP'];

export function BooksPage() {
  const { lang } = useI18n();
  const [books, setBooks] = useState<BookDetail[]>([]);
  const [strategies, setStrategies] = useState<StrategySummary[]>([]);
  const [accounts, setAccounts] = useState<AccountSummary[]>([]);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [pending, setPending] = useState(false);
  const [createError, setCreateError] = useState('');
  const [name, setName] = useState('');
  const [assetClass, setAssetClass] = useState<AssetClass>('CN_STOCK');
  const [fusionPolicy, setFusionPolicy] = useState<FusionPolicy>('PRIORITY');
  const [selected, setSelected] = useState<string[]>([]);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editSelected, setEditSelected] = useState<string[]>([]);
  const [signalsBookId, setSignalsBookId] = useState<string | null>(null);
  const [signals, setSignals] = useState<BookSignal[]>([]);
  const [signalsLoading, setSignalsLoading] = useState(false);
  /** 正在被单独移除的成员：`${bookPublicId}:${strategyPublicId}`，用于禁用对应按钮。 */
  const [removingKey, setRemovingKey] = useState<string | null>(null);
  /** 已单独开启执行（订阅 execution.mode ≠ OFF）的策略 publicId 集合，用于重复下单提示。 */
  const [executingStrategyIds, setExecutingStrategyIds] = useState<ReadonlySet<string>>(
    () => new Set<string>(),
  );

  const load = useCallback(async () => {
    setError(null);
    try {
      const [bookList, strategyList, accountList, connectionList] = await Promise.all([
        fetchBooks(),
        fetchStrategies(),
        fetchAccounts(),
        fetchConnections(),
      ]);
      setBooks(bookList);
      setStrategies(strategyList);
      setAccounts(accountList);
      setConnections(connectionList);
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('加载策略组合失败');
    } finally {
      setLoading(false);
    }
  }, [lang]);

  useEffect(() => {
    void load();
  }, [load]);

  /** 加载策略订阅的执行模式索引，仅用于「可能与组合重复下单」提示；失败时静默降级。 */
  const loadExecutingSubscriptions = useCallback(async () => {
    try {
      const subs = await fetchSubscriptions();
      setExecutingStrategyIds(
        new Set(
          subs
            .filter((s) => s.execution.mode !== 'OFF')
            .map((s) => s.strategyPublicId),
        ),
      );
    } catch {
      // 订阅信息加载失败不影响组合页，只是不显示 ⚠ 标记
    }
  }, []);

  useEffect(() => {
    void loadExecutingSubscriptions();
  }, [loadExecutingSubscriptions]);

  const candidates = useMemo(
    () => strategies.filter((s) => s.assetClass === assetClass),
    [strategies, assetClass],
  );

  const editingBook = books.find((b) => b.publicId === editingId) ?? null;
  const editCandidates = useMemo(() => {
    if (!editingBook) return [];
    return strategies.filter((s) => s.assetClass === editingBook.assetClass);
  }, [strategies, editingBook]);

  function toggle(id: string, current: string[], setter: (next: string[]) => void) {
    setter(current.includes(id) ? current.filter((x) => x !== id) : [...current, id]);
  }

  function resetCreate() {
    setName('');
    setAssetClass('CN_STOCK');
    setFusionPolicy('PRIORITY');
    setSelected([]);
    setCreateError('');
    setShowCreate(false);
  }

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setCreateError('');
    if (!name.trim()) {
      setCreateError('请输入名称');
      return;
    }
    setPending(true);
    try {
      await createBook({
        name: name.trim(),
        assetClass,
        fusionPolicy,
        members: selected.map((strategyPublicId, sortOrder) => ({
          strategyPublicId,
          sortOrder,
          weight: '1',
        })),
      });
      resetCreate();
      await load();
    } catch (err) {
      if (err instanceof ApiError) setCreateError(apiErrorText(err, lang));
      else setCreateError('创建失败');
    } finally {
      setPending(false);
    }
  }

  async function onDelete(book: BookDetail) {
    if (
      !window.confirm(
        `确定删除组合「${book.name}」？成员关系与该组合的信号会一并清除，此操作不可恢复。`,
      )
    )
      return;
    setPending(true);
    setError(null);
    try {
      await deleteBook(book.publicId);
      if (editingId === book.publicId) setEditingId(null);
      await load();
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('删除失败');
    } finally {
      setPending(false);
    }
  }

  function startEdit(book: BookDetail) {
    setEditingId(book.publicId);
    setEditSelected(book.members.map((m) => m.strategyPublicId));
  }

  async function onRemoveMember(book: BookDetail, member: BookMember) {
    const memberLabel = member.name || member.strategyPublicId.slice(0, 8);
    if (!window.confirm(`确定把「${memberLabel}」移出组合「${book.name}」？`)) return;
    setRemovingKey(`${book.publicId}:${member.strategyPublicId}`);
    setError(null);
    try {
      await removeBookMember(book.publicId, member.strategyPublicId);
      await load();
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('移除成员失败');
    } finally {
      setRemovingKey(null);
    }
  }

  async function onShowSignals(publicId: string) {
    setSignalsBookId(publicId);
    setSignalsLoading(true);
    setError(null);
    try {
      setSignals(await fetchBookSignals(publicId));
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('加载融合信号失败');
      setSignals([]);
    } finally {
      setSignalsLoading(false);
    }
  }

  async function onPatchExecution(
    book: BookDetail,
    patch: {
      executionEnabled?: boolean;
      accountPublicId?: string;
      executionMode?: ExecutionMode;
      connectionPublicId?: string;
    },
  ) {
    setPending(true);
    setError(null);
    try {
      const nextEnabled = patch.executionEnabled ?? book.executionEnabled;
      const nextAccount = patch.accountPublicId ?? book.accountPublicId ?? '';
      const nextMode = patch.executionMode ?? (book.executionMode === 'LIVE' ? 'LIVE' : 'PAPER');
      const nextConnection = patch.connectionPublicId ?? book.connectionPublicId ?? '';
      if (nextEnabled && !nextAccount) {
        setError('开启执行须选择账户');
        return;
      }
      if (nextEnabled && nextMode === 'LIVE' && !nextConnection) {
        setError('LIVE 须选择 ACTIVE 交易所连接');
        return;
      }
      await updateBook(book.publicId, {
        executionEnabled: nextEnabled,
        accountPublicId: nextAccount || undefined,
        executionMode: nextMode,
        ...(nextMode === 'LIVE' ? { connectionPublicId: nextConnection } : {}),
      });
      await load();
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('更新执行订阅失败');
    } finally {
      setPending(false);
    }
  }

  async function onSaveMembers(e: FormEvent) {
    e.preventDefault();
    if (!editingBook) return;
    setPending(true);
    setError(null);
    try {
      await replaceBookMembers(editingBook.publicId, {
        members: editSelected.map((strategyPublicId, sortOrder) => ({
          strategyPublicId,
          sortOrder,
          weight: '1',
        })),
      });
      setEditingId(null);
      await load();
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('更新成员失败');
    } finally {
      setPending(false);
    }
  }

  return (
    <AppShell activeNav="books">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">研究</div>
            <h1 className="page-title">策略组合</h1>
            <p className="page-subtitle">
              同资产线多策略编组与融合。勾选执行后，融合信号会在绑定账户下自动 NEW 单。
            </p>
          </div>
          <div className="page-actions">
            <button className="btn btn-primary" type="button" onClick={() => setShowCreate(true)}>
              新建组合
            </button>
          </div>
        </header>

        <details className="placeholder-panel" style={{ marginBottom: 16 }}>
          <summary className="small" style={{ cursor: 'pointer', padding: '12px 16px' }}>
            策略组合是什么？什么时候用？（点开看说明）
          </summary>
          <div className="panel-body" style={{ paddingTop: 0 }}>
            <p style={{ margin: '0 0 8px' }}>
              <strong>一句话：</strong>把多个策略的买卖信号按一套规则合成一个信号，减少单策略误判。
              单个策略像一位分析师，组合就是让多位分析师按固定规则投票后再下单。
            </p>
            <p style={{ margin: '0 0 8px' }}>
              <strong>典型用法：</strong>同一标的（如 BTCUSDT 永续）上挂了 2–3 个策略，信号经常打架。
              建一个组合把它们编入，选一种融合政策，组合层面只输出一个方向；再开启执行绑定模拟盘账户，
              融合信号就会自动下单。
            </p>
            <div className="snapshot-list" style={{ marginTop: 12 }}>
              <div className="snapshot-row">
                <span>PRIORITY 优先级</span>
                <span className="small muted">按成员排序，排最前的非空仓策略说了算</span>
              </div>
              <div className="snapshot-row">
                <span>WEIGHT 加权</span>
                <span className="small muted">买卖各按权重打分求和，超过阈值才出信号</span>
              </div>
              <div className="snapshot-row">
                <span>VOTE 投票</span>
                <span className="small muted">多数派胜出，平票不下单</span>
              </div>
              <div className="snapshot-row">
                <span>SAME_DIRECTION_SUM 同向共振</span>
                <span className="small muted">全部同向才出信号，最保守</span>
              </div>
              <div className="snapshot-row">
                <span>CONFLICT_DROP 冲突丢弃</span>
                <span className="small muted">出现多空冲突时放弃这一根 K 线</span>
              </div>
            </div>
            <p style={{ margin: '12px 0 8px' }}>
              <strong>与「策略订阅」的分工：</strong>
              策略订阅 = 单策略执行：该策略的信号直接进入执行链路；
              策略组合 = 多策略组合执行：成员信号先按融合策略合并，再由组合的执行配置下单。
            </p>
            <p className="small muted" style={{ margin: '0 0 8px' }}>
              注意：同一策略如果既单独开启了执行、又在已开启执行的组合里，同一根 K
              线可能各生成一张单。列表中已开启执行的组合，其成员旁的 ⚠ 标记即提示这种重复下单风险。
            </p>
            <p className="small muted" style={{ margin: '8px 0 0' }}>
              只用一个策略时不需要组合；直接在模拟盘「策略订阅」挂载即可。
            </p>
          </div>
        </details>

        {error ? <p className="field-error">{error}</p> : null}

        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">我的 Book</h2>
            <span className="badge">{books.length}</span>
          </div>
          <div className="panel-body">
            {loading ? (
              <p className="muted">加载中…</p>
            ) : books.length === 0 ? (
              <p className="muted">还没有策略组合。创建一个 Book，并勾选同资产线策略。</p>
            ) : (
              <div className="table-wrap">
                <table className="data-table table-auto responsive-cards">
                  <thead>
                    <tr>
                      <th>名称</th>
                      <th>资产</th>
                      <th>融合策略</th>
                      <th>成员</th>
                      <th>执行</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {books.map((book) => (
                      <tr key={book.publicId}>
                        <td data-label="名称">{book.name}</td>
                        <td data-label="资产">{enumLabel(ASSET_CLASS_LABELS, book.assetClass, lang)}</td>
                        <td data-label="融合策略">
                          {enumLabel(FUSION_POLICY_LABELS, book.fusionPolicy, lang)}
                        </td>
                        <td data-label="成员">
                          {book.members.length === 0 ? (
                            '—'
                          ) : (
                            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                              {book.members.map((m) => {
                                const removing =
                                  removingKey === `${book.publicId}:${m.strategyPublicId}`;
                                const duplicateRisk =
                                  book.executionEnabled &&
                                  executingStrategyIds.has(m.strategyPublicId);
                                return (
                                  <span
                                    key={m.strategyPublicId}
                                    data-testid="book-member-chip"
                                    style={{
                                      display: 'inline-flex',
                                      alignItems: 'center',
                                      gap: 6,
                                      padding: '2px 4px 2px 10px',
                                      border: '1px solid var(--border)',
                                      borderRadius: 'var(--radius-pill)',
                                      background: 'var(--surface-warm)',
                                      fontSize: 'var(--text-xs)',
                                    }}
                                  >
                                    {duplicateRisk ? (
                                      <span
                                        className="badge badge-warn"
                                        title="该策略已单独开启执行，可能与组合重复下单"
                                        aria-label="该策略已单独开启执行，可能与组合重复下单"
                                      >
                                        ⚠
                                      </span>
                                    ) : null}
                                    <span>{m.name || m.strategyPublicId.slice(0, 8)}</span>
                                    <button
                                      type="button"
                                      className="btn btn-sm"
                                      data-testid="book-member-remove"
                                      title="从组合移除该成员"
                                      disabled={pending || removing}
                                      onClick={() => void onRemoveMember(book, m)}
                                      style={{ minHeight: 22, padding: '0 8px' }}
                                    >
                                      × 移除
                                    </button>
                                  </span>
                                );
                              })}
                            </div>
                          )}
                        </td>
                        <td data-label="执行">
                          <div className="exec-controls">
                            <label className="small" style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                              <input
                                type="checkbox"
                                checked={book.executionEnabled}
                                disabled={pending}
                                onChange={(e) =>
                                  void onPatchExecution(book, { executionEnabled: e.target.checked })
                                }
                              />
                              开
                            </label>
                            <select
                              className="select"
                              aria-label="执行账户"
                              disabled={pending}
                              value={book.accountPublicId ?? ''}
                              onChange={(e) =>
                                void onPatchExecution(book, { accountPublicId: e.target.value })
                              }
                            >
                              <option value="">账户</option>
                              {accounts
                                .filter((a) => a.assetClass === book.assetClass)
                                .map((a) => (
                                  <option key={a.publicId} value={a.publicId}>
                                    {a.name || a.publicId.slice(0, 8)}
                                  </option>
                                ))}
                            </select>
                            <select
                              className="select"
                              aria-label="下单环境"
                              disabled={pending}
                              value={book.executionMode === 'LIVE' ? 'LIVE' : 'PAPER'}
                              onChange={(e) =>
                                void onPatchExecution(book, {
                                  executionMode: e.target.value as ExecutionMode,
                                })
                              }
                            >
                              <option value="PAPER">{enumLabel(EXEC_ENV_LABELS, 'PAPER', lang)}</option>
                              <option value="LIVE">{enumLabel(EXEC_ENV_LABELS, 'LIVE', lang)}</option>
                            </select>
                            {book.executionMode === 'LIVE' ? (
                              <select
                                className="select"
                                aria-label="交易所连接"
                                disabled={pending}
                                value={book.connectionPublicId ?? ''}
                                onChange={(e) =>
                                  void onPatchExecution(book, { connectionPublicId: e.target.value })
                                }
                              >
                                <option value="">连接</option>
                                {connections
                                  .filter((c) => c.status === 'ACTIVE')
                                  .map((c) => (
                                    <option key={c.publicId} value={c.publicId}>
                                      {c.label || c.publicId.slice(0, 8)}
                                    </option>
                                  ))}
                              </select>
                            ) : null}
                          </div>
                        </td>
                        <td data-label="" className="card-actions">
                          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
                            <button
                              className="btn btn-sm"
                              type="button"
                              onClick={() => void onShowSignals(book.publicId)}
                              disabled={pending}
                            >
                              信号
                            </button>
                            <button
                              className="btn btn-sm"
                              type="button"
                              onClick={() => startEdit(book)}
                              disabled={pending}
                            >
                              成员
                            </button>
                            <button
                              className="btn btn-sm btn-danger"
                              type="button"
                              onClick={() => void onDelete(book)}
                              disabled={pending}
                            >
                              删除
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>

        {signalsBookId ? (
          <section className="panel" style={{ marginTop: 16 }}>
            <div className="panel-head">
              <h2 className="panel-title">
                融合信号 ·{' '}
                {books.find((b) => b.publicId === signalsBookId)?.name ?? signalsBookId.slice(0, 8)}
              </h2>
              <button className="btn btn-sm" type="button" onClick={() => setSignalsBookId(null)}>
                关闭
              </button>
            </div>
            <div className="panel-body">
              {signalsLoading ? (
                <p className="muted">加载中…</p>
              ) : signals.length === 0 ? (
                <p className="muted">
                  暂无融合信号。请确认 fusion_engine 在跑，且成员策略已有信号。
                </p>
              ) : (
                <div className="table-wrap">
                  <table className="data-table responsive-cards">
                    <thead>
                      <tr>
                        <th>时间</th>
                        <th>标的</th>
                        <th>方向</th>
                        <th>周期</th>
                        <th>强度</th>
                      </tr>
                    </thead>
                    <tbody>
                      {signals.map((s) => (
                        <tr key={`${s.barTime}-${s.instrumentId}-${s.side}`}>
                          <td className="mono small" data-label="时间">
                            {new Date(s.barTime).toLocaleString()}
                          </td>
                          <td className="mono small" data-label="标的">
                            {s.instrumentId}
                          </td>
                          <td data-label="方向">{enumLabel(SIDE_LABELS, s.side, lang)}</td>
                          <td data-label="周期">{s.interval}</td>
                          <td className="mono" data-label="强度">
                            {s.strength ?? '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </section>
        ) : null}
      </div>

      {showCreate ? (
        <div
          className="modal-backdrop is-open"
          role="presentation"
          onClick={resetCreate}
        >
          <div
            className="modal"
            role="dialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="eyebrow">策略组合</div>
            <h2>新建 Book</h2>
            <p className="muted">成员必须属于当前账号，且与 Book 资产类别一致。</p>
            <form onSubmit={(e) => void onCreate(e)}>
              <div className="field">
                <label htmlFor="book-name">名称</label>
                <input
                  className="input"
                  id="book-name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="例如：BTC 多策略"
                />
              </div>
              <div className="field">
                <label htmlFor="book-ac">资产类别</label>
                <select
                  id="book-ac"
                  className="select"
                  value={assetClass}
                  onChange={(e) => {
                    setAssetClass(e.target.value as AssetClass);
                    setSelected([]);
                  }}
                >
                  <option value="CN_STOCK">CN_STOCK（A 股）</option>
                  <option value="CRYPTO">CRYPTO（加密）</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor="book-policy">融合策略</label>
                <select
                  id="book-policy"
                  className="select"
                  value={fusionPolicy}
                  onChange={(e) => setFusionPolicy(e.target.value as FusionPolicy)}
                >
                  {POLICIES.map((p) => (
                    <option key={p} value={p}>
                      {enumLabel(FUSION_POLICY_LABELS, p, lang)}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <span>成员策略</span>
                {candidates.length === 0 ? (
                  <p className="small muted">该资产线下暂无策略。</p>
                ) : (
                  <div className="group-list" style={{ maxHeight: 220, overflow: 'auto' }}>
                    {candidates.map((s) => (
                      <label key={s.publicId} className="group-item" style={{ cursor: 'pointer' }}>
                        <input
                          type="checkbox"
                          checked={selected.includes(s.publicId)}
                          onChange={() => toggle(s.publicId, selected, setSelected)}
                        />
                        <span>
                          {s.name}{' '}
                          <span className="muted small">
                            {enumLabel(ASSET_CLASS_LABELS, s.assetClass, lang)} ·{' '}
                            {enumLabel(STRATEGY_STATUS_LABELS, s.status, lang)}
                          </span>
                        </span>
                      </label>
                    ))}
                  </div>
                )}
              </div>
              <div className="field-error">{createError}</div>
              <div className="modal-actions">
                <button className="btn" type="button" onClick={resetCreate} disabled={pending}>
                  取消
                </button>
                <button className="btn btn-primary" type="submit" disabled={pending}>
                  创建
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      {editingBook ? (
        <div
          className="modal-backdrop is-open"
          role="presentation"
          onClick={() => setEditingId(null)}
        >
          <div
            className="modal"
            role="dialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="eyebrow">成员管理</div>
            <h2>{editingBook.name}</h2>
            <p className="muted">保存后整表替换成员。仅显示与 Book 同资产线的策略。</p>
            <form onSubmit={(e) => void onSaveMembers(e)}>
              <div className="field">
                {editCandidates.length === 0 ? (
                  <p className="small muted">没有可加入的策略。</p>
                ) : (
                  <div className="group-list" style={{ maxHeight: 280, overflow: 'auto' }}>
                    {editCandidates.map((s) => (
                      <label key={s.publicId} className="group-item" style={{ cursor: 'pointer' }}>
                        <input
                          type="checkbox"
                          checked={editSelected.includes(s.publicId)}
                          onChange={() => toggle(s.publicId, editSelected, setEditSelected)}
                        />
                        <span>{s.name}</span>
                      </label>
                    ))}
                  </div>
                )}
              </div>
              <p className="small muted" style={{ margin: '0 0 8px' }}>
                取消勾选后保存即可移除成员；也可以在列表中点成员旁的「移除」单独移除。
              </p>
              <div className="modal-actions">
                <button
                  className="btn"
                  type="button"
                  onClick={() => setEditingId(null)}
                  disabled={pending}
                >
                  取消
                </button>
                <button className="btn btn-primary" type="submit" disabled={pending}>
                  保存成员
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </AppShell>
  );
}
