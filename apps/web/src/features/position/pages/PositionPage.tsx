import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { apiErrorText } from '../../../shared/http/errors';
import {
  AUTO_EXEC_MODE_LABELS,
  enumLabel,
  PLAN_STATUS_LABELS,
  RISK_CHECK_LABELS,
  RISK_LEVEL_LABELS,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { LivePositionsPanel } from '../../paper/components/LivePositionsPanel';
import { fetchAccount, fetchAccounts, updateAccountRisk } from '../../paper/api';
import { pickAccountPublicId } from '../../paper/positionMath';
import type { AccountRisk, AccountSummary } from '../../paper/types';
import { AppShell } from '../../shell/AppShell';
import {
  approvePlan,
  autoExecutePlan,
  calculatePosition,
  deletePlan,
  executePlan,
  fetchAllocation,
  fetchExecutionMode,
  fetchPlans,
  fetchShadowOrders,
  precheck,
  rejectPlan,
  savePlan,
  updateExecutionMode,
} from '../api';
import type {
  Allocation,
  CalculationResult,
  ExecutionModeKind,
  Plan,
  Period,
  RiskLevel,
  ShadowOrderList,
  Side,
  StopMode,
} from '../types';
import { ShadowOrdersPanel, type ShadowFilter } from '../components/ShadowOrdersPanel';
import { loadTradeOptions } from '../../trades/api';

const PERIODS: { value: Period; label: string }[] = [
  { value: 'SCALP', label: '剥头皮（1m/5m）' },
  { value: 'INTRADAY', label: '短线（15m/1h）' },
  { value: 'SWING', label: '波段（4h/1d）' },
  { value: 'POSITION', label: '长线（1w+）' },
];

const LEVELS: { value: RiskLevel; label: string }[] = [
  { value: 'LOW', label: '低风险' },
  { value: 'MEDIUM', label: '中风险' },
  { value: 'HIGH', label: '高风险' },
];

/** 账户限额表单：三个金额字段留空 = 不限制（后端收到空串清成 NULL）；每分钟笔数必填 1–1000。 */
type RiskFormState = {
  maxOrderValue: string;
  maxPositionValuePerInstrument: string;
  maxTotalPositionValue: string;
  maxOrdersPerMinute: string;
};

const RISK_CLEARABLE_FIELDS: { key: 'maxOrderValue' | 'maxPositionValuePerInstrument' | 'maxTotalPositionValue'; label: string }[] = [
  { key: 'maxOrderValue', label: '单笔名义' },
  { key: 'maxPositionValuePerInstrument', label: '单标的仓位' },
  { key: 'maxTotalPositionValue', label: '总仓位' },
];

function riskFormFrom(risk: AccountRisk | null): RiskFormState {
  return {
    maxOrderValue: risk?.maxOrderValue ?? '',
    maxPositionValuePerInstrument: risk?.maxPositionValuePerInstrument ?? '',
    maxTotalPositionValue: risk?.maxTotalPositionValue ?? '',
    maxOrdersPerMinute: risk ? String(risk.maxOrdersPerMinute) : '',
  };
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 13 }}>
      <span style={{ opacity: 0.75 }}>{label}</span>
      {children}
    </label>
  );
}

const inputStyle: React.CSSProperties = {
  padding: '6px 8px',
  borderRadius: 6,
  border: '1px solid var(--border, #3a3a3a)',
  background: 'var(--surface, #1b1b1b)',
  color: 'inherit',
};

/**
 * 影子订单接线层（需求 §15.3 Q7）：负责拉数据与分页状态，展示交给纯组件 ShadowOrdersPanel。
 * 进入页面拉一次；切换过滤 / 翻页 / 点刷新时重新拉取。
 */
function ShadowOrdersSection() {
  const { lang } = useI18n();
  const [filter, setFilter] = useState<ShadowFilter>('ALL');
  const [page, setPage] = useState(0);
  const [data, setData] = useState<ShadowOrderList | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    fetchShadowOrders(filter === 'ALL' ? undefined : filter, page)
      .then((res) => {
        if (cancelled) return;
        setData(res);
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(apiErrorText(err, lang));
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [filter, page, reloadTick, lang]);

  return (
    <ShadowOrdersPanel
      data={data}
      loading={loading}
      error={error}
      filter={filter}
      page={page}
      onFilterChange={(next) => {
        setFilter(next);
        setPage(0);
      }}
      onPageChange={setPage}
      onRefresh={() => setReloadTick((tick) => tick + 1)}
    />
  );
}

export function PositionPage() {
  const { lang, t } = useI18n();
  const [accounts, setAccounts] = useState<AccountSummary[]>([]);
  const [accountId, setAccountId] = useState('');
  const [instrumentId, setInstrumentId] = useState('BINANCE:SPOT:ETHUSDT');
  const [equity, setEquity] = useState('10000');
  const [leverage, setLeverage] = useState('2');
  const [side, setSide] = useState<Side>('LONG');
  const [stopMode, setStopMode] = useState<StopMode>('ZONE');
  const [entry, setEntry] = useState('1895');
  const [stop, setStop] = useState('1872.5');
  const [zoneTop, setZoneTop] = useState('1900');
  const [zoneBottom, setZoneBottom] = useState('1880');
  const [atr, setAtr] = useState('30');
  const [target, setTarget] = useState('1960');
  const [period, setPeriod] = useState<Period>('INTRADAY');
  const [riskLevel, setRiskLevel] = useState<RiskLevel>('MEDIUM');

  const [result, setResult] = useState<CalculationResult | null>(null);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [allocation, setAllocation] = useState<Allocation | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<ExecutionModeKind>('MANUAL');
  const [modeMaxNotional, setModeMaxNotional] = useState('9000');
  const [modeMaxPerDay, setModeMaxPerDay] = useState('3');
  const [modeAck, setModeAck] = useState(false);
  const [modeSaving, setModeSaving] = useState(false);

  // Q-13 旧入口收敛：交易管理就绪后「自动执行方式」卡片只读 + 跳转；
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

  const [risk, setRisk] = useState<AccountRisk | null>(null);
  const [riskForm, setRiskForm] = useState<RiskFormState>(() =>
    riskFormFrom(null),
  );
  const [riskLoading, setRiskLoading] = useState(false);
  const [riskSaving, setRiskSaving] = useState(false);
  const [riskError, setRiskError] = useState<string | null>(null);

  // 「当前持仓」卡片的刷新令牌：计划执行成功后 +1，让面板进入快速轮询（需求 §16.4）。
  const [positionsToken, setPositionsToken] = useState(0);

  const [searchParams] = useSearchParams();
  const limitsCardRef = useRef<HTMLDivElement | null>(null);
  // 深链 /position?account=<publicId>（走查 X1）：URL 指定的账户优先。
  const wantedAccount = searchParams.get('account');
  const scrolledWantedRef = useRef<string | null>(null);

  // 账户加载与选中（走查 X1）：由单一 effect 拥有选中决策，消除竞态。
  // 旧实现的两个问题：loadBase 依赖 accountId（选中变化 → 重新请求），
  // 其过期响应带着 accountId='' 的旧闭包返回，把深链选中的账户覆盖回第一个；
  // 深链 effect 又用 appliedDeepLink ref 只应用一次，无法自愈。
  // 现在：请求只在 [lang, wantedAccount] 变化时发出；过期响应经 cleanup 丢弃
  // （StrictMode 双挂载的两个在途请求只留后到的那个）；选中用函数式 setState
  // 读最新值，按「URL 指定 > 当前已选 > 第一个」决策（pickAccountPublicId）。
  useEffect(() => {
    let cancelled = false;
    fetchAccounts()
      .then((list) => {
        if (cancelled) return;
        setAccounts(list);
        // accountId state 不可为 null：空列表时保持现状（?? prev）
        setAccountId((prev) => pickAccountPublicId(list.map((a) => a.publicId), wantedAccount, prev) ?? prev);
      })
      .catch((err) => {
        if (!cancelled) setError(apiErrorText(err, lang));
      });
    return () => {
      cancelled = true;
    };
  }, [lang, wantedAccount]);

  const loadPlans = useCallback(async () => {
    try {
      const list = await fetchPlans();
      setPlans(list.items);
    } catch (err) {
      setError(apiErrorText(err, lang));
    }
  }, [lang]);

  const loadAllocation = useCallback(async () => {
    if (!accountId) return;
    try {
      setAllocation(await fetchAllocation(accountId, Number(leverage) || 2));
    } catch (err) {
      setError(apiErrorText(err, lang));
    }
  }, [accountId, leverage, lang]);

  useEffect(() => {
    void loadPlans();
    void loadAllocation();
  }, [loadPlans, loadAllocation]);

  useEffect(() => {
    if (!accountId || !instrumentId) return;
    let cancelled = false;
    fetchExecutionMode(accountId, instrumentId.trim())
      .then((data) => {
        if (cancelled) return;
        setMode(data.mode);
        setModeMaxNotional(data.maxNotionalPerOrder ?? '9000');
        setModeMaxPerDay(String(data.maxAutoOrdersPerDay));
        setModeAck(data.acknowledgedRisk);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [accountId, instrumentId]);

  useEffect(() => {
    if (!accountId) return;
    let cancelled = false;
    setRiskLoading(true);
    setRiskError(null);
    fetchAccount(accountId)
      .then((detail) => {
        if (cancelled) return;
        const saved = detail.risk ?? null;
        setRisk(saved);
        setRiskForm(riskFormFrom(saved));
      })
      .catch((err) => {
        if (cancelled) return;
        setRiskError(apiErrorText(err, lang));
      })
      .finally(() => {
        if (!cancelled) setRiskLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [accountId, lang]);

  // 深链账户存在时滚动到「账户限额」卡片；选中已由上面的加载 effect 负责（走查 X1）。
  // 每个 wanted 值只滚一次，URL 参数变化时重新应用。
  useEffect(() => {
    if (!wantedAccount || accounts.length === 0) return;
    if (!accounts.some((a) => a.publicId === wantedAccount)) return;
    if (scrolledWantedRef.current === wantedAccount) return;
    scrolledWantedRef.current = wantedAccount;
    const timer = window.setTimeout(() => {
      limitsCardRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 0);
    return () => window.clearTimeout(timer);
  }, [accounts, wantedAccount]);

  const body = useMemo(() => {
    const base = {
      accountPublicId: accountId,
      instrumentId: instrumentId.trim(),
      equity: equity.trim(),
      leverage: Number(leverage) || 2,
      side,
      stopMode,
      entry: entry.trim(),
      target: target.trim() || undefined,
      period,
      riskLevel,
      atr: atr.trim() || undefined,
    };
    if (stopMode === 'PRICE') {
      return { ...base, stop: stop.trim() };
    }
    return { ...base, zoneTop: zoneTop.trim(), zoneBottom: zoneBottom.trim() };
  }, [
    accountId,
    instrumentId,
    equity,
    leverage,
    side,
    stopMode,
    entry,
    stop,
    zoneTop,
    zoneBottom,
    atr,
    target,
    period,
    riskLevel,
  ]);

  async function onCalculate() {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      setResult(await calculatePosition(body));
    } catch (err) {
      setError(apiErrorText(err, lang));
    } finally {
      setBusy(false);
    }
  }

  async function onSave() {
    setBusy(true);
    setError(null);
    try {
      const plan = await savePlan(body, '前端创建');
      setMessage(`已保存计划 ${plan.publicId.slice(0, 8)}…`);
      await loadPlans();
    } catch (err) {
      setError(apiErrorText(err, lang));
    } finally {
      setBusy(false);
    }
  }

  async function onApprove(plan: Plan) {
    setBusy(true);
    setError(null);
    try {
      await approvePlan(plan.publicId);
      await loadPlans();
    } catch (err) {
      setError(apiErrorText(err, lang));
    } finally {
      setBusy(false);
    }
  }

  async function onReject(plan: Plan) {
    setBusy(true);
    setError(null);
    try {
      await rejectPlan(plan.publicId, '前端拒绝');
      await loadPlans();
    } catch (err) {
      setError(apiErrorText(err, lang));
    } finally {
      setBusy(false);
    }
  }

  async function onSaveMode() {
    setModeSaving(true);
    setError(null);
    setMessage(null);
    try {
      const saved = await updateExecutionMode({
        accountPublicId: accountId,
        instrumentId: instrumentId.trim(),
        mode,
        maxNotionalPerOrder: modeMaxNotional.trim() || undefined,
        maxAutoOrdersPerDay: Number(modeMaxPerDay) || 3,
        acknowledgedRisk: modeAck,
      });
      setMode(saved.mode);
      setMessage(`自动执行方式已切到 ${enumLabel(AUTO_EXEC_MODE_LABELS, saved.mode, lang)}`);
    } catch (err) {
      setError(apiErrorText(err, lang));
    } finally {
      setModeSaving(false);
    }
  }

  async function onSaveRisk() {
    if (!accountId) return;
    const perMinRaw = riskForm.maxOrdersPerMinute.trim();
    const perMin = Number(perMinRaw);
    if (!perMinRaw || !Number.isInteger(perMin) || perMin < 1 || perMin > 1000) {
      setRiskError('每分钟笔数须为 1–1000 的整数');
      return;
    }
    for (const field of RISK_CLEARABLE_FIELDS) {
      const raw = riskForm[field.key].trim();
      if (raw && !(Number(raw) > 0)) {
        setRiskError(`${field.label}留空 = 不限制；填写时须为大于 0 的数值`);
        return;
      }
    }
    setRiskSaving(true);
    setRiskError(null);
    try {
      // 金额字段留空时提交空串：后端把空串清成 NULL（不限制）；传 null 反而等于「不修改」。
      const saved = await updateAccountRisk(accountId, {
        maxOrderValue: riskForm.maxOrderValue.trim() || '',
        maxPositionValuePerInstrument: riskForm.maxPositionValuePerInstrument.trim() || '',
        maxTotalPositionValue: riskForm.maxTotalPositionValue.trim() || '',
        maxOrdersPerMinute: perMin,
      });
      setRisk(saved);
      setRiskForm(riskFormFrom(saved));
      setMessage('账户限额已保存（仅对实盘 LIVE 单生效）');
    } catch (err) {
      setRiskError(apiErrorText(err, lang));
    } finally {
      setRiskSaving(false);
    }
  }

  function onResetRisk() {
    setRiskForm(riskFormFrom(risk));
    setRiskError(null);
  }

  async function onDeletePlan(plan: Plan) {
    const label = `${plan.instrumentId} · ${plan.publicId.slice(0, 8)}`;
    if (!window.confirm(`确定删除计划「${label}」？删除后不可恢复。`)) return;
    setBusy(true);
    setError(null);
    try {
      await deletePlan(plan.publicId);
      setMessage(`已删除计划 ${label}`);
      await loadPlans();
    } catch (err) {
      setError(apiErrorText(err, lang));
    } finally {
      setBusy(false);
    }
  }

  async function onAutoExecute(plan: Plan) {
    setBusy(true);
    setError(null);
    try {
      const executed = await autoExecutePlan(plan.publicId);
      setMessage(`自动执行完成，订单 ${executed.orderPublicId?.slice(0, 8) ?? '已提交'}…`);
      await loadPlans();
      await loadAllocation();
      setPositionsToken((n) => n + 1);
    } catch (err) {
      setError(apiErrorText(err, lang));
    } finally {
      setBusy(false);
    }
  }

  async function onExecute(plan: Plan) {
    setBusy(true);
    setError(null);
    try {
      const computed = JSON.parse(plan.computed) as { qty?: string };
      // 预检参数必须与计划保存的值一致（令牌绑定订单参数，执行时逐项核对）
      const parsedInput = JSON.parse(plan.input) as {
        side?: string;
        entry?: string;
        stop?: string;
        leverage?: number;
        period?: string;
      };
      const check = await precheck({
        accountPublicId: plan.accountPublicId ?? accountId,
        instrumentId: plan.instrumentId,
        side: parsedInput.side === 'LONG' ? 'LONG' : 'SHORT',
        qty: computed.qty ?? '0',
        entry: parsedInput.entry ?? '',
        stop: parsedInput.stop ?? undefined,
        leverage: parsedInput.leverage,
        period: parsedInput.period,
      });
      if (!check.allowed || !check.orderToken) {
        setError(
          `预检未通过：${check.checks
            .filter((item) => !item.pass && item.blocking)
            .map((item) => `${enumLabel(RISK_CHECK_LABELS, item.code, lang)} ${item.detail}`)
            .join('；')}`,
        );
        return;
      }
      const executed = await executePlan(plan.publicId, check.orderToken);
      setMessage(`已执行，订单 ${executed.orderPublicId?.slice(0, 8) ?? '已提交'}…`);
      await loadPlans();
      await loadAllocation();
      setPositionsToken((n) => n + 1);
    } catch (err) {
      setError(apiErrorText(err, lang));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell activeNav="position">
      <div style={{ padding: 24, display: 'flex', flexDirection: 'column', gap: 16 }}>
        <header>
          <h1 style={{ margin: 0, fontSize: 20 }}>仓位计算与计划</h1>
          <p style={{ margin: '6px 0 0', opacity: 0.7, fontSize: 13 }}>
            风险预算驱动：先定最多亏多少，再由区域止损反推手数，最后按分仓上限收敛。
          </p>
        </header>

        {error && (
          <div style={{ padding: 10, borderRadius: 6, background: '#4a1f1f', color: '#ffd9d9' }}>
            {error}
          </div>
        )}
        {message && (
          <div style={{ padding: 10, borderRadius: 6, background: '#1f3a28', color: '#d9ffe3' }}>
            {message}
          </div>
        )}

        <section style={{ display: 'grid', gridTemplateColumns: 'minmax(320px, 1fr) 1.2fr', gap: 16 }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
              <Field label="账户">
                <select
                  value={accountId}
                  onChange={(event) => setAccountId(event.target.value)}
                  style={inputStyle}
                >
                  {accounts.map((account) => (
                    <option key={account.publicId} value={account.publicId}>
                      {(account.name || '未命名') + ` · ${account.currency} ${account.cash}`}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="标的">
                <input
                  value={instrumentId}
                  onChange={(event) => setInstrumentId(event.target.value)}
                  style={inputStyle}
                />
              </Field>
              <Field label="权益">
                <input value={equity} onChange={(event) => setEquity(event.target.value)} style={inputStyle} />
              </Field>
              <Field label="杠杆">
                <select value={leverage} onChange={(event) => setLeverage(event.target.value)} style={inputStyle}>
                  {['1', '2', '3', '5'].map((value) => (
                    <option key={value} value={value}>
                      {value}x
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="方向">
                <select
                  value={side}
                  onChange={(event) => setSide(event.target.value as Side)}
                  style={inputStyle}
                >
                  <option value="LONG">做多</option>
                  <option value="SHORT">做空</option>
                </select>
              </Field>
              <Field label="止损方式">
                <select
                  value={stopMode}
                  onChange={(event) => setStopMode(event.target.value as StopMode)}
                  style={inputStyle}
                >
                  <option value="ZONE">结构区域</option>
                  <option value="PRICE">直接给价</option>
                </select>
              </Field>
            </div>

            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
              <Field label="入场价">
                <input value={entry} onChange={(event) => setEntry(event.target.value)} style={inputStyle} />
              </Field>
              {stopMode === 'PRICE' ? (
                <Field label="止损价">
                  <input value={stop} onChange={(event) => setStop(event.target.value)} style={inputStyle} />
                </Field>
              ) : (
                <>
                  <Field label="区域上沿">
                    <input value={zoneTop} onChange={(event) => setZoneTop(event.target.value)} style={inputStyle} />
                  </Field>
                  <Field label="区域下沿">
                    <input
                      value={zoneBottom}
                      onChange={(event) => setZoneBottom(event.target.value)}
                      style={inputStyle}
                    />
                  </Field>
                  <Field label="ATR(14)">
                    <input value={atr} onChange={(event) => setAtr(event.target.value)} style={inputStyle} />
                  </Field>
                </>
              )}
              <Field label="止盈价">
                <input value={target} onChange={(event) => setTarget(event.target.value)} style={inputStyle} />
              </Field>
              <Field label="周期档">
                <select
                  value={period}
                  onChange={(event) => setPeriod(event.target.value as Period)}
                  style={inputStyle}
                >
                  {PERIODS.map((item) => (
                    <option key={item.value} value={item.value}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="风险等级">
                <select
                  value={riskLevel}
                  onChange={(event) => setRiskLevel(event.target.value as RiskLevel)}
                  style={inputStyle}
                >
                  {LEVELS.map((item) => (
                    <option key={item.value} value={item.value}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            <div style={{ display: 'flex', gap: 8 }}>
              <button onClick={onCalculate} disabled={busy || !accountId} style={{ padding: '8px 16px' }}>
                计算
              </button>
              <button onClick={onSave} disabled={busy || !accountId} style={{ padding: '8px 16px' }}>
                保存计划
              </button>
            </div>

            {allocation && (
              <div style={{ border: '1px solid var(--border, #333)', borderRadius: 8, padding: 12 }}>
                <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>
                  分仓额度（权益 {allocation.equity} · {allocation.leverage}x ·{' '}
                  {enumLabel(RISK_LEVEL_LABELS, allocation.riskTier, lang)}）
                </div>
                <div style={{ fontSize: 12, opacity: 0.8 }}>
                  上限：占用 {allocation.capacity.uCapPct}% · 敞口 {allocation.capacity.exposureCap}x · 总名义{' '}
                  {allocation.capacity.totalCapNotional} · 硬顶 {allocation.capacity.absoluteCapNotional}
                </div>
                <table style={{ width: '100%', marginTop: 8, fontSize: 12, borderCollapse: 'collapse' }}>
                  <thead>
                    <tr style={{ opacity: 0.7 }}>
                      <th align="left">层</th>
                      <th align="right">比例</th>
                      <th align="right">额度</th>
                      <th align="right">已用</th>
                      <th align="right">剩余</th>
                    </tr>
                  </thead>
                  <tbody>
                    {allocation.layers.map((layer) => (
                      <tr key={layer.layer}>
                        <td>{layer.layer}</td>
                        <td align="right">{layer.pct}%</td>
                        <td align="right">{layer.capNotional}</td>
                        <td align="right">{layer.usedNotional}</td>
                        <td align="right">{layer.remainingNotional}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {allocation.locked && (
                  <div style={{ marginTop: 6, fontSize: 12, color: '#ffb4b4' }}>
                    已锁仓：{allocation.lockReason}
                  </div>
                )}
              </div>
            )}

            {/* 需求 §16.4 / §16.6：所选账户的实时持仓，可直接平仓 */}
            <div style={{ border: '1px solid var(--border, #333)', borderRadius: 8, padding: 12 }}>
              <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>
                {t('live_pos_card_title')}
              </div>
              <LivePositionsPanel
                accountPublicId={accountId}
                refreshToken={positionsToken}
                testAccount={
                  accounts.find((a) => a.publicId === accountId)?.testAccount === true
                }
                currency={accounts.find((a) => a.publicId === accountId)?.currency}
              />
            </div>

            <div style={{ border: '1px solid var(--border, #333)', borderRadius: 8, padding: 12 }}>
              <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>
                {tradeBackend === 'ready'
                  ? t('trades_position_readonly_title')
                  : '自动执行方式'}
              </div>
              {tradeBackend === 'loading' ? (
                // Q-13：探测中先显示加载态，避免「保存」按钮闪烁
                <p className="muted small" data-testid="execution-mode-probe-loading">
                  加载中…
                </p>
              ) : tradeBackend === 'ready' ? (
                // Q-13：自动执行方式只在交易管理改，这里只读展示当前配置 + 跳转
                <div data-testid="execution-mode-readonly">
                  <p className="small muted">{t('trades_position_readonly_note')}</p>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 18px', fontSize: 13 }}>
                    <span>
                      自动执行方式：
                      {enumLabel(AUTO_EXEC_MODE_LABELS, mode, lang)}
                    </span>
                    <span>单笔名义上限：{modeMaxNotional || '—'}</span>
                    <span>每日自动笔数：{modeMaxPerDay || '—'}</span>
                  </div>
                  <div style={{ marginTop: 8 }}>
                    <Link className="btn btn-sm btn-primary" to="/trades">
                      {t('trades_goto_trades_short')}
                    </Link>
                  </div>
                </div>
              ) : (
                <>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'flex-end' }}>
                <Field label="自动执行方式">
                  <select
                    value={mode}
                    onChange={(event) => setMode(event.target.value as ExecutionModeKind)}
                    style={inputStyle}
                  >
                    <option value="MANUAL">{enumLabel(AUTO_EXEC_MODE_LABELS, 'MANUAL', lang)}</option>
                    <option value="AUTO_LIMITED">{enumLabel(AUTO_EXEC_MODE_LABELS, 'AUTO_LIMITED', lang)}</option>
                    <option value="AUTO">{enumLabel(AUTO_EXEC_MODE_LABELS, 'AUTO', lang)}</option>
                  </select>
                </Field>
                <Field label="单笔名义上限">
                  <input
                    value={modeMaxNotional}
                    onChange={(event) => setModeMaxNotional(event.target.value)}
                    style={inputStyle}
                  />
                </Field>
                <Field label="每日自动笔数">
                  <input
                    value={modeMaxPerDay}
                    onChange={(event) => setModeMaxPerDay(event.target.value)}
                    style={inputStyle}
                  />
                </Field>
                <button
                  onClick={() => void onSaveMode()}
                  disabled={modeSaving || !accountId}
                  style={{ padding: '6px 12px' }}
                >
                  保存
                </button>
              </div>
              {/* 自动执行扫单说明：限额自动 / 全自动会自动执行新信号与最近 5 分钟内保存的草稿计划。 */}
              <div style={{ fontSize: 12, opacity: 0.7, marginTop: 6 }}>
                {t('mode_auto_sweep_hint')}
              </div>
              {mode !== 'MANUAL' && (
                <label style={{ display: 'flex', gap: 6, alignItems: 'center', marginTop: 8, fontSize: 12 }}>
                  <input
                    type="checkbox"
                    checked={modeAck}
                    onChange={(event) => setModeAck(event.target.checked)}
                  />
                  我已了解自动执行风险（切换自动必须勾选；长线档不允许自动执行）
                </label>
              )}
                </>
              )}
            </div>

            <div
              ref={limitsCardRef}
              data-testid="account-limits-card"
              style={{ border: '1px solid var(--border, #333)', borderRadius: 8, padding: 12 }}
            >
              <div
                style={{
                  fontSize: 13,
                  fontWeight: 600,
                  marginBottom: 8,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  flexWrap: 'wrap',
                }}
              >
                账户限额
                <span
                  style={{
                    fontSize: 11,
                    fontWeight: 400,
                    padding: '2px 8px',
                    borderRadius: 999,
                    background: 'rgba(255,255,255,0.06)',
                  }}
                >
                  仅对实盘（LIVE）单生效
                </span>
              </div>
              <div style={{ fontSize: 12, opacity: 0.7, marginBottom: 8 }}>
                单笔名义 / 单标的仓位 / 总仓位：留空 = 不限制；每分钟笔数须为 1–1000 的整数。模拟（PAPER）下单不受此限额约束。
              </div>
              {riskLoading ? (
                <div style={{ fontSize: 12, opacity: 0.7 }}>限额加载中…</div>
              ) : (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'flex-end' }}>
                  <Field label="单笔名义">
                    <input
                      value={riskForm.maxOrderValue}
                      onChange={(event) =>
                        setRiskForm((f) => ({ ...f, maxOrderValue: event.target.value }))
                      }
                      style={{ ...inputStyle, width: 110 }}
                      placeholder="不限"
                    />
                  </Field>
                  <Field label="单标的仓位">
                    <input
                      value={riskForm.maxPositionValuePerInstrument}
                      onChange={(event) =>
                        setRiskForm((f) => ({
                          ...f,
                          maxPositionValuePerInstrument: event.target.value,
                        }))
                      }
                      style={{ ...inputStyle, width: 110 }}
                      placeholder="不限"
                    />
                  </Field>
                  <Field label="总仓位">
                    <input
                      value={riskForm.maxTotalPositionValue}
                      onChange={(event) =>
                        setRiskForm((f) => ({ ...f, maxTotalPositionValue: event.target.value }))
                      }
                      style={{ ...inputStyle, width: 110 }}
                      placeholder="不限"
                    />
                  </Field>
                  <Field label="每分钟笔数">
                    <input
                      value={riskForm.maxOrdersPerMinute}
                      onChange={(event) =>
                        setRiskForm((f) => ({ ...f, maxOrdersPerMinute: event.target.value }))
                      }
                      style={{ ...inputStyle, width: 80 }}
                      inputMode="numeric"
                    />
                  </Field>
                  <button
                    onClick={() => void onSaveRisk()}
                    disabled={riskSaving || !accountId}
                    style={{ padding: '6px 12px' }}
                  >
                    {riskSaving ? '保存中…' : '保存限额'}
                  </button>
                  <button
                    onClick={onResetRisk}
                    disabled={riskSaving || !accountId}
                    style={{ padding: '6px 12px' }}
                  >
                    重置
                  </button>
                </div>
              )}
              {riskError && (
                <div style={{ marginTop: 8, fontSize: 12, color: '#ffb4b4' }}>{riskError}</div>
              )}
            </div>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {result ? (
              <div style={{ border: '1px solid var(--border, #333)', borderRadius: 8, padding: 12 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
                  <strong style={{ fontSize: 14 }}>计算结果</strong>
                  <span
                    style={{
                      padding: '2px 8px',
                      borderRadius: 999,
                      fontSize: 12,
                      background: result.verdict.allowed ? '#1f3a28' : '#4a1f1f',
                      color: result.verdict.allowed ? '#b7f0c6' : '#ffd9d9',
                    }}
                  >
                    {result.verdict.allowed ? '允许' : '拦截'}
                  </span>
                  {result.computed.converged && (
                    <span style={{ fontSize: 12, opacity: 0.7 }}>
                      已收敛（{result.computed.convergeReason}）
                    </span>
                  )}
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8, fontSize: 12 }}>
                  {[
                    ['手数', result.computed.qty],
                    ['名义', result.computed.notional],
                    ['保证金', result.computed.margin],
                    ['占用率', `${result.computed.marginUsagePct}%`],
                    ['敞口', `${result.computed.exposureMultiple}x`],
                    ['R:R', result.computed.rr ?? '—'],
                    ['止损距离', `${result.computed.stopPct}%`],
                    ['风险金额', result.computed.riskBudget],
                    ['理论手数', result.computed.theoreticalQty],
                  ].map(([label, value]) => (
                    <div key={label} style={{ background: 'rgba(255,255,255,0.03)', padding: 8, borderRadius: 6 }}>
                      <div style={{ opacity: 0.7 }}>{label}</div>
                      <div style={{ fontSize: 14, fontWeight: 600 }}>{value}</div>
                    </div>
                  ))}
                </div>
                <table style={{ width: '100%', marginTop: 10, fontSize: 12, borderCollapse: 'collapse' }}>
                  <tbody>
                    {result.verdict.checks.map((check) => (
                      <tr key={check.code}>
                        <td style={{ padding: '3px 0', color: check.pass ? '#8fe0a6' : check.blocking ? '#ff9d9d' : '#ffd98a' }}>
                          {check.pass ? '✓' : '✗'} {enumLabel(RISK_CHECK_LABELS, check.code, lang)}
                        </td>
                        <td style={{ padding: '3px 0', opacity: 0.8 }}>{check.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {result.verdict.suggestions.length > 0 && (
                  <ul style={{ margin: '8px 0 0', paddingLeft: 18, fontSize: 12, opacity: 0.85 }}>
                    {result.verdict.suggestions.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                )}
              </div>
            ) : (
              <div style={{ border: '1px dashed var(--border, #333)', borderRadius: 8, padding: 24, fontSize: 13, opacity: 0.7 }}>
                点「计算」查看手数、保证金、敞口与逐条校验。
              </div>
            )}

            <div style={{ border: '1px solid var(--border, #333)', borderRadius: 8, padding: 12 }}>
              <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>我的计划</div>
              {plans.length === 0 ? (
                <div style={{ fontSize: 12, opacity: 0.7 }}>暂无计划</div>
              ) : (
                <table style={{ width: '100%', fontSize: 12, borderCollapse: 'collapse' }}>
                  <thead>
                    <tr style={{ opacity: 0.7 }}>
                      <th align="left">标的</th>
                      <th align="left">状态</th>
                      <th align="right">手数</th>
                      <th align="right">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {plans.map((plan) => {
                      const computed = JSON.parse(plan.computed) as {
                        qty?: string;
                        riskBudget?: string;
                        riskPct?: string;
                        stopDistance?: string;
                        stopPct?: string;
                      };
                      const stopSourceLabel =
                        plan.stopSource === 'ZONE'
                          ? t('plan_stop_source_zone')
                          : plan.stopSource === 'ATR'
                            ? t('plan_stop_source_atr')
                            : plan.stopSource === 'MANUAL'
                              ? t('plan_stop_source_manual')
                              : plan.stopSource ?? '—';
                      const approvedAt = plan.approvedAt ? new Date(plan.approvedAt).toLocaleString() : '';
                      return (
                        <tr key={plan.publicId} style={{ borderTop: '1px solid rgba(255,255,255,0.06)' }}>
                          <td style={{ padding: '6px 0' }}>
                            {plan.instrumentId}
                            {plan.origin === 'SIGNAL' && (
                              <span
                                data-testid="plan-origin-signal"
                                title={t('plan_origin_signal_title')}
                                style={{
                                  marginLeft: 6,
                                  fontSize: 11,
                                  padding: '1px 8px',
                                  borderRadius: 999,
                                  background: 'rgba(255,255,255,0.06)',
                                  whiteSpace: 'nowrap',
                                }}
                              >
                                {t('plan_origin_signal')}
                              </span>
                            )}
                            <div
                              data-testid="plan-stop-source"
                              title={plan.zonePublicId ?? undefined}
                              style={{ fontSize: 11, opacity: 0.75, marginTop: 2 }}
                            >
                              {t('plan_stop_source')}: {stopSourceLabel}
                              {plan.zonePublicId
                                ? ` · ${t('plan_zone')} ${plan.zonePublicId.slice(0, 8)}`
                                : ''}
                              {plan.permissionState
                                ? ` · ${t('permission_title')} ${plan.permissionState}`
                                : ''}
                              {plan.permissionSizeMultiplier
                                ? ` x${plan.permissionSizeMultiplier}`
                                : ''}
                            </div>
                          </td>
                          <td>
                            {enumLabel(PLAN_STATUS_LABELS, plan.status, lang)}
                            {plan.status === 'APPROVED' && plan.expiresAt && (
                              <div style={{ fontSize: 11, opacity: 0.7 }}>
                                有效至 {new Date(plan.expiresAt).toLocaleString()}
                              </div>
                            )}
                            {plan.approvedBy != null && (
                              <div style={{ fontSize: 11, opacity: 0.7 }}>
                                审批人 #{plan.approvedBy}
                                {approvedAt ? ` · ${approvedAt}` : ''}
                              </div>
                            )}
                            {plan.executionNote && (
                              <div style={{ fontSize: 11, color: '#ffd98a' }}>{plan.executionNote}</div>
                            )}
                          </td>
                          <td align="right" style={{ verticalAlign: 'top' }}>
                            {computed.qty ?? '—'}
                            {computed.riskBudget ? (
                              <div
                                data-testid="plan-risk-budget"
                                title={t('plan_risk_budget')}
                                style={{ fontSize: 11, opacity: 0.72 }}
                              >
                                {t('plan_risk_budget')} {computed.riskBudget}
                                {computed.riskPct ? ` (${computed.riskPct}%)` : ''}
                              </div>
                            ) : null}
                            {computed.qty && computed.stopDistance ? (
                              <div
                                data-testid="plan-size-derivation"
                                title={t('plan_size_derivation')}
                                style={{ fontSize: 10, opacity: 0.6 }}
                              >
                                {computed.qty} × {computed.stopDistance}
                                {computed.stopPct ? ` (${computed.stopPct}%)` : ''}
                              </div>
                            ) : null}
                          </td>
                          <td align="right">
                            {plan.status === 'DRAFT' && mode !== 'MANUAL' && (
                              <button
                                onClick={() => void onAutoExecute(plan)}
                                disabled={busy}
                                style={{ marginRight: 6 }}
                              >
                                自动执行
                              </button>
                            )}
                            {plan.status === 'DRAFT' && (
                              <>
                                <button onClick={() => void onApprove(plan)} disabled={busy} style={{ marginRight: 6 }}>
                                  审批
                                </button>
                                <button onClick={() => void onReject(plan)} disabled={busy}>
                                  拒绝
                                </button>
                              </>
                            )}
                            {(plan.status === 'DRAFT' ||
                              plan.status === 'EXPIRED' ||
                              plan.status === 'REJECTED') && (
                              <button
                                onClick={() => void onDeletePlan(plan)}
                                disabled={busy}
                                style={{ marginLeft: 6 }}
                              >
                                删除
                              </button>
                            )}
                            {plan.status === 'APPROVED' && (
                              <button onClick={() => void onExecute(plan)} disabled={busy}>
                                执行
                              </button>
                            )}
                            {plan.status === 'EXECUTED' && (
                              <span style={{ opacity: 0.7 }}>
                                {plan.orderPublicId ? `订单 ${plan.orderPublicId.slice(0, 8)}` : '已执行'}
                              </span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>

            <ShadowOrdersSection />
          </div>
        </section>
      </div>
    </AppShell>
  );
}
