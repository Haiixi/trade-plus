import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { ApiError } from '../../../shared/http';
import { fetchStrategies } from '../../strategies/api';
import type { StrategySummary } from '../../strategies/types';
import { AppShell } from '../../shell/AppShell';
import { createBook, deleteBook, fetchBooks, replaceBookMembers } from '../api';
import type { AssetClass, BookDetail, FusionPolicy } from '../types';

const POLICIES: { value: FusionPolicy; label: string }[] = [
  { value: 'PRIORITY', label: 'PRIORITY（优先级）' },
  { value: 'WEIGHT', label: 'WEIGHT（加权）' },
  { value: 'VOTE', label: 'VOTE（投票）' },
  { value: 'SAME_DIRECTION_SUM', label: 'SAME_DIRECTION_SUM' },
  { value: 'CONFLICT_DROP', label: 'CONFLICT_DROP' },
];

export function BooksPage() {
  const [books, setBooks] = useState<BookDetail[]>([]);
  const [strategies, setStrategies] = useState<StrategySummary[]>([]);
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

  const load = useCallback(async () => {
    setError(null);
    try {
      const [bookList, strategyList] = await Promise.all([fetchBooks(), fetchStrategies()]);
      setBooks(bookList);
      setStrategies(strategyList);
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      else setError('加载策略组合失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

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
      if (err instanceof ApiError) setCreateError(`${err.code}: ${err.message}`);
      else setCreateError('创建失败');
    } finally {
      setPending(false);
    }
  }

  async function onDelete(publicId: string) {
    setPending(true);
    setError(null);
    try {
      await deleteBook(publicId);
      if (editingId === publicId) setEditingId(null);
      await load();
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      else setError('删除失败');
    } finally {
      setPending(false);
    }
  }

  function startEdit(book: BookDetail) {
    setEditingId(book.publicId);
    setEditSelected(book.members.map((m) => m.strategyPublicId));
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
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      else setError('更新成员失败');
    } finally {
      setPending(false);
    }
  }

  return (
    <AppShell activeNav="books" marketId="cn-stock">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">研究</div>
            <h1 className="page-title">策略组合</h1>
            <p className="page-subtitle">
              同资产线多策略编组与融合策略。本页只做 CRUD，不跑融合引擎。
            </p>
          </div>
          <div className="page-actions">
            <button className="btn btn-primary" type="button" onClick={() => setShowCreate(true)}>
              新建组合
            </button>
          </div>
        </header>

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
                <table className="table">
                  <thead>
                    <tr>
                      <th>名称</th>
                      <th>资产</th>
                      <th>融合策略</th>
                      <th>成员</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {books.map((book) => (
                      <tr key={book.publicId}>
                        <td>{book.name}</td>
                        <td>{book.assetClass === 'CRYPTO' ? '加密' : 'A 股'}</td>
                        <td className="mono">{book.fusionPolicy}</td>
                        <td>
                          {book.members.length === 0
                            ? '—'
                            : book.members
                                .map((m) => m.name || m.strategyPublicId.slice(0, 8))
                                .join('、')}
                        </td>
                        <td>
                          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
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
                              onClick={() => void onDelete(book.publicId)}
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
      </div>

      {showCreate ? (
        <div className="modal-backdrop is-open" role="presentation">
          <div className="modal" role="dialog" aria-modal="true">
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
                    <option key={p.value} value={p.value}>
                      {p.label}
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
                            {s.instrumentId} · {s.status}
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
        <div className="modal-backdrop is-open" role="presentation">
          <div className="modal" role="dialog" aria-modal="true">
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
