import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import {
  analysisPath,
  formatPct,
  formatPrice,
  parseInstrumentId,
} from '../../markets/marketId';
import type { AssetClass } from '../../markets/types';
import { lastMarket } from '../../markets/recentInstruments';
import { AppShell } from '../../shell/AppShell';
import {
  createGroup,
  deleteGroup,
  fetchGroupItems,
  fetchGroups,
  removeGroupItem,
} from '../api';
import type { WatchlistGroup, WatchlistItem } from '../types';

type MarketFilter = 'ALL' | AssetClass;

function isDefaultGroup(g: WatchlistGroup): boolean {
  return g.name === '默认' || Boolean(g.isDefault);
}

export function WatchlistsPage() {
  const { groupId: routeGroupId } = useParams();
  const navigate = useNavigate();
  const [groups, setGroups] = useState<WatchlistGroup[]>([]);
  const [activeId, setActiveId] = useState<string | null>(routeGroupId ?? null);
  const [items, setItems] = useState<WatchlistItem[]>([]);
  const [marketFilter, setMarketFilter] = useState<MarketFilter>('ALL');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [groupsLoading, setGroupsLoading] = useState(true);
  /** 已加载分组标的数（后端列表不带 itemCount 时用）；按 groupId 缓存。 */
  const [itemCounts, setItemCounts] = useState<Record<string, number>>({});
  const [showCreate, setShowCreate] = useState(false);
  const [newName, setNewName] = useState('');
  const [createError, setCreateError] = useState('');
  const [showDelete, setShowDelete] = useState(false);
  const [pending, setPending] = useState(false);
  const [mobilePane, setMobilePane] = useState<'list' | 'detail'>(
    routeGroupId ? 'detail' : 'list',
  );

  const active = groups.find((g) => g.groupId === activeId) ?? groups[0] ?? null;

  const loadGroups = useCallback(async () => {
    setError(null);
    setGroupsLoading(true);
    try {
      const list = await fetchGroups();
      setGroups(list);
      setActiveId((prev) => {
        if (routeGroupId && list.some((g) => g.groupId === routeGroupId)) {
          return routeGroupId;
        }
        if (prev && list.some((g) => g.groupId === prev)) return prev;
        return list[0]?.groupId ?? null;
      });
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      else setError('加载分组失败');
    } finally {
      setGroupsLoading(false);
    }
  }, [routeGroupId]);

  useEffect(() => {
    void loadGroups();
  }, [loadGroups]);

  useEffect(() => {
    if (!activeId) {
      setItems([]);
      setLoading(false);
      setMobilePane('list');
      return;
    }
    let cancelled = false;
    setLoading(true);
    fetchGroupItems(activeId)
      .then((list) => {
        if (!cancelled) {
          setItems(list);
          setItemCounts((prev) => ({ ...prev, [activeId]: list.length }));
        }
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeId]);

  function selectGroup(id: string) {
    setActiveId(id);
    setMobilePane('detail');
    navigate(`/watchlists/${id}`, { replace: true });
  }

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setCreateError('');
    if (!newName.trim()) {
      setCreateError('请输入分组名称');
      return;
    }
    setPending(true);
    try {
      const g = await createGroup(newName.trim());
      setShowCreate(false);
      setNewName('');
      await loadGroups();
      selectGroup(g.groupId);
    } catch (err) {
      if (err instanceof ApiError) setCreateError(`${err.code}: ${err.message}`);
      else setCreateError('创建失败');
    } finally {
      setPending(false);
    }
  }

  async function onDeleteGroup() {
    if (!active || isDefaultGroup(active)) return;
    setPending(true);
    setError(null);
    try {
      await deleteGroup(active.groupId);
      setShowDelete(false);
      setMobilePane('list');
      await loadGroups();
      navigate('/watchlists', { replace: true });
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      else setError('删除失败');
    } finally {
      setPending(false);
    }
  }

  async function onRemoveItem(instrumentId: string) {
    if (!activeId) return;
    setError(null);
    try {
      await removeGroupItem(activeId, instrumentId);
      setItems((prev) => prev.filter((i) => i.instrumentId !== instrumentId));
      await loadGroups();
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
    }
  }

  const filtered = useMemo(() => {
    if (marketFilter === 'ALL') return items;
    return items.filter((i) => {
      const ac = i.assetClass ?? parseInstrumentId(i.instrumentId).assetClass;
      return ac === marketFilter;
    });
  }, [items, marketFilter]);
  return (
    <AppShell activeNav="watchlists">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">关注池</div>
            <h1 className="page-title">自选分组</h1>
            <p className="page-subtitle">同一标的可加入多个分组；默认组不可删除。</p>
          </div>
          <div className="page-actions">
            <button className="btn" type="button" onClick={() => setShowCreate(true)}>
              新建分组
            </button>
            <Link className="btn btn-primary" to={`/markets/${lastMarket()}`}>
              添加标的
            </Link>
          </div>
        </header>

        {error ? <p className="field-error">{error}</p> : null}

        <div className={`watch-layout ${mobilePane === 'detail' ? 'mobile-detail' : 'mobile-list'}`}>
          <aside className="panel panel-flat master-pane">
            <div className="panel-head">
              <h2 className="panel-title">分组</h2>
              <span className="badge">{groupsLoading ? '…' : `${groups.length} 组`}</span>
            </div>
            <div className="group-list">
              {groups.map((g) => (
                <button
                  key={g.groupId}
                  type="button"
                  className={`group-item${active?.groupId === g.groupId ? ' is-active' : ''}`}
                  onClick={() => selectGroup(g.groupId)}
                >
                  <strong>{g.name}</strong>
                  <span className="group-count">{itemCounts[g.groupId] ?? g.itemCount ?? ''}</span>
                </button>
              ))}
            </div>
            <div className="panel-body">
              <button
                className="btn btn-ghost btn-sm"
                style={{ width: '100%' }}
                type="button"
                disabled={!active || isDefaultGroup(active)}
                onClick={() => setShowDelete(true)}
              >
                删除当前分组
              </button>
            </div>
          </aside>

          <section className="panel detail-pane">
            <button type="button" className="mobile-back" onClick={() => setMobilePane('list')}>
              ← 返回列表
            </button>
            <div className="panel-head">
              <div>
                <h2 className="panel-title">{active?.name ?? '自选'}</h2>
                <div className="small muted">
                  {loading ? '加载中…' : `${filtered.length} 个标的`}
                </div>
              </div>
              <div className="toolbar-group">
                <select
                  className="select"
                  style={{ width: 'min(130px, 100%)' }}
                  value={marketFilter}
                  onChange={(e) => setMarketFilter(e.target.value as MarketFilter)}
                >
                  <option value="ALL">全部市场</option>
                  <option value="CN_STOCK">A 股</option>
                  <option value="CRYPTO">加密货币</option>
                </select>
              </div>
            </div>
            <div className="table-wrap">
              <table className="data-table responsive-cards">
                <thead>
                  <tr>
                    <th style={{ width: 190 }}>标的</th>
                    <th>市场</th>
                    <th className="num">最新价</th>
                    <th className="num">涨跌</th>
                    <th style={{ width: 160 }}>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.length === 0 && !loading ? (
                    <tr>
                      <td colSpan={5}>
                        <span className="muted">本组暂无标的，</span>
                        <Link to={`/markets/${lastMarket()}`}>去行情星标添加</Link>
                      </td>
                    </tr>
                  ) : null}
                  {filtered.map((row) => {
                    const pct = formatPct(row.changePct);
                    const parsed = parseInstrumentId(row.instrumentId);
                    const ac =
                      (row.assetClass as AssetClass | undefined) ?? parsed.assetClass;
                    const mid = parsed.marketId;
                    const symbol = row.symbol ?? parsed.symbol;
                    const name = row.name ?? symbol;
                    return (
                      <tr key={row.instrumentId}>
                        <td data-label="标的">
                          <Link className="symbol-cell" to={analysisPath(mid, row.instrumentId)}>
                            <span className="symbol-name">{name}</span>
                            {name !== symbol ? <span className="symbol-code mono">{symbol}</span> : null}
                          </Link>
                        </td>
                        <td data-label="市场">
                          <span className="badge">{ac === 'CRYPTO' ? '加密' : 'A 股'}</span>
                        </td>
                        <td className="num mono" data-label="最新价">
                          {formatPrice(row.lastPrice)}
                        </td>
                        <td className={`num mono ${pct.tone}`} data-label="涨跌">
                          {pct.text}
                        </td>
                        <td data-label="" className="card-actions">
                          <div className="toolbar-group">
                            <button
                              className="btn btn-sm btn-danger"
                              type="button"
                              onClick={() => void onRemoveItem(row.instrumentId)}
                            >
                              移除
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      </div>

      {showCreate ? (
        <div className="modal-backdrop is-open" role="presentation">
          <div className="modal" role="dialog" aria-modal="true">
            <div className="eyebrow">自选管理</div>
            <h2>新建分组</h2>
            <p className="muted">分组名称在当前账号下不可重复。</p>
            <form onSubmit={onCreate}>
              <div className="field">
                <label htmlFor="group-name">分组名称</label>
                <input
                  className="input"
                  id="group-name"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="例如：财报观察"
                />
                <div className="field-error">{createError}</div>
              </div>
              <div className="modal-actions">
                <button className="btn" type="button" onClick={() => setShowCreate(false)}>
                  取消
                </button>
                <button className="btn btn-primary" type="submit" disabled={pending}>
                  创建分组
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      {showDelete && active ? (
        <div className="modal-backdrop is-open" role="presentation">
          <div className="modal" role="dialog" aria-modal="true">
            <div className="eyebrow">危险操作</div>
            <h2>删除当前分组</h2>
            <p>
              删除「{active.name}」只会移除分组关系，不会删除标的实体。
            </p>
            <div className="modal-actions">
              <button className="btn" type="button" onClick={() => setShowDelete(false)}>
                取消
              </button>
              <button
                className="btn btn-danger"
                type="button"
                disabled={pending}
                onClick={() => void onDeleteGroup()}
              >
                删除分组
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </AppShell>
  );
}
