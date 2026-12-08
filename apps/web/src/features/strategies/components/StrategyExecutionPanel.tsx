import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import { useI18n } from '../../../shared/i18n';
import { fetchAllocations, type AllocationItem } from '../../allocation/api';
import { fetchAccounts } from '../../paper/api';
import type { AccountSummary } from '../../paper/types';
import { updateSubscriptionExecution } from '../../subscriptions/api';
import type { SubscriptionSummary } from '../types';

type ExecMode = 'OFF' | 'PAPER' | 'LIVE';

type Props = {
  assetClass: string;
  subscriptions?: SubscriptionSummary[] | null;
  /** 保存成功回调（父组件刷新策略详情）。 */
  onSaved?: () => void;
};

type RowDraft = { mode: ExecMode; accountId: string; allocationId: string; qty: string };

function draftOf(sub: SubscriptionSummary): RowDraft {
  return {
    mode: (sub.execution?.mode as ExecMode) || 'OFF',
    accountId: sub.execution?.accountPublicId ?? '',
    allocationId: sub.execution?.allocationPublicId ?? '',
    qty: sub.execution?.qty ?? '',
  };
}

/**
 * 策略执行绑定面板（账户 ↔ 策略 ↔ 标的/周期）。
 *
 * <p>后端的执行配置挂在「订阅」上（PUT /strategy-subscriptions/{id}/execution），
 * 不是策略本身；这里把策略下每个订阅列出来，逐行绑定账户，避免
 * 「mode=PAPER 但 accountPublicId 为空 → 信号来了不下单」。
 */
export function StrategyExecutionPanel({ assetClass, subscriptions, onSaved }: Props) {
  const { lang } = useI18n();
  const zh = lang === 'zh';

  const [accounts, setAccounts] = useState<AccountSummary[]>([]);
  const [allocationsByAccount, setAllocationsByAccount] = useState<Record<string, AllocationItem[]>>({});
  const [loading, setLoading] = useState(true);
  const [drafts, setDrafts] = useState<Record<string, RowDraft>>({});
  const [savingId, setSavingId] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [okId, setOkId] = useState<string | null>(null);

  const rows = useMemo(() => subscriptions ?? [], [subscriptions]);

  useEffect(() => {
    setDrafts((prev) => {
      const next: Record<string, RowDraft> = {};
      for (const sub of rows) next[sub.publicId] = prev[sub.publicId] ?? draftOf(sub);
      return next;
    });
  }, [rows]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const list = await fetchAccounts();
      const filtered = list.filter((a) => !assetClass || a.assetClass === assetClass);
      setAccounts(filtered);
      const pairs = await Promise.all(
        filtered.map(async (a) => {
          try {
            const data = await fetchAllocations(a.publicId);
            return [a.publicId, data.items] as const;
          } catch {
            return [a.publicId, []] as const;
          }
        }),
      );
      setAllocationsByAccount(Object.fromEntries(pairs));
    } catch {
      setAccounts([]);
    } finally {
      setLoading(false);
    }
  }, [assetClass]);

  useEffect(() => {
    void load();
  }, [load]);

  function patch(id: string, next: Partial<RowDraft>) {
    setDrafts((prev) => ({ ...prev, [id]: { ...(prev[id] ?? { mode: 'OFF', accountId: '', allocationId: '', qty: '' }), ...next } }));
    setErrors((prev) => ({ ...prev, [id]: '' }));
    setOkId(null);
  }

  async function save(sub: SubscriptionSummary) {
    const draft = drafts[sub.publicId] ?? draftOf(sub);
    if (draft.mode !== 'OFF' && !draft.accountId) {
      setErrors((prev) => ({
        ...prev,
        [sub.publicId]: zh ? '选择执行账户后才能启用 PAPER / LIVE' : 'Pick an account before enabling PAPER / LIVE',
      }));
      return;
    }
    setSavingId(sub.publicId);
    try {
      await updateSubscriptionExecution(sub.publicId, {
        mode: draft.mode,
        accountPublicId: draft.accountId || null,
        allocationPublicId: draft.allocationId || null,
        qty: draft.qty.trim() || null,
      });
      setOkId(sub.publicId);
      onSaved?.();
    } catch (err) {
      setErrors((prev) => ({
        ...prev,
        [sub.publicId]: err instanceof ApiError ? apiErrorText(err, lang) : zh ? '保存失败' : 'Save failed',
      }));
    } finally {
      setSavingId(null);
    }
  }

  const accountName = (id: string) => accounts.find((a) => a.publicId === id)?.name ?? id.slice(0, 8);

  return (
    <div className="strategy-execution" data-testid="strategy-execution-panel" style={{ marginTop: 24, borderTop: '1px solid var(--line, #d8e2cf)', paddingTop: 16 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
        <h3 className="panel-title" style={{ margin: 0 }}>{zh ? '执行账户（按标的绑定）' : 'Execution accounts (per instrument)'}</h3>
        <Link className="btn btn-sm btn-ghost" to={`/paper?ac=${encodeURIComponent(assetClass)}&tab=subscriptions`}>
          {zh ? '新建 / 管理订阅' : 'New / manage subscriptions'}
        </Link>
      </div>

      <p className="small muted" style={{ marginTop: 8 }}>
        {zh
          ? '执行配置挂在「订阅」上：同一策略的不同标的/周期可以绑定不同账户；未绑定账户的订阅不会下单。'
          : 'Execution is configured per subscription; unbound subscriptions never place orders.'}
      </p>

      {loading ? (
        <p className="muted small">{zh ? '加载账户…' : 'Loading accounts…'}</p>
      ) : accounts.length === 0 ? (
        <p className="small" style={{ margin: '8px 0' }}>
          {zh ? '还没有可用账户。' : 'No account yet.'}{' '}
          <Link className="btn btn-sm btn-primary" to={`/paper?ac=${encodeURIComponent(assetClass)}&tab=accounts`}>
            {zh ? '去创建账户' : 'Create account'}
          </Link>
        </p>
      ) : rows.length === 0 ? (
        <p className="small muted" style={{ margin: '8px 0' }}>
          {zh ? '该策略还没有订阅（订阅 = 策略 + 标的 + 周期 + 账户）。' : 'No subscription yet (strategy + instrument + interval + account).'}
        </p>
      ) : (
        <div className="snapshot-list" style={{ marginTop: 8 }}>
          {rows.map((sub) => {
            const draft = drafts[sub.publicId] ?? draftOf(sub);
            const bound = draft.accountId ? accountName(draft.accountId) : null;
            const badge =
              draft.mode === 'OFF'
                ? { cls: 'badge', text: zh ? '未启用' : 'off' }
                : bound
                  ? { cls: 'badge badge-ok', text: zh ? `已绑定 ${bound}` : `bound ${bound}` }
                  : { cls: 'badge badge-warn', text: zh ? '未绑定账户' : 'no account' };
            return (
              <div key={sub.publicId} style={{ borderTop: '1px dashed var(--line, #d8e2cf)', padding: '10px 0' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                  <span className="mono small">
                    {sub.instrumentId} · {sub.interval}
                  </span>
                  <span className={badge.cls}>{badge.text}</span>
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 10, marginTop: 8 }}>
                  <label className="field">
                    <span className="field-label">{zh ? '模式' : 'Mode'}</span>
                    <select
                      className="input"
                      value={draft.mode}
                      onChange={(e) => patch(sub.publicId, { mode: e.target.value as ExecMode })}
                    >
                      <option value="OFF">{zh ? '关闭' : 'OFF'}</option>
                      <option value="PAPER">{zh ? '模拟' : 'PAPER'}</option>
                      <option value="LIVE">{zh ? '实盘' : 'LIVE'}</option>
                    </select>
                  </label>
                  <label className="field">
                    <span className="field-label">{zh ? '账户' : 'Account'}</span>
                    <select
                      className="input"
                      value={draft.accountId}
                      disabled={draft.mode === 'OFF'}
                      onChange={(e) => patch(sub.publicId, { accountId: e.target.value })}
                    >
                      <option value="">{zh ? '未选择' : 'none'}</option>
                      {accounts.map((a) => (
                        <option key={a.publicId} value={a.publicId}>
                          {a.name} · {a.cash} {a.currency}
                        </option>
                      ))}
                    </select>
                  </label>

                  <label className="field">
                    <span className="field-label">{zh ? '资金桶' : 'Bucket'}</span>
                    <select
                      className="input"
                      value={draft.allocationId}
                      disabled={draft.mode === 'OFF' || !draft.accountId}
                      onChange={(e) => patch(sub.publicId, { allocationId: e.target.value })}
                    >
                      <option value="">{zh ? '不绑定（按账户级）' : 'none (account level)'}</option>
                      {(allocationsByAccount[draft.accountId] ?? []).map((a) => (
                        <option key={a.publicId} value={a.publicId}>
                          {a.strategyName ?? a.publicId.slice(0, 8)} · {a.allocatedAmount}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    <span className="field-label">{zh ? '每次数量' : 'Qty'}</span>
                    <input
                      className="input"
                      value={draft.qty}
                      disabled={draft.mode === 'OFF'}
                      placeholder={zh ? '留空 = 1' : 'blank = 1'}
                      onChange={(e) => patch(sub.publicId, { qty: e.target.value })}
                    />
                  </label>
                  <div style={{ display: 'flex', alignItems: 'flex-end' }}>
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={savingId === sub.publicId}
                      onClick={() => void save(sub)}
                    >
                      {savingId === sub.publicId ? (zh ? '保存中…' : 'Saving…') : zh ? '保存绑定' : 'Save'}
                    </button>
                  </div>
                </div>
                {errors[sub.publicId] && (
                  <p className="small" style={{ color: 'var(--danger, #b03a2e)', marginTop: 6 }} role="alert">
                    {errors[sub.publicId]}
                  </p>
                )}
                {okId === sub.publicId && (
                  <p className="small" style={{ color: 'var(--accent, #2c8150)', marginTop: 6 }} role="status">
                    {zh ? '已保存，信号触发时会按该账户下单' : 'Saved — orders will use this account'}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
