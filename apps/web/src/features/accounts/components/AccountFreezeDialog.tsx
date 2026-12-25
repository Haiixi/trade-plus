import { useState } from 'react';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import { useI18n } from '../../../shared/i18n';
import type { DictKey } from '../../../shared/i18n';
import { accountModeOf } from '../accountFilters';
import { freezeAccount, unfreezeAccount } from '../api';
import type { AccountCore } from '../types';
import '../accounts.css';

type Props = {
  action: 'freeze' | 'unfreeze';
  account: AccountCore;
  onClose: () => void;
  /** 成功后由父页面设置全局提示并刷新详情 / 列表 / 操作记录。 */
  onDone: (message: string) => void;
};

/** 词典文案里的 {key} 占位符替换（同 AccountPage 的 fillTemplate）。 */
function fillTemplate(template: string, vars: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) =>
    key in vars ? String(vars[key]) : match,
  );
}

const FREEZE_REASON_KEYS: { value: string; key: DictKey }[] = [
  { value: 'watch', key: 'accounts_freeze_reason_watch' },
  { value: 'rekey', key: 'accounts_freeze_reason_rekey' },
  { value: 'security', key: 'accounts_freeze_reason_security' },
  { value: 'other', key: 'accounts_freeze_reason_other' },
];

/**
 * 冻结 / 解冻弹窗（需求 §4.3 / 任务 A）：
 * - 冻结：原因下拉 + 可补填 + 「同时撤销未成交挂单」默认勾选；结果提示里说明
 *   cancelledOrders（已撤挂单数）与 liveOpenOrders（交易所在途挂单需手动撤）；
 * - 解冻：确认弹窗；实盘账户授权未生效时禁用并说明（后端也会 400）。
 */
export function AccountFreezeDialog({ action, account, onClose, onDone }: Props) {
  const { lang, t } = useI18n();
  const [reasonPreset, setReasonPreset] = useState('');
  const [reasonText, setReasonText] = useState('');
  const [cancelOpenOrders, setCancelOpenOrders] = useState(true);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  const name = account.name?.trim() || account.publicId.slice(0, 8);
  const live = accountModeOf(account) === 'LIVE';
  const authNotActive = (account.authStatus ?? 'UNCONFIGURED') !== 'ACTIVE';
  const unfreezeBlocked = action === 'unfreeze' && live && authNotActive;

  async function submit() {
    setPending(true);
    setError('');
    try {
      if (action === 'freeze') {
        const custom = reasonText.trim();
        const presetLabel = reasonPreset
          ? t(FREEZE_REASON_KEYS.find((r) => r.value === reasonPreset)?.key ?? 'accounts_freeze_reason_other')
          : '';
        const reason = custom || presetLabel || undefined;
        const result = await freezeAccount(account.publicId, {
          ...(reason ? { reason } : {}),
          cancelOpenOrders,
        });
        if (result.liveOpenOrders > 0) {
          onDone(fillTemplate(t('accounts_freeze_live_open'), { count: result.liveOpenOrders }));
        } else if (result.cancelledOrders > 0) {
          onDone(fillTemplate(t('accounts_freeze_ok'), { count: result.cancelledOrders }));
        } else {
          onDone(t('accounts_freeze_ok_none'));
        }
      } else {
        await unfreezeAccount(account.publicId);
        onDone(t('accounts_unfreeze_ok'));
      }
    } catch (err) {
      setError(err instanceof ApiError ? apiErrorText(err, lang) : t('accounts_action_failed'));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="modal-backdrop is-open" role="presentation" onClick={onClose}>
      <div className="modal" role="dialog" aria-labelledby="acct-freeze-title" onClick={(e) => e.stopPropagation()}>
        <h2 id="acct-freeze-title">
          {action === 'freeze' ? t('accounts_freeze_title') : t('accounts_unfreeze_title')}
        </h2>
        <p className="small muted">
          {action === 'freeze' ? t('accounts_freeze_body') : t('accounts_unfreeze_body')}
        </p>
        <p className="small" style={{ fontWeight: 600 }}>
          {fillTemplate(
            action === 'freeze' ? t('accounts_freeze_confirm') : t('accounts_unfreeze_confirm'),
            { name },
          )}
        </p>

        {action === 'freeze' ? (
          <div className="acct-section" style={{ borderTop: 'none', paddingTop: 0 }}>
            <div className="field">
              <label htmlFor="acct-freeze-reason">{t('accounts_freeze_reason_label')}</label>
              <select
                id="acct-freeze-reason"
                className="select"
                value={reasonPreset}
                onChange={(e) => setReasonPreset(e.target.value)}
              >
                <option value="">{t('accounts_freeze_reason_placeholder')}</option>
                {FREEZE_REASON_KEYS.map(({ value, key }) => (
                  <option key={value} value={value}>
                    {t(key)}
                  </option>
                ))}
              </select>
              <input
                className="input"
                style={{ marginTop: 6 }}
                value={reasonText}
                placeholder={t('accounts_freeze_reason_placeholder')}
                maxLength={128}
                aria-label={t('accounts_freeze_reason_label')}
                onChange={(e) => setReasonText(e.target.value)}
              />
            </div>
            <label className="check-label">
              <input
                type="checkbox"
                checked={cancelOpenOrders}
                onChange={(e) => setCancelOpenOrders(e.target.checked)}
              />
              {t('accounts_freeze_cancel_orders')}
            </label>
          </div>
        ) : null}

        {unfreezeBlocked ? <p className="field-error">{t('accounts_unfreeze_auth_hint')}</p> : null}
        {error ? <p className="field-error" role="alert">{error}</p> : null}

        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={pending}>
            {t('cancel')}
          </button>
          <button
            type="button"
            className={`btn ${action === 'freeze' ? 'btn-danger' : 'btn-primary'}`}
            disabled={pending || unfreezeBlocked}
            onClick={() => void submit()}
          >
            {pending
              ? t('submitting')
              : action === 'freeze'
                ? t('accounts_action_confirm')
                : t('accounts_unfreeze_btn')}
          </button>
        </div>
      </div>
    </div>
  );
}
