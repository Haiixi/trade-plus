import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import { enumLabel, EXEC_ENV_LABELS } from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { fetchAllocations, type AllocationItem } from '../../allocation/api';
import { fetchAccounts } from '../../paper/api';
import type { AccountSummary } from '../../paper/types';
import { loadTradeOptions } from '../../trades/api';
import { updateSubscriptionExecution } from '../../subscriptions/api';
import type { SubscriptionSummary } from '../types';

type ExecMode = 'OFF' | 'PAPER' | 'LIVE';

type Props = {
  assetClass: string;
  subscriptions?: SubscriptionSummary[] | null;
  /** 保存成功回调（父组件刷新策略详情）。 */
  onSaved?: () => void;
};

type RowDraft = {
  mode: ExecMode;
  accountId: string;
  allocationId: string;
  qty: string;
  maxNotional: string;
};

const EMPTY_DRAFT: RowDraft = { mode: 'OFF', accountId: '', allocationId: '', qty: '', maxNotional: '' };

function draftOf(sub: SubscriptionSummary): RowDraft {
  return {
    mode: (sub.execution?.mode as ExecMode) || 'OFF',
    accountId: sub.execution?.accountPublicId ?? '',
    allocationId: sub.execution?.allocationPublicId ?? '',
    qty: sub.execution?.qty ?? '',
    maxNotional: sub.execution?.maxNotional ?? '',
  };
}

/**
 * 策略执行绑定面板（账户 ↔ 策略 ↔ 标的/周期）。
 *
 * <p>执行配置挂在「订阅」上（PUT /strategy-subscriptions/{id}/execution）：同一策略的
 * 不同周期共享同一个资金桶，但可以用「子额度」限制每个订阅最多占用的名义金额。
 */
export function StrategyExecutionPanel({ assetClass, subscriptions, onSaved }: Props) {
  const { lang, t } = useI18n();
  const zh = lang === 'zh';

  const [accounts, setAccounts] = useState<AccountSummary[]>([]);
  const [allocationsByAccount, setAllocationsByAccount] = useState<Record<string, AllocationItem[]>>({});
  const [loading, setLoading] = useState(true);
  const [drafts, setDrafts] = useState<Record<string, RowDraft>>({});
  const [savingId, setSavingId] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [okId, setOkId] = useState<string | null>(null);

  // Q-13 旧入口收敛：交易管理就绪后本面板只读 + 跳转；旧后端行为与升级前完全一致；
  // 探测中先显示加载态避免「保存」按钮闪烁。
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
  const readOnly = tradeBackend === 'ready';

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
    setDrafts((prev) => ({ ...prev, [id]: { ...(prev[id] ?? EMPTY_DRAFT), ...next } }));
    setErrors((prev) => ({ ...prev, [id]: '' }));
    setOkId(null);
  }

  async function save(sub: SubscriptionSummary) {
    const draft = drafts[sub.publicId] ?? draftOf(sub);
    if (draft.mode !== 'OFF' && !draft.accountId) {
      setErrors((prev) => ({
        ...prev,
        [sub.publicId]: zh ? '选择执行账户后才能启用模拟/实盘' : 'Pick an account before enabling paper/live',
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
        maxNotional: draft.maxNotional.trim() || null,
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

  // Q-13：探测中先显示加载态，避免「保存」按钮闪烁
  if (tradeBackend === 'loading') {
    return (
      <section className="exec-panel" data-testid="strategy-execution-panel">
        <p className="muted small" data-testid="execution-probe-loading">
          {t('trades_loading')}
        </p>
      </section>
    );
  }

  return (
    <section className="exec-panel" data-testid="strategy-execution-panel">
      <div className="exec-panel-head">
        <div>
          <h3 className="exec-panel-title">{zh ? '执行账户' : 'Execution'}</h3>
          <p className="exec-panel-sub">
            {readOnly
              ? t('trades_legacy_readonly_note')
              : zh
                ? '每个标的/周期单独绑定账户与资金桶；子额度是它在该桶里的名义上限。'
                : 'Each instrument/interval binds an account and a capital bucket; the sub-limit caps its notional in that bucket.'}
          </p>
        </div>
        <Link className="btn btn-sm btn-ghost" to={`/paper?ac=${encodeURIComponent(assetClass)}&tab=subscriptions`}>
          {zh ? '管理订阅' : 'Manage subscriptions'}
        </Link>
      </div>

      {loading ? (
        <p className="muted small">{zh ? '加载账户…' : 'Loading accounts…'}</p>
      ) : accounts.length === 0 ? (
        <div className="exec-empty">
          <span>{zh ? '还没有可用账户。' : 'No account yet.'}</span>
          <Link className="btn btn-sm btn-primary" to={`/paper?ac=${encodeURIComponent(assetClass)}&tab=accounts`}>
            {zh ? '去创建账户' : 'Create account'}
          </Link>
        </div>
      ) : rows.length === 0 ? (
        <div className="exec-empty">
          <span>{zh ? '该策略还没有订阅（订阅 = 策略 + 标的 + 周期）。' : 'No subscription yet.'}</span>
          <Link className="btn btn-sm btn-primary" to={`/paper?ac=${encodeURIComponent(assetClass)}&tab=subscriptions`}>
            {zh ? '去挂载订阅' : 'Add subscription'}
          </Link>
        </div>
      ) : (
        <div className="exec-list">
          {rows.map((sub) => {
            const draft = drafts[sub.publicId] ?? draftOf(sub);
            const bound = draft.accountId ? accountName(draft.accountId) : null;
            const status =
              draft.mode === 'OFF'
                ? { cls: 'chip chip-muted', text: zh ? '未启用' : 'off' }
                : bound
                  ? { cls: 'chip chip-ok', text: zh ? `已绑定 · ${bound}` : `bound · ${bound}` }
                  : { cls: 'chip chip-warn', text: zh ? '未绑定账户' : 'no account' };
            const bucketMissing = draft.mode !== 'OFF' && draft.accountId && !draft.allocationId;
            const allocation = (allocationsByAccount[draft.accountId] ?? []).find(
              (a) => a.publicId === draft.allocationId,
            );
            return (
              <article className="exec-card" key={sub.publicId}>
                <header className="exec-card-head">
                  <div className="exec-card-title">
                    <span className="exec-instrument">{sub.instrumentId}</span>
                    <span className="exec-interval">{sub.interval}</span>
                  </div>
                  <span className={status.cls}>{status.text}</span>
                </header>

                {readOnly ? (
                  // Q-13：交易管理就绪后只读展示执行绑定 + 跳转，保存入口去掉
                  <div className="exec-grid" data-testid="execution-readonly">
                    <div>
                      <span className="field-label">{zh ? '模式' : 'Mode'}</span>
                      <div>{enumLabel(EXEC_ENV_LABELS, draft.mode, lang)}</div>
                    </div>
                    <div>
                      <span className="field-label">{zh ? '账户' : 'Account'}</span>
                      <div>{bound ?? (zh ? '未选择' : 'none')}</div>
                    </div>
                    <div>
                      <span className="field-label">{zh ? '资金桶' : 'Bucket'}</span>
                      <div>
                        {allocation
                          ? `${allocation.strategyName ?? allocation.publicId.slice(0, 8)} · ${allocation.allocatedAmount}`
                          : draft.allocationId
                            ? draft.allocationId.slice(0, 8)
                            : zh
                              ? '账户级'
                              : 'account level'}
                      </div>
                    </div>
                    <div>
                      <span className="field-label">{zh ? '子额度' : 'Sub-limit'}</span>
                      <div>{draft.maxNotional || (zh ? '不限制' : 'no cap')}</div>
                    </div>
                    <div>
                      <span className="field-label">{zh ? '固定数量' : 'Fixed qty'}</span>
                      <div>{draft.qty || (zh ? '自动算手数' : 'auto size')}</div>
                    </div>
                    <div className="exec-actions">
                      <Link className="btn btn-sm btn-primary" to="/trades" data-testid="execution-goto-trades">
                        {t('trades_goto_trades')}
                      </Link>
                    </div>
                  </div>
                ) : (
                  <>
                <div className="exec-grid">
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
                      onChange={(e) => patch(sub.publicId, { accountId: e.target.value, allocationId: '' })}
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
                      <option value="">{zh ? '账户级（不推荐）' : 'account level'}</option>
                      {(allocationsByAccount[draft.accountId] ?? []).map((a) => (
                        <option key={a.publicId} value={a.publicId}>
                          {a.strategyName ?? a.publicId.slice(0, 8)} · {a.allocatedAmount}
                        </option>
                      ))}
                    </select>
                  </label>

                  <label className="field">
                    <span className="field-label">{zh ? '子额度（USDT）' : 'Sub-limit (USDT)'}</span>
                    <input
                      className="input"
                      value={draft.maxNotional}
                      disabled={draft.mode === 'OFF'}
                      inputMode="decimal"
                      placeholder={zh ? '留空 = 不限制' : 'blank = no cap'}
                      onChange={(e) => patch(sub.publicId, { maxNotional: e.target.value })}
                    />
                  </label>

                  <label className="field">
                    <span className="field-label">{zh ? '固定数量（可选）' : 'Fixed qty (optional)'}</span>
                    <input
                      className="input"
                      value={draft.qty}
                      disabled={draft.mode === 'OFF'}
                      placeholder={zh ? '留空 = 仓位计算' : 'blank = auto size'}
                      onChange={(e) => patch(sub.publicId, { qty: e.target.value })}
                    />
                  </label>

                  <div className="exec-actions">
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={savingId === sub.publicId}
                      onClick={() => void save(sub)}
                    >
                      {savingId === sub.publicId ? (zh ? '保存中…' : 'Saving…') : zh ? '保存' : 'Save'}
                    </button>
                  </div>
                </div>

                {bucketMissing && (
                  <p className="exec-hint">
                    {zh ? '未选资金桶：将退回账户级风控，建议绑定到对应策略桶。' : 'No bucket: falls back to account-level risk.'}
                  </p>
                )}
                {errors[sub.publicId] && (
                  <p className="exec-error" role="alert">
                    {errors[sub.publicId]}
                  </p>
                )}
                {okId === sub.publicId && (
                  <p className="exec-ok" role="status">
                    {zh ? '已保存' : 'Saved'}
                  </p>
                )}
                  </>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
