import { useEffect, useState, type FormEvent } from 'react';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import {
  enumLabel,
  optionWithCode,
  ACCOUNT_CATEGORY_LABELS,
  ASSET_CLASS_LABELS,
  CONNECTION_STATUS_LABELS,
  EXEC_ENV_LABELS,
  NETWORK_LABELS,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import type { DictKey } from '../../../shared/i18n';
import type { AssetClass } from '../../paper/types';
import { fetchConnections } from '../../exchange/api';
import type { Connection } from '../../exchange/types';
import { reusableConnections, venueOptionOf, venueRequiresPassphrase } from '../accountFilters';
import {
  canGoNextAccountCreate,
  goBackAccountCreate,
  goNextAccountCreate,
  initialAccountCreateFlow,
  selectAccountCategory,
  selectAccountMode,
  type AccountCreateFlowState,
} from '../accountCreateFlow';
import { createAccountV2 } from '../api';
import { feeRateErrorKey, percentInputToRate } from '../feeRate';
import '../accounts.css';
import { EgressIps } from './EgressIps';
import type { AccountCategory, AccountMode, AccountOptions, AccountView } from '../types';

type Props = {
  options: AccountOptions;
  /** 预选市场（来自 ?ac=），仅自有账户可改。 */
  defaultAssetClass: AssetClass;
  onCreated: (account: AccountView) => void;
  onClose: () => void;
};

/** 按交易所返回「如何获取」指引的词典 key；未收录的交易所不显示指引。 */
function guideKeyForVenue(venue: string): DictKey | null {
  if (venue === 'DEEPCOIN') return 'accounts_guide_deepcoin';
  if (venue === 'BINANCE') return 'accounts_guide_binance';
  if (venue.startsWith('OKX')) return 'accounts_guide_okx';
  return null;
}

/**
 * 三步新建账户（需求 §4.1 / 任务 A）：
 * 1 选类别（自有 / 币圈 / A 股置灰）；2 选模式（自有固定模拟）；3 按类别出字段。
 * - 实盘必须录入授权（按 requiresPassphrase 动态出 Passphrase），勾选权限确认后才能提交；
 * - 密钥输入框 type=password、提交后立即清空，任何界面都不回显密钥；
 * - 提交报错用 apiErrorText 显示后端中文原因。
 */
export function AccountCreateModal({ options, defaultAssetClass, onCreated, onClose }: Props) {
  const { lang, t } = useI18n();
  const [flow, setFlow] = useState<AccountCreateFlowState>(() => initialAccountCreateFlow());
  const { step, category, mode } = flow;

  const [name, setName] = useState('');
  const [assetClass, setAssetClass] = useState<AssetClass>(defaultAssetClass);
  const [cash, setCash] = useState(options.defaultPaperCash || '10000');
  const [venue, setVenue] = useState('');
  const [network, setNetwork] = useState<'MAINNET' | 'TESTNET'>('MAINNET');
  const [notes, setNotes] = useState('');
  // 每边手续费率（百分数文本；空 = 使用后端默认，不写进请求体）
  const [feeRateValue, setFeeRateValue] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [apiSecret, setApiSecret] = useState('');
  const [passphrase, setPassphrase] = useState('');
  const [ackLive, setAckLive] = useState(false);
  // R1（Q-8）：实盘授权两条路——新录密钥（默认）或复用已有连接
  const [authSource, setAuthSource] = useState<'new' | 'existing'>('new');
  const [connections, setConnections] = useState<Connection[]>([]);
  const [connectionsLoading, setConnectionsLoading] = useState(false);
  const [connectionsError, setConnectionsError] = useState(false);
  const [selectedConnectionId, setSelectedConnectionId] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  const needsPassphrase = venueRequiresPassphrase(options, venue);
  const venueOption = venueOptionOf(options, venue);
  const guideKey = venue ? guideKeyForVenue(venue) : null;
  // 该交易所可复用的连接（Q-8）；列表加载失败不阻断新建——回退「新录 API Key」
  const reusable = venue ? reusableConnections(connections, venue) : [];
  // 费率即时校验：填了才进请求体；非法时禁止提交。
  const feeRateParsed = percentInputToRate(feeRateValue);
  const feeRateError = feeRateParsed.ok ? null : feeRateErrorKey(feeRateParsed.reason);

  useEffect(() => {
    if (!(category === 'CRYPTO' && mode === 'LIVE' && step === 3)) return;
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
          setAuthSource('new');
        }
      })
      .finally(() => {
        if (!cancelled) setConnectionsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [category, mode, step]);

  function pickCategory(next: AccountCategory) {
    if (next === 'A_SHARE') return; // 暂未开放（aShareOpen=false 时不给入口）
    setFlow((current) => selectAccountCategory(current, next));
    setError('');
  }

  function pickMode(next: AccountMode) {
    setFlow((current) => selectAccountMode(current, next));
    setError('');
  }

  function goBack() {
    setFlow((current) => goBackAccountCreate(current));
    setError('');
  }

  function goNext() {
    setFlow((current) => goNextAccountCreate(current));
    setError('');
  }

  function validateStep3(): string {
    if (!category) return t('accounts_create_failed');
    if (!name.trim()) return t('accounts_field_name_required');
    const cashNumber = Number(cash.trim());
    if (!cash.trim() || !Number.isFinite(cashNumber) || cashNumber <= 0) {
      return t('accounts_cash_invalid');
    }
    if (!feeRateParsed.ok) return t(feeRateErrorKey(feeRateParsed.reason));
    if (category === 'CRYPTO') {
      if (!venue) return t('accounts_venue_required');
      if (mode === 'LIVE') {
        if (!ackLive) return t('accounts_live_ack_required');
        if (authSource === 'existing') {
          // 复用已有连接：只要求选中一条
          if (!selectedConnectionId) return t('accounts_conn_pick_required');
        } else {
          if (!apiKey.trim() || !apiSecret.trim()) return t('accounts_auth_keys_required');
          if (needsPassphrase && !passphrase.trim()) return t('accounts_auth_passphrase_required');
        }
      }
    }
    return '';
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const invalid = validateStep3();
    if (invalid) {
      setError(invalid);
      return;
    }
    setError('');
    setPending(true);
    try {
      const trimmedNotes = notes.trim();
      // 费率：填了才带（清除 / 空串不出现 = 后端默认）
      const feeRateField =
        feeRateParsed.ok && feeRateParsed.rate != null ? { feeRate: feeRateParsed.rate } : {};
      const body =
        category === 'OWN'
          ? {
              category: 'OWN' as const,
              assetClass,
              name: name.trim(),
              cash: cash.trim(),
              ...(trimmedNotes ? { notes: trimmedNotes } : {}),
              ...feeRateField,
            }
          : mode === 'PAPER'
            ? {
                category: 'CRYPTO' as const,
                mode: 'PAPER' as const,
                name: name.trim(),
                cash: cash.trim(),
                venue,
                ...(trimmedNotes ? { notes: trimmedNotes } : {}),
                ...feeRateField,
              }
            : authSource === 'existing'
              ? {
                  // 复用已有连接（Q-8）：不带 authorization，网络随连接走
                  category: 'CRYPTO' as const,
                  mode: 'LIVE' as const,
                  name: name.trim(),
                  cash: cash.trim(),
                  venue,
                  connectionPublicId: selectedConnectionId,
                  ...(trimmedNotes ? { notes: trimmedNotes } : {}),
                  ...feeRateField,
                }
              : {
                  category: 'CRYPTO' as const,
                  mode: 'LIVE' as const,
                  name: name.trim(),
                  cash: cash.trim(),
                  venue,
                  network,
                  authorization: {
                    apiKey: apiKey.trim(),
                    apiSecret: apiSecret.trim(),
                    ...(needsPassphrase && passphrase.trim() ? { passphrase: passphrase.trim() } : {}),
                  },
                  ...(trimmedNotes ? { notes: trimmedNotes } : {}),
                  ...feeRateField,
                };
      const account = await createAccountV2(body);
      // 提交后清空密钥输入框（成功后弹窗关闭，失败后留在表单重填）。
      setApiKey('');
      setApiSecret('');
      setPassphrase('');
      setAckLive(false);
      onCreated(account);
    } catch (err) {
      setApiKey('');
      setApiSecret('');
      setPassphrase('');
      setError(err instanceof ApiError ? apiErrorText(err, lang) : t('accounts_create_failed'));
    } finally {
      setPending(false);
    }
  }

  const stepsLabel = [t('accounts_create_step_category'), t('accounts_create_step_mode'), t('accounts_create_step_info')];

  return (
    <div className="modal-backdrop is-open" role="presentation" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-labelledby="acct-create-title"
        style={{ width: 'min(640px, 100%)' }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="panel-head">
          <h2 id="acct-create-title" className="panel-title">
            {t('accounts_create_title')}
          </h2>
        </div>

        <div className="acct-steps" aria-hidden="true">
          {stepsLabel.map((label, index) => (
            <span key={label} className={`acct-step${step === index + 1 ? ' is-active' : ''}`}>
              {label}
            </span>
          ))}
        </div>

        {step === 1 ? (
          <div className="acct-cards">
            <button type="button" className="acct-card" onClick={() => pickCategory('OWN')}>
              <span className="acct-card-title">
                {enumLabel(ACCOUNT_CATEGORY_LABELS, 'OWN', lang)}
              </span>
              <span className="acct-card-desc">{t('accounts_cat_own_desc')}</span>
            </button>
            <button type="button" className="acct-card" onClick={() => pickCategory('CRYPTO')}>
              <span className="acct-card-title">
                {enumLabel(ACCOUNT_CATEGORY_LABELS, 'CRYPTO', lang)}
              </span>
              <span className="acct-card-desc">{t('accounts_cat_crypto_desc')}</span>
            </button>
            <div
              className="acct-card is-disabled"
              role="presentation"
              title={t('accounts_cat_ashare_unavailable')}
            >
              <span className="acct-card-title">
                {enumLabel(ACCOUNT_CATEGORY_LABELS, 'A_SHARE', lang)}
                <span className="badge badge-warn">{t('accounts_cat_ashare_unavailable')}</span>
              </span>
              <span className="acct-card-desc">{t('accounts_cat_ashare_hint')}</span>
            </div>
          </div>
        ) : null}

        {step === 2 && category ? (
          category === 'OWN' ? (
            <div className="acct-cards">
              <div className="acct-card is-selected" role="presentation">
                <span className="acct-card-title">
                  {enumLabel(EXEC_ENV_LABELS, 'PAPER', lang)}
                </span>
                <span className="acct-card-desc">{t('accounts_mode_own_fixed')}</span>
              </div>
            </div>
          ) : (
            <div className="acct-cards">
              <button type="button" className="acct-card" onClick={() => pickMode('PAPER')}>
                <span className="acct-card-title">
                  {enumLabel(EXEC_ENV_LABELS, 'PAPER', lang)}
                </span>
                <span className="acct-card-desc">{t('accounts_mode_paper_hint')}</span>
              </button>
              <button type="button" className="acct-card" onClick={() => pickMode('LIVE')}>
                <span className="acct-card-title">
                  {enumLabel(EXEC_ENV_LABELS, 'LIVE', lang)}
                </span>
                <span className="acct-card-desc">{t('accounts_mode_live_hint')}</span>
              </button>
            </div>
          )
        ) : null}

        {step === 3 && category ? (
          <form className="form-grid" onSubmit={(e) => void onSubmit(e)}>
            <div className="field">
              <label htmlFor="acct-create-name">{t('accounts_field_name')}</label>
              <input
                id="acct-create-name"
                className="input"
                value={name}
                onChange={(e) => setName(e.target.value)}
                maxLength={64}
                required
              />
            </div>
            {category === 'OWN' ? (
              <div className="field">
                <label htmlFor="acct-create-market">{t('accounts_field_market')}</label>
                <select
                  id="acct-create-market"
                  className="select"
                  value={assetClass}
                  onChange={(e) => setAssetClass(e.target.value as AssetClass)}
                >
                  <option value="CN_STOCK">{enumLabel(ASSET_CLASS_LABELS, 'CN_STOCK', lang)}</option>
                  <option value="CRYPTO">{enumLabel(ASSET_CLASS_LABELS, 'CRYPTO', lang)}</option>
                </select>
              </div>
            ) : (
              <div className="field">
                <label htmlFor="acct-create-venue">{t('accounts_field_venue')}</label>
                <select
                  id="acct-create-venue"
                  className="select"
                  value={venue}
                  onChange={(e) => {
                    const nextVenue = e.target.value;
                    setVenue(nextVenue);
                    // 换交易所后 passphrase 可能不再需要，清掉避免把口令发给别的交易所
                    if (!venueRequiresPassphrase(options, nextVenue)) setPassphrase('');
                    // 换交易所：清掉已选连接；新交易所无可复用连接时回退「新录 API Key」
                    setSelectedConnectionId('');
                    if (reusableConnections(connections, nextVenue).length === 0) setAuthSource('new');
                  }}
                  required
                >
                  <option value="">{t('accounts_venue_required')}</option>
                  {options.venues.map((v) => (
                    <option key={v.venue} value={v.venue}>
                      {lang === 'zh' ? v.nameZh || v.venue : v.nameEn || v.venue}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <div className="field field-span-2">
              <label htmlFor="acct-create-cash">
                {category === 'OWN'
                  ? t('accounts_cash_label')
                  : mode === 'PAPER'
                    ? t('accounts_cash_paper_label')
                    : t('accounts_cash_live_label')}
              </label>
              <input
                id="acct-create-cash"
                className="input mono"
                value={cash}
                inputMode="decimal"
                onChange={(e) => setCash(e.target.value)}
                required
              />
              {category === 'CRYPTO' && mode === 'LIVE' ? (
                <p className="small muted" style={{ margin: '4px 0 0' }}>
                  {t('accounts_cash_live_hint')}
                </p>
              ) : null}
            </div>

            {category === 'CRYPTO' && mode === 'LIVE' ? (
              <div className="acct-section field-span-2">
                <p className="acct-section-title">{t('accounts_auth_title')}</p>

                {/* R1（需求 §2.4 / Q-8）：授权两条路——新录密钥（默认）或复用已有连接 */}
                <div className="acct-section" style={{ borderTop: 'none', paddingTop: 0, gap: 6 }}>
                  <label className="check-label">
                    <input
                      type="radio"
                      name="acct-auth-source"
                      checked={authSource === 'new'}
                      onChange={() => setAuthSource('new')}
                    />
                    {t('accounts_auth_source_new')}
                  </label>
                  <label className="check-label">
                    <input
                      type="radio"
                      name="acct-auth-source"
                      checked={authSource === 'existing'}
                      disabled={!connectionsLoading && reusable.length === 0}
                      onChange={() => setAuthSource('existing')}
                    />
                    {t('accounts_auth_source_existing')}
                  </label>
                  {!connectionsLoading && reusable.length === 0 ? (
                    <p className="small muted" style={{ margin: 0 }}>
                      {t('accounts_conn_none_reusable')}
                    </p>
                  ) : null}
                  {connectionsError ? (
                    <p className="small muted" style={{ margin: 0 }}>
                      {t('accounts_conn_load_failed')}
                    </p>
                  ) : null}
                  {authSource === 'existing' ? (
                    connectionsLoading ? (
                      <p className="small muted" style={{ margin: 0 }}>
                        {t('loading_general')}
                      </p>
                    ) : (
                      <div role="radiogroup" aria-label={t('accounts_auth_source_existing')} style={{ display: 'grid', gap: 6 }}>
                        {reusable.map((c) => (
                          <label className="check-label" key={c.publicId}>
                            <input
                              type="radio"
                              name="acct-existing-connection"
                              checked={selectedConnectionId === c.publicId}
                              onChange={() => setSelectedConnectionId(c.publicId)}
                            />
                            {(c.label?.trim() || c.venue) +
                              ' · ' +
                              enumLabel(NETWORK_LABELS, c.network, lang) +
                              ' · ' +
                              enumLabel(CONNECTION_STATUS_LABELS, c.status, lang)}
                          </label>
                        ))}
                      </div>
                    )
                  ) : null}
                </div>

                {authSource === 'new' ? (
                  <div className="form-grid">
                    <div className="field">
                      <label htmlFor="acct-create-apikey">{t('accounts_field_api_key')}</label>
                      <input
                        id="acct-create-apikey"
                        className="input mono"
                        type="password"
                        autoComplete="off"
                        value={apiKey}
                        onChange={(e) => setApiKey(e.target.value)}
                        required
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="acct-create-apisecret">{t('accounts_field_api_secret')}</label>
                      <input
                        id="acct-create-apisecret"
                        className="input mono"
                        type="password"
                        autoComplete="off"
                        value={apiSecret}
                        onChange={(e) => setApiSecret(e.target.value)}
                        required
                      />
                    </div>
                    {needsPassphrase ? (
                      <div className="field field-span-2">
                        <label htmlFor="acct-create-passphrase">{t('accounts_field_passphrase')}</label>
                        <input
                          id="acct-create-passphrase"
                          className="input mono"
                          type="password"
                          autoComplete="off"
                          value={passphrase}
                          onChange={(e) => setPassphrase(e.target.value)}
                          required
                        />
                      </div>
                    ) : null}
                    <div className="field field-span-2">
                      <label htmlFor="acct-create-network">{t('accounts_field_network')}</label>
                      <select
                        id="acct-create-network"
                        className="select"
                        value={network}
                        onChange={(e) => setNetwork(e.target.value as 'MAINNET' | 'TESTNET')}
                      >
                        <option value="MAINNET">{optionWithCode(NETWORK_LABELS, 'MAINNET', lang)}</option>
                        <option value="TESTNET">{optionWithCode(NETWORK_LABELS, 'TESTNET', lang)}</option>
                      </select>
                    </div>
                  </div>
                ) : null}

                <label className="check-label" style={{ marginTop: 8 }}>
                  <input
                    type="checkbox"
                    checked={ackLive}
                    onChange={(e) => setAckLive(e.target.checked)}
                  />
                  {t('accounts_live_ack_label')}
                </label>

                <EgressIps options={options} />

                {guideKey ? (
                  <details>
                    <summary className="small" style={{ cursor: 'pointer' }}>
                      {t('accounts_guide_toggle')}
                    </summary>
                    <p className="small muted" style={{ whiteSpace: 'pre-line', margin: '8px 0 0' }}>
                      {t(guideKey)}
                    </p>
                  </details>
                ) : null}

                <p className="small" style={{ margin: 0 }}>
                  {venueOption?.docUrl ? (
                    <>
                      <a href={venueOption.docUrl} target="_blank" rel="noreferrer">
                        {t('accounts_doc_link')}
                      </a>
                      {' · '}
                    </>
                  ) : null}
                  {venueOption?.helpUrl ? (
                    <a href={venueOption.helpUrl} target="_blank" rel="noreferrer">
                      {t('accounts_help_link')}
                    </a>
                  ) : null}
                </p>
              </div>
            ) : null}

            <div className="field field-span-2">
              <label htmlFor="acct-create-fee-rate">{t('account_fee_rate_label')}</label>
              <input
                id="acct-create-fee-rate"
                className="input mono"
                style={{ maxWidth: 220 }}
                value={feeRateValue}
                inputMode="decimal"
                placeholder={t('account_fee_rate_placeholder')}
                aria-invalid={feeRateError != null}
                onChange={(e) => setFeeRateValue(e.target.value)}
              />
              <p className="small muted" style={{ margin: 0 }}>
                {t('account_fee_rate_hint')}
              </p>
              {feeRateError ? (
                <p className="field-error" role="alert" data-testid="acct-create-fee-rate-error">
                  {t(feeRateError)}
                </p>
              ) : null}
            </div>

            <div className="field field-span-2">
              <label htmlFor="acct-create-notes">{t('accounts_field_notes')}</label>
              <input
                id="acct-create-notes"
                className="input"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                maxLength={500}
              />
            </div>

            {error ? (
              <p className="field-error field-span-2" role="alert">
                {error}
              </p>
            ) : null}
            <div className="field field-span-2 acct-actions-row">
              <button
                type="button"
                className="btn"
                onClick={goBack}
                disabled={pending}
              >
                {t('accounts_create_back')}
              </button>
              <button type="submit" className="btn btn-primary" disabled={pending || feeRateError != null}>
                {t('accounts_create_submit')}
              </button>
              <button type="button" className="btn btn-ghost" onClick={onClose} disabled={pending}>
                {t('cancel')}
              </button>
            </div>
          </form>
        ) : null}

        {step < 3 ? (
          <div className="acct-actions-row" style={{ marginTop: 12 }}>
            {step === 2 ? (
              <button type="button" className="btn" onClick={goBack}>
                {t('accounts_create_back')}
              </button>
            ) : null}
            {canGoNextAccountCreate(flow) ? (
              <button type="button" className="btn btn-primary" onClick={goNext}>
                {t('accounts_create_next')}
              </button>
            ) : null}
            <button type="button" className="btn btn-ghost" onClick={onClose}>
              {t('cancel')}
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
