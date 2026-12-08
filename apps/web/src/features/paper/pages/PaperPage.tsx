import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import {
  ASSET_CLASS_LABELS,
  ASSET_CLASS_OPTION_LABELS,
  enumLabel,
  EXEC_ENV_LABELS,
  formatLocaleDateTime,
  ORDER_STATUS_LABELS,
  PAPER_AUDIT_ACTION_LABELS,
  SIDE_LABELS,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import type { UiLang } from '../../../shared/i18n';
import { fetchInstruments } from '../../markets/api';
import type { Instrument } from '../../markets/types';
import { AppShell } from '../../shell/AppShell';
import { fetchConnections } from '../../exchange/api';
import type { Connection } from '../../exchange/types';
import { LivePositionsPanel } from '../components/LivePositionsPanel';
import { AccountAllocationCard } from '../components/AccountAllocationCard';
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
  fetchPaperAudits,
  setTestAccount,
  updateAccount,
} from '../api';
import {
  AUDITS_PAGE_SIZE,
  auditsHasMore,
  instrumentDisplayParts,
  mergeAuditItems,
  nextAuditsPage,
  rejectReasonText,
} from '../positionMath';
import type {
  AccountDetail,
  AccountStats,
  AccountSummary,
  AssetClass,
  Order,
  OrderMode,
  OrderSide,
  OrderType,
  PaperAuditItem,
} from '../types';

const POLL_MS = 2000;

function formatAssetClass(ac: AssetClass, lang: UiLang): string {
  return enumLabel(ASSET_CLASS_LABELS, ac, lang);
}

function parseAcParam(raw: string | null): AssetClass {
  return raw === 'CRYPTO' ? 'CRYPTO' : 'CN_STOCK';
}

function marketIdFromAssetClass(ac: AssetClass): string {
  return ac === 'CRYPTO' ? 'crypto' : 'cn-stock';
}

function accountLabel(a: Pick<AccountSummary, 'name' | 'assetClass' | 'cash'>, lang: UiLang): string {
  const trimmed = a.name?.trim();
  if (trimmed) return trimmed;
  return `${formatAssetClass(a.assetClass, lang)} · ${a.cash}`;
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
  const { lang, t } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();
  const filterAc = parseAcParam(searchParams.get('ac'));
  const pageTab = searchParams.get('tab') === 'subscriptions' ? 'subscriptions' : 'accounts';
  const prefillInstrumentId = searchParams.get('instrumentId');
  // 提醒中心深链（P2）：/paper?ac=…&account=<publicId>，按账户直接选中
  const accountParam = searchParams.get('account');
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
  const [connections, setConnections] = useState<Connection[]>([]);
  const [mobilePane, setMobilePane] = useState<'list' | 'detail'>('list');
  // 成功提示（需求 §16.0：状态齐全），如「已删除账户及其持仓」。
  const [notice, setNotice] = useState<string | null>(null);
  // 实时持仓面板的刷新令牌：下单 / 撤单成功后 +1，触发快速轮询。
  const [positionsToken, setPositionsToken] = useState(0);
  const [audits, setAudits] = useState<PaperAuditItem[] | null>(null);
  // 走查 P1：审计分页——总数与「加载更多」追加模式；后续页失败不清空已加载记录
  const [auditsTotal, setAuditsTotal] = useState<number | null>(null);
  const [auditsLoading, setAuditsLoading] = useState(false);
  const [auditsMoreLoading, setAuditsMoreLoading] = useState(false);
  const [auditError, setAuditError] = useState<string | null>(null);
  // 操作记录 <details> 是否展开：操作成功后据此决定是立即重拉还是等下次展开（验收 G3）。
  const auditsOpenRef = useRef(false);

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
      if (err instanceof ApiError) setListError(apiErrorText(err, lang));
      else setListError('加载账户失败');
    } finally {
      setLoadingList(false);
    }
  }, [lang]);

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
      if (err instanceof ApiError) setDetailError(apiErrorText(err, lang));
      else setDetailError('加载账户详情失败');
    }
  }, [lang]);

  useEffect(() => {
    void loadAccounts();
  }, [loadAccounts]);

  // 深链 account 参数（P2）：账户列表加载后按参数选中；参数变化时重新生效，
  // 之后的用户手动切换不经过本 effect，不会被覆盖。
  useEffect(() => {
    if (!accountParam) return;
    const linked = accounts.find((a) => a.publicId === accountParam);
    if (!linked) return;
    setSelectedId(accountParam);
    // 链接没带 ac 或 ac 与账户市场不符时，把 ac 过滤对齐到账户所属市场，
    // 否则账户不在 filteredAccounts 里，详情区会显示空态（P2）。
    if (linked.assetClass !== filterAc) {
      const next = new URLSearchParams(searchParams);
      next.set('ac', linked.assetClass);
      setSearchParams(next, { replace: true });
    }
  }, [accountParam, accounts, filterAc, searchParams, setSearchParams]);

  useEffect(() => {
    // 深链账户优先：account 参数指向的账户哪怕不在当前 ac 过滤结果里，
    // 也不要回退到「选第一个」，避免跳到别的账户（P2）。
    if (accountParam && accounts.some((a) => a.publicId === accountParam)) return;
    setSelectedId((prev) => {
      if (prev && filteredAccounts.some((a) => a.publicId === prev)) return prev;
      return filteredAccounts[0]?.publicId ?? null;
    });
  }, [filteredAccounts, accountParam, accounts]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      setOrders([]);
      setRenameValue('');
      setMobilePane('list');
      setAudits(null);
      setAuditError(null);
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    setOrderForm(emptyOrderForm());
    setOrderError('');
    setInstHits([]);
    setInstError(null);
    setAudits(null);
    setAuditError(null);
    refreshDetail(selectedId).finally(() => {
      if (!cancelled) setLoadingDetail(false);
    });
    return () => {
      cancelled = true;
    };
  }, [selectedId, refreshDetail]);

  // 换账户 / 下单 / 撤单后让实时持仓面板立即刷新一次并进入快速轮询。
  const bumpPositions = useCallback(() => setPositionsToken((n) => n + 1), []);

  // 操作记录（审计）懒加载：展开 <details> 时才请求。
  // 走查 X5：改为当前用户全部账户（不按选中账户过滤），已删除账户的记录仍可见。
  // 走查 P1：分页加载——首屏第 0 页，之后「加载更多」整页追加。
  const loadAudits = useCallback(async () => {
    setAuditsLoading(true);
    setAuditError(null);
    try {
      const res = await fetchPaperAudits(undefined, 0, AUDITS_PAGE_SIZE);
      setAudits(res.items);
      setAuditsTotal(res.total ?? res.items.length);
    } catch (err) {
      setAuditError(apiErrorText(err, lang));
    } finally {
      setAuditsLoading(false);
    }
  }, [lang]);

  // 加载更多（下一页）：失败时只提示，不清空已加载的记录；重试即再点一次。
  const loadMoreAudits = useCallback(async () => {
    const loaded = audits?.length ?? 0;
    setAuditsMoreLoading(true);
    setAuditError(null);
    try {
      const res = await fetchPaperAudits(undefined, nextAuditsPage(loaded, AUDITS_PAGE_SIZE), AUDITS_PAGE_SIZE);
      setAudits((prev) => mergeAuditItems(prev ?? [], res.items));
      setAuditsTotal(res.total ?? null);
    } catch (err) {
      setAuditError(apiErrorText(err, lang));
    } finally {
      setAuditsMoreLoading(false);
    }
  }, [audits, lang]);

  // 标记测试账户 / 强删持仓 / 连同删除账户等操作成功后刷新审计（验收 G3）：
  // 展开状态下立即重拉（回到第 0 页）；收起状态置空，下次展开时由 onToggle 重拉。
  const refreshAudits = useCallback(() => {
    setAudits(null);
    setAuditsTotal(null);
    setAuditError(null);
    if (auditsOpenRef.current) void loadAudits();
  }, [loadAudits]);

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
          if (err instanceof ApiError) setInstError(apiErrorText(err, lang));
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
    lang,
  ]);

  function setFilterAc(ac: AssetClass) {
    const next = new URLSearchParams(searchParams);
    next.set('ac', ac);
    // 市场切换后深链账户不再适用（可能属于另一类市场），消费掉 account 参数（P2）
    next.delete('account');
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
      if (err instanceof ApiError) setCreateError(apiErrorText(err, lang));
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
      if (err instanceof ApiError) setDetailError(apiErrorText(err, lang));
      else setDetailError('改名失败');
    } finally {
      setPending(false);
    }
  }

  async function onDeleteAccount(force: boolean) {
    if (!selectedId) return;
    const label = detail ? accountLabel(detail, lang) : selectedId;
    if (force) {
      // 两次确认（需求 §16.6）：第一次说明后果，第二次要求输入账户名。
      const posCount = detail?.positions.length ?? 0;
      const confirmName = detail?.name?.trim() || label;
      const first = window.confirm(
        t('paper_delete_force_confirm')
          .replace('{name}', confirmName)
          .replace('{count}', String(posCount)),
      );
      if (!first) return;
      const expected = detail?.name?.trim() || t('delete');
      const typed = window.prompt(t('paper_delete_force_prompt').replace('{name}', expected));
      if (typed == null || typed.trim() !== expected) return;
    } else {
      if (!window.confirm(`确定删除账户「${label}」？此操作不可恢复。`)) return;
    }
    setPending(true);
    setDetailError(null);
    try {
      await deleteAccount(selectedId, force ? { force: true } : {});
      setSelectedId(null);
      setDetail(null);
      setOrders([]);
      setMobilePane('list');
      if (force) setNotice(t('paper_delete_force_ok'));
      await loadAccounts();
      // 走查 X5：连同删除的审计不依赖选中账户，删除后刷新即可见
      refreshAudits();
    } catch (err) {
      if (err instanceof ApiError) setDetailError(apiErrorText(err, lang));
      else setDetailError('删除失败');
    } finally {
      setPending(false);
    }
  }

  /** 标记 / 取消测试账户标记（需求 §16.6），成功后同步详情与列表。 */
  async function onToggleTestAccount() {
    if (!selectedId || !detail) return;
    const next = !detail.testAccount;
    if (!window.confirm(next ? t('paper_test_mark_confirm') : t('paper_test_unmark_confirm'))) {
      return;
    }
    setPending(true);
    setDetailError(null);
    try {
      const acct = await setTestAccount(selectedId, next);
      setDetail(acct);
      setNotice(next ? t('paper_test_mark_ok') : t('paper_test_unmark_ok'));
      await loadAccounts();
      refreshAudits();
    } catch (err) {
      if (err instanceof ApiError) setDetailError(apiErrorText(err, lang));
      else setDetailError('操作失败');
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
      // 下单成功 → 持仓面板立即刷新并进入快速轮询，成交后持仓立刻出现。
      bumpPositions();
    } catch (err) {
      if (err instanceof ApiError) setOrderError(apiErrorText(err, lang));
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
      // 撤单成功 → 同步刷新持仓面板。
      bumpPositions();
    } catch (err) {
      if (err instanceof ApiError) setDetailError(apiErrorText(err, lang));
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
            <div className="eyebrow">账户</div>
            <h1 className="page-title">账户工作台</h1>
            <p className="page-subtitle">
              管理资金分配、持仓与策略订阅；同一策略的多个周期共享一个资金桶。
            </p>
          </div>
          <div className="page-actions">
            <div className="segmented" role="tablist" aria-label="账户视图">
              <button
                type="button"
                role="tab"
                aria-selected={pageTab === 'accounts'}
                className={`segmented-item${pageTab === 'accounts' ? ' is-active' : ''}`}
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
                role="tab"
                aria-selected={pageTab === 'subscriptions'}
                className={`segmented-item${pageTab === 'subscriptions' ? ' is-active' : ''}`}
                onClick={() => {
                  const next = new URLSearchParams(searchParams);
                  next.set('tab', 'subscriptions');
                  setSearchParams(next, { replace: true });
                }}
              >
                策略订阅
              </button>
            </div>
          </div>
        </header>

        {notice ? <p className="small success">{notice}</p> : null}
        {listError ? <p className="field-error">{listError}</p> : null}

        {pageTab === 'accounts' ? (
        <>
        <div className={`strategy-layout ${mobilePane === 'detail' ? 'mobile-detail' : 'mobile-list'}`}>
          <aside className="panel panel-flat master-pane">
            <div className="panel-head">
              <h2 className="panel-title">账户</h2>
              <div className="panel-head-actions">
                <span className="badge">{loadingList ? '…' : `${filteredAccounts.length} 个`}</span>
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  onClick={() => {
                    setCreateForm({ assetClass: filterAc, cash: '10000', name: '' });
                    setCreateError('');
                    setShowCreate(true);
                  }}
                >
                  新建账户
                </button>
              </div>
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
                    // 手动选中即消费深链 account 参数，避免账户列表刷新后被再次回选（P2）
                    if (accountParam) {
                      const next = new URLSearchParams(searchParams);
                      next.delete('account');
                      setSearchParams(next, { replace: true });
                    }
                    setMobilePane('detail');
                  }}
                >
                  <strong>{accountLabel(a, lang)}</strong>
                  {a.testAccount ? (
                    <span className="badge badge-warn" title={t('paper_test_badge_title')}>
                      {t('paper_test_badge')}
                    </span>
                  ) : null}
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
                      {detail ? accountLabel(detail, lang) : accountLabel(selected, lang)}
                    </h2>
                    <div className="small muted">
                      {formatAssetClass(selected.assetClass, lang)} · {selected.currency} ·{' '}
                      {shortId(selected.publicId)}
                    </div>
                  </div>
                  <div className="panel-actions">
                    {detail?.testAccount ? (
                      <span className="badge badge-warn" title={t('paper_test_badge_title')}>
                        {t('paper_test_badge')}
                      </span>
                    ) : null}
                    <span className="badge">现金 {detail?.cash ?? selected.cash}</span>
                    {detail?.risk ? (
                      <span
                        className="badge"
                        title="账户限额：在「仓位风控 → 账户限额」设置；仅对实盘（LIVE）单生效"
                      >
                        单笔≤{detail.risk.maxOrderValue ?? '∞'} · {detail.risk.maxOrdersPerMinute}/分
                      </span>
                    ) : null}
                    <Link
                      className="btn btn-sm"
                      to={`/position?account=${encodeURIComponent(selected.publicId)}`}
                    >
                      去设置
                    </Link>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => setRenaming((v) => !v)}
                      disabled={pending}
                    >
                      改名
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => void onToggleTestAccount()}
                      disabled={pending}
                    >
                      {detail?.testAccount ? t('paper_test_unmark') : t('paper_test_mark')}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => void onDeleteAccount(false)}
                      disabled={pending}
                    >
                      删除
                    </button>
                    {detail?.testAccount ? (
                      <button
                        type="button"
                        className="btn btn-sm btn-danger"
                        onClick={() => void onDeleteAccount(true)}
                        disabled={pending}
                      >
                        {t('paper_delete_force_btn')}
                      </button>
                    ) : null}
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

                {detailError ? <p className="field-error">{detailError}</p> : null}

                <AccountAllocationCard
                  accountPublicId={selected.publicId}
                  accountCash={selected.cash}
                  assetClass={selected.assetClass}
                />

                <div className="panel-body">
                  <h3 className="panel-subtitle">持仓</h3>
                  <LivePositionsPanel
                    accountPublicId={selected.publicId}
                    refreshToken={positionsToken}
                    testAccount={Boolean(detail?.testAccount)}
                    currency={selected.currency}
                    onChanged={() => {
                      if (selectedId) {
                        void refreshDetail(selectedId);
                        // 强制删除持仓会在后端留审计，同步刷新操作记录（验收 G3）
                        refreshAudits();
                      }
                    }}
                  />

                  {/* 需求 §16.6：用大白话解释持仓来源与清理方式 */}
                  <details className="paper-collapsible" style={{ marginTop: 16 }}>
                    <summary>{t('paper_help_summary')}</summary>
                    <p className="small muted paper-help-body">{t('paper_help_body')}</p>
                  </details>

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
                          <label htmlFor="paper-mode">下单环境</label>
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
                            <option value="PAPER">{enumLabel(EXEC_ENV_LABELS, 'PAPER', lang)}</option>
                            <option value="LIVE">{enumLabel(EXEC_ENV_LABELS, 'LIVE', lang)}</option>
                          </select>
                        </div>
                        {orderForm.mode === 'LIVE' ? (
                          <>
                            <p className="small muted" style={{ margin: '0 0 8px' }}>
                              LIVE 仅支持加密 <strong>SPOT 市价</strong>（BINANCE/OKX:SPOT:…）；合约
                              SWAP / LIMIT / A 股实盘未开放。账户限额（单笔名义 / 单标的 / 总仓位 /
                              每分钟笔数）在「仓位风控 → 账户限额」设置，仅对实盘单生效。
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
                        <option value="BUY">{enumLabel(SIDE_LABELS, 'BUY', lang)}</option>
                        <option value="SELL">{enumLabel(SIDE_LABELS, 'SELL', lang)}</option>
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
                      {/* 走查 X7：paper-orders 表走与持仓表相同的列宽规则 */}
                      <table className="data-table responsive-cards paper-orders">
                        <thead>
                          <tr>
                            <th>标的</th>
                            <th>策略</th>
                            <th>方向</th>
                            <th>数量</th>
                            <th>类型</th>
                            <th>价格</th>
                            <th>下单环境</th>
                            <th>状态</th>
                            <th>操作</th>
                          </tr>
                        </thead>
                        <tbody>
                          {orders.map((o) => (
                            <tr key={o.publicId}>
                              <td className="mono" data-label="标的">
                                {/* 与持仓表同一显示规则：名称 + 完整编码，不重复、不省略号 */}
                                {instrumentDisplayParts(o.instrumentId, o.instrumentName).primary}
                                {o.autoExecuted ? (
                                  // §16.0：悬停提示不放枚举原码，用中文方式名
                                  <span className="badge" style={{ marginLeft: 8 }} title="由自动执行方式下单：限额自动 / 全自动">
                                    自动执行
                                  </span>
                                ) : null}
                              </td>
                              <td className="mono" data-label="策略">
                                {o.strategyPublicId ?? '—'}
                              </td>
                              <td data-label="方向">{enumLabel(SIDE_LABELS, o.side, lang)}</td>
                              <td className="mono" data-label="数量">
                                {o.quantity}
                              </td>
                              <td data-label="类型">{o.orderType ?? 'MARKET'}</td>
                              <td className="mono" data-label="价格">
                                {o.orderType === 'LIMIT' && o.limitPrice
                                  ? o.limitPrice
                                  : o.price}
                              </td>
                              <td data-label="下单环境">{enumLabel(EXEC_ENV_LABELS, o.mode, lang)}</td>
                              <td data-label="状态">
                                {enumLabel(ORDER_STATUS_LABELS, o.status, lang)}
                                {o.rejectReason ? (
                                  // 走查 P2：悬停提示不放原始原因（§16.0），原文只进调试用 data 属性
                                  <span
                                    className="small muted"
                                    data-reject-reason={o.rejectReason ?? undefined}
                                  >
                                    {' '}
                                    · {rejectReasonText(o.rejectReason, lang)}
                                  </span>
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

        {/* 需求 §16.6 / 走查 X5：危险清理操作的操作记录（审计）。
            改为当前用户全部账户（含已删除账户），放在不依赖选中账户的位置；展开时才拉取。 */}
        <details
          className="paper-collapsible paper-audits"
          onToggle={(e) => {
            const open = (e.target as HTMLDetailsElement).open;
            auditsOpenRef.current = open;
            if (open && audits == null && !auditsLoading) {
              void loadAudits();
            }
          }}
        >
          <summary>{t('paper_audit_title')}</summary>
          {auditsLoading ? <p className="small muted">{t('loading_general')}</p> : null}
          {auditError ? (
            // 走查 P1：加载失败有提示且可重试——没有已加载记录时整页重拉，有则重试当前页
            <p className="field-error">
              {auditError}{' '}
              <button
                type="button"
                className="btn btn-sm"
                disabled={auditsLoading || auditsMoreLoading}
                onClick={() => (audits != null && audits.length > 0 ? void loadMoreAudits() : void loadAudits())}
              >
                {t('paper_audit_retry')}
              </button>
            </p>
          ) : null}
          {audits != null && audits.length === 0 ? (
            <p className="small muted">{t('paper_audit_empty')}</p>
          ) : null}
          {audits != null && audits.length > 0 ? (
            <div className="table-wrap">
              <table className="data-table responsive-cards table-auto">
                <thead>
                  <tr>
                    <th>{t('col_time')}</th>
                    <th>{t('paper_audit_col_account')}</th>
                    <th>{t('paper_audit_col_action')}</th>
                    <th>{t('paper_audit_col_detail')}</th>
                  </tr>
                </thead>
                <tbody>
                  {audits.map((a) => (
                    <tr key={a.id}>
                      <td data-label={t('col_time')}>
                        {formatLocaleDateTime(a.createdAt, lang)}
                      </td>
                      <td data-label={t('paper_audit_col_account')}>
                        {/* 后端带 accountName 快照；为空（历史未命名）显示兜底文案 */}
                        {a.accountName?.trim() || t('paper_audit_account_unnamed')}
                      </td>
                      <td data-label={t('paper_audit_col_action')}>
                        {enumLabel(PAPER_AUDIT_ACTION_LABELS, a.action, lang)}
                      </td>
                      <td data-label={t('paper_audit_col_detail')}>
                        {a.detail ?? '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          {audits != null && audits.length > 0 ? (
            // 走查 P1：总数 + 「加载更多」追加下一页；后续页失败时已加载记录保留在上表
            <div className="paper-audits-foot">
              <span className="small muted">
                {t('paper_audit_total').replace('{total}', String(auditsTotal ?? audits.length))}
              </span>
              {auditsHasMore(audits.length, auditsTotal) ? (
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={auditsMoreLoading || auditsLoading}
                  onClick={() => void loadMoreAudits()}
                >
                  {t('paper_audit_load_more')}
                </button>
              ) : null}
            </div>
          ) : null}
        </details>
        </>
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
                      <option value="CN_STOCK">{enumLabel(ASSET_CLASS_OPTION_LABELS, 'CN_STOCK', lang)}</option>
                      <option value="CRYPTO">{enumLabel(ASSET_CLASS_OPTION_LABELS, 'CRYPTO', lang)}</option>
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
