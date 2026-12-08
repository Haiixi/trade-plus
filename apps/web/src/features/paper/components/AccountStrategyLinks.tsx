import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useI18n } from '../../../shared/i18n';
import { fetchSubscriptions } from '../../subscriptions/api';
import type { StrategySubscription } from '../../subscriptions/types';
import { fetchAccounts } from '../api';
import type { AccountSummary } from '../types';

type Props = {
  /** 只展示指定资产类别；缺省展示全部。 */
  assetClass?: string;
};

/**
 * 账户 ↔ 策略绑定总览（反向可见）：
 * 从「账户」视角列出每个账户被哪些订阅/策略绑定，解决
 * 「策略里绑了账户，但账户页看不到自己关联了哪些策略」的问题。
 */
export function AccountStrategyLinks({ assetClass }: Props) {
  const { lang } = useI18n();
  const zh = lang === 'zh';
  const [accounts, setAccounts] = useState<AccountSummary[]>([]);
  const [subs, setSubs] = useState<StrategySubscription[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [accs, list] = await Promise.all([fetchAccounts(), fetchSubscriptions()]);
      setAccounts(accs);
      setSubs(list);
    } catch {
      setError(zh ? '加载账户与订阅失败' : 'Failed to load accounts/subscriptions');
    } finally {
      setLoading(false);
    }
  }, [zh]);

  useEffect(() => {
    void load();
  }, [load]);

  const visibleAccounts = useMemo(
    () => accounts.filter((a) => !assetClass || a.assetClass === assetClass),
    [accounts, assetClass],
  );

  const byAccount = useMemo(() => {
    const map = new Map<string, StrategySubscription[]>();
    for (const sub of subs) {
      const accountId = sub.execution?.accountPublicId;
      if (!accountId) continue;
      const list = map.get(accountId) ?? [];
      list.push(sub);
      map.set(accountId, list);
    }
    return map;
  }, [subs]);

  return (
    <section className="placeholder-panel" style={{ marginTop: 40, maxWidth: 900 }} data-testid="account-strategy-links">
      <h3 style={{ marginTop: 0 }}>{zh ? '账户 ↔ 策略绑定' : 'Accounts ↔ strategies'}</h3>
      <p className="muted small" style={{ marginTop: 4 }}>
        {zh
          ? '执行配置挂在策略订阅上：这里从账户视角列出它被哪些策略/标的绑定，便于核对「账户到底接了哪些策略」。'
          : 'Execution is bound on subscriptions; this lists which strategies/instruments each account serves.'}
      </p>

      {loading ? (
        <p className="muted small">{zh ? '加载中…' : 'Loading…'}</p>
      ) : error ? (
        <p className="small" style={{ color: 'var(--danger, #b03a2e)' }}>{error}</p>
      ) : visibleAccounts.length === 0 ? (
        <p className="small">
          {zh ? '还没有账户。' : 'No account yet.'}{' '}
          <Link className="btn btn-sm btn-primary" to={`/paper?ac=${encodeURIComponent(assetClass ?? 'CRYPTO')}&tab=accounts`}>
            {zh ? '去创建账户' : 'Create account'}
          </Link>
        </p>
      ) : (
        <div className="snapshot-list" style={{ marginTop: 8 }}>
          {visibleAccounts.map((account) => {
            const bound = byAccount.get(account.publicId) ?? [];
            const active = bound.filter((s) => s.status === 'ACTIVE');
            return (
              <div key={account.publicId} style={{ borderTop: '1px dashed var(--line, #d8e2cf)', padding: '10px 0' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                  <span>
                    <strong>{account.name}</strong>{' '}
                    <span className="muted small">
                      {account.assetClass} · {account.cash} {account.currency}
                    </span>
                  </span>
                  <span className={active.length ? 'badge badge-success' : 'badge badge-warn'}>
                    {active.length
                      ? zh
                        ? `已绑定 ${active.length} 个策略订阅`
                        : `${active.length} bound`
                      : zh
                        ? '未绑定任何策略'
                        : 'no binding'}
                  </span>
                </div>

                {bound.length === 0 ? (
                  <p className="small muted" style={{ margin: '6px 0 0' }}>
                    {zh ? '该账户还没有策略订阅。' : 'No subscription yet.'}{' '}
                    <Link to={`/paper?ac=${encodeURIComponent(account.assetClass)}&tab=subscriptions`}>
                      {zh ? '去策略订阅绑定' : 'Bind in subscriptions'}
                    </Link>
                  </p>
                ) : (
                  <div className="snapshot-list" style={{ marginTop: 6 }}>
                    {bound.map((sub) => (
                      <div className="snapshot-row" key={sub.publicId}>
                        <span className="mono small">
                          {sub.instrumentId} · {sub.interval}
                        </span>
                        <span className="small">
                          <Link to={`/strategies?id=${encodeURIComponent(sub.strategyPublicId)}`}>
                            {sub.strategyName || sub.strategyPublicId.slice(0, 8)}
                          </Link>
                          {' · '}
                          {sub.execution?.mode === 'OFF'
                            ? zh
                              ? '未启用'
                              : 'off'
                            : `${sub.execution?.mode ?? '-'}${sub.status === 'ACTIVE' ? '' : zh ? '（暂停）' : ' (paused)'}`}
                        </span>
                      </div>
                    ))}
                  </div>
                )}

                <p style={{ margin: '6px 0 0' }}>
                  <Link
                    className="btn btn-sm btn-ghost"
                    to={`/paper?ac=${encodeURIComponent(account.assetClass)}&account=${encodeURIComponent(account.publicId)}`}
                  >
                    {zh ? '查看账户持仓/订单' : 'Open account'}
                  </Link>
                </p>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
