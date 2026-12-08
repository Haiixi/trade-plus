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
 * 模拟盘账户「资金分配」卡片（设计 §8）：
 * 账户现金 / 已分配 / 未分配 + 每个策略资金桶（分配、已用、可用、状态、调整/停用/删除）。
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

  return (
    <section className="panel panel-flat" data-testid="account-allocation-card" style={{ margin: '16px 0' }}>
      <div className="panel-head" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
        <h3 className="panel-title" style={{ margin: 0 }}>
          {zh ? '资金分配' : 'Capital allocation'}
        </h3>
        <span className="muted small">
          {zh ? '账户现金' : 'cash'} {fmt(accountCash)}
        </span>
      </div>
      <div className="panel-body">
        <p className="small muted" style={{ marginTop: 0 }}>
          {zh
            ? '一个账户可以给多个策略分配资金；每个桶独立计算风险、独立持仓与统计，互不挤占。'
            : 'Allocate capital to strategies; each bucket sizes and tracks independently.'}
        </p>

        {loading ? (
          <p className="muted small">{zh ? '加载中…' : 'Loading…'}</p>
        ) : data ? (
          <>
            <div className="snapshot-list">
              <div className="snapshot-row">
                <span>{zh ? '已分配' : 'allocated'}</span>
                <span className="mono">{fmt(data.totalAllocated)}</span>
              </div>
              <div className="snapshot-row">
                <span>{zh ? '未分配（可再分配）' : 'unallocated'}</span>
                <span className="mono">{fmt(data.unallocated)}</span>
              </div>
              <div className="snapshot-row">
                <span>{zh ? '已实现（扣手续费）' : 'realized (net)'}</span>
                <span className="mono">{fmt(data.totalRealizedPnl)}</span>
              </div>
              <div className="snapshot-row">
                <span>{zh ? '浮动盈亏' : 'unrealized'}</span>
                <span className="mono">{fmt(data.totalUnrealizedPnl)}</span>
              </div>
              <div className="snapshot-row">
                <span>{zh ? '手续费合计' : 'fees'}</span>
                <span className="mono">{fmt(data.totalFees)}</span>
              </div>
            </div>

            {data.items.length === 0 ? (
              <p className="small muted" style={{ margin: '8px 0' }}>
                {zh ? '还没有分配资金。' : 'No allocation yet.'}
              </p>
            ) : (
              <div style={{ marginTop: 8 }}>
                {data.items.map((item) => {
                  const draft = draftAmount[item.publicId] ?? item.allocatedAmount;
                  const over = num(item.usedAmount) > num(item.allocatedAmount);
                  return (
                    <div
                      key={item.publicId}
                      style={{ borderTop: '1px dashed var(--line, #d8e2cf)', padding: '10px 0' }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                        <span>
                          <strong>{item.strategyName ?? item.strategyPublicId?.slice(0, 8) ?? '-'}</strong>{' '}
                          <span className="muted small">
                            {item.origin === 'DEFAULT' ? (zh ? '· 默认桶' : '· default') : ''}
                          </span>
                        </span>
                        <span className={item.status === 'ACTIVE' ? 'badge badge-success' : 'badge badge-warn'}>
                          {item.status}
                        </span>
                      </div>
                      <div className="small" style={{ display: 'flex', gap: 16, flexWrap: 'wrap', marginTop: 6 }}>
                        <span>
                          {zh ? '分配' : 'alloc'} <span className="mono">{fmt(item.allocatedAmount)}</span>
                        </span>
                        <span>
                          {zh ? '已用' : 'used'} <span className="mono">{fmt(item.usedAmount)}</span>
                        </span>
                        <span style={{ color: over ? 'var(--danger, #b03a2e)' : undefined }}>
                          {zh ? '可用' : 'free'} <span className="mono">{fmt(item.availableAmount)}</span>
                        </span>
                        <span>
                          {zh ? '已实现' : 'realized'}{' '}
                          <span className="mono" style={{ color: num(item.realizedPnl) >= 0 ? 'var(--accent, #2c8150)' : 'var(--danger, #b03a2e)' }}>
                            {fmt(item.realizedPnl)}
                          </span>
                        </span>
                        <span>
                          {zh ? '浮动' : 'unrealized'}{' '}
                          <span className="mono" style={{ color: num(item.unrealizedPnl) >= 0 ? 'var(--accent, #2c8150)' : 'var(--danger, #b03a2e)' }}>
                            {fmt(item.unrealizedPnl)}
                          </span>
                        </span>
                        <span>
                          {zh ? '胜率' : 'win rate'}{' '}
                          <span className="mono">
                            {item.winRate == null ? '—' : `${(num(item.winRate) * 100).toFixed(1)}%`}
                          </span>
                        </span>
                        {over ? <span className="small">⚠ {zh ? '分配额低于已用，请调高' : 'allocated < used'}</span> : null}
                      </div>
                      <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 8, flexWrap: 'wrap' }}>
                        <input
                          className="input"
                          style={{ maxWidth: 140 }}
                          value={draft}
                          onChange={(e) => setDraftAmount((prev) => ({ ...prev, [item.publicId]: e.target.value }))}
                        />
                        <button
                          type="button"
                          className="btn btn-sm"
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
                    </div>
                  );
                })}
              </div>
            )}

            <div style={{ marginTop: 12, borderTop: '1px solid var(--line, #d8e2cf)', paddingTop: 10 }}>
              <div className="small muted">{zh ? '给策略分配资金' : 'Allocate to a strategy'}</div>
              <div style={{ display: 'flex', gap: 8, marginTop: 6, flexWrap: 'wrap' }}>
                <select
                  className="input"
                  style={{ maxWidth: 260 }}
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
                  className="input"
                  style={{ maxWidth: 140 }}
                  placeholder={zh ? '金额' : 'amount'}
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
                <p className="small muted" style={{ margin: '6px 0 0' }}>
                  {zh ? '没有可分配的策略，先去复制/创建策略。' : 'No available strategy.'}
                </p>
              ) : null}
            </div>
          </>
        ) : null}

        {error ? (
          <p className="small" style={{ color: 'var(--danger, #b03a2e)', marginTop: 8 }} role="alert">
            {error}
          </p>
        ) : null}
        {ok ? (
          <p className="small" style={{ color: 'var(--accent, #2c8150)', marginTop: 8 }} role="status">
            {ok}
          </p>
        ) : null}
      </div>
    </section>
  );
}
