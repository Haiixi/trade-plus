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
  ACCOUNT_CATEGORY_LABELS,
  ACCOUNT_STATUS_LABELS,
  ORDER_STATUS_LABELS,
  PAPER_AUDIT_ACTION_LABELS,
  ORDER_DIRECTION_LABELS,
  SIDE_LABELS,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import type { UiLang } from '../../../shared/i18n';
import { fetchInstruments } from '../../markets/api';
import type { Instrument } from '../../markets/types';
import { AppShell } from '../../shell/AppShell';
import { fetchConnections } from '../../exchange/api';
import type { Connection } from '../../exchange/types';
import {
  isBackendNotUpgraded,
  loadAccountOptions,
  patchAccountView,
} from '../../accounts/api';
import {
  accountCategoryOf,
  accountFiltersToSearchParams,
  accountModeOf,
  accountStatusOf,
  filterAccounts,
  hasActiveAccountFilters,
  matchesAccountFilters,
  paginateAccounts,
  readAccountFilters,
  readAccountPagination,
  sortAccounts,
  type AccountFilterCategory,
  type AccountFilterMode,
  type AccountFilterStatus,
  type AccountFilters,
} from '../../accounts/accountFilters';
import { AccountCreateModal } from '../../accounts/components/AccountCreateModal';
import { AccountFreezeDialog } from '../../accounts/components/AccountFreezeDialog';
import { AccountStatusBadge } from '../../accounts/components/AccountStatusBadge';
import { AccountCashPanel } from '../../accounts/components/AccountCashPanel';
import { AccountAuthorizationPanel } from '../../accounts/components/AccountAuthorizationPanel';
import {
  feeRateErrorKey,
  formatFeeRate,
  normalizeFeeRate,
  percentInputToRate,
  rateToPercentInput,
} from '../../accounts/feeRate';
import type { AccountOptions, AccountView } from '../../accounts/types';
import { LivePositionsPanel } from '../components/LivePositionsPanel';
import { AccountAllocationCard } from '../components/AccountAllocationCard';
import { PaperSubscriptions } from '../components/PaperSubscriptions';
import { AccountTradesPanel } from '../../trades/components/AccountTradesPanel';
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
  DEFAULT_LEVERAGE,
  estimateMargin,
  formatAmount,
  instrumentDisplayParts,
  LEVERAGE_OPTIONS,
  mergeAuditItems,
  nextAuditsPage,
  orderFieldsForAction,
  rejectReasonText,
  toNumber,
  type OrderAction,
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
    // 模拟盘做空与杠杆：默认做多、1 倍（不带方向 / 杠杆的旧后端不会读到这些字段）
    action: 'OPEN_LONG' as OrderAction,
    leverage: DEFAULT_LEVERAGE,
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
  // 每边手续费率输入（百分数文本；空 = 使用默认 / 清除）
  const [feeRateValue, setFeeRateValue] = useState('');
  // 表单打开时的原始费率文本：后端允许 8 位小数，换算成百分数可能超过输入框的 4 位上限；
  // 字段未被用户改动时不做精度拦截，避免「只改名称」被历史高精度费率挡住。
  const [feeRateInitialValue, setFeeRateInitialValue] = useState('');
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

  // ---- 账户管理（阶段一）----
  // 新接口探测：options 404 = 后端未升级 → 降级为原有功能（列表 / 详情 / 下单 / 持仓 /
  // 资金分配 / 策略订阅 / 操作记录全部照旧），并提示「新功能需要后端升级后可用」。
  const [optionsState, setOptionsState] = useState<'loading' | 'ready' | 'legacy'>('loading');
  const [accountOptions, setAccountOptions] = useState<AccountOptions | null>(null);
  const [upgradeRequired, setUpgradeRequired] = useState(false);
  const [freezeDialog, setFreezeDialog] = useState<'freeze' | 'unfreeze' | null>(null);
  const [notesValue, setNotesValue] = useState('');

  const newBackend = optionsState === 'ready' && accountOptions != null;

  useEffect(() => {
    let cancelled = false;
    loadAccountOptions()
      .then((opts) => {
        if (cancelled) return;
        setAccountOptions(opts);
        setOptionsState('ready');
      })
      .catch((err) => {
        if (cancelled) return;
        setOptionsState('legacy');
        if (isBackendNotUpgraded(err)) setUpgradeRequired(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // 市场分段（?ac=，沿用既有交互）→ 账户筛选（q/category/mode/status，存 URL）→ 分页
  const acctFilters = useMemo(() => readAccountFilters(searchParams), [searchParams]);
  const acctPagination = useMemo(() => readAccountPagination(searchParams), [searchParams]);
  const marketAccounts = useMemo(
    () => accounts.filter((a) => a.assetClass === filterAc),
    [accounts, filterAc],
  );
  const filteredAccounts = useMemo(
    () => sortAccounts(filterAccounts(marketAccounts, acctFilters), acctFilters.sort, acctFilters.dir),
    [marketAccounts, acctFilters],
  );
  const accountsPage = useMemo(
    () => paginateAccounts(filteredAccounts, acctPagination.page, acctPagination.size),
    [filteredAccounts, acctPagination],
  );
  // 详情选中账户不再依赖列表筛选结果：筛选把账户挡住时详情区保持可见（列表仅是入口）
  const selected = accounts.find((a) => a.publicId === selectedId) ?? null;
  // 费率来源：详情接口（新后端带 feeRate）优先；旧后端 / 未带字段时回退列表行。
  // 只有「明确缺省」才回退，显式 null（清除）按默认费率处理。
  const effectiveFeeRate =
    detail && detail.feeRate !== undefined ? detail.feeRate : selected?.feeRate ?? null;
  // 编辑表单里的费率即时校验：非法时禁止保存，原因显示在输入框旁。
  // 初始值原样未改（且本身超出输入精度）时不拦截——保存时该字段不会进请求体。
  const feeRateParsed = percentInputToRate(feeRateValue);
  const feeRateTouched = feeRateValue !== feeRateInitialValue;
  const feeRateError =
    feeRateParsed.ok || !feeRateTouched ? null : feeRateErrorKey(feeRateParsed.reason);
  // 另一个市场是否还有账户：当前市场为空时给出切换入口，避免误以为没有账户。
  const otherAc = filterAc === 'CRYPTO' ? 'CN_STOCK' : 'CRYPTO';
  const otherMarketCount = useMemo(
    () => accounts.filter((a) => a.assetClass === otherAc).length,
    [accounts, otherAc],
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
    } else if (!matchesAccountFilters(linked, acctFilters)) {
      // 阶段一筛选（q/category/mode/status）把深链账户挡住时清掉筛选，保证详情可见
      const next = new URLSearchParams(searchParams);
      for (const key of ['q', 'category', 'mode', 'status', 'page']) next.delete(key);
      setSearchParams(next, { replace: true });
    }
  }, [accountParam, accounts, filterAc, searchParams, setSearchParams, acctFilters]);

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
    if (detail) {
      setRenameValue(detail.name ?? '');
      setNotesValue(detail.notes ?? '');
      const initialFeeRate = rateToPercentInput(
        detail.feeRate !== undefined ? detail.feeRate : selected?.feeRate,
      );
      setFeeRateValue(initialFeeRate);
      setFeeRateInitialValue(initialFeeRate);
    }
    // 仅在详情变化时同步表单初值（列表刷新不覆盖用户正在编辑的内容）
    // eslint-disable-next-line react-hooks/exhaustive-deps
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

  // ---- 实盘账户下单限制（账户管理阶段一）----
  const liveAccount = detail ? accountModeOf(detail) === 'LIVE' : false;
  const frozenAccount = detail ? accountStatusOf(detail) === 'FROZEN' : false;
  const authBlocked = liveAccount && (detail?.authStatus ?? 'UNCONFIGURED') !== 'ACTIVE';
  /**
   * 做空与杠杆表单：仅当账户详情明确返回 marginTrading === true 且下单环境是模拟（PAPER）。
   * 旧后端没有该字段 / A 股账户 / 实盘环境 → 表单与现在完全一致（买入 / 卖出 + 无杠杆）。
   */
  const marginForm =
    detail?.marginTrading === true && detail.assetClass === 'CRYPTO' && orderForm.mode === 'PAPER';
  // 预计占用保证金 = 数量 × 价格 ÷ 杠杆（限价单取限价）；输入不完整时 null。
  const marginEstimate = marginForm
    ? estimateMargin(
        toNumber(orderForm.quantity),
        toNumber(
          orderForm.orderType === 'LIMIT' ? orderForm.limitPrice : orderForm.price,
        ),
        orderForm.leverage,
      )
    : null;
  // 实盘账户锁定使用账户绑定的连接：按账户 venue 过滤 ACTIVE 连接（旧后端无 venue，保持原样）
  const accountConnections = useMemo(
    () =>
      liveAccount && detail?.venue
        ? activeConnections.filter((c) => c.venue === detail.venue)
        : activeConnections,
    [activeConnections, liveAccount, detail?.venue],
  );

  useEffect(() => {
    // 实盘账户不能下模拟单：锁定实盘模式
    if (liveAccount) {
      setOrderForm((f) => (f.mode === 'LIVE' ? f : { ...f, mode: 'LIVE' }));
    }
  }, [liveAccount]);

  useEffect(() => {
    // 自动选中账户绑定的连接：当前选择不在候选里时选第一个
    if (!liveAccount || accountConnections.length === 0) return;
    if (accountConnections.some((c) => c.publicId === orderForm.connectionPublicId)) return;
    const first = accountConnections[0];
    if (first) setOrderForm((f) => ({ ...f, connectionPublicId: first.publicId }));
  }, [liveAccount, accountConnections, orderForm.connectionPublicId]);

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

  /** 翻页：页码写 URL（0 = 不写，保持 URL 短小）。 */
  function setAccountsPage(next: number) {
    const merged = new URLSearchParams(searchParams);
    if (next > 0) merged.set('page', String(next));
    else merged.delete('page');
    setSearchParams(merged, { replace: true });
  }

  /** 改筛选：写 URL 并回到第 0 页；默认值对应的键从 URL 移除。 */
  function patchAcctFilters(patch: Partial<AccountFilters>) {
    const mergedFilters: AccountFilters = { ...acctFilters, ...patch };
    const filterParams = accountFiltersToSearchParams(mergedFilters, 0, acctPagination.size);
    const merged = new URLSearchParams(searchParams);
    for (const key of ['q', 'category', 'mode', 'status', 'page']) merged.delete(key);
    for (const [key, value] of filterParams) merged.set(key, value);
    setSearchParams(merged, { replace: true });
  }

  /** 清除全部账户筛选（保留 ac / account / tab 等既有参数）。 */
  function clearAcctFilters() {
    const merged = new URLSearchParams(searchParams);
    for (const key of ['q', 'category', 'mode', 'status', 'page']) merged.delete(key);
    setSearchParams(merged, { replace: true });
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
    // 费率在提交前先校验：非法输入不保存（错误显示在输入框旁）。
    const parsedFeeRate = newBackend ? percentInputToRate(feeRateValue) : { ok: true as const, rate: null };
    // 未改动且原值超出输入精度时，按「不修改」处理（不校验、不进请求体）。
    const feeRateUntouched = feeRateValue === feeRateInitialValue;
    if (!parsedFeeRate.ok && !feeRateUntouched) {
      setDetailError(t(feeRateErrorKey(parsedFeeRate.reason)));
      return;
    }
    setPending(true);
    setDetailError(null);
    try {
      if (newBackend) {
        // 新后端：PATCH /api/v1/accounts/{id}（名称 + 备注 + 费率，冻结中也可用）。
        // 费率只有被改动才出现在请求体里：清除传 null，未改不传。
        const originalFeeRate = normalizeFeeRate(detail?.feeRate !== undefined ? detail.feeRate : selected?.feeRate);
        const nextFeeRate = parsedFeeRate.ok ? parsedFeeRate.rate : null;
        const feeRateChanged = parsedFeeRate.ok && !feeRateUntouched && originalFeeRate !== nextFeeRate;
        const acct = await patchAccountView(selectedId, {
          name: renameValue.trim(),
          notes: notesValue.trim(),
          ...(feeRateChanged ? { feeRate: nextFeeRate } : {}),
        });
        setDetail((prev) =>
          prev && prev.publicId === acct.publicId
            ? {
                ...prev,
                name: acct.name,
                notes: acct.notes,
                // 旧后端可能不回显 feeRate：以本次提交值兜底
                feeRate: acct.feeRate !== undefined ? acct.feeRate : feeRateChanged ? nextFeeRate : prev.feeRate,
              }
            : prev,
        );
        setNotice(t('accounts_rename_saved'));
      } else {
        await updateAccount(selectedId, { name: renameValue.trim() });
      }
      setRenaming(false);
      await loadAccounts();
    } catch (err) {
      if (err instanceof ApiError) setDetailError(apiErrorText(err, lang));
      else setDetailError(t('accounts_rename_failed'));
    } finally {
      setPending(false);
    }
  }

  /** 新建 / 冻结 / 解冻 / 金额变动后统一刷新：详情 + 列表 + 操作记录。 */
  const refreshAfterAccountAction = useCallback(async () => {
    if (selectedId) await refreshDetail(selectedId);
    await loadAccounts();
    refreshAudits();
  }, [selectedId, refreshDetail, loadAccounts, refreshAudits]);

  /** 三步弹窗创建成功：刷新列表、对齐市场分段并选中新账户。 */
  async function onAccountCreatedV2(account: AccountView) {
    await loadAccounts();
    if (account.assetClass !== filterAc) {
      setFilterAc(account.assetClass);
    }
    setSelectedId(account.publicId);
    setMobilePane('detail');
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
      // R3（需求 §4.2 / §9.2）：删除实盘账户要输入账户名确认；绑定的授权一并清除。
      // 账户没有名称时以 publicId 为准（详情头部显示的也是它）。
      if (detail && accountModeOf(detail) === 'LIVE') {
        const expected = detail.name?.trim() || selectedId;
        const typed = window.prompt(t('accounts_delete_live_prompt').replace('{name}', expected));
        if (typed == null || typed.trim() !== expected) return;
      }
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
    // 授权未生效时前端直接拦下；冻结账户照常提交（R2：减仓/平仓放行、开仓由后端判定并给出可读原因）
    if (authBlocked) {
      setOrderError(t('accounts_order_auth_required'));
      return;
    }
    if (liveAccount && orderForm.mode !== 'LIVE') {
      setOrderError(t('accounts_order_live_locked'));
      return;
    }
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
    // 做空与杠杆：只有 marginTrading 账户的模拟单才带方向 / 开平 / 杠杆字段。
    const marginFields = marginForm
      ? orderFieldsForAction(orderForm.action, orderForm.leverage)
      : null;
    if (marginForm && !marginFields) {
      setOrderError(t('paper_order_leverage_invalid'));
      return;
    }
    setPending(true);
    try {
      await createOrder({
        accountPublicId: selectedId,
        instrumentId: instrumentId.trim(),
        side: marginFields ? marginFields.side : side,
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
        ...(marginFields
          ? {
              direction: marginFields.direction,
              positionEffect: marginFields.positionEffect,
              leverage: marginFields.leverage,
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

  // 详情选中账户的 selected 在 hooks 区提前声明（费率初值 effect 要读列表行的 feeRate）。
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
        {upgradeRequired ? (
          // 旧后端降级提示：新功能不可用，原有功能照常
          <p className="small muted" data-testid="accounts-upgrade-notice">
            {t('accounts_upgrade_notice')}
          </p>
        ) : null}

        {pageTab === 'accounts' ? (
        <>
        <div className={`strategy-layout ${mobilePane === 'detail' ? 'mobile-detail' : 'mobile-list'}`}>
          <aside className="panel panel-flat master-pane">
            <div className="panel-head">
              <h2 className="panel-title">账户</h2>
              <div className="panel-head-actions">
                <span className="badge">{loadingList ? '…' : `${accountsPage.total} 个`}</span>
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
            {/* 阶段一筛选：关键字 + 类别 / 模式 / 状态，条件写入 URL（与提醒页同做法） */}
            <div className="acct-toolbar">
              <div className="acct-filter-row">
                <input
                  className="input"
                  value={acctFilters.q}
                  placeholder={t('accounts_search_placeholder')}
                  aria-label={t('accounts_search_placeholder')}
                  onChange={(e) => patchAcctFilters({ q: e.target.value })}
                />
              </div>
              <div className="acct-filter-row">
                <select
                  className="select"
                  value={acctFilters.category}
                  aria-label={t('accounts_filter_category')}
                  onChange={(e) => patchAcctFilters({ category: e.target.value as AccountFilterCategory })}
                >
                  <option value="">{`${t('accounts_filter_category')} · ${t('accounts_filter_all')}`}</option>
                  <option value="OWN">{enumLabel(ACCOUNT_CATEGORY_LABELS, 'OWN', lang)}</option>
                  <option value="CRYPTO">{enumLabel(ACCOUNT_CATEGORY_LABELS, 'CRYPTO', lang)}</option>
                  <option value="A_SHARE">{enumLabel(ACCOUNT_CATEGORY_LABELS, 'A_SHARE', lang)}</option>
                </select>
                <select
                  className="select"
                  value={acctFilters.mode}
                  aria-label={t('accounts_filter_mode')}
                  onChange={(e) => patchAcctFilters({ mode: e.target.value as AccountFilterMode })}
                >
                  <option value="">{`${t('accounts_filter_mode')} · ${t('accounts_filter_all')}`}</option>
                  <option value="PAPER">{enumLabel(EXEC_ENV_LABELS, 'PAPER', lang)}</option>
                  <option value="LIVE">{enumLabel(EXEC_ENV_LABELS, 'LIVE', lang)}</option>
                </select>
                <select
                  className="select"
                  value={acctFilters.status}
                  aria-label={t('accounts_filter_status')}
                  onChange={(e) => patchAcctFilters({ status: e.target.value as AccountFilterStatus })}
                >
                  <option value="">{`${t('accounts_filter_status')} · ${t('accounts_filter_all')}`}</option>
                  <option value="ACTIVE">{enumLabel(ACCOUNT_STATUS_LABELS, 'ACTIVE', lang)}</option>
                  <option value="FROZEN">{enumLabel(ACCOUNT_STATUS_LABELS, 'FROZEN', lang)}</option>
                </select>
                <select
                  className="select"
                  value={`${acctFilters.sort}:${acctFilters.dir}`}
                  aria-label={t('accounts_sort_label')}
                  onChange={(e) => {
                    const [sort, dir] = e.target.value.split(':');
                    patchAcctFilters({
                      sort: sort as AccountFilters['sort'],
                      dir: dir === 'asc' ? 'asc' : 'desc',
                    });
                  }}
                >
                  <option value="createdAt:desc">{t('accounts_sort_created')}</option>
                  <option value="equity:desc">{t('accounts_sort_equity_desc')}</option>
                  <option value="equity:asc">{t('accounts_sort_equity_asc')}</option>
                </select>
                {hasActiveAccountFilters(acctFilters) ? (
                  <button type="button" className="btn btn-sm" onClick={clearAcctFilters}>
                    {t('alerts_filter_clear')}
                  </button>
                ) : null}
              </div>
            </div>
            <div className="strategy-list">
              {!loadingList && accountsPage.total === 0 && (
                <div className="small muted" style={{ padding: 12 }}>
                  <p style={{ margin: 0 }}>
                    {hasActiveAccountFilters(acctFilters)
                      ? t('accounts_empty_filtered')
                      : '当前市场暂无账户。点击「新建账户」开始。'}
                  </p>
                  {otherMarketCount > 0 ? (
                    <button
                      type="button"
                      className="btn btn-sm"
                      style={{ marginTop: 8 }}
                      onClick={() => {
                        clearAcctFilters();
                        setFilterAc(otherAc);
                      }}
                    >
                      {t('accounts_other_market_hint')
                        .replace('{count}', String(otherMarketCount))
                        .replace('{market}', otherAc === 'CRYPTO' ? '加密' : 'A 股')}
                    </button>
                  ) : null}
                </div>
              )}
              {accountsPage.items.map((a) => (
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
                  {/* 阶段一：行内状态标签（类别 + 实盘 + 状态 + 实盘时的授权状态，旧后端缺字段按默认值显示） */}
                  <AccountStatusBadge
                    compact
                    category={accountCategoryOf(a)}
                    mode={accountModeOf(a)}
                    status={accountStatusOf(a)}
                    authStatus={a.authStatus ?? null}
                  />
                  <span className="small muted">
                    {shortId(a.publicId)} · {formatDate(a.createdAt)} · {a.currency}
                  </span>
                  {a.equity != null || a.available != null ? (
                    <span className="small muted">
                      {t('accounts_row_equity')} {a.equity ?? '—'} · {t('accounts_row_available')}{' '}
                      {a.available ?? '—'}
                    </span>
                  ) : null}
                  <span className="small muted" data-testid="account-fee-rate-row">
                    {t('account_fee_rate_row_label')}{' '}
                    {formatFeeRate(a.feeRate, t('account_fee_rate_default'))}
                  </span>
                </button>
              ))}
            </div>
            {accountsPage.pages > 1 ? (
              <div className="paper-audits-foot" style={{ padding: '8px 12px' }}>
                <span className="small muted">
                  {t('accounts_page_info')
                    .replace('{total}', String(accountsPage.total))
                    .replace('{page}', String(accountsPage.page + 1))
                    .replace('{pages}', String(accountsPage.pages))}
                </span>
                <div className="acct-actions-row">
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={accountsPage.page <= 0}
                    onClick={() => setAccountsPage(accountsPage.page - 1)}
                  >
                    {t('accounts_page_prev')}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={accountsPage.page >= accountsPage.pages - 1}
                    onClick={() => setAccountsPage(accountsPage.page + 1)}
                  >
                    {t('accounts_page_next')}
                  </button>
                </div>
              </div>
            ) : null}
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
                    <div className="small muted" data-testid="account-fee-rate-detail">
                      {t('account_fee_rate_row_label')}{' '}
                      {formatFeeRate(effectiveFeeRate, t('account_fee_rate_default'))}
                    </div>
                  </div>
                  <div className="panel-actions">
                    {newBackend && detail ? (
                      // 阶段一：类别 / 模式 / 状态 / 授权状态标签
                      <AccountStatusBadge
                        category={accountCategoryOf(detail)}
                        mode={accountModeOf(detail)}
                        status={accountStatusOf(detail)}
                        authStatus={detail.authStatus ?? null}
                      />
                    ) : null}
                    {detail?.testAccount ? (
                      <span className="badge badge-warn" title={t('paper_test_badge_title')}>
                        {t('paper_test_badge')}
                      </span>
                    ) : null}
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
                      data-testid="account-rename-open"
                    >
                      改名
                    </button>
                    {newBackend && detail ? (
                      // 冻结 / 解冻（阶段一）：结果提示里说明撤单与在途挂单
                      <button
                        type="button"
                        className={`btn btn-sm${accountStatusOf(detail) === 'FROZEN' ? ' btn-primary' : ''}`}
                        onClick={() =>
                          setFreezeDialog(accountStatusOf(detail) === 'FROZEN' ? 'unfreeze' : 'freeze')
                        }
                        disabled={pending}
                      >
                        {accountStatusOf(detail) === 'FROZEN'
                          ? t('accounts_unfreeze_btn')
                          : t('accounts_freeze_btn')}
                      </button>
                    ) : null}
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

                {newBackend && detail && accountStatusOf(detail) === 'FROZEN' ? (
                  // 冻结横幅：原因 + 时间 + 冻结期间的行为说明（需求 §4.3）
                  <p className="acct-frozen-banner">
                    {t('accounts_frozen_banner')}
                    {detail.frozenReason ? (
                      <>
                        {' '}
                        · {t('accounts_frozen_reason')}：{detail.frozenReason}
                      </>
                    ) : null}
                    {detail.frozenAt ? (
                      <>
                        {' '}
                        · {t('accounts_frozen_at')}：{formatLocaleDateTime(detail.frozenAt, lang)}
                      </>
                    ) : null}
                  </p>
                ) : null}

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
                    data-testid="account-rename-form"
                  >
                    <div className="toolbar">
                      <div className="toolbar-group" style={{ flex: 1, flexWrap: 'wrap' }}>
                        <input
                          className="input"
                          style={{ flex: '1 1 140px', minWidth: 0, maxWidth: '100%' }}
                          value={renameValue}
                          onChange={(e) => setRenameValue(e.target.value)}
                          maxLength={64}
                          placeholder="账户名称（可空）"
                          aria-label="账户名称"
                          data-testid="account-rename-name"
                        />
                        {newBackend ? (
                          // 阶段一：名称 + 备注一起 PATCH（冻结中也可改）
                          <input
                            className="input"
                            style={{ flex: '1 1 180px', minWidth: 0, maxWidth: '100%' }}
                            value={notesValue}
                            onChange={(e) => setNotesValue(e.target.value)}
                            maxLength={500}
                            placeholder={t('accounts_notes_placeholder')}
                            aria-label={t('accounts_notes_label')}
                          />
                        ) : null}
                        <button
                          type="submit"
                          className="btn btn-primary btn-sm"
                          disabled={pending || feeRateError != null}
                          data-testid="account-rename-save"
                        >
                          保存
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => {
                            setRenaming(false);
                            setRenameValue(detail?.name ?? '');
                            setNotesValue(detail?.notes ?? '');
                            setFeeRateValue(
                              rateToPercentInput(
                                detail?.feeRate !== undefined ? detail.feeRate : selected?.feeRate,
                              ),
                            );
                          }}
                          disabled={pending}
                        >
                          取消
                        </button>
                      </div>
                    </div>
                    {newBackend ? (
                      <div className="field" style={{ marginTop: 8 }}>
                        <label htmlFor="account-fee-rate-input">{t('account_fee_rate_label')}</label>
                        <input
                          id="account-fee-rate-input"
                          className="input mono"
                          style={{ maxWidth: 220 }}
                          value={feeRateValue}
                          inputMode="decimal"
                          placeholder={t('account_fee_rate_placeholder')}
                          aria-label={t('account_fee_rate_label')}
                          aria-invalid={feeRateError != null}
                          onChange={(e) => setFeeRateValue(e.target.value)}
                          data-testid="account-fee-rate-input"
                        />
                        <p className="small muted" style={{ margin: 0 }}>
                          {t('account_fee_rate_hint')}
                        </p>
                        {feeRateError ? (
                          <p className="field-error" role="alert" data-testid="account-fee-rate-error">
                            {t(feeRateError)}
                          </p>
                        ) : null}
                      </div>
                    ) : null}
                  </form>
                ) : null}

                {detailError ? (
                  <p className="field-error" data-testid="paper-detail-error">
                    {detailError}
                  </p>
                ) : null}

                <AccountAllocationCard
                  accountPublicId={selected.publicId}
                  accountCash={selected.cash}
                  assetClass={selected.assetClass}
                />

                {/* 阶段一「资金」区：入金 / 出金 / 重置 + 流水（仅新后端；分配卡片照旧保留） */}
                {newBackend ? (
                  <div className="panel-body">
                    <AccountCashPanel
                      account={detail ?? selected}
                      onChanged={() => void refreshAfterAccountAction()}
                    />
                  </div>
                ) : null}

                {/* 阶段一「授权」区：仅实盘币圈账户（仅新后端） */}
                {newBackend && accountOptions && detail
                  ? accountModeOf(detail) === 'LIVE' &&
                    accountCategoryOf(detail) === 'CRYPTO' && (
                      <div className="panel-body">
                        <AccountAuthorizationPanel
                          account={detail}
                          options={accountOptions}
                          onChanged={() => void refreshAfterAccountAction()}
                        />
                      </div>
                    )
                  : null}

                {/* 阶段二「关联交易」区块（任务 I.4 / 需求 §4.5）：交易管理后端就绪才渲染，
                    旧后端整块不出现（面板内部自探测，options 404 / 405 时返回 null）。 */}
                {selected ? (
                  <div className="panel-body">
                    <AccountTradesPanel
                      accountPublicId={selected.publicId}
                      refreshToken={positionsToken}
                    />
                  </div>
                ) : null}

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
                            {/* 实盘账户不能下模拟单：禁用模拟选项并锁定实盘 */}
                            <option value="PAPER" disabled={liveAccount}>
                              {enumLabel(EXEC_ENV_LABELS, 'PAPER', lang)}
                            </option>
                            <option value="LIVE">{enumLabel(EXEC_ENV_LABELS, 'LIVE', lang)}</option>
                          </select>
                          {liveAccount ? (
                            <p className="small muted" style={{ margin: '4px 0 0' }}>
                              {t('accounts_order_live_locked')}
                            </p>
                          ) : null}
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
                                {/* 实盘账户：只列账户绑定交易所的连接；模拟/旧账户：全部 ACTIVE 连接 */}
                                {accountConnections.map((c) => (
                                  <option key={c.publicId} value={c.publicId}>
                                    {(c.label || c.venue) + ` · ${c.network}`}
                                  </option>
                                ))}
                              </select>
                              {liveAccount && detail?.venue ? (
                                <p className="small muted" style={{ margin: '4px 0 0' }}>
                                  {t('accounts_order_connection_bound')} · {detail.venue}
                                </p>
                              ) : null}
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
                    {marginForm ? (
                      <>
                        <div className="field">
                          <label htmlFor="paper-direction">{t('paper_order_direction')}</label>
                          <select
                            id="paper-direction"
                            className="select"
                            value={orderForm.action}
                            data-testid="paper-direction"
                            onChange={(e) =>
                              setOrderForm((f) => ({
                                ...f,
                                action: e.target.value as OrderAction,
                              }))
                            }
                          >
                            <option value="OPEN_LONG">{t('paper_order_action_long')}</option>
                            <option value="OPEN_SHORT">{t('paper_order_action_short')}</option>
                          </select>
                        </div>
                        <div className="field">
                          <label htmlFor="paper-leverage">{t('paper_order_leverage')}</label>
                          <select
                            id="paper-leverage"
                            className="select"
                            value={orderForm.leverage}
                            data-testid="paper-leverage"
                            onChange={(e) =>
                              setOrderForm((f) => ({
                                ...f,
                                leverage: Number(e.target.value) || DEFAULT_LEVERAGE,
                              }))
                            }
                          >
                            {LEVERAGE_OPTIONS.map((lev) => (
                              <option key={lev} value={lev}>
                                {t('paper_order_leverage_option').replace('{value}', String(lev))}
                              </option>
                            ))}
                          </select>
                        </div>
                      </>
                    ) : (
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
                    )}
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
                    {marginForm ? (
                      <div className="field field-span-2">
                        <p className="small muted" style={{ margin: 0 }}>
                          {t('paper_order_margin_estimate')}
                          <span
                            className="mono"
                            style={{ marginLeft: 8 }}
                            data-testid="paper-margin-estimate"
                          >
                            {marginEstimate != null
                              ? `${formatAmount(marginEstimate) ?? '—'}${detail?.currency ? ` ${detail.currency}` : ''}`
                              : '—'}
                          </span>
                        </p>
                        <p className="small muted" style={{ margin: '4px 0 0' }}>
                          {t('paper_order_margin_hint')}
                        </p>
                      </div>
                    ) : null}
                    <div className="field field-span-2">
                      {/* 冻结说明（R2：提示不拦截，减仓/平仓照常提交，开仓由后端拒绝并给出原因）；授权未生效仍禁用 */}
                      {frozenAccount ? <p className="small muted">{t('accounts_order_frozen_hint')}</p> : null}
                      {authBlocked ? <p className="field-error">{t('accounts_order_auth_required')}</p> : null}
                      {orderError ? <p className="field-error">{orderError}</p> : null}
                      <button
                        type="submit"
                        className="btn btn-primary"
                        disabled={pending || authBlocked}
                        data-testid="paper-order-submit"
                      >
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
                              <td data-label="方向" data-testid="paper-order-direction">
                                {o.direction && o.positionEffect
                                  ? enumLabel(
                                      ORDER_DIRECTION_LABELS,
                                      `${o.direction}:${o.positionEffect}`,
                                      lang,
                                    )
                                  : enumLabel(SIDE_LABELS, o.side, lang)}
                              </td>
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

        {/* 阶段一三步新建（新后端）：选类别 → 选模式 → 填信息；旧后端降级为原简单表单 */}
        {showCreate && newBackend && accountOptions ? (
          <AccountCreateModal
            options={accountOptions}
            defaultAssetClass={filterAc}
            onClose={() => setShowCreate(false)}
            onCreated={(account) => {
              setShowCreate(false);
              void onAccountCreatedV2(account);
            }}
          />
        ) : null}
        {showCreate && !newBackend ? (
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

        {/* 冻结 / 解冻弹窗（阶段一，仅新后端）：结果提示说明撤单数与在途挂单 */}
        {freezeDialog && detail ? (
          <AccountFreezeDialog
            action={freezeDialog}
            account={detail}
            onClose={() => setFreezeDialog(null)}
            onDone={(message) => {
              setFreezeDialog(null);
              setNotice(message);
              void refreshAfterAccountAction();
            }}
          />
        ) : null}
      </div>
    </AppShell>
  );
}
