import { useCallback, useEffect, useState } from 'react';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import {
  enumLabel,
  formatLocaleDateTime,
  ACCOUNT_BALANCE_SOURCE_LABELS,
  CASH_LEDGER_TYPE_LABELS,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import type { DictKey } from '../../../shared/i18n';
import { accountStatusOf } from '../accountFilters';
import { adjustAccountCash, fetchCashLedger } from '../api';
import type { AccountCore, CashLedgerPage, CashMovementType } from '../types';
import '../accounts.css';

const LEDGER_PAGE_SIZE = 20;

/** 词典文案里的 {key} 占位符替换（同 AccountPage 的 fillTemplate）。 */
function fillTemplate(template: string, vars: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) =>
    key in vars ? String(vars[key]) : match,
  );
}

type Props = {
  account: AccountCore;
  /** 金额变动成功后通知父页面刷新详情 / 列表 / 操作记录。 */
  onChanged: () => void;
};

/**
 * 账户「资金」区（需求 §4.4 / 任务 A）：
 * - 余额 + 入金 / 出金 / 重置三个操作（金额 + 备注，二次确认）；实盘账户只给「重置」；
 * - 资金流水分页列表（类型中文化，未知类型回退原值）；
 * - 冻结期间全部禁用并说明原因。
 * 仅在新后端下渲染（旧接口没有这些端点）。
 */
export function AccountCashPanel({ account, onChanged }: Props) {
  const { lang, t } = useI18n();
  const frozen = accountStatusOf(account) === 'FROZEN';
  const live = account.mode === 'LIVE';

  const [op, setOp] = useState<CashMovementType | null>(null);
  const [amount, setAmount] = useState('');
  const [note, setNote] = useState('');
  const [msg, setMsg] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  const [ledger, setLedger] = useState<CashLedgerPage | null>(null);
  const [ledgerPage, setLedgerPage] = useState(0);
  const [ledgerLoading, setLedgerLoading] = useState(false);
  const [ledgerError, setLedgerError] = useState('');

  const loadLedger = useCallback(async () => {
    setLedgerLoading(true);
    setLedgerError('');
    try {
      const res = await fetchCashLedger(account.publicId, ledgerPage, LEDGER_PAGE_SIZE);
      setLedger(res);
    } catch (err) {
      setLedgerError(apiErrorText(err, lang));
    } finally {
      setLedgerLoading(false);
    }
  }, [account.publicId, ledgerPage, lang]);

  useEffect(() => {
    void loadLedger();
  }, [loadLedger]);

  // 换账户时重置本地状态，避免把上一账户的金额草稿带过来
  useEffect(() => {
    setOp(null);
    setAmount('');
    setNote('');
    setMsg('');
    setError('');
    setLedgerPage(0);
  }, [account.publicId]);

  function pickOp(next: CashMovementType) {
    setOp((prev) => (prev === next ? null : next));
    setAmount('');
    setNote('');
    setMsg('');
    setError('');
  }

  async function submitOp() {
    if (!op) return;
    const value = amount.trim();
    if (!value || !Number.isFinite(Number(value)) || Number(value) <= 0) {
      setError(t('accounts_cash_invalid'));
      return;
    }
    const vars = { amount: value, currency: account.currency };
    const confirmKey: Record<CashMovementType, DictKey> = {
      DEPOSIT: 'accounts_cash_deposit_confirm',
      WITHDRAW: 'accounts_cash_withdraw_confirm',
      RESET: 'accounts_cash_reset_confirm',
    };
    if (!window.confirm(fillTemplate(t(confirmKey[op]), vars))) return;

    setPending(true);
    setError('');
    try {
      const trimmedNote = note.trim();
      await adjustAccountCash(account.publicId, {
        type: op,
        amount: value,
        ...(trimmedNote ? { note: trimmedNote } : {}),
      });
      const okKey: Record<CashMovementType, DictKey> = {
        DEPOSIT: 'accounts_cash_deposit_ok',
        WITHDRAW: 'accounts_cash_withdraw_ok',
        RESET: 'accounts_cash_reset_ok',
      };
      setMsg(t(okKey[op]));
      setOp(null);
      setAmount('');
      setNote('');
      // 金额变了：流水回到第 0 页，并通知父页面刷新详情与列表
      setLedgerPage(0);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? apiErrorText(err, lang) : t('accounts_action_failed'));
    } finally {
      setPending(false);
    }
  }

  const ops: { kind: CashMovementType; label: string }[] = [
    { kind: 'DEPOSIT', label: t('accounts_cash_deposit') },
    { kind: 'WITHDRAW', label: t('accounts_cash_withdraw') },
    { kind: 'RESET', label: t('accounts_cash_reset') },
  ];

  return (
    <section className="acct-panel-body" data-testid="account-cash-panel">
      <h3 className="panel-subtitle">{t('accounts_cash_title')}</h3>
      <div className="acct-meta-grid">
        <dl className="acct-meta-item">
          <dt>{t('accounts_cash_balance')}</dt>
          <dd className="mono">
            {account.cash} {account.currency}
          </dd>
        </dl>
        <dl className="acct-meta-item">
          <dt>{t('accounts_ledger_col_note')}</dt>
          <dd>{account.notes?.trim() || '—'}</dd>
        </dl>
        {account.balanceSource ? (
          <dl className="acct-meta-item">
            <dt>{t('accounts_balance_source_label')}</dt>
            <dd>
              {enumLabel(ACCOUNT_BALANCE_SOURCE_LABELS, account.balanceSource, lang)}
            </dd>
          </dl>
        ) : null}
      </div>

      {frozen ? (
        <p className="small muted" style={{ margin: 0 }}>
          {t('accounts_cash_frozen_hint')}
        </p>
      ) : null}
      {live && !frozen ? (
        <p className="small muted" style={{ margin: 0 }}>
          {t('accounts_cash_live_only_reset')}
        </p>
      ) : null}

      {!frozen ? (
        <>
          <div className="acct-actions-row">
            {ops.map(({ kind, label }) => (
              <button
                key={kind}
                type="button"
                className={`btn btn-sm${op === kind ? ' btn-primary' : ''}`}
                disabled={pending || (live && kind !== 'RESET')}
                onClick={() => pickOp(kind)}
              >
                {label}
              </button>
            ))}
          </div>

          {op ? (
            <div className="acct-section">
              <div className="acct-filter-row">
                <input
                  className="input mono"
                  style={{ flex: '1 1 140px' }}
                  value={amount}
                  inputMode="decimal"
                  aria-label={t('accounts_cash_label')}
                  placeholder={t('accounts_cash_label')}
                  onChange={(e) => setAmount(e.target.value)}
                />
                <input
                  className="input"
                  style={{ flex: '1 1 180px' }}
                  value={note}
                  aria-label={t('accounts_ledger_col_note')}
                  placeholder={t('accounts_ledger_col_note')}
                  maxLength={128}
                  onChange={(e) => setNote(e.target.value)}
                />
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  disabled={pending}
                  onClick={() => void submitOp()}
                >
                  {t('accounts_action_confirm')}
                </button>
              </div>
              {op === 'WITHDRAW' ? (
                <p className="small muted" style={{ margin: 0 }}>
                  {t('accounts_cash_withdraw_hint')}
                </p>
              ) : null}
            </div>
          ) : null}
        </>
      ) : null}

      {msg ? (
        <p className="small success" role="status">
          {msg}
        </p>
      ) : null}
      {error ? (
        <p className="field-error" role="alert">
          {error}
        </p>
      ) : null}

      <h3 className="panel-subtitle" style={{ marginTop: 8 }}>
        {t('accounts_ledger_title')}
      </h3>
      {ledgerLoading && !ledger ? <p className="small muted">{t('loading_general')}</p> : null}
      {ledgerError ? <p className="field-error">{ledgerError}</p> : null}
      {ledger && ledger.items.length === 0 ? (
        <p className="small muted" style={{ margin: 0 }}>
          {t('accounts_ledger_empty')}
        </p>
      ) : null}
      {ledger && ledger.items.length > 0 ? (
        <>
          <div className="table-wrap">
            <table className="data-table responsive-cards">
              <thead>
                <tr>
                  <th>{t('col_time')}</th>
                  <th>{t('accounts_ledger_col_type')}</th>
                  <th>{t('accounts_ledger_col_amount')}</th>
                  <th>{t('accounts_ledger_col_balance_after')}</th>
                  <th>{t('accounts_ledger_col_note')}</th>
                </tr>
              </thead>
              <tbody>
                {ledger.items.map((entry) => (
                  <tr key={entry.id}>
                    <td data-label={t('col_time')}>
                      {formatLocaleDateTime(entry.createdAt, lang)}
                    </td>
                    <td data-label={t('accounts_ledger_col_type')}>
                      {enumLabel(CASH_LEDGER_TYPE_LABELS, entry.type, lang)}
                    </td>
                    <td className="mono" data-label={t('accounts_ledger_col_amount')}>
                      {entry.amount}
                    </td>
                    <td className="mono" data-label={t('accounts_ledger_col_balance_after')}>
                      {entry.balanceAfter}
                    </td>
                    <td data-label={t('accounts_ledger_col_note')}>{entry.note || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="paper-audits-foot">
            <span className="small muted">
              {fillTemplate(t('paper_audit_total'), { total: ledger.total })}
            </span>
            <div className="acct-actions-row">
              <button
                type="button"
                className="btn btn-sm"
                disabled={ledgerPage <= 0 || ledgerLoading}
                onClick={() => setLedgerPage((p) => Math.max(0, p - 1))}
              >
                {t('accounts_page_prev')}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                disabled={
                  ledgerLoading ||
                  (ledgerPage + 1) * LEDGER_PAGE_SIZE >= ledger.total
                }
                onClick={() => setLedgerPage((p) => p + 1)}
              >
                {t('accounts_page_next')}
              </button>
            </div>
          </div>
        </>
      ) : null}
    </section>
  );
}
