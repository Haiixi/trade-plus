import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { fetchInstruments } from '../../markets/api';
import type { Instrument } from '../../markets/types';
import { AppShell } from '../../shell/AppShell';
import { fetchConnections } from '../../exchange/api';
import type { Connection } from '../../exchange/types';
import { PaperSubscriptions } from '../components/PaperSubscriptions';
import {
  cancelOrder,
  createAccount,
  createOrder,
  deleteAccount,
  fetchAccount,
  fetchAccountStats,
  fetchAccounts,
  fetchOrders,
  updateAccount,
  updateAccountRisk,
} from '../api';
import type {
  AccountDetail,
  AccountStats,
  AccountSummary,
  AssetClass,
  Order,
  OrderMode,
  OrderSide,
  OrderType,
} from '../types';

const POLL_MS = 2000;

function formatAssetClass(ac: AssetClass): string {
  return ac === 'CN_STOCK' ? 'A 股' : '加密货币';
}

function parseAcParam(raw: string | null): AssetClass {
  return raw === 'CRYPTO' ? 'CRYPTO' : 'CN_STOCK';
}

function marketIdFromAssetClass(ac: AssetClass): string {
  return ac === 'CRYPTO' ? 'crypto' : 'cn-stock';
}

function accountLabel(a: Pick<AccountSummary, 'name' | 'assetClass' | 'cash'>): string {
  const trimmed = a.name?.trim();
  if (trimmed) return trimmed;
  return `${formatAssetClass(a.assetClass)} · ${a.cash}`;
}

function shortId(publicId: string): string {
  return publicId.slice(0, 8);
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString('zh-CN');
  } catch {
    return iso.slice(0, 10);
  }
}

function emptyOrderForm() {
  return {
    instrumentId: '',
    instrumentLabel: '',
    side: 'BUY' as OrderSide,
    quantity: '',
    price: '',
    orderType: 'MARKET' as OrderType,
    limitPrice: '',
    searchQ: '',
    mode: 'PAPER' as OrderMode,
    connectionPublicId: '',
  };
}

export function PaperPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const filterAc = parseAcParam(searchParams.get('ac'));
  const pageTab = searchParams.get('tab') === 'subscriptions' ? 'subscriptions' : 'accounts';
  const prefillInstrumentId = searchParams.get('instrumentId');
  const marketId = marketIdFromAssetClass(filterAc);

  const [accounts, setAccounts] = useState<AccountSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<AccountDetail | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [stats, setStats] = useState<AccountStats | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [pending, setPending] = useState(false);

  const [showCreate, setShowCreate] = useState(false);
  const [createForm, setCreateForm] = useState<{
    assetClass: AssetClass;
    cash: string;
    name: string;
  }>({
    assetClass: filterAc,
    cash: '10000',
    name: '',
  });
  const [createError, setCreateError] = useState('');

  const [orderForm, setOrderForm] = useState(emptyOrderForm);
  const [orderError, setOrderError] = useState('');
  const [instHits, setInstHits] = useState<Instrument[]>([]);
  const [instLoading, setInstLoading] = useState(false);
  const [instError, setInstError] = useState<string | null>(null);

  const [renameValue, setRenameValue] = useState('');
  const [renaming, setRenaming] = useState(false);
  const [editingRisk, setEditingRisk] = useState(false);
  const [riskForm, setRiskForm] = useState({
    maxOrderValue: '10000',
    maxPositionValuePerInstrument: '',
    maxTotalPositionValue: '',
    maxOrdersPerMinute: '10',
  });
  const [connections, setConnections] = useState<Connection[]>([]);
  const [mobilePane, setMobilePane] = useState<'list' | 'detail'>('list');

  const filteredAccounts = useMemo(
    () => accounts.filter((a) => a.assetClass === filterAc),
    [accounts, filterAc],
  );

  const hasOpenOrders = orders.some((o) => o.status === 'NEW' || o.status === 'SUBMITTED');
  const activeConnections = useMemo(
    () => connections.filter((c) => c.status === 'ACTIVE'),
    [connections],
  );

  const loadAccounts = useCallback(async () => {
    setListError(null);
    try {
      const list = await fetchAccounts();
      setAccounts(list);
    } catch (err) {
      if (err instanceof ApiError) setListError(`${err.code}: ${err.message}`);
      else setListError('加载账户失败');
    } finally {
      setLoadingList(false);
    }
  }, []);

  const refreshDetail = useCallback(async (accountId: string) => {
    try {
      const [acct, ords, st] = await Promise.all([
        fetchAccount(accountId),
        fetchOrders(accountId),
        fetchAccountStats(accountId).catch(() => null),
      ]);
      setDetail(acct);
      setOrders(ords);
      setStats(st);
      setDetailError(null);
    } catch (err) {
      if (err instanceof ApiError) setDetailError(`${err.code}: ${err.message}`);
      else setDetailError('加载账户详情失败');
    }
  }, []);

  useEffect(() => {
    void loadAccounts();
  }, [loadAccounts]);

  useEffect(() => {
    setSelectedId((prev) => {
      if (prev && filteredAccounts.some((a) => a.publicId === prev)) return prev;
      return filteredAccounts[0]?.publicId ?? null;
    });
  }, [filteredAccounts]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      setOrders([]);
      setRenameValue('');
      setMobilePane('list');
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    setOrderForm(emptyOrderForm());
    setOrderError('');
    setInstHits([]);
    setInstError(null);
    refreshDetail(selectedId).finally(() => {
      if (!cancelled) setLoadingDetail(false);
    });
    return () => {
      cancelled = true;
    };
  }, [selectedId, refreshDetail]);

  useEffect(() => {
    if (detail) setRenameValue(detail.name ?? '');
  }, [detail]);

  useEffect(() => {
    if (!selectedId || !hasOpenOrders) return;
    const id = window.setInterval(() => {
      void refreshDetail(selectedId);
    }, POLL_MS);
    return () => window.clearInterval(id);
  }, [selectedId, hasOpenOrders, refreshDetail]);

  useEffect(() => {
    if (detail?.assetClass !== 'CRYPTO') {
      setConnections([]);
      return;
    }
    let cancelled = false;
    void fetchConnections()
      .then((items) => {
        if (!cancelled) setConnections(items);
      })
      .catch(() => {
        if (!cancelled) setConnections([]);
      });
    return () => {
      cancelled = true;
    };
  }, [detail?.assetClass, selectedId]);

  useEffect(() => {
    const q = orderForm.searchQ.trim();
    if (!selectedId || !detail) {
      setInstHits([]);
      return;
    }
    // Avoid reopening the menu after a pick (searchQ becomes the symbol).
    if (
      orderForm.instrumentId &&
      orderForm.instrumentLabel &&
      (q === orderForm.instrumentId ||
        orderForm.instrumentLabel.startsWith(q) ||
        q === orderForm.instrumentLabel.split(' · ')[0])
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
      setInstError(null);
      void fetchInstruments({
        assetClass: detail.assetClass,
        q,
        page: 0,
        size: 20,
      })
        .then((res) => {
          if (!cancelled) setInstHits(res.items);
        })
        .catch((err) => {
          if (cancelled) return;
          if (err instanceof ApiError) setInstError(`${err.code}: ${err.message}`);
          else setInstError('搜索标的失败');
          setInstHits([]);
        })
        .finally(() => {
          if (!cancelled) setInstLoading(false);
        });
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [
    orderForm.searchQ,
    orderForm.instrumentId,
    orderForm.instrumentLabel,
    selectedId,
    detail,
  ]);

  function setFilterAc(ac: AssetClass) {
    const next = new URLSearchParams(searchParams);
    next.set('ac', ac);
    setSearchParams(next, { replace: true });
  }

  async function onCreateAccount(e: FormEvent) {
    e.preventDefault();
    setCreateError('');
    const cash = createForm.cash.trim();
    if (!cash || Number(cash) <= 0) {
      setCreateError('初始资金须大于 0');
      return;
    }
    setPending(true);
    try {
      const name = createForm.name.trim();
      const acct = await createAccount({
        assetClass: createForm.assetClass,
        cash,
        ...(name ? { name } : {}),
      });
      setShowCreate(false);
      setCreateForm({ assetClass: filterAc, cash: '10000', name: '' });
      await loadAccounts();
      if (acct.assetClass !== filterAc) {
        setFilterAc(acct.assetClass);
      }
      setSelectedId(acct.publicId);
      setMobilePane('detail');
    } catch (err) {
      if (err instanceof ApiError) setCreateError(`${err.code}: ${err.message}`);
      else setCreateError('创建失败');
    } finally {
      setPending(false);
    }
  }

  async function onRename(e: FormEvent) {
    e.preventDefault();
    if (!selectedId) return;
    setPending(true);
    setDetailError(null);
    try {
      const acct = await updateAccount(selectedId, { name: renameValue.trim() });
      setDetail(acct);
      setRenaming(false);
      await loadAccounts();
    } catch (err) {
      if (err instanceof ApiError) setDetailError(`${err.code}: ${err.message}`);
      else setDetailError('改名失败');
    } finally {
      setPending(false);
    }
  }

  function openRiskEditor() {
    const r = detail?.risk;
    setRiskForm({
      maxOrderValue: r?.maxOrderValue ?? '10000',
      maxPositionValuePerInstrument: r?.maxPositionValuePerInstrument ?? '',
      maxTotalPositionValue: r?.maxTotalPositionValue ?? '',
      maxOrdersPerMinute: String(r?.maxOrdersPerMinute ?? 10),
    });
    setEditingRisk((v) => !v);
    setRenaming(false);
  }

  async function onSaveRisk(e: FormEvent) {
    e.preventDefault();
    if (!selectedId) return;
    const perMin = Number(riskForm.maxOrdersPerMinute);
    if (!Number.isInteger(perMin) || perMin < 1 || perMin > 1000) {
      setDetailError('每分钟笔数须为 1–1000 的整数');
      return;
    }
    setPending(true);
    setDetailError(null);
    try {
      const risk = await updateAccountRisk(selectedId, {
        maxOrderValue: riskForm.maxOrderValue.trim() || null,
        maxPositionValuePerInstrument: riskForm.maxPositionValuePerInstrument.trim() || null,
        maxTotalPositionValue: riskForm.maxTotalPositionValue.trim() || null,
        maxOrdersPerMinute: perMin,
      });
      setDetail((prev) => (prev ? { ...prev, risk } : prev));
      setEditingRisk(false);
    } catch (err) {
      if (err instanceof ApiError) setDetailError(`${err.code}: ${err.message}`);
      else setDetailError('保存风控失败');
    } finally {
      setPending(false);
    }
  }

  async function onDeleteAccount() {
    if (!selectedId) return;
    const label = detail ? accountLabel(detail) : selectedId;
    if (!window.confirm(`确定删除账户「${label}」？此操作不可恢复。`)) return;
    setPending(true);
    setDetailError(null);
    try {
      await deleteAccount(selectedId);
      setSelectedId(null);
      setDetail(null);
      setOrders([]);
      setMobilePane('list');
      await loadAccounts();
    } catch (err) {
      if (err instanceof ApiError) setDetailError(`${err.code}: ${err.message}`);
      else setDetailError('删除失败');
    } finally {
      setPending(false);
    }
  }

  async function onSubmitOrder(e: FormEvent) {
    e.preventDefault();
    if (!selectedId || !detail) return;
    setOrderError('');
    const { instrumentId, side, quantity, price, orderType, limitPrice } = orderForm;
    if (!instrumentId.trim()) {
      setOrderError('请搜索并选择标的');
      return;
    }
    if (!quantity.trim() || Number(quantity) <= 0) {
      setOrderError('数量须大于 0');
      return;
    }
    if (detail.assetClass === 'CN_STOCK') {
      const qty = Number(quantity);
      if (!Number.isInteger(qty) || qty % 100 !== 0) {
        setOrderError('A 股数量须为 100 股整数倍');
        return;
      }
    }
    if (orderType === 'LIMIT') {
      if (orderForm.mode === 'LIVE') {
        setOrderError('LIVE 暂不支持 LIMIT');
        return;
      }
      if (!limitPrice.trim() || Number(limitPrice) <= 0) {
        setOrderError('限价须大于 0');
        return;
      }
    } else if (!price.trim() || Number(price) <= 0) {
      setOrderError('价格须大于 0');
      return;
    }
    if (detail.assetClass === 'CRYPTO' && orderForm.mode === 'LIVE' && !orderForm.connectionPublicId) {
      setOrderError('LIVE 须选择 ACTIVE 交易所连接');
      return;
    }
    setPending(true);
    try {
      await createOrder({
        accountPublicId: selectedId,
        instrumentId: instrumentId.trim(),
        side,
        quantity: quantity.trim(),
        price: orderType === 'LIMIT' ? limitPrice.trim() : price.trim(),
        orderType,
        ...(orderType === 'LIMIT' ? { limitPrice: limitPrice.trim() } : {}),
        ...(detail.assetClass === 'CRYPTO'
          ? {
              mode: orderForm.mode,
              ...(orderForm.mode === 'LIVE'
                ? { connectionPublicId: orderForm.connectionPublicId }
                : {}),
            }
          : {}),
      });
      setOrderForm((f) => ({ ...f, quantity: '', price: '', limitPrice: '' }));
      await refreshDetail(selectedId);
    } catch (err) {
      if (err instanceof ApiError) setOrderError(`${err.code}: ${err.message}`);
      else setOrderError('下单失败');
    } finally {
      setPending(false);
    }
  }

  async function onCancelOrder(publicId: string) {
    if (!selectedId) return;
    setDetailError(null);
    try {
      await cancelOrder(publicId);
      await refreshDetail(selectedId);
    } catch (err) {
      if (err instanceof ApiError) setDetailError(`${err.code}: ${err.message}`);
      else setDetailError('撤单失败');
    }
  }

  const selected = filteredAccounts.find((a) => a.publicId === selectedId) ?? null;
  const orderPlaceholder =
    detail?.assetClass === 'CN_STOCK' ? 'CN:SPOT:000001.SZ' : 'BINANCE:SPOT:BTC-USDT';

  return (
    <AppShell activeNav="paper" marketId={marketId}>
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">模拟盘</div>
            <h1 className="page-title">PAPER 账户工作台</h1>
            <p className="page-subtitle">
              按市场查看账户、改名或删除；搜索标的下单。策略通过「策略订阅」挂载到标的。
            </p>
          </div>
          <div className="page-actions">
            <div className="toolbar-group">
              <button
                type="button"
                className={`btn btn-sm${pageTab === 'accounts' ? ' btn-primary' : ''}`}
                onClick={() => {
                  const next = new URLSearchParams(searchParams);
                  next.delete('tab');
                  setSearchParams(next, { replace: true });
                }}
              >
                账户
              </button>
              <button
                type="button"
                className={`btn btn-sm${pageTab === 'subscriptions' ? ' btn-primary' : ''}`}
                onClick={() => {
                  const next = new URLSearchParams(searchParams);
                  next.set('tab', 'subscriptions');
                  setSearchParams(next, { replace: true });
                }}
              >
                策略订阅
              </button>
            </div>
            {pageTab === 'accounts' ? (
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => {
                  setCreateForm({ assetClass: filterAc, cash: '10000', name: '' });
                  setCreateError('');
                  setShowCreate(true);
                }}
              >
                新建账户
              </button>
            ) : null}
          </div>
        </header>

        {listError ? <p className="field-error">{listError}</p> : null}

        {pageTab === 'accounts' ? (
        <div className={`strategy-layout ${mobilePane === 'detail' ? 'mobile-detail' : 'mobile-list'}`}>
          <aside className="panel panel-flat master-pane">
            <div className="panel-head">
              <h2 className="panel-title">账户</h2>
              <span className="badge">
                {loadingList ? '…' : `${filteredAccounts.length} 个`}
              </span>
            </div>
            <div className="toolbar" style={{ padding: '0 12px 8px' }}>
              <div className="toolbar-group">
                <button
                  type="button"
                  className={`btn btn-sm${filterAc === 'CN_STOCK' ? ' btn-primary' : ''}`}
                  onClick={() => setFilterAc('CN_STOCK')}
                >
                  A 股
                </button>
                <button
                  type="button"
                  className={`btn btn-sm${filterAc === 'CRYPTO' ? ' btn-primary' : ''}`}
                  onClick={() => setFilterAc('CRYPTO')}
                >
                  加密
                </button>
              </div>
            </div>
            <div className="strategy-list">
              {!loadingList && filteredAccounts.length === 0 && (
                <p className="small muted" style={{ padding: 12 }}>
                  当前市场暂无模拟账户。点击「新建账户」开始。
                </p>
              )}
              {filteredAccounts.map((a) => (
                <button
                  key={a.publicId}
                  type="button"
                  className={`strategy-item${selectedId === a.publicId ? ' is-active' : ''}`}
                  onClick={() => {
                    setSelectedId(a.publicId);
                    setMobilePane('detail');
                  }}
                >
                  <strong>{accountLabel(a)}</strong>
                  <span className="small muted">
                    {shortId(a.publicId)} · {formatDate(a.createdAt)} · {a.currency}
                  </span>
                </button>
              ))}
            </div>
          </aside>

          <section className="panel detail-pane">
            <button type="button" className="mobile-back" onClick={() => setMobilePane('list')}>
              ← 返回列表
            </button>
            {!selected ? (
              <div className="panel-body">
                <p className="muted">选择或创建一个模拟账户。</p>
              </div>
            ) : loadingDetail && !detail ? (
              <div className="panel-body">
                <p className="muted">加载中…</p>
              </div>
            ) : (
              <>
                <div className="panel-head">
                  <div>
                    <h2 className="panel-title">
                      {detail ? accountLabel(detail) : accountLabel(selected)}
                    </h2>
                    <div className="small muted">
                      {formatAssetClass(selected.assetClass)} · {selected.currency} ·{' '}
                      {shortId(selected.publicId)}
                    </div>
                  </div>
                  <div className="panel-actions">
                    <span className="badge">现金 {detail?.cash ?? selected.cash}</span>
                    {detail?.risk ? (
                      <span className="badge" title="LIVE 风控">
                        单笔≤{detail.risk.maxOrderValue ?? '∞'} · {detail.risk.maxOrdersPerMinute}/分
                      </span>
                    ) : null}
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        setRenaming((v) => !v);
                        setEditingRisk(false);
                      }}
                      disabled={pending}
                    >
                      改名
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => openRiskEditor()}
                      disabled={pending}
                    >
                      风控
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => void onDeleteAccount()}
                      disabled={pending}
                    >
                      删除
                    </button>
                  </div>
                </div>

                {stats ? (
                  <div className="metric-strip" style={{ margin: 12 }}>
                    <div className="metric">
                      <div className="metric-label">胜率</div>
                      <div
                        className="metric-value mono"
                        style={{
                          color:
                            stats.winRate != null && Number(stats.winRate) >= 0.5
                              ? 'var(--success)'
                              : undefined,
                        }}
                      >
                        {stats.winRate != null
                          ? `${(Number(stats.winRate) * 100).toFixed(1)}%`
                          : '—'}
                      </div>
                      <div className="metric-context">
                        {stats.closedTrades > 0
                          ? `${stats.winCount}/${stats.closedTrades} 笔平仓`
                          : '暂无平仓交易'}
                      </div>
                    </div>
                    <div className="metric">
                      <div className="metric-label">已实现盈亏</div>
                      <div
                        className="metric-value mono"
                        style={{
                          color:
                            Number(stats.realizedPnl) > 0
                              ? 'var(--success)'
                              : Number(stats.realizedPnl) < 0
                                ? 'var(--danger)'
                                : undefined,
                        }}
                      >
                        {Number(stats.realizedPnl) > 0 ? '+' : ''}
                        {stats.realizedPnl}
                      </div>
                      <div className="metric-context">FIFO 配对 · 实时刷新</div>
                    </div>
                    <div className="metric">
                      <div className="metric-label">现金</div>
                      <div className="metric-value mono">{detail?.cash ?? selected.cash}</div>
                      <div className="metric-context">{selected.currency}</div>
                    </div>
                  </div>
                ) : null}

                {renaming ? (
                  <form
                    className="panel-body"
                    style={{ paddingBottom: 0 }}
                    onSubmit={(e) => void onRename(e)}
                  >
                    <div className="toolbar">
                      <div className="toolbar-group" style={{ flex: 1 }}>
                        <input
                          className="input"
                          style={{ flex: '1 1 140px', minWidth: 0, maxWidth: '100%' }}
                          value={renameValue}
                          onChange={(e) => setRenameValue(e.target.value)}
                          maxLength={64}
                          placeholder="账户名称（可空）"
                          aria-label="账户名称"
                        />
                        <button type="submit" className="btn btn-primary btn-sm" disabled={pending}>
                          保存
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => {
                            setRenaming(false);
                            setRenameValue(detail?.name ?? '');
                          }}
                          disabled={pending}
                        >
                          取消
                        </button>
                      </div>
                    </div>
                  </form>
                ) : null}

                {editingRisk ? (
                  <form
                    className="panel-body"
                    style={{ paddingBottom: 0 }}
                    onSubmit={(e) => void onSaveRisk(e)}
                  >
                    <p className="small muted" style={{ marginTop: 0 }}>
                      LIVE 下单风控（空表示该维度不限制；Java API 与 execution 引擎双侧校验）
                    </p>
                    <div className="toolbar">
                      <div className="toolbar-group" style={{ flex: 1, flexWrap: 'wrap' }}>
                        <label className="small muted">
                          单笔名义
                          <input
                            className="input"
                            style={{ width: 110, marginLeft: 6 }}
                            value={riskForm.maxOrderValue}
                            onChange={(e) =>
                              setRiskForm((f) => ({ ...f, maxOrderValue: e.target.value }))
                            }
                            placeholder="不限"
                            aria-label="单笔名义上限"
                          />
                        </label>
                        <label className="small muted">
                          单标的仓位
                          <input
                            className="input"
                            style={{ width: 110, marginLeft: 6 }}
                            value={riskForm.maxPositionValuePerInstrument}
                            onChange={(e) =>
                              setRiskForm((f) => ({
                                ...f,
                                maxPositionValuePerInstrument: e.target.value,
                              }))
                            }
                            placeholder="不限"
                            aria-label="单标的仓位上限"
                          />
                        </label>
                        <label className="small muted">
                          总仓位
                          <input
                            className="input"
                            style={{ width: 110, marginLeft: 6 }}
                            value={riskForm.maxTotalPositionValue}
                            onChange={(e) =>
                              setRiskForm((f) => ({
                                ...f,
                                maxTotalPositionValue: e.target.value,
                              }))
                            }
                            placeholder="不限"
                            aria-label="总仓位上限"
                          />
                        </label>
                        <label className="small muted">
                          每分钟笔数
                          <input
                            className="input"
                            style={{ width: 72, marginLeft: 6 }}
                            value={riskForm.maxOrdersPerMinute}
                            onChange={(e) =>
                              setRiskForm((f) => ({
                                ...f,
                                maxOrdersPerMinute: e.target.value,
                              }))
                            }
                            aria-label="每分钟最大下单数"
                          />
                        </label>
                        <button type="submit" className="btn btn-primary btn-sm" disabled={pending}>
                          保存风控
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => setEditingRisk(false)}
                          disabled={pending}
                        >
                          取消
                        </button>
                      </div>
                    </div>
                  </form>
                ) : null}

                {detailError ? <p className="field-error">{detailError}</p> : null}

                <div className="panel-body">
                  <h3 className="panel-subtitle">持仓</h3>
                  {detail && detail.positions.length > 0 ? (
                    <div className="table-wrap">
                      <table className="data-table responsive-cards">
                        <thead>
                          <tr>
                            <th>标的</th>
                            <th>数量</th>
                            <th>均价</th>
                          </tr>
                        </thead>
                        <tbody>
                          {detail.positions.map((p) => (
                            <tr key={p.instrumentId}>
                              <td className="mono" data-label="标的">
                                {p.instrumentId}
                              </td>
                              <td className="mono" data-label="数量">
                                {p.quantity}
                              </td>
                              <td className="mono" data-label="均价">
                                {p.avgPrice}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <p className="small muted">暂无持仓。</p>
                  )}

                  <h3 className="panel-subtitle" style={{ marginTop: 24 }}>
                    下单
                  </h3>
                  <form className="form-grid" onSubmit={(e) => void onSubmitOrder(e)}>
                    <div className="field field-span-2">
                      <label htmlFor="paper-inst-search">搜索标的</label>
                      <div className="autocomplete">
                        <input
                          id="paper-inst-search"
                          className="input"
                          value={orderForm.searchQ}
                          autoComplete="off"
                          onChange={(e) =>
                            setOrderForm((f) => ({
                              ...f,
                              searchQ: e.target.value,
                              instrumentId: '',
                              instrumentLabel: '',
                            }))
                          }
                          placeholder={
                            detail?.assetClass === 'CN_STOCK'
                              ? '代码或名称，如 平安'
                              : '交易对，如 BTC'
                          }
                        />
                        {instLoading ? (
                          <p className="small muted" style={{ marginTop: 6 }}>
                            搜索中…
                          </p>
                        ) : null}
                        {!instLoading && instHits.length > 0 ? (
                          <div className="autocomplete-menu" role="listbox">
                            {instHits.map((inst) => (
                              <button
                                key={inst.instrumentId}
                                type="button"
                                role="option"
                                className={`autocomplete-option${
                                  orderForm.instrumentId === inst.instrumentId
                                    ? ' is-active'
                                    : ''
                                }`}
                                onClick={() => {
                                  setInstHits([]);
                                  setOrderForm((f) => ({
                                    ...f,
                                    instrumentId: inst.instrumentId,
                                    instrumentLabel: `${inst.symbol} · ${inst.name}`,
                                    searchQ: inst.symbol,
                                  }));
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
                      {orderForm.instrumentId ? (
                        <p className="small muted" style={{ marginTop: 6 }}>
                          已选{' '}
                          <span className="mono">
                            {orderForm.instrumentLabel || orderForm.instrumentId}
                          </span>
                        </p>
                      ) : (
                        <p className="small muted" style={{ marginTop: 6 }}>
                          示例格式：{orderPlaceholder}
                        </p>
                      )}
                      {instError ? <p className="field-error">{instError}</p> : null}
                    </div>
                    {detail?.assetClass === 'CRYPTO' ? (
                      <>
                        <div className="field">
                          <label htmlFor="paper-mode">模式</label>
                          <select
                            id="paper-mode"
                            className="select"
                            value={orderForm.mode}
                            onChange={(e) =>
                              setOrderForm((f) => ({
                                ...f,
                                mode: e.target.value as OrderMode,
                                orderType:
                                  e.target.value === 'LIVE' ? 'MARKET' : f.orderType,
                                connectionPublicId:
                                  e.target.value === 'LIVE' ? f.connectionPublicId : '',
                              }))
                            }
                          >
                            <option value="PAPER">PAPER</option>
                            <option value="LIVE">LIVE</option>
                          </select>
                        </div>
                        {orderForm.mode === 'LIVE' ? (
                          <>
                            <p className="small muted" style={{ margin: '0 0 8px' }}>
                              LIVE 仅支持加密 <strong>SPOT 市价</strong>（BINANCE/OKX:SPOT:…）；合约
                              SWAP / LIMIT / A 股实盘未开放。账户风控见详情徽章（单笔上限 /
                              每分钟笔数）；execution 侧同样校验。
                            </p>
                            <div className="field">
                              <label htmlFor="paper-connection">交易所连接</label>
                              <select
                                id="paper-connection"
                                className="select"
                                value={orderForm.connectionPublicId}
                                onChange={(e) =>
                                  setOrderForm((f) => ({
                                    ...f,
                                    connectionPublicId: e.target.value,
                                  }))
                                }
                              >
                                <option value="">选择 ACTIVE 连接</option>
                                {activeConnections.map((c) => (
                                  <option key={c.publicId} value={c.publicId}>
                                    {(c.label || c.venue) + ` · ${c.network}`}
                                  </option>
                                ))}
                              </select>
                            </div>
                          </>
                        ) : null}
                      </>
                    ) : null}
                    <div className="field">
                      <label htmlFor="paper-order-type">类型</label>
                      <select
                        id="paper-order-type"
                        className="select"
                        value={orderForm.orderType}
                        onChange={(e) =>
                          setOrderForm((f) => ({
                            ...f,
                            orderType: e.target.value as OrderType,
                          }))
                        }
                        disabled={orderForm.mode === 'LIVE'}
                      >
                        <option value="MARKET">MARKET</option>
                        <option value="LIMIT">LIMIT</option>
                      </select>
                    </div>
                    <div className="field">
                      <label htmlFor="paper-side">方向</label>
                      <select
                        id="paper-side"
                        className="select"
                        value={orderForm.side}
                        onChange={(e) =>
                          setOrderForm((f) => ({ ...f, side: e.target.value as OrderSide }))
                        }
                      >
                        <option value="BUY">BUY</option>
                        <option value="SELL">SELL</option>
                      </select>
                    </div>
                    <div className="field">
                      <label htmlFor="paper-qty">数量</label>
                      <input
                        id="paper-qty"
                        className="input mono"
                        value={orderForm.quantity}
                        onChange={(e) => setOrderForm((f) => ({ ...f, quantity: e.target.value }))}
                        placeholder={detail?.assetClass === 'CN_STOCK' ? '100' : '0.01'}
                        required
                      />
                      {detail?.assetClass === 'CN_STOCK' ? (
                        <p className="small muted" style={{ marginTop: 4 }}>
                          A 股通常为 100 股整数倍
                        </p>
                      ) : null}
                    </div>
                    {orderForm.orderType === 'LIMIT' ? (
                      <div className="field">
                        <label htmlFor="paper-limit-price">限价</label>
                        <input
                          id="paper-limit-price"
                          className="input mono"
                          value={orderForm.limitPrice}
                          onChange={(e) =>
                            setOrderForm((f) => ({ ...f, limitPrice: e.target.value }))
                          }
                          placeholder={detail?.assetClass === 'CN_STOCK' ? '10.5' : '65000'}
                          required
                        />
                        <p className="small muted" style={{ marginTop: 4 }}>
                          BUY 在最新收盘 ≤ 限价时成交；SELL 在收盘 ≥ 限价时成交
                        </p>
                      </div>
                    ) : (
                      <div className="field">
                        <label htmlFor="paper-price">价格</label>
                        <input
                          id="paper-price"
                          className="input mono"
                          value={orderForm.price}
                          onChange={(e) => setOrderForm((f) => ({ ...f, price: e.target.value }))}
                          placeholder={detail?.assetClass === 'CN_STOCK' ? '10.5' : '60000'}
                          required
                        />
                      </div>
                    )}
                    <div className="field field-span-2">
                      {orderError ? <p className="field-error">{orderError}</p> : null}
                      <button type="submit" className="btn btn-primary" disabled={pending}>
                        提交订单
                      </button>
                    </div>
                  </form>

                  <h3 className="panel-subtitle" style={{ marginTop: 24 }}>
                    订单
                    {hasOpenOrders ? (
                      <span className="small muted" style={{ marginLeft: 8 }}>
                        · 刷新中（2s）
                      </span>
                    ) : null}
                  </h3>
                  {orders.length > 0 ? (
                    <div className="table-wrap">
                      <table className="data-table responsive-cards">
                        <thead>
                          <tr>
                            <th>标的</th>
                            <th>策略</th>
                            <th>方向</th>
                            <th>数量</th>
                            <th>类型</th>
                            <th>价格</th>
                            <th>模式</th>
                            <th>状态</th>
                            <th>操作</th>
                          </tr>
                        </thead>
                        <tbody>
                          {orders.map((o) => (
                            <tr key={o.publicId}>
                              <td className="mono" data-label="标的">
                                {o.instrumentId}
                                {o.autoExecuted ? (
                                  <span className="badge" style={{ marginLeft: 8 }} title="由 AUTO / AUTO_LIMITED 自动执行">
                                    自动执行
                                  </span>
                                ) : null}
                              </td>
                              <td className="mono" data-label="策略">
                                {o.strategyPublicId ?? '—'}
                              </td>
                              <td data-label="方向">{o.side}</td>
                              <td className="mono" data-label="数量">
                                {o.quantity}
                              </td>
                              <td data-label="类型">{o.orderType ?? 'MARKET'}</td>
                              <td className="mono" data-label="价格">
                                {o.orderType === 'LIMIT' && o.limitPrice
                                  ? o.limitPrice
                                  : o.price}
                              </td>
                              <td data-label="模式">{o.mode}</td>
                              <td data-label="状态">
                                {o.status}
                                {o.rejectReason ? (
                                  <span className="small muted"> · {o.rejectReason}</span>
                                ) : null}
                              </td>
                              <td data-label="" className="card-actions">
                                {o.status === 'NEW' ? (
                                  <button
                                    type="button"
                                    className="btn btn-ghost btn-sm"
                                    onClick={() => void onCancelOrder(o.publicId)}
                                  >
                                    撤单
                                  </button>
                                ) : (
                                  '—'
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <p className="small muted">暂无订单。</p>
                  )}
                </div>
              </>
            )}
          </section>
        </div>
        ) : (
          <PaperSubscriptions
            assetClass={filterAc}
            prefillInstrumentId={prefillInstrumentId}
          />
        )}

        {showCreate ? (
          <div
            className="modal-backdrop is-open"
            role="presentation"
            onClick={() => setShowCreate(false)}
          >
            <div
              className="modal panel"
              role="dialog"
              aria-labelledby="paper-create-title"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="panel-head">
                <h2 id="paper-create-title" className="panel-title">
                  新建模拟账户
                </h2>
              </div>
              <form className="panel-body" onSubmit={(e) => void onCreateAccount(e)}>
                <div className="form-grid">
                  <div className="field">
                    <label htmlFor="paper-asset">资产类别</label>
                    <select
                      id="paper-asset"
                      className="select"
                      value={createForm.assetClass}
                      onChange={(e) =>
                        setCreateForm((f) => ({
                          ...f,
                          assetClass: e.target.value as AssetClass,
                        }))
                      }
                    >
                      <option value="CN_STOCK">CN_STOCK（A 股）</option>
                      <option value="CRYPTO">CRYPTO（加密）</option>
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="paper-cash">初始资金</label>
                    <input
                      id="paper-cash"
                      className="input mono"
                      value={createForm.cash}
                      onChange={(e) => setCreateForm((f) => ({ ...f, cash: e.target.value }))}
                      required
                    />
                  </div>
                  <div className="field field-span-2">
                    <label htmlFor="paper-name">名称（可选）</label>
                    <input
                      id="paper-name"
                      className="input"
                      value={createForm.name}
                      onChange={(e) => setCreateForm((f) => ({ ...f, name: e.target.value }))}
                      maxLength={64}
                      placeholder="例如：测试户-平安"
                    />
                  </div>
                  {createError ? (
                    <p className="field-error field-span-2">{createError}</p>
                  ) : null}
                  <div className="field field-span-2" style={{ display: 'flex', gap: 8 }}>
                    <button type="submit" className="btn btn-primary" disabled={pending}>
                      创建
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
      </div>
    </AppShell>
  );
}
