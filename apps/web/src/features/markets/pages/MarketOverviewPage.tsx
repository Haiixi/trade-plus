import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import { readStoredLang } from '../../../shared/i18n';
import { AppShell } from '../../shell/AppShell';
import {
  addGroupItem,
  fetchGroupItems,
  getDefaultGroup,
  removeGroupItem,
} from '../../watchlists/api';
import { fetchCategories, fetchInstruments } from '../api';
import {
  analysisPath,
  formatAsOf,
  formatPct,
  formatPrice,
  marketLabel,
  toAssetClass,
} from '../marketId';
import type { Category, Instrument } from '../types';

export function MarketOverviewPage() {
  const { marketId = 'cn-stock' } = useParams();
  const assetClass = toAssetClass(marketId);

  const [q, setQ] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  const [categoryId, setCategoryId] = useState('');
  const [categories, setCategories] = useState<Category[]>([]);
  const [items, setItems] = useState<Instrument[]>([]);
  const [page, setPage] = useState(0);
  const [total, setTotal] = useState(0);
  const size = 50;
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [starred, setStarred] = useState<Set<string>>(new Set());
  const [starring, setStarring] = useState<string | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedQ(q.trim()), 250);
    return () => window.clearTimeout(t);
  }, [q]);

  useEffect(() => {
    setPage(0);
    setCategoryId('');
    setQ('');
    setDebouncedQ('');
  }, [marketId]);

  useEffect(() => {
    let cancelled = false;
    fetchCategories(assetClass)
      .then((list) => {
        if (!cancelled) setCategories(list);
      })
      .catch(() => {
        if (!cancelled) setCategories([]);
      });
    return () => {
      cancelled = true;
    };
  }, [assetClass]);

  // 后端可能残留重复/测试分类（同名多行），下拉里按「名称 + 归属」去重，
  // 避免用户看到三个一模一样的选项。
  const uniqueCategories = useMemo(() => {
    const seen = new Set<string>();
    return categories.filter((c) => {
      const key = `${c.scope}:${c.name.trim()}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }, [categories]);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchInstruments({
        assetClass,
        q: debouncedQ || undefined,
        categoryId: categoryId || undefined,
        page,
        size,
      });
      setItems(res.items);
      setTotal(res.total);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(apiErrorText(err, readStoredLang()));
      } else {
        setError('加载标的失败');
      }
    } finally {
      setLoading(false);
    }
  }, [assetClass, debouncedQ, categoryId, page]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const group = await getDefaultGroup();
        const itemsInGroup = await fetchGroupItems(group.groupId);
        if (cancelled) return;
        setStarred(new Set(itemsInGroup.map((i) => i.instrumentId)));
      } catch {
        if (!cancelled) setStarred(new Set());
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [marketId]);

  async function onToggleStar(instrumentId: string) {
    setStarring(instrumentId);
    setError(null);
    const wasStarred = starred.has(instrumentId);
    try {
      const group = await getDefaultGroup();
      if (wasStarred) {
        await removeGroupItem(group.groupId, instrumentId);
        setStarred((prev) => {
          const next = new Set(prev);
          next.delete(instrumentId);
          return next;
        });
      } else {
        await addGroupItem(group.groupId, instrumentId);
        setStarred((prev) => new Set(prev).add(instrumentId));
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setError(apiErrorText(err, readStoredLang()));
      } else {
        setError(wasStarred ? '取消自选失败' : '加入自选失败');
      }
    } finally {
      setStarring(null);
    }
  }

  const totalPages = Math.max(1, Math.ceil(total / size));
  const hasFilters = Boolean(debouncedQ || categoryId);

  return (
    <AppShell activeNav="market" marketId={marketId}>
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">行情研究</div>
            <h1 className="page-title">{marketLabel(marketId)}</h1>
            <p className="page-subtitle">
              {total > 0 ? `${total} 个标的 · ` : ''}星标同步默认自选
            </p>
          </div>
          <div className="page-actions">
            <button className="btn" type="button" onClick={() => void load()} disabled={loading}>
              刷新
            </button>
            <Link className="btn btn-primary" to="/watchlists">
              查看自选
            </Link>
          </div>
        </header>
        <div className="toolbar">
          <div className="toolbar-group">
            <input
              className="input"
              style={{ width: 'min(320px, 100%)' }}
              placeholder="搜索代码、名称或交易对"
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setPage(0);
              }}
            />
            <select
              className="select"
              style={{ width: 'min(180px, 100%)' }}
              value={categoryId}
              onChange={(e) => {
                setCategoryId(e.target.value);
                setPage(0);
              }}
              aria-label="分类筛选"
            >
              <option value="">全部分类</option>
              {uniqueCategories.map((c) => (
                <option key={c.categoryId} value={c.categoryId}>
                  {c.name}
                  {c.scope === 'USER' ? ' · 我的' : ''}
                </option>
              ))}
            </select>
            <button
              className="btn btn-ghost"
              type="button"
              onClick={() => {
                setQ('');
                setDebouncedQ('');
                setCategoryId('');
                setPage(0);
              }}
            >
              清除筛选
            </button>
          </div>
        </div>

        {error ? <p className="field-error">{error}</p> : null}

        <div className="market-layout">
          <section className="panel" aria-busy={loading}>
            <div className="table-wrap">
              <table className="data-table responsive-cards market-table">
                <thead>
                  <tr>
                    <th style={{ width: 52 }}>自选</th>
                    <th style={{ width: 220 }}>标的</th>
                    <th className="num">最新价</th>
                    <th className="num">涨跌幅</th>
                    <th className="num">成交量</th>
                    <th className="num">更新时间</th>
                  </tr>
                </thead>
                <tbody>
                  {loading && items.length === 0 ? (
                    <tr>
                      <td colSpan={6}>
                        <span className="muted">正在加载标的…</span>
                      </td>
                    </tr>
                  ) : null}
                  {!loading && items.length === 0 ? (
                    <tr>
                      <td colSpan={6}>
                        {hasFilters ? (
                          <>
                            <span className="muted">没有匹配的标的。</span>{' '}
                            <button
                              type="button"
                              className="btn btn-sm btn-ghost"
                              onClick={() => {
                                setQ('');
                                setDebouncedQ('');
                                setCategoryId('');
                                setPage(0);
                              }}
                            >
                              清除筛选
                            </button>
                          </>
                        ) : (
                          <>
                            <span className="muted">暂无标的。</span>{' '}
                            <Link to="/account">去账户导入 CSV / 同步</Link>
                          </>
                        )}
                      </td>
                    </tr>
                  ) : null}
                  {items.map((row) => {
                    const pct = formatPct(row.changePct);
                    const isStarred = starred.has(row.instrumentId);
                    return (
                      <tr key={row.instrumentId}>
                        <td data-label="自选">
                          <button
                            type="button"
                            className={`star-btn${isStarred ? ' is-active' : ''}`}
                            aria-label={isStarred ? '取消自选' : '加入默认自选'}
                            aria-pressed={isStarred}
                            disabled={starring === row.instrumentId}
                            onClick={() => void onToggleStar(row.instrumentId)}
                          >
                            ★
                          </button>
                        </td>
                        <td data-label="标的">
                          <Link className="symbol-cell" to={analysisPath(marketId, row.instrumentId)}>
                            <span className="symbol-name">{row.name}</span>
                            <span className="symbol-code mono">{row.symbol}</span>
                          </Link>
                        </td>
                        <td className="num mono" data-label="最新价">
                          {formatPrice(row.lastPrice)}
                        </td>
                        <td className={`num mono ${pct.tone}`} data-label="涨跌幅">
                          {pct.text}
                        </td>
                        <td className="num mono" data-label="成交量">
                          {formatPrice(row.volume)}
                        </td>
                        <td className="num mono" data-label="更新时间">
                          {formatAsOf(row.asOf)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className="pagination">
              <span className="muted small">
                {loading
                  ? '加载中…'
                  : `第 ${page + 1} / ${totalPages} 页 · 共 ${total} 条`}
              </span>
              <div className="toolbar-group">
                <button
                  className="btn btn-sm"
                  type="button"
                  disabled={page <= 0}
                  onClick={() => setPage((p) => Math.max(0, p - 1))}
                >
                  上一页
                </button>
                <button
                  className="btn btn-sm"
                  type="button"
                  disabled={page + 1 >= totalPages}
                  onClick={() => setPage((p) => p + 1)}
                >
                  下一页
                </button>
              </div>
            </div>
          </section>

          <aside className="panel">
            <div className="panel-head">
              <h2 className="panel-title">市场快照</h2>
              <span className="badge">{assetClass === 'CRYPTO' ? 'CRYPTO' : 'A 股'}</span>
            </div>
            <div className="panel-body">
              <div className="snapshot-list">
                <div className="snapshot-row">
                  <span className="muted">标的数</span>
                  <strong className="mono">{loading ? '—' : total}</strong>
                </div>
                <div className="snapshot-row">
                  <span className="muted">分类数</span>
                  <strong className="mono">{uniqueCategories.length}</strong>
                </div>
              </div>
            </div>
          </aside>
        </div>
      </div>
    </AppShell>
  );
}
