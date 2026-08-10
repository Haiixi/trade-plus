import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import {
  cancelOrder,
  createAccount,
  createOrder,
  fetchAccount,
  fetchAccounts,
  fetchOrders,
} from '../api';
import type { AccountDetail, AccountSummary, AssetClass, Order, OrderSide } from '../types';

const POLL_MS = 2000;

function formatAssetClass(ac: AssetClass): string {
  return ac === 'CN_STOCK' ? 'A 股' : '加密货币';
}

export function PaperPage() {
  const [accounts, setAccounts] = useState<AccountSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<AccountDetail | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [listError, setListError] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [pending, setPending] = useState(false);

  const [showCreate, setShowCreate] = useState(false);
  const [createForm, setCreateForm] = useState<{ assetClass: AssetClass; cash: string }>({
    assetClass: 'CRYPTO',
    cash: '10000',
  });
  const [createError, setCreateError] = useState('');

  const [orderForm, setOrderForm] = useState({
    instrumentId: '',
    side: 'BUY' as OrderSide,
    quantity: '',
    price: '',
  });
  const [orderError, setOrderError] = useState('');

  const hasNewOrders = orders.some((o) => o.status === 'NEW');

  const loadAccounts = useCallback(async () => {
    setListError(null);
    try {
      const list = await fetchAccounts();
      setAccounts(list);
      setSelectedId((prev) => {
        if (prev && list.some((a) => a.publicId === prev)) return prev;
        return list[0]?.publicId ?? null;
      });
    } catch (err) {
      if (err instanceof ApiError) setListError(`${err.code}: ${err.message}`);
      else setListError('加载账户失败');
    } finally {
      setLoadingList(false);
    }
  }, []);

  const refreshDetail = useCallback(async (accountId: string) => {
    try {
      const [acct, ords] = await Promise.all([
        fetchAccount(accountId),
        fetchOrders(accountId),
      ]);
      setDetail(acct);
      setOrders(ords);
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
    if (!selectedId) {
      setDetail(null);
      setOrders([]);
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    refreshDetail(selectedId).finally(() => {
      if (!cancelled) setLoadingDetail(false);
    });
    return () => {
      cancelled = true;
    };
  }, [selectedId, refreshDetail]);

  useEffect(() => {
    if (!selectedId || !hasNewOrders) return;
    const id = window.setInterval(() => {
      void refreshDetail(selectedId);
    }, POLL_MS);
    return () => window.clearInterval(id);
  }, [selectedId, hasNewOrders, refreshDetail]);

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
      const acct = await createAccount({ assetClass: createForm.assetClass, cash });
      setShowCreate(false);
      setCreateForm({ assetClass: 'CRYPTO', cash: '10000' });
      await loadAccounts();
      setSelectedId(acct.publicId);
    } catch (err) {
      if (err instanceof ApiError) setCreateError(`${err.code}: ${err.message}`);
      else setCreateError('创建失败');
    } finally {
      setPending(false);
    }
  }

  async function onSubmitOrder(e: FormEvent) {
    e.preventDefault();
    if (!selectedId) return;
    setOrderError('');
    const { instrumentId, side, quantity, price } = orderForm;
    if (!instrumentId.trim()) {
      setOrderError('请输入 instrumentId');
      return;
    }
    if (!quantity.trim() || Number(quantity) <= 0) {
      setOrderError('数量须大于 0');
      return;
    }
    if (!price.trim() || Number(price) <= 0) {
      setOrderError('价格须大于 0');
      return;
    }
    setPending(true);
    try {
      await createOrder({
        accountPublicId: selectedId,
        instrumentId: instrumentId.trim(),
        side,
        quantity: quantity.trim(),
        price: price.trim(),
      });
      setOrderForm((f) => ({ ...f, quantity: '', price: '' }));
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

  const selected = accounts.find((a) => a.publicId === selectedId) ?? null;

  return (
    <AppShell activeNav="paper" marketId="cn-stock">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">模拟盘</div>
            <h1 className="page-title">PAPER 账户工作台</h1>
            <p className="page-subtitle">
              创建模拟账户、查看持仓与现金，提交限价单；NEW 订单每 2 秒自动刷新。
            </p>
          </div>
          <div className="page-actions">
            <button type="button" className="btn btn-primary" onClick={() => setShowCreate(true)}>
              新建账户
            </button>
          </div>
        </header>

        {listError ? <p className="field-error">{listError}</p> : null}

        <div className="strategy-layout">
          <aside className="panel panel-flat">
            <div className="panel-head">
              <h2 className="panel-title">账户</h2>
              <span className="badge">{loadingList ? '…' : `${accounts.length} 个`}</span>
            </div>
            <div className="strategy-list">
              {!loadingList && accounts.length === 0 && (
                <p className="small muted" style={{ padding: 12 }}>
                  暂无模拟账户。点击「新建账户」开始。
                </p>
              )}
              {accounts.map((a) => (
                <button
                  key={a.publicId}
                  type="button"
                  className={`strategy-item${selectedId === a.publicId ? ' is-active' : ''}`}
                  onClick={() => setSelectedId(a.publicId)}
                >
                  <strong>{formatAssetClass(a.assetClass)}</strong>
                  <span className="small muted">
                    {a.currency} · {a.cash}
                  </span>
                </button>
              ))}
            </div>
          </aside>

          <section className="panel">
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
                      {formatAssetClass(selected.assetClass)} · {selected.currency}
                    </h2>
                    <div className="small muted">publicId: {selected.publicId}</div>
                  </div>
                  <div className="panel-actions">
                    <span className="badge">现金 {detail?.cash ?? selected.cash}</span>
                  </div>
                </div>

                {detailError ? <p className="field-error">{detailError}</p> : null}

                <div className="panel-body">
                  <h3 className="panel-subtitle">持仓</h3>
                  {detail && detail.positions.length > 0 ? (
                    <div className="table-wrap">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>instrumentId</th>
                            <th>数量</th>
                            <th>均价</th>
                          </tr>
                        </thead>
                        <tbody>
                          {detail.positions.map((p) => (
                            <tr key={p.instrumentId}>
                              <td className="mono">{p.instrumentId}</td>
                              <td className="mono">{p.quantity}</td>
                              <td className="mono">{p.avgPrice}</td>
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
                      <label htmlFor="paper-inst">instrumentId</label>
                      <input
                        id="paper-inst"
                        className="input mono"
                        value={orderForm.instrumentId}
                        onChange={(e) =>
                          setOrderForm((f) => ({ ...f, instrumentId: e.target.value }))
                        }
                        placeholder="BINANCE:SWAP:BTC-USDT"
                        required
                      />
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
                        placeholder="0.01"
                        required
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="paper-price">价格</label>
                      <input
                        id="paper-price"
                        className="input mono"
                        value={orderForm.price}
                        onChange={(e) => setOrderForm((f) => ({ ...f, price: e.target.value }))}
                        placeholder="60000"
                        required
                      />
                    </div>
                    <div className="field field-span-2">
                      {orderError ? <p className="field-error">{orderError}</p> : null}
                      <button type="submit" className="btn btn-primary" disabled={pending}>
                        提交订单
                      </button>
                    </div>
                  </form>

                  <h3 className="panel-subtitle" style={{ marginTop: 24 }}>
                    订单
                    {hasNewOrders ? (
                      <span className="small muted" style={{ marginLeft: 8 }}>
                        · 刷新中（2s）
                      </span>
                    ) : null}
                  </h3>
                  {orders.length > 0 ? (
                    <div className="table-wrap">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>instrumentId</th>
                            <th>策略</th>
                            <th>方向</th>
                            <th>数量</th>
                            <th>价格</th>
                            <th>状态</th>
                            <th>操作</th>
                          </tr>
                        </thead>
                        <tbody>
                          {orders.map((o) => (
                            <tr key={o.publicId}>
                              <td className="mono">{o.instrumentId}</td>
                              <td className="mono">{o.strategyPublicId ?? '—'}</td>
                              <td>{o.side}</td>
                              <td className="mono">{o.quantity}</td>
                              <td className="mono">{o.price}</td>
                              <td>
                                {o.status}
                                {o.rejectReason ? (
                                  <span className="small muted"> · {o.rejectReason}</span>
                                ) : null}
                              </td>
                              <td>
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

        {showCreate ? (
          <div className="modal-backdrop" role="presentation" onClick={() => setShowCreate(false)}>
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
                      <option value="CRYPTO">CRYPTO</option>
                      <option value="CN_STOCK">CN_STOCK</option>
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
