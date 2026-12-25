import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import {
  ACCOUNT_AUTH_STATUS_LABELS,
  ACCOUNT_CATEGORY_LABELS,
  ACCOUNT_STATUS_LABELS,
  enumLabel,
  EXEC_ENV_LABELS,
  STRATEGY_STATUS_LABELS,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { fetchAllocations } from '../../allocation/api';
import { accountModeOf, accountStatusOf } from '../../accounts/accountFilters';
import { fetchInstruments } from '../../markets/api';
import type { Instrument } from '../../markets/types';
import type { AccountSummary } from '../../paper/types';
import type { StrategySummary } from '../../strategies/types';
import {
  createTradeTask,
  fetchRealExecutionEligibility,
  patchTradeTask,
} from '../api';
import { fetchConnections } from '../../exchange/api';
import type { Connection } from '../../exchange/types';
import {
  executionConnectionRejectLabel,
  filterExecutionConnections,
  isUsableExecutionConnection,
} from '../executionFormat';
import { defaultTradeName, fillTemplate, intervalWithTier } from '../tradeFormat';
import {
  hasTemplateTimeframeName,
  htfIntervalFor,
  usesAutoHtf,
} from '../tradeTimeframe';
import { TRADE_INTERVALS } from '../tradeFilters';
import { RealEligibilityPanel } from './RealEligibilityPanel';
import type {
  CreateTradeTaskBody,
  PatchTradeTaskBody,
  RealExecutionEligibility,
  TradeExecutionChannel,
  TradeOptions,
  TradeTaskView,
} from '../types';
import '../trades.css';

type Props = {
  options: TradeOptions;
  accounts: AccountSummary[];
  strategies: StrategySummary[];
  /** 编辑时传入现有交易；null / undefined = 新建。 */
  task?: TradeTaskView | null;
  /** 深链 /trades?new=1&accountPublicId=… 预选账户。 */
  defaultAccountPublicId?: string;
  /** 回测结果深链：预填策略 / 标的 / 周期 / 金额（用户仍需选择账户）。 */
  defaultStrategyPublicId?: string;
  defaultInstrumentId?: string;
  defaultInterval?: string;
  defaultAmount?: string;
  onClose: () => void;
  /** created=true 表示新建（提示「已创建，默认未开启」）。 */
  onSaved: (view: TradeTaskView, created: boolean) => void;
};

const AMOUNT_RE = /^\d+(\.\d{1,8})?$/;

function normalizedDecimal(raw: string): string | null {
  const trimmed = raw.trim();
  if (!AMOUNT_RE.test(trimmed)) return null;
  return trimmed;
}

function sameDecimal(a: string | null | undefined, b: string | null | undefined): boolean {
  const na = Number(a ?? NaN);
  const nb = Number(b ?? NaN);
  if (Number.isNaN(na) || Number.isNaN(nb)) return (a ?? '') === (b ?? '');
  return na === nb;
}

/** ISO 时间 → datetime-local 输入值（本地时区，分钟精度）。 */
function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** datetime-local 输入值 → ISO；空值返回 null。 */
function toIso(value: string): string | null {
  if (!value.trim()) return null;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

/**
 * 新建 / 编辑交易（需求 §5.3 / §5.6）：
 * - 选中账户后顶部显示只读账户信息卡（含可用 = 未分配金额）；
 * - 冻结 / 授权失效账户置灰；平台内置策略置灰并提示先复制；
 * - 金额默认带出账户未分配金额；表单写明 Q-6 资金桶规则；
 * - 编辑：开启中时账户 / 策略 / 标的 / 周期置灰（先关闭再改），PATCH 只发改动字段。
 */
export function TradeCreateModal({
  options,
  accounts,
  strategies,
  task = null,
  defaultAccountPublicId,
  defaultStrategyPublicId,
  defaultInstrumentId,
  defaultInterval,
  defaultAmount,
  onClose,
  onSaved,
}: Props) {
  const { lang, t } = useI18n();
  const editing = task != null;
  const lockedCore = editing && task.enabled;

  const [accountId, setAccountId] = useState(
    task?.accountPublicId ?? defaultAccountPublicId ?? '',
  );
  const [strategyId, setStrategyId] = useState(
    task?.strategyPublicId ?? defaultStrategyPublicId ?? '',
  );
  const [interval, setInterval] = useState(
    task?.interval ?? (defaultInterval || '1d'),
  );
  const [amount, setAmount] = useState(task?.amount ?? defaultAmount ?? '');
  const [executionMode, setExecutionMode] = useState<string>(task?.executionMode ?? 'AUTO');
  // 执行通道：默认影子；仅显式选择 REAL 才真实执行。
  const [executionChannel, setExecutionChannel] = useState<TradeExecutionChannel>(
    task?.executionChannel === 'REAL' ? 'REAL' : 'SHADOW',
  );
  const [executionConnectionId, setExecutionConnectionId] = useState(
    task?.executionConnection?.publicId ?? '',
  );
  const [connections, setConnections] = useState<Connection[]>([]);
  const [connectionsLoading, setConnectionsLoading] = useState(false);
  const [connectionsError, setConnectionsError] = useState(false);
  const [eligibility, setEligibility] = useState<RealExecutionEligibility | null>(null);
  const [eligibilityLoading, setEligibilityLoading] = useState(false);
  const [eligibilityError, setEligibilityError] = useState(false);
  const [riskPct, setRiskPct] = useState(task?.riskPct ?? '');
  const [maxNotional, setMaxNotional] = useState(task?.maxNotionalPerOrder ?? '');
  const [maxPerDay, setMaxPerDay] = useState(
    task?.maxAutoOrdersPerDay != null ? String(task.maxAutoOrdersPerDay) : '',
  );
  const [notes, setNotes] = useState(task?.notes ?? '');
  const [scheduledStart, setScheduledStart] = useState(toLocalInput(task?.scheduledStartAt));
  const [expiresAtInput, setExpiresAtInput] = useState(toLocalInput(task?.expiresAt));
  const [name, setName] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  // 账户信息卡：余额来自账户列表，可用（未分配）来自资金桶接口（取不到留空）
  const [unallocated, setUnallocated] = useState<string | null>(null);
  const [unallocatedFailed, setUnallocatedFailed] = useState(false);

  // 标的搜索（与 PaperSubscriptions 同一交互：300ms 防抖 + 下拉选择）
  const [searchQ, setSearchQ] = useState(
    task?.instrumentId ?? defaultInstrumentId ?? '',
  );
  const [instrumentId, setInstrumentId] = useState(
    task?.instrumentId ?? defaultInstrumentId ?? '',
  );
  const [instrumentLabel, setInstrumentLabel] = useState(defaultInstrumentId ?? '');
  const [instHits, setInstHits] = useState<Instrument[]>([]);
  const [instLoading, setInstLoading] = useState(false);

  const selectedAccount = useMemo(
    () => accounts.find((a) => a.publicId === accountId) ?? null,
    [accounts, accountId],
  );
  const accountAssetClass = selectedAccount?.assetClass ?? null;
  const accountMode = selectedAccount ? accountModeOf(selectedAccount) : 'PAPER';
  const accountFrozen = selectedAccount ? accountStatusOf(selectedAccount) === 'FROZEN' : false;

  // 该账户市场下可用的策略：我的策略 + 状态 ACTIVE + 转译成功；平台内置 / 其余置灰
  const strategiesForMarket = useMemo(
    () => strategies.filter((s) => s.assetClass === (accountAssetClass ?? s.assetClass)),
    [strategies, accountAssetClass],
  );
  const eligibleStrategies = useMemo(
    () =>
      strategiesForMarket.filter(
        (s) =>
          s.isPlatform !== true &&
          s.status === 'ACTIVE' &&
          s.latestVersion?.transpileStatus === 'OK',
      ),
    [strategiesForMarket],
  );
  const selectedStrategy = useMemo(
    () => strategiesForMarket.find((s) => s.publicId === strategyId) ?? null,
    [strategiesForMarket, strategyId],
  );
  const autoHtf =
    selectedStrategy && usesAutoHtf(selectedStrategy.name)
      ? htfIntervalFor(interval)
      : null;

  const intervals = useMemo(
    () => (options.intervals.length > 0 ? options.intervals : [...TRADE_INTERVALS]),
    [options.intervals],
  );

  // —— 账户可用金额（未分配）——
  useEffect(() => {
    if (!accountId) {
      setUnallocated(null);
      setUnallocatedFailed(false);
      return;
    }
    let cancelled = false;
    setUnallocatedFailed(false);
    fetchAllocations(accountId)
      .then((data) => {
        if (!cancelled) setUnallocated(data.unallocated ?? null);
      })
      .catch(() => {
        if (!cancelled) {
          setUnallocated(null);
          setUnallocatedFailed(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [accountId]);

  // —— 金额默认带出账户未分配金额（新建；取不到留空；换账户后若为空重新带出）——
  const lastDefaultedAccountRef = useRef<string>('');
  useEffect(() => {
    if (editing) return;
    if (!accountId || unallocated == null || unallocated === '') return;
    if (lastDefaultedAccountRef.current === accountId) return;
    lastDefaultedAccountRef.current = accountId;
    setAmount((prev) => (prev.trim() ? prev : unallocated));
  }, [accountId, unallocated, editing]);

  // —— 真实执行：可用连接列表（仅 DEEPCOIN + MAINNET + ACTIVE）——
  useEffect(() => {
    if (executionChannel !== 'REAL') return;
    let cancelled = false;
    setConnectionsLoading(true);
    setConnectionsError(false);
    fetchConnections()
      .then((items) => {
        if (!cancelled) setConnections(items);
      })
      .catch(() => {
        if (!cancelled) {
          setConnections([]);
          setConnectionsError(true);
        }
      })
      .finally(() => {
        if (!cancelled) setConnectionsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [executionChannel]);

  const usableConnections = useMemo(
    () => filterExecutionConnections(connections),
    [connections],
  );
  const unavailableDeepcoinConnections = useMemo(
    () =>
      connections.filter(
        (conn) => conn.venue === 'DEEPCOIN' && !isUsableExecutionConnection(conn),
      ),
    [connections],
  );

  // —— 真实执行资格：新建用账户 + 标的（+ 连接），编辑用 tradeTaskPublicId ——
  const editTradeId = task?.publicId ?? '';
  useEffect(() => {
    if (executionChannel !== 'REAL') {
      setEligibility(null);
      setEligibilityLoading(false);
      setEligibilityError(false);
      return;
    }
    if (editing && editTradeId) {
      // 编辑按已保存的交易路由检查
    } else if (!accountId || !instrumentId.trim()) {
      setEligibility(null);
      setEligibilityLoading(false);
      setEligibilityError(false);
      return;
    }
    let cancelled = false;
    setEligibilityLoading(true);
    setEligibilityError(false);
    const query =
      editing && editTradeId
        ? { tradeTaskPublicId: editTradeId }
        : {
            accountPublicId: accountId,
            instrumentId: instrumentId.trim(),
            ...(executionConnectionId ? { connectionPublicId: executionConnectionId } : {}),
          };
    fetchRealExecutionEligibility(query)
      .then((res) => {
        if (!cancelled) setEligibility(res);
      })
      .catch(() => {
        if (!cancelled) {
          setEligibility(null);
          setEligibilityError(true);
        }
      })
      .finally(() => {
        if (!cancelled) setEligibilityLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [executionChannel, editing, editTradeId, accountId, instrumentId, executionConnectionId]);

  // —— 标的搜索 ——
  useEffect(() => {
    if (!accountAssetClass) {
      setInstHits([]);
      return;
    }
    const q = searchQ.trim();
    if (
      instrumentId &&
      instrumentLabel &&
      (q === instrumentId || instrumentLabel.startsWith(q) || q === instrumentLabel.split(' · ')[0])
    ) {
      setInstHits([]);
      return;
    }
    if (!q) {
      setInstHits([]);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      setInstLoading(true);
      fetchInstruments({ assetClass: accountAssetClass, q, page: 0, size: 20 })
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
  }, [searchQ, instrumentId, instrumentLabel, accountAssetClass]);

  const pickInstrument = useCallback((inst: Instrument) => {
    setInstHits([]);
    setInstrumentId(inst.instrumentId);
    setInstrumentLabel(`${inst.symbol} · ${inst.name}`);
    setSearchQ(inst.symbol);
  }, []);

  function validate(): string {
    if (!accountId) return t('trades_required_account');
    if (!strategyId) return t('trades_required_strategy');
    if (!instrumentId.trim()) return t('trades_instrument_required');
    if (!interval) return t('trades_required_interval');
    const raw = amount.trim();
    if (!raw) return t('trades_amount_required');
    if (!AMOUNT_RE.test(raw) || Number(raw) <= 0) return t('trades_amount_invalid');
    if (executionChannel === 'REAL' && !executionConnectionId) {
      return t('trades_required_connection');
    }
    const startIso = toIso(scheduledStart);
    const expiresIso = toIso(expiresAtInput);
    if (startIso && expiresIso && new Date(expiresIso) <= new Date(startIso)) {
      return t('trades_schedule_invalid_order');
    }
    if (expiresIso && new Date(expiresIso) <= new Date()) {
      return t('trades_schedule_expires_past');
    }
    return '';
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const invalid = validate();
    if (invalid) {
      setError(invalid);
      return;
    }
    if (name.trim().length > 64) {
      setError(t('trades_name_too_long'));
      return;
    }
    setError('');
    setPending(true);
    try {
      const trimmedNotes = notes.trim();
      const trimmedName = name.trim();
      const amountValue = normalizedDecimal(amount) ?? amount.trim();
      if (editing && task) {
        // PATCH 只发改动的字段（后端用 Map 区分「未出现」与「显式 null」）
        const patch: PatchTradeTaskBody = {};
        if (!lockedCore) {
          if (accountId !== task.accountPublicId) patch.accountPublicId = accountId;
          if (strategyId !== task.strategyPublicId) patch.strategyPublicId = strategyId;
          if (instrumentId !== task.instrumentId) patch.instrumentId = instrumentId;
          if (interval !== task.interval) patch.interval = interval;
        }
        if (!sameDecimal(amountValue, task.amount)) patch.amount = amountValue;
        if (executionMode !== task.executionMode) patch.executionMode = executionMode;
        const taskChannel: TradeExecutionChannel =
          task.executionChannel === 'REAL' ? 'REAL' : 'SHADOW';
        const prevConnectionId = task.executionConnection?.publicId ?? null;
        if (executionChannel !== taskChannel) patch.executionChannel = executionChannel;
        if (executionChannel === 'REAL') {
          if (
            executionConnectionId !== prevConnectionId ||
            executionChannel !== taskChannel
          ) {
            patch.executionConnectionPublicId = executionConnectionId;
          }
        } else if (taskChannel === 'REAL' || prevConnectionId) {
          patch.executionConnectionPublicId = null;
        }
        if (!sameDecimal(riskPct, task.riskPct)) {
          patch.riskPct = riskPct.trim() ? normalizedDecimal(riskPct) ?? riskPct.trim() : null;
        }
        if (!sameDecimal(maxNotional, task.maxNotionalPerOrder)) {
          patch.maxNotionalPerOrder = maxNotional.trim()
            ? normalizedDecimal(maxNotional) ?? maxNotional.trim()
            : null;
        }
        const perDayRaw = maxPerDay.trim();
        const perDay = perDayRaw ? Number.parseInt(perDayRaw, 10) : null;
        if (perDay !== task.maxAutoOrdersPerDay) {
          patch.maxAutoOrdersPerDay = perDay != null && Number.isInteger(perDay) ? perDay : null;
        }
        if (trimmedName && trimmedName !== task.name) patch.name = trimmedName;
        if (trimmedNotes !== (task.notes ?? '')) patch.notes = trimmedNotes || null;
        const startIso = toIso(scheduledStart);
        if (startIso !== (task.scheduledStartAt ?? null)) patch.scheduledStartAt = startIso;
        const expiresIso = toIso(expiresAtInput);
        if (expiresIso !== (task.expiresAt ?? null)) patch.expiresAt = expiresIso;
        if (Object.keys(patch).length === 0) {
          onClose();
          return;
        }
        const view = await patchTradeTask(task.publicId, patch);
        onSaved(view, false);
      } else {
        const body: CreateTradeTaskBody = {
          accountPublicId: accountId,
          strategyPublicId: strategyId,
          instrumentId: instrumentId.trim(),
          interval,
          amount: amountValue,
          executionMode,
          executionChannel,
          executionConnectionPublicId:
            executionChannel === 'REAL' ? executionConnectionId : null,
        };
        if (riskPct.trim()) body.riskPct = normalizedDecimal(riskPct) ?? riskPct.trim();
        if (maxNotional.trim()) {
          body.maxNotionalPerOrder = normalizedDecimal(maxNotional) ?? maxNotional.trim();
        }
        const perDayRaw = maxPerDay.trim();
        if (perDayRaw) {
          const perDay = Number.parseInt(perDayRaw, 10);
          if (Number.isInteger(perDay)) body.maxAutoOrdersPerDay = perDay;
        }
        if (trimmedName) body.name = trimmedName;
        if (trimmedNotes) body.notes = trimmedNotes;
        const startIso = toIso(scheduledStart);
        if (startIso) body.scheduledStartAt = startIso;
        const expiresIso = toIso(expiresAtInput);
        if (expiresIso) body.expiresAt = expiresIso;
        const view = await createTradeTask(body);
        onSaved(view, true);
      }
    } catch (err) {
      setError(err instanceof ApiError ? apiErrorText(err, lang) : t('trades_save_failed'));
    } finally {
      setPending(false);
    }
  }

  const accountCard = selectedAccount ? (
    <div className="trade-account-card" data-testid="trade-account-card">
      <strong className="small">{t('trades_account_card_title')}</strong>
      <dl className="trade-account-card-grid">
        <div>
          <dt>{t('trades_account_card_category')}</dt>
          <dd>
            {enumLabel(ACCOUNT_CATEGORY_LABELS, selectedAccount.category ?? 'OWN', lang)}
          </dd>
        </div>
        <div>
          <dt>{t('trades_account_card_mode')}</dt>
          <dd>{enumLabel(EXEC_ENV_LABELS, accountMode === 'LIVE' ? 'LIVE' : 'PAPER', lang)}</dd>
        </div>
        <div>
          <dt>{t('trades_account_card_currency')}</dt>
          <dd>{selectedAccount.currency}</dd>
        </div>
        <div>
          <dt>{t('trades_account_card_balance')}</dt>
          <dd>{selectedAccount.cash}</dd>
        </div>
        <div>
          <dt>{t('trades_account_card_available')}</dt>
          <dd data-testid="trade-account-unallocated">
            {unallocated != null ? unallocated : '—'}
          </dd>
        </div>
        <div>
          <dt>{t('trades_account_card_status')}</dt>
          <dd>
            {enumLabel(ACCOUNT_STATUS_LABELS, accountFrozen ? 'FROZEN' : 'ACTIVE', lang)}
          </dd>
        </div>
        {accountMode === 'LIVE' && selectedAccount.authStatus ? (
          <div>
            <dt>{t('trades_account_card_auth')}</dt>
            <dd>
              {enumLabel(ACCOUNT_AUTH_STATUS_LABELS, selectedAccount.authStatus, lang)}
            </dd>
          </div>
        ) : null}
      </dl>
      {unallocatedFailed ? (
        <span className="small muted">{t('trades_account_info_failed')}</span>
      ) : null}
    </div>
  ) : null;

  return (
    <div className="modal-backdrop is-open" role="presentation" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-labelledby="trade-form-title"
        onClick={(e) => e.stopPropagation()}
        style={{ width: 'min(680px, 100%)' }}
      >
        <h2 id="trade-form-title">
          {editing ? t('trades_edit_title') : t('trades_create_title')}
        </h2>
        {editing && task ? <p className="small muted">{task.name || task.publicId.slice(0, 8)}</p> : null}
        {lockedCore ? <p className="small muted">{t('trades_locked_fields_note')}</p> : null}
        <form className="form-grid" onSubmit={(e) => void onSubmit(e)}>
          {accountCard}
          <div className="field field-span-2">
            <label htmlFor="trade-account">{t('trades_field_account')}</label>
            <select
              id="trade-account"
              className="select"
              value={accountId}
              disabled={lockedCore}
              onChange={(e) => setAccountId(e.target.value)}
              required
            >
              <option value="">{t('trades_account_placeholder')}</option>
              {accounts.map((a) => {
                const mode = accountModeOf(a);
                const frozen = accountStatusOf(a) === 'FROZEN';
                const authBad =
                  mode === 'LIVE' && a.authStatus != null && a.authStatus === 'INVALID';
                const disabled = frozen || authBad;
                const reason = frozen
                  ? t('trades_account_frozen_disabled')
                  : authBad
                    ? t('trades_account_auth_invalid_disabled')
                    : '';
                return (
                  <option key={a.publicId} value={a.publicId} disabled={disabled}>
                    {a.name?.trim() || a.publicId.slice(0, 8)}
                    {` · ${enumLabel(EXEC_ENV_LABELS, mode === 'LIVE' ? 'LIVE' : 'PAPER', lang)}`}
                    {reason ? ` · ${reason}` : ''}
                  </option>
                );
              })}
            </select>
          </div>
          <div className="field field-span-2">
            <label htmlFor="trade-strategy">{t('trades_filter_strategy')}</label>
            <select
              id="trade-strategy"
              className="select"
              value={strategyId}
              disabled={lockedCore}
              onChange={(e) => setStrategyId(e.target.value)}
              required
            >
              <option value="">{t('trades_strategy_placeholder')}</option>
              {strategiesForMarket.map((s) => {
                const eligible =
                  s.isPlatform !== true &&
                  s.status === 'ACTIVE' &&
                  s.latestVersion?.transpileStatus === 'OK';
                const suffix = s.isPlatform
                  ? ` · ${t('trades_strategy_platform_disabled')}`
                  : eligible
                    ? ` · ${enumLabel(STRATEGY_STATUS_LABELS, s.status, lang)}`
                    : '';
                return (
                  <option key={s.publicId} value={s.publicId} disabled={!eligible}>
                    {s.name}
                    {suffix}
                  </option>
                );
              })}
            </select>
            {selectedStrategy && hasTemplateTimeframeName(selectedStrategy.name) ? (
              <p className="small muted trade-template-note" style={{ margin: '4px 0 0' }}>
                {t('trades_template_name_note')}
              </p>
            ) : null}
            {accountId && eligibleStrategies.length === 0 ? (
              <p className="small muted" style={{ margin: '4px 0 0' }}>
                {t('trades_strategy_none_hint')}
              </p>
            ) : null}
          </div>
          <div className="field field-span-2">
            <label htmlFor="trade-inst-search">{t('trades_filter_instrument')}</label>
            <div className="autocomplete">
              <input
                id="trade-inst-search"
                className="input"
                value={searchQ}
                autoComplete="off"
                disabled={lockedCore}
                onChange={(e) => {
                  setSearchQ(e.target.value);
                  setInstrumentId('');
                  setInstrumentLabel('');
                }}
                placeholder={t('trades_instrument_search_placeholder')}
              />
              {instLoading ? (
                <p className="small muted">{t('trades_instrument_searching')}</p>
              ) : null}
              {!instLoading && instHits.length > 0 ? (
                <div className="autocomplete-menu" role="listbox">
                  {instHits.map((inst) => (
                    <button
                      key={inst.instrumentId}
                      type="button"
                      role="option"
                      className="autocomplete-option"
                      onClick={() => pickInstrument(inst)}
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
                {t('trades_instrument_selected')}{' '}
                <span className="mono">{instrumentLabel || instrumentId}</span>
              </p>
            ) : null}
          </div>
          <div className="field">
            <label htmlFor="trade-interval">{t('trades_field_interval')}</label>
            <select
              id="trade-interval"
              className="select"
              value={interval}
              disabled={lockedCore}
              onChange={(e) => setInterval(e.target.value)}
              required
            >
              {intervals.map((iv) => (
                <option key={iv} value={iv}>
                  {intervalWithTier(iv, lang)}
                </option>
              ))}
            </select>
            {autoHtf ? (
              <p
                className="small muted trade-htf-hint"
                style={{ margin: '4px 0 0' }}
                data-testid="trade-htf-hint"
              >
                {fillTemplate(t('trades_htf_auto'), {
                  execution: interval,
                  htf: autoHtf,
                })}
              </p>
            ) : null}
          </div>
          <div className="field">
            <label htmlFor="trade-amount">{t('trades_field_amount')}</label>
            <input
              id="trade-amount"
              className="input mono"
              value={amount}
              inputMode="decimal"
              onChange={(e) => setAmount(e.target.value)}
              required
            />
            <p className="small muted" style={{ margin: '4px 0 0' }}>
              {t('trades_amount_bucket_note')}
            </p>
          </div>
          <div className="field field-span-2">
            <label htmlFor="trade-exec-mode">{t('trades_field_execution')}</label>
            <select
              id="trade-exec-mode"
              className="select"
              value={executionMode}
              onChange={(e) => setExecutionMode(e.target.value)}
            >
              <option value="AUTO">{t('trades_execution_auto')}</option>
              <option value="MANUAL">{t('trades_execution_manual')}</option>
            </select>
          </div>
          <fieldset className="field field-span-2 trade-channel-field">
            <legend>{t('trades_field_execution_channel')}</legend>
            <label className="check-label">
              <input
                type="radio"
                name="trade-execution-channel"
                value="SHADOW"
                checked={executionChannel === 'SHADOW'}
                disabled={lockedCore}
                onChange={() => setExecutionChannel('SHADOW')}
                data-testid="trade-channel-shadow"
              />
              {t('trades_channel_shadow_option')}
            </label>
            <p className="small muted" style={{ margin: '2px 0 6px' }}>
              {t('trades_channel_shadow_desc')}
            </p>
            <label className="check-label">
              <input
                type="radio"
                name="trade-execution-channel"
                value="REAL"
                checked={executionChannel === 'REAL'}
                disabled={lockedCore}
                onChange={() => setExecutionChannel('REAL')}
                data-testid="trade-channel-real"
              />
              {t('trades_channel_real_option')}
            </label>
            <p className="small muted" style={{ margin: '2px 0 0' }}>
              {t('trades_channel_real_desc')}
            </p>
          </fieldset>
          {executionChannel === 'REAL' ? (
            <div className="field field-span-2 trade-channel-real" data-testid="trade-real-panel">
              <label htmlFor="trade-execution-connection">{t('trades_real_connection_label')}</label>
              {connectionsLoading ? (
                <p className="small muted">{t('trades_real_connection_loading')}</p>
              ) : null}
              {connectionsError ? (
                <p className="small field-error" role="alert">
                  {t('trades_real_connection_failed')}
                </p>
              ) : null}
              <select
                id="trade-execution-connection"
                className="select"
                value={executionConnectionId}
                disabled={lockedCore}
                onChange={(e) => setExecutionConnectionId(e.target.value)}
              >
                <option value="">{t('trades_real_connection_placeholder')}</option>
                {usableConnections.map((conn) => (
                  <option key={conn.publicId} value={conn.publicId}>
                    {conn.label?.trim() || conn.publicId}
                    {` · ${conn.network}`}
                  </option>
                ))}
              </select>
              {!connectionsLoading && !connectionsError && usableConnections.length === 0 ? (
                <p className="small muted" data-testid="trade-real-no-connection">
                  {t('trades_real_connection_none')}
                </p>
              ) : null}
              {unavailableDeepcoinConnections.length > 0 ? (
                <div className="small muted" data-testid="trade-real-unavailable-connections">
                  <div>{t('trades_real_unavailable_connections')}</div>
                  <ul>
                    {unavailableDeepcoinConnections.map((conn) => (
                      <li key={conn.publicId}>
                        {conn.label?.trim() || conn.publicId}
                        {` · ${executionConnectionRejectLabel(conn, lang) ?? ''}`}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
              <RealEligibilityPanel
                eligibility={eligibility}
                loading={eligibilityLoading}
                error={eligibilityError}
                savedRouteNote={editing}
              />
            </div>
          ) : null}
          <details className="paper-collapsible field-span-2" style={{ marginTop: 4 }}>
            <summary>{t('trades_advanced')}</summary>
            <div className="form-grid" style={{ marginTop: 8 }}>
              <div className="field">
                <label htmlFor="trade-risk-pct">{t('trades_field_risk_pct')}</label>
                <input
                  id="trade-risk-pct"
                  className="input mono"
                  value={riskPct}
                  inputMode="decimal"
                  onChange={(e) => setRiskPct(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="trade-max-notional">{t('trades_field_max_notional')}</label>
                <input
                  id="trade-max-notional"
                  className="input mono"
                  value={maxNotional}
                  inputMode="decimal"
                  onChange={(e) => setMaxNotional(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="trade-max-per-day">{t('trades_field_max_orders_per_day')}</label>
                <input
                  id="trade-max-per-day"
                  className="input mono"
                  value={maxPerDay}
                  inputMode="numeric"
                  placeholder={String(options.defaultMaxAutoOrdersPerDay || 3)}
                  onChange={(e) => setMaxPerDay(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="trade-scheduled-start">{t('trades_field_scheduled_start')}</label>
                <input
                  id="trade-scheduled-start"
                  className="input"
                  type="datetime-local"
                  value={scheduledStart}
                  onChange={(e) => setScheduledStart(e.target.value)}
                />
                <span className="small muted">{t('trades_field_scheduled_start_hint')}</span>
              </div>
              <div className="field">
                <label htmlFor="trade-expires-at">{t('trades_field_expires_at')}</label>
                <input
                  id="trade-expires-at"
                  className="input"
                  type="datetime-local"
                  value={expiresAtInput}
                  onChange={(e) => setExpiresAtInput(e.target.value)}
                />
                <span className="small muted">{t('trades_field_expires_at_hint')}</span>
              </div>
              <div className="field field-span-2">
                <label htmlFor="trade-notes">{t('trades_field_notes')}</label>
                <input
                  id="trade-notes"
                  className="input"
                  value={notes}
                  maxLength={500}
                  placeholder={t('trades_notes_placeholder')}
                  onChange={(e) => setNotes(e.target.value)}
                />
              </div>
            </div>
          </details>
          <div className="field field-span-2">
            <label htmlFor="trade-name">{t('trades_field_name')}</label>
            <input
              id="trade-name"
              className="input"
              value={name}
              maxLength={64}
              placeholder={
                editing
                  ? task?.name ?? t('trades_name_placeholder')
                  : defaultTradeName(
                      strategies.find((s) => s.publicId === strategyId)?.name,
                      instrumentLabel || instrumentId,
                      interval,
                    ) || t('trades_name_placeholder')
              }
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          {error ? (
            <p className="field-error field-span-2" role="alert">
              {error}
            </p>
          ) : null}
          <div className="field field-span-2 modal-actions" style={{ marginTop: 8 }}>
            <button type="button" className="btn" onClick={onClose} disabled={pending}>
              {t('cancel')}
            </button>
            <button type="submit" className="btn btn-primary" disabled={pending}>
              {pending
                ? t('trades_submitting')
                : editing
                  ? t('trades_submit_save')
                  : t('trades_submit_create')}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
