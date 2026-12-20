import { useCallback, useEffect, useState } from 'react';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import {
  enumLabel,
  formatLocaleDateTime,
  ACCOUNT_AUTH_STATUS_LABELS,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { venueOptionOf, venueRequiresPassphrase } from '../accountFilters';
import { updateAccountAuthorization, verifyAccountAuthorization } from '../api';
import {
  connectionStatusReasonLabel,
  extractConnectionStatusReason,
} from '../../trades/executionFormat';
import type { AccountCore, AccountOptions } from '../types';
import '../accounts.css';
import { EgressIps } from './EgressIps';

type Props = {
  account: AccountCore;
  options: AccountOptions;
  /** 授权变化（重新录入 / 校验）后通知父页面刷新详情与列表。 */
  onChanged: () => void;
};

/**
 * 账户「授权」区（需求 §3.7 / §4.5 / 任务 A，仅实盘币圈账户渲染）：
 * - 交易所、授权状态、最近校验时间、最近错误；失效 / 待校验有醒目提示；
 * - 「重新授权」表单（按 requiresPassphrase 动态出字段；密钥不回显、提交后清空）；
 * - 「测试连接」（深币等暂不支持校验的交易所禁用并说明）；出口 IP 展示。
 */
export function AccountAuthorizationPanel({ account, options, onChanged }: Props) {
  const { lang, t } = useI18n();
  const [apiKey, setApiKey] = useState('');
  const [apiSecret, setApiSecret] = useState('');
  const [passphrase, setPassphrase] = useState('');
  const [msg, setMsg] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  const venue = account.venue ?? '';
  const venueOption = venue ? venueOptionOf(options, venue) : null;
  const venueName = venueOption
    ? lang === 'zh'
      ? venueOption.nameZh || venue
      : venueOption.nameEn || venue
    : venue;
  const needsPassphrase = venueRequiresPassphrase(options, venue);
  // DEEPCOIN 本轮已支持签名只读校验：即使旧 options 仍返回 false 也放开按钮
  const verifySupported = venue === 'DEEPCOIN' || (venueOption ? venueOption.verifySupported : true);
  const authStatus = account.authStatus ?? 'UNCONFIGURED';
  const statusReasonCode = extractConnectionStatusReason(account.statusReason, account.authError);
  const statusReasonLabel = connectionStatusReasonLabel(statusReasonCode, lang);

  // 换账户时清空表单与提示，密钥绝不跨账户残留
  useEffect(() => {
    setApiKey('');
    setApiSecret('');
    setPassphrase('');
    setMsg('');
    setError('');
  }, [account.publicId]);

  const refreshAfter = useCallback(() => {
    onChanged();
  }, [onChanged]);

  async function onReauthorize() {
    if (!apiKey.trim() || !apiSecret.trim()) {
      setError(t('accounts_auth_keys_required'));
      return;
    }
    if (needsPassphrase && !passphrase.trim()) {
      setError(t('accounts_auth_passphrase_required'));
      return;
    }
    setPending(true);
    setError('');
    setMsg('');
    try {
      await updateAccountAuthorization(account.publicId, {
        apiKey: apiKey.trim(),
        apiSecret: apiSecret.trim(),
        ...(needsPassphrase && passphrase.trim() ? { passphrase: passphrase.trim() } : {}),
      });
      // 提交后清空密钥输入框；状态变 PENDING 由后端返回
      setApiKey('');
      setApiSecret('');
      setPassphrase('');
      setMsg(t('accounts_auth_saved'));
      refreshAfter();
    } catch (err) {
      setApiKey('');
      setApiSecret('');
      setPassphrase('');
      setError(err instanceof ApiError ? apiErrorText(err, lang) : t('accounts_action_failed'));
    } finally {
      setPending(false);
    }
  }

  async function onVerify() {
    setPending(true);
    setError('');
    setMsg('');
    try {
      const next = await verifyAccountAuthorization(account.publicId);
      const verifiedOk =
        next.authStatus === 'ACTIVE' &&
        next.verified !== false &&
        !next.statusReason;
      if (verifiedOk) {
        setMsg(t('accounts_auth_test_ok'));
      } else {
        // 校验未通过：优先展示 statusReason 中文说明，其次后端最近错误，最后如实说未通过
        const reasonCode = extractConnectionStatusReason(next.statusReason, next.authError);
        const reason = connectionStatusReasonLabel(reasonCode, lang);
        setError(reason || next.authError || t('accounts_auth_verify_failed'));
      }
      refreshAfter();
    } catch (err) {
      setError(err instanceof ApiError ? apiErrorText(err, lang) : t('accounts_action_failed'));
    } finally {
      setPending(false);
    }
  }

  const authBadgeClass =
    authStatus === 'ACTIVE'
      ? 'badge badge-success'
      : authStatus === 'PENDING'
        ? 'badge badge-warn'
        : 'badge badge-danger';

  return (
    <section className="acct-panel-body" data-testid="account-authorization-panel">
      <h3 className="panel-subtitle">{t('accounts_auth_title')}</h3>

      <div className="acct-meta-grid">
        <dl className="acct-meta-item">
          <dt>{t('accounts_field_venue')}</dt>
          <dd>{venueName || '—'}</dd>
        </dl>
        <dl className="acct-meta-item">
          <dt>{t('accounts_filter_status')}</dt>
          <dd>
            {!verifySupported && authStatus === 'PENDING' ? (
              <span className="badge">{t('accounts_auth_adapter_pending')}</span>
            ) : (
              <span className={authBadgeClass}>
                {enumLabel(ACCOUNT_AUTH_STATUS_LABELS, authStatus, lang)}
              </span>
            )}
          </dd>
        </dl>
        <dl className="acct-meta-item">
          <dt>{t('accounts_auth_last_verified')}</dt>
          <dd>{formatLocaleDateTime(account.authVerifiedAt, lang)}</dd>
        </dl>
      </div>
      {account.authError ? (
        <p className="small muted" style={{ margin: 0 }}>
          {t('accounts_auth_last_error')}：{account.authError}
        </p>
      ) : null}
      {statusReasonLabel ? (
        <p className="small muted" style={{ margin: 0 }} data-testid="accounts-auth-status-reason">
          {t('accounts_auth_status_reason')}：{statusReasonLabel}
        </p>
      ) : null}
      {venue === 'DEEPCOIN' ? (
        <p className="small muted" style={{ margin: 0 }} data-testid="accounts-deepcoin-network-note">
          {t('accounts_deepcoin_mainnet_note')}
        </p>
      ) : null}

      {authStatus === 'INVALID' ? (
        <p className="field-error" role="alert">
          {t('accounts_auth_invalid_notice')}
        </p>
      ) : null}
      {authStatus === 'PENDING' ? (
        <p className="small" style={{ color: 'var(--warn)', margin: 0 }}>
          {verifySupported
            ? t('accounts_auth_pending_notice')
            : t('accounts_auth_test_unsupported')}
        </p>
      ) : null}
      {authStatus === 'UNCONFIGURED' ? (
        <p className="small muted" style={{ margin: 0 }}>
          {t('accounts_auth_unconfigured_notice')}
        </p>
      ) : null}

      <details className="paper-collapsible">
        <summary>{t('accounts_reauth_title')}</summary>
        <div className="acct-section">
          <p className="small muted" style={{ margin: 0 }}>
            {t('accounts_reauth_hint')}
          </p>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="acct-reauth-apikey">{t('accounts_field_api_key')}</label>
              <input
                id="acct-reauth-apikey"
                className="input mono"
                type="password"
                autoComplete="off"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="acct-reauth-apisecret">{t('accounts_field_api_secret')}</label>
              <input
                id="acct-reauth-apisecret"
                className="input mono"
                type="password"
                autoComplete="off"
                value={apiSecret}
                onChange={(e) => setApiSecret(e.target.value)}
              />
            </div>
            {needsPassphrase ? (
              <div className="field field-span-2">
                <label htmlFor="acct-reauth-passphrase">{t('accounts_field_passphrase')}</label>
                <input
                  id="acct-reauth-passphrase"
                  className="input mono"
                  type="password"
                  autoComplete="off"
                  value={passphrase}
                  onChange={(e) => setPassphrase(e.target.value)}
                />
              </div>
            ) : null}
          </div>
          <div className="acct-actions-row">
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={pending}
              onClick={() => void onReauthorize()}
            >
              {t('accounts_auth_submit')}
            </button>
            {verifySupported ? (
              <button
                type="button"
                className="btn btn-sm"
                disabled={pending}
                onClick={() => void onVerify()}
              >
                {t('accounts_auth_test_btn')}
              </button>
            ) : null}
          </div>
          {!verifySupported ? (
            <p className="small muted" style={{ margin: 0 }}>
              {t('accounts_auth_test_unsupported')}
            </p>
          ) : null}
        </div>
      </details>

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

      <EgressIps options={options} />
    </section>
  );
}
