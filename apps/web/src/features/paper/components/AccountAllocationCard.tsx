import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import { useI18n } from '../../../shared/i18n';
import { fetchStrategies } from '../../strategies/api';
import type { StrategySummary } from '../../strategies/types';
import {
  createAllocation,
  deleteAllocation,
  fetchAllocations,
  updateAllocation,
  type AccountAllocations,
} from '../../allocation/api';

type Props = {
  accountPublicId: string;
  accountCash: string;
  assetClass: string;
};

/**
 * 账户「资金分配」：一个账户给多个策略分钱，每个桶独立风控/持仓/统计。
 * 同一策略的多个订阅共享本桶，订阅的「子额度」在策略执行面板里设置。
 */
export function AccountAllocationCard({ accountPublicId, accountCash, assetClass }: Props) {
  const { lang } = useI18n();
  const zh = lang === 'zh';

  const [data, setData] = useState<AccountAllocations | null>(null);
  const [strategies, setStrategies] = useState<StrategySummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [draftAmount, setDraftAmount] = useState<Record<string, string>>({});
  const [createStrategy, setCreateStrategy] = useState('');
  const [createAmount, setCreateAmount] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [alloc, list] = await Promise.all([fetchAllocations(accountPublicId), fetchStrategies()]);
      setData(alloc);
      setStrategies(list.filter((s) => s.assetClass === assetClass && !s.isPlatform));
    } catch (err) {
      setError(err instanceof ApiError ? apiErrorText(err, lang) : zh ? '加载资金分配失败' : 'Failed to load allocations');
    } finally {
      setLoading(false);
    }
  }, [accountPublicId, assetClass, lang, zh]);

  useEffect(() => {
    void load();
  }, [load]);

  const allocatedIds = useMemo(
    () => new Set((data?.items ?? []).map((i) => i.strategyPublicId).filter(Boolean) as string[]),
    [data],
  );
  const candidates = strategies.filter((s) => !allocatedIds.has(s.publicId));

  async function run(fn: () => Promise<unknown>, done: string) {
    setBusy(true);
    setError(null);
    setOk(null);
    try {
      await fn();
      setOk(done);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? apiErrorText(err, lang) : zh ? '操作失败' : 'Operation failed');
    } finally {
      setBusy(false);
    }
  }

  const num = (v: string) => Number(v) || 0;
  const fmt = (v: string) => num(v).toLocaleString(undefined, { maximumFractionDigits: 2 });
  const pnlClass = (v: string) => (num(v) > 0 ? 'is-up' : num(v) < 0 ? 'is-down' : '');

  const allocatedPct = data && num(data.accountCash) > 0
    ? Math.min(100, (num(data.totalAllocated) / num(data.accountCash)) * 100)
    : 0;

  return (
    <section className="alloc-panel" data-testid="account-allocation-card">
      <header className="alloc-head">
        <div>
          <h3 className="alloc-title">{zh ? '资金分配' : 'Capital allocation'}</h3>
          <p className="alloc-sub">
            {zh
              ? '按策略切分预算，各桶独立风控与统计；同一策略的不同周期（如 5m/15m/1h）共享一个桶，各周期金额在「交易管理 → 编辑交易 → 金额」里设置，子额度合计不超过桶额度。'
              : 'Split capital by strategy; buckets size and track independently. Intervals of the same strategy share one bucket; set each trade amount in Trading → Edit, with sub-limits summing to no more than the bucket.'}
          </p>
        </div>
        <div className="alloc-cash">
          <span>{zh ? '账户现金' : 'Cash'}</span>
          <strong>{fmt(accountCash)}</strong>
        </div>
      </header>

      {loading ? (
        <p className="muted small">{zh ? '加载中…' : 'Loading…'}</p>
      ) : data ? (
        <>
          <div className="alloc-stats">
            <div className="alloc-stat">
              <span>{zh ? '已分配' : 'Allocated'}</span>
              <strong>{fmt(data.totalAllocated)}</strong>
              <em>{allocatedPct.toFixed(0)}%</em>
            </div>
            <div className="alloc-stat">
              <span>{zh ? '未分配' : 'Unallocated'}</span>
              <strong>{fmt(data.unallocated)}</strong>
            </div>
            <div className="alloc-stat">
              <span>{zh ? '已实现（净）' : 'Realized'}</span>
              <strong className={pnlClass(data.totalRealizedPnl)}>{fmt(data.totalRealizedPnl)}</strong>
            </div>
            <div className="alloc-stat">
              <span>{zh ? '浮动盈亏' : 'Unrealized'}</span>
              <strong className={pnlClass(data.totalUnrealizedPnl)}>{fmt(data.totalUnrealizedPnl)}</strong>
            </div>
            <div className="alloc-stat">
              <span>{zh ? '手续费' : 'Fees'}</span>
              <strong>{fmt(data.totalFees)}</strong>
            </div>
          </div>

          {data.items.length === 0 ? (
            <div className="alloc-empty">{zh ? '还没有资金桶，先给策略分配一笔预算。' : 'No bucket yet.'}</div>
          ) : (
            <div className="alloc-buckets">
              {data.items.map((item) => {
                const draft = draftAmount[item.publicId] ?? item.allocatedAmount;
                const usedPct = num(item.allocatedAmount) > 0
                  ? Math.min(100, (num(item.usedAmount) / num(item.allocatedAmount)) * 100)
                  : 0;
                const over = num(item.usedAmount) > num(item.allocatedAmount);
                return (
                  <article className="alloc-bucket" key={item.publicId}>
                    <header className="alloc-bucket-head">
                      <div className="alloc-bucket-name">
                        <strong>{item.strategyName ?? item.strategyPublicId?.slice(0, 8) ?? '-'}</strong>
                        {item.origin === 'DEFAULT' ? (
                          <span className="chip chip-muted">{zh ? '默认桶' : 'default'}</span>
                        ) : null}
                      </div>
                      <span className={item.status === 'ACTIVE' ? 'chip chip-ok' : 'chip chip-warn'}>
                        {item.status === 'ACTIVE' ? (zh ? '启用' : 'active') : zh ? '暂停' : 'paused'}
                      </span>
                    </header>

                    <div className="alloc-bar">
                      <div className={`alloc-bar-fill${over ? ' is-over' : ''}`} style={{ width: `${usedPct}%` }} />
                    </div>
                    <div className="alloc-bar-label">
                      <span>
                        {zh ? '已用' : 'used'} <b>{fmt(item.usedAmount)}</b> / {fmt(item.allocatedAmount)}
                      </span>
                      <span className={over ? 'is-down' : ''}>
                        {zh ? '可用' : 'free'} <b>{fmt(item.availableAmount)}</b>
                      </span>
                    </div>

                    <dl className="alloc-metrics">
                      <div>
                        <dt>{zh ? '已实现' : 'Realized'}</dt>
                        <dd className={pnlClass(item.realizedPnl)}>{fmt(item.realizedPnl)}</dd>
                      </div>
                      <div>
                        <dt>{zh ? '浮动' : 'Unrealized'}</dt>
                        <dd className={pnlClass(item.unrealizedPnl)}>{fmt(item.unrealizedPnl)}</dd>
                      </div>
                      <div>
                        <dt>{zh ? '胜率' : 'Win rate'}</dt>
                        <dd>{item.winRate == null ? '—' : `${(num(item.winRate) * 100).toFixed(1)}%`}</dd>
                      </div>
                      <div>
                        <dt>{zh ? '手续费' : 'Fees'}</dt>
                        <dd>{fmt(item.fees)}</dd>
                      </div>
                    </dl>

                    <div className="alloc-actions">
                      <input
                        className="input alloc-input"
                        value={draft}
                        inputMode="decimal"
                        aria-label={zh ? '分配金额' : 'allocated amount'}
                        onChange={(e) => setDraftAmount((prev) => ({ ...prev, [item.publicId]: e.target.value }))}
                      />
                      <button
                        type="button"
                        className="btn btn-sm btn-primary"
                        disabled={busy}
                        onClick={() =>
                          void run(
                            () => updateAllocation(item.publicId, { allocatedAmount: draft }),
                            zh ? '已保存分配额' : 'Allocation saved',
                          )
                        }
                      >
                        {zh ? '保存' : 'Save'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost"
                        disabled={busy}
                        onClick={() =>
                          void run(
                            () =>
                              updateAllocation(item.publicId, {
                                status: item.status === 'PAUSED' ? 'ACTIVE' : 'PAUSED',
                              }),
                            zh ? '状态已更新' : 'Status updated',
                          )
                        }
                      >
                        {item.status === 'PAUSED' ? (zh ? '启用' : 'Enable') : zh ? '暂停' : 'Pause'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm btn-danger"
                        disabled={busy}
                        onClick={() => {
                          if (!window.confirm(zh ? '删除该资金桶？有持仓时会被拒绝。' : 'Delete this bucket?')) return;
                          void run(() => deleteAllocation(item.publicId), zh ? '已删除资金桶' : 'Bucket deleted');
                        }}
                      >
                        {zh ? '删除' : 'Delete'}
                      </button>
                      {item.strategyPublicId ? (
                        <Link className="btn btn-sm btn-ghost" to={`/strategies?id=${encodeURIComponent(item.strategyPublicId)}`}>
                          {zh ? '打开策略' : 'Open strategy'}
                        </Link>
                      ) : null}
                    </div>
                    {over ? (
                      <p className="alloc-warn">{zh ? '分配额低于已用，请调高或先减仓。' : 'Allocated is below used.'}</p>
                    ) : null}
                  </article>
                );
              })}
            </div>
          )}

          <div className="alloc-create">
            <div className="alloc-create-head">
              <strong>{zh ? '给策略分配资金' : 'Allocate to a strategy'}</strong>
              <span>{zh ? '可分配 ' + fmt(data.unallocated) : fmt(data.unallocated) + ' available'}</span>
            </div>
            <div className="alloc-create-row">
              <select
                className="input"
                value={createStrategy}
                onChange={(e) => setCreateStrategy(e.target.value)}
              >
                <option value="">{zh ? '选择策略' : 'Select strategy'}</option>
                {candidates.map((s) => (
                  <option key={s.publicId} value={s.publicId}>
                    {s.name}
                  </option>
                ))}
              </select>
              <input
                className="input alloc-input"
                placeholder={zh ? '金额' : 'amount'}
                inputMode="decimal"
                value={createAmount}
                onChange={(e) => setCreateAmount(e.target.value)}
              />
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={busy || !createStrategy || !createAmount}
                onClick={() =>
                  void run(async () => {
                    await createAllocation({
                      accountPublicId,
                      strategyPublicId: createStrategy,
                      allocatedAmount: createAmount,
                    });
                    setCreateStrategy('');
                    setCreateAmount('');
                  }, zh ? '已创建资金桶' : 'Bucket created')
                }
              >
                {zh ? '分配' : 'Allocate'}
              </button>
            </div>
            {candidates.length === 0 ? (
              <p className="small muted">
                {zh
                  ? '没有其他可分配的策略；同一策略的多个周期共用当前资金桶，请到交易管理里设置各交易的金额（子额度）。'
                  : 'No other strategies available; intervals of the same strategy share this bucket — set each trade amount (sub-limit) in Trading.'}
              </p>
            ) : null}
          </div>
        </>
      ) : null}

      {error ? <p className="form-error" role="alert">{error}</p> : null}
      {ok ? <p className="form-ok" role="status">{ok}</p> : null}
    </section>
  );
}
