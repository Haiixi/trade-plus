import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import {
  enumLabel,
  CONNECTION_STATUS_LABELS,
  NETWORK_LABELS,
  optionWithCode,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { loadAccountOptions } from '../../accounts/api';
import { connectionStatusReasonLabel } from '../../trades/executionFormat';
import { getSettings, putSettings, type AgentSettings } from '../../agent/api';
import {
  createConnection,
  deleteConnection,
  fetchConnections,
  verifyConnection,
} from '../../exchange/api';
import { isTestConnectionLabel } from '../../exchange/testConnections';
import type { Connection, Network, Venue } from '../../exchange/types';
import {
  fetchRecomputeJob,
  importCsv,
  startRecompute,
} from '../../markets/api';
import { AccountStrategyLinks } from '../../paper/components/AccountStrategyLinks';
import type { AssetClass, CandleInterval, RecomputeJob } from '../../markets/types';
import { AppShell } from '../../shell/AppShell';
import { useAuth } from '../AuthContext';

/** 把词典文案里的 {key} 占位符替换成实际值（未提供的键原样保留）。 */
function fillTemplate(template: string, vars: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) =>
    key in vars ? String(vars[key]) : match,
  );
}

export function AccountPage() {
  const { lang, t } = useI18n();
  const { user, refreshMe, logout, logoutAll, changePassword } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [oldPassword, setOldPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [pending, setPending] = useState(false);

  const [instrumentsFile, setInstrumentsFile] = useState<File | null>(null);
  const [candlesFile, setCandlesFile] = useState<File | null>(null);
  const [importMsg, setImportMsg] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);

  const [recomputeAssetClass, setRecomputeAssetClass] = useState<AssetClass>('CN_STOCK');
  const [recomputeIntervals, setRecomputeIntervals] = useState<CandleInterval[]>(['1d']);
  const [job, setJob] = useState<RecomputeJob | null>(null);
  const [recomputeMsg, setRecomputeMsg] = useState<string | null>(null);
  const pollRef = useRef<number | null>(null);

  const [connections, setConnections] = useState<Connection[]>([]);
  const [connMsg, setConnMsg] = useState<string | null>(null);
  const [connPending, setConnPending] = useState(false);
  const [cleanupPending, setCleanupPending] = useState(false);
  const [showConnModal, setShowConnModal] = useState(false);
  const [showAllConns, setShowAllConns] = useState(false);
  // Q-9：新后端下连接区块只读（新增 / 校验 / 删除 / 清理移到「账户」页的实盘账户）。
  // 探测 /api/v1/accounts/options：404 = 旧后端，保持原有全部入口可用。
  const [connOptionsState, setConnOptionsState] = useState<'loading' | 'new' | 'legacy'>('loading');
  const [connForm, setConnForm] = useState({
    venue: 'BINANCE' as Venue,
    network: 'TESTNET' as Network,
    label: '',
    permissions: 'SPOT_READ,SPOT_TRADE',
    apiKey: '',
    apiSecret: '',
    passphrase: '',
  });

  const [agentSettings, setAgentSettings] = useState<AgentSettings | null>(null);
  const [agentLlmForm, setAgentLlmForm] = useState({
    enabled: false,
    baseUrl: '',
    apiKey: '',
    model: 'gpt-4o-mini',
    path: '/v1/chat/completions',
  });
  const [agentLlmMsg, setAgentLlmMsg] = useState<string | null>(null);
  const [agentLlmPending, setAgentLlmPending] = useState(false);

  const loadConnections = useCallback(async () => {
    try {
      setConnections(await fetchConnections());
    } catch (err) {
      if (err instanceof ApiError) setConnMsg(apiErrorText(err, lang));
      else setConnMsg('加载交易所连接失败');
    }
  }, [lang]);

  const loadAgentSettings = useCallback(async () => {
    try {
      const next = await getSettings();
      setAgentSettings(next);
      setAgentLlmForm({
        enabled: next.enabled,
        baseUrl: next.baseUrl,
        apiKey: '',
        model: next.model || 'gpt-4o-mini',
        path: next.path || '/v1/chat/completions',
      });
    } catch (err) {
      if (err instanceof ApiError) setAgentLlmMsg(apiErrorText(err, lang));
      else setAgentLlmMsg('加载 Agent LLM 配置失败');
    }
  }, [lang]);

  useEffect(() => {
    refreshMe().catch((err) => {
      if (err instanceof ApiError) {
        setError(apiErrorText(err, lang));
      }
    });
    void loadConnections();
    void loadAgentSettings();
  }, [refreshMe, loadConnections, loadAgentSettings, lang]);

  useEffect(() => {
    let cancelled = false;
    loadAccountOptions()
      .then(() => {
        if (!cancelled) setConnOptionsState('new');
      })
      .catch(() => {
        // 404（旧后端）或探测失败：保持原有交互不变
        if (!cancelled) setConnOptionsState('legacy');
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (window.location.hash === '#agent-llm') {
      document.getElementById('agent-llm')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, [agentSettings]);

  useEffect(() => {
    return () => {
      if (pollRef.current != null) window.clearInterval(pollRef.current);
    };
  }, []);

  async function onLogout() {
    setPending(true);
    try {
      await logout();
      navigate('/login', { replace: true });
    } finally {
      setPending(false);
    }
  }

  async function onLogoutAll() {
    setPending(true);
    try {
      await logoutAll();
      navigate('/login', { replace: true });
    } finally {
      setPending(false);
    }
  }

  async function onSaveAgentLlm(e: FormEvent) {
    e.preventDefault();
    setAgentLlmMsg(null);
    setAgentLlmPending(true);
    try {
      const next = await putSettings({
        enabled: agentLlmForm.enabled,
        baseUrl: agentLlmForm.baseUrl.trim(),
        model: agentLlmForm.model.trim() || 'gpt-4o-mini',
        path: agentLlmForm.path.trim() || '/v1/chat/completions',
        ...(agentLlmForm.apiKey.trim() ? { apiKey: agentLlmForm.apiKey.trim() } : {}),
      });
      setAgentSettings(next);
      setAgentLlmForm({
        enabled: next.enabled,
        baseUrl: next.baseUrl,
        apiKey: '',
        model: next.model,
        path: next.path,
      });
      setAgentLlmMsg('已保存 Agent LLM 配置');
    } catch (err) {
      if (err instanceof ApiError) setAgentLlmMsg(apiErrorText(err, lang));
      else setAgentLlmMsg('保存失败');
    } finally {
      setAgentLlmPending(false);
    }
  }

  async function onChangePassword(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setPending(true);
    try {
      await changePassword(oldPassword, newPassword);
      navigate('/login', { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(apiErrorText(err, lang));
      } else {
        setError('改密失败');
      }
    } finally {
      setPending(false);
    }
  }

  async function onCreateConnection(e: FormEvent) {
    e.preventDefault();
    setConnMsg(null);
    setConnPending(true);
    try {
      const label = connForm.label.trim();
      const passphrase = connForm.passphrase.trim();
      await createConnection({
        venue: connForm.venue,
        network: connForm.network,
        permissions: connForm.permissions.trim(),
        apiKey: connForm.apiKey,
        apiSecret: connForm.apiSecret,
        ...(label ? { label } : {}),
        ...(passphrase ? { passphrase } : {}),
      });
      setConnForm((f) => ({ ...f, apiKey: '', apiSecret: '', passphrase: '' }));
      setConnMsg('已添加连接');
      setShowConnModal(false);
      await loadConnections();
    } catch (err) {
      if (err instanceof ApiError) setConnMsg(apiErrorText(err, lang));
      else setConnMsg('添加连接失败');
    } finally {
      setConnPending(false);
    }
  }

  async function onVerifyConnection(publicId: string) {
    setConnMsg(null);
    setConnPending(true);
    try {
      const next = await verifyConnection(publicId);
      setConnections((prev) => prev.map((c) => (c.publicId === publicId ? next : c)));
      const reason = connectionStatusReasonLabel(next.statusReason, lang);
      const verifiedOk =
        next.status === 'ACTIVE' && next.verified !== false && !next.statusReason;
      setConnMsg(verifiedOk ? '校验通过' : reason || next.lastError || '校验未通过');
    } catch (err) {
      if (err instanceof ApiError) setConnMsg(apiErrorText(err, lang));
      else setConnMsg('校验失败');
    } finally {
      setConnPending(false);
    }
  }

  async function onDeleteConnection(connection: Connection) {
    const label = connection.label?.trim() || `${connection.venue} ${connection.network}`;
    if (!window.confirm(`确定删除连接「${label}」？此操作不可恢复。`)) return;
    setConnMsg(null);
    setConnPending(true);
    try {
      await deleteConnection(connection.publicId);
      setConnections((prev) => prev.filter((c) => c.publicId !== connection.publicId));
      setConnMsg('已删除连接');
    } catch (err) {
      if (err instanceof ApiError) setConnMsg(apiErrorText(err, lang));
      else setConnMsg('删除失败');
    } finally {
      setConnPending(false);
    }
  }

  /** R7 批量清理：确认后逐条删除测试连接，全部结束统一刷新并写结果消息（失败项如实列出）。 */
  async function onCleanupTestConnections() {
    const targets = connections.filter((c) => isTestConnectionLabel(c.label));
    if (targets.length === 0) return;
    const connName = (c: Connection) => c.label?.trim() || `${c.venue} ${c.network}`;
    const sep = lang === 'zh' ? '、' : ', ';
    const names = targets.map(connName);
    // 确认文案最多列 5 个名称，超出部分用「等 N 个」收尾。
    let namesText = names.slice(0, 5).join(sep);
    if (names.length > 5) {
      namesText += fillTemplate(t('conn_cleanup_confirm_more'), { count: names.length });
    }
    if (
      !window.confirm(
        fillTemplate(t('conn_cleanup_confirm'), {
          count: names.length,
          names: namesText,
        }),
      )
    ) {
      return; // 取消确认：不发任何请求。
    }
    setConnMsg(null);
    setCleanupPending(true);
    let deleted = 0;
    const failed: string[] = [];
    for (const target of targets) {
      try {
        await deleteConnection(target.publicId);
        deleted += 1;
      } catch {
        failed.push(connName(target));
      }
    }
    await loadConnections();
    setCleanupPending(false);
    setConnMsg(
      failed.length === 0
        ? fillTemplate(t('conn_cleanup_done'), { count: deleted })
        : fillTemplate(t('conn_cleanup_partial'), {
            ok: deleted,
            fail: failed.length,
            names: failed.join(sep),
          }),
    );
  }

  async function onImport(e: FormEvent) {
    e.preventDefault();
    setImportMsg(null);
    setError(null);
    if (!instrumentsFile && !candlesFile) {
      setImportMsg('请至少选择 instruments 或 candles CSV');
      return;
    }
    setImporting(true);
    try {
      const res = await importCsv({
        instruments: instrumentsFile,
        candles: candlesFile,
      });
      setImportMsg(
        `导入成功：instruments ${res.instrumentsUpserted} · candles ${res.candlesUpserted}` +
          ` · categories ${res.categoriesUpserted} · memberships ${res.membershipsUpserted}`,
      );
      setInstrumentsFile(null);
      setCandlesFile(null);
    } catch (err) {
      if (err instanceof ApiError) setImportMsg(apiErrorText(err, lang));
      else setImportMsg('导入失败');
    } finally {
      setImporting(false);
    }
  }

  function toggleInterval(iv: CandleInterval) {
    setRecomputeIntervals((prev) =>
      prev.includes(iv) ? prev.filter((x) => x !== iv) : [...prev, iv],
    );
  }

  function startPolling(jobId: string) {
    if (pollRef.current != null) window.clearInterval(pollRef.current);
    const tick = async () => {
      try {
        const next = await fetchRecomputeJob(jobId);
        setJob(next);
        if (
          next.status === 'SUCCEEDED' ||
          next.status === 'FAILED' ||
          next.status === 'CANCELLED'
        ) {
          if (pollRef.current != null) {
            window.clearInterval(pollRef.current);
            pollRef.current = null;
          }
        }
      } catch (err) {
        if (err instanceof ApiError) setRecomputeMsg(apiErrorText(err, lang));
        if (pollRef.current != null) {
          window.clearInterval(pollRef.current);
          pollRef.current = null;
        }
      }
    };
    void tick();
    pollRef.current = window.setInterval(() => void tick(), 1500);
  }

  async function onRecompute(e: FormEvent) {
    e.preventDefault();
    setRecomputeMsg(null);
    setError(null);
    if (recomputeIntervals.length === 0) {
      setRecomputeMsg('请至少选择一个周期');
      return;
    }
    try {
      const { jobId } = await startRecompute({
        assetClass: recomputeAssetClass,
        intervals: recomputeIntervals,
      });
      setRecomputeMsg(`已创建任务 ${jobId}`);
      startPolling(jobId);
    } catch (err) {
      if (err instanceof ApiError) setRecomputeMsg(apiErrorText(err, lang));
      else setRecomputeMsg('提交失败');
    }
  }

  // R7：列表中的测试连接（名称以测试前缀开头），决定「清理测试连接」按钮是否出现。
  const testConns = connections.filter((c) => isTestConnectionLabel(c.label));
  // Q-9：新后端下本区块只读；旧后端（404）保持原有全部操作
  const connReadOnly = connOptionsState === 'new';
  const connActionsVisible = connOptionsState === 'legacy';

  return (
    <AppShell activeNav="account">
      <div className="page settings-page">
        <header className="page-header">
          <div>
            <h1 className="page-title">账户设置</h1>
            <p className="page-subtitle">账号安全、AI 模型、交易所连接与数据工具。</p>
          </div>
        </header>

        {user ? (
          <section className="placeholder-panel">
            <p style={{ marginTop: 0 }}>
              <strong>邮箱</strong> {user.email}
            </p>
            <details className="small muted">
              <summary style={{ cursor: 'pointer' }}>账户信息</summary>
              <p>
                <strong>账户 ID</strong> <span className="mono">{user.publicId}</span>
              </p>
              <p>
                <strong>角色</strong> {user.role === 'USER' ? '普通用户' : user.role} ·{' '}
                <strong>状态</strong> {user.status === 'ACTIVE' ? '正常' : user.status}
              </p>
            </details>
          </section>
        ) : (
          <p>加载用户…</p>
        )}

        {error ? <p className="field-error">{error}</p> : null}

        <div className="account-actions">
          <button className="btn" type="button" onClick={onLogout} disabled={pending}>
            退出
          </button>
          <button className="btn btn-danger" type="button" onClick={onLogoutAll} disabled={pending}>
            退出全部设备
          </button>
        </div>

        <form className="login-fields" style={{ maxWidth: 420, marginTop: 32 }} onSubmit={onChangePassword}>
          <h2>修改密码</h2>
          <div className="field">
            <label htmlFor="oldPassword">旧密码</label>
            <input
              className="input"
              id="oldPassword"
              type="password"
              value={oldPassword}
              onChange={(e) => setOldPassword(e.target.value)}
              required
              minLength={6}
            />
          </div>
          <div className="field">
            <label htmlFor="newPassword">新密码</label>
            <input
              className="input"
              id="newPassword"
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              required
              minLength={6}
            />
          </div>
          <button className="btn btn-primary" type="submit" disabled={pending}>
            确认改密
          </button>
        </form>

        <section id="agent-llm" className="placeholder-panel" style={{ marginTop: 40, maxWidth: 560 }}>
          <h2 style={{ margin: '0 0 8px' }}>AI 模型</h2>
          <p className="small muted">
            仅当前账号生效，密钥加密保存且不会回显。DeepSeek 示例：接口地址{' '}
            <code>https://api.deepseek.com</code>，模型 <code>deepseek-chat</code>，路径{' '}
            <code>/v1/chat/completions</code>。
          </p>
          {agentLlmMsg ? <p className="small">{agentLlmMsg}</p> : null}
          <form className="login-fields" style={{ marginTop: 16 }} onSubmit={onSaveAgentLlm}>
            <label className="check-label">
              <input
                type="checkbox"
                checked={agentLlmForm.enabled}
                onChange={(e) => setAgentLlmForm((f) => ({ ...f, enabled: e.target.checked }))}
              />
              启用 AI 对话
            </label>
            <div className="field">
              <label htmlFor="agent-llm-base-url">接口地址</label>
              <input
                className="input"
                id="agent-llm-base-url"
                value={agentLlmForm.baseUrl}
                onChange={(e) => setAgentLlmForm((f) => ({ ...f, baseUrl: e.target.value }))}
                placeholder="https://api.deepseek.com 或 https://api.openai.com"
                maxLength={512}
              />
            </div>
            <div className="field">
              <label htmlFor="agent-llm-api-key">apiKey</label>
              <input
                className="input"
                id="agent-llm-api-key"
                type="password"
                autoComplete="off"
                value={agentLlmForm.apiKey}
                onChange={(e) => setAgentLlmForm((f) => ({ ...f, apiKey: e.target.value }))}
                placeholder={agentSettings?.apiKeySet ? '已保存，留空则不修改' : ''}
              />
            </div>
            <div className="field">
              <label htmlFor="agent-llm-model">模型</label>
              <input
                className="input"
                id="agent-llm-model"
                value={agentLlmForm.model}
                onChange={(e) => setAgentLlmForm((f) => ({ ...f, model: e.target.value }))}
                placeholder="deepseek-v4-flash / deepseek-chat / gpt-4o-mini"
                maxLength={128}
              />
            </div>
            <div className="field">
              <label htmlFor="agent-llm-path">请求路径</label>
              <input
                className="input"
                id="agent-llm-path"
                value={agentLlmForm.path}
                onChange={(e) => setAgentLlmForm((f) => ({ ...f, path: e.target.value }))}
                maxLength={256}
              />
            </div>
            <button className="btn btn-primary" type="submit" disabled={agentLlmPending}>
              {agentLlmPending ? '保存中…' : '保存'}
            </button>
          </form>
        </section>

        <section className="placeholder-panel" style={{ marginTop: 40, maxWidth: 560 }}>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 8,
              marginBottom: 8,
            }}
          >
            <h2 style={{ margin: 0 }}>交易所连接</h2>
            {connActionsVisible ? (
              <div style={{ display: 'flex', gap: 8 }}>
                {testConns.length > 0 ? (
                  <button
                    className="btn btn-sm btn-danger"
                    type="button"
                    data-testid="conn-cleanup-button"
                    disabled={cleanupPending || connPending}
                    onClick={() => void onCleanupTestConnections()}
                  >
                    {cleanupPending
                      ? t('conn_cleanup_running')
                      : t('conn_cleanup_button')}
                  </button>
                ) : null}
                <button
                  className="btn btn-sm btn-primary"
                  type="button"
                  onClick={() => setShowConnModal(true)}
                >
                  新增连接
                </button>
              </div>
            ) : null}
          </div>
          {connReadOnly ? (
            // Q-9：只读说明 + 跳转「账户」页（新账户的授权在账户页完成）
            <p className="small muted" data-testid="conn-readonly-note" style={{ marginTop: 0 }}>
              {t('settings_conn_readonly_note')}{' '}
              <Link className="btn btn-sm" to="/paper?ac=CRYPTO">
                {t('settings_conn_goto_accounts')}
              </Link>
            </p>
          ) : null}
          {connOptionsState === 'loading' && !connReadOnly ? (
            <p className="small muted">{t('loading_general')}</p>
          ) : null}
          {!connReadOnly ? (
            <p className="small muted">绑定 Binance / OKX / 深币密钥（AES-GCM 加密落库）。响应永不回显密钥。</p>
          ) : null}
          {connMsg && connActionsVisible ? <p className="small">{connMsg}</p> : null}
          {connections.length === 0 ? (
            <p className="small muted">
              {connActionsVisible ? '尚无连接，点「新增连接」添加。' : t('none')}
            </p>
          ) : (
            <ul style={{ listStyle: 'none', padding: 0, margin: '16px 0 0' }}>
              {(showAllConns ? connections : connections.slice(0, 1)).map((c) => (
                <li
                  key={c.publicId}
                  style={{
                    display: 'grid',
                    gap: 8,
                    padding: '12px 0',
                    borderTop: '1px solid var(--border-soft)',
                  }}
                >
                  <div>
                    <strong>
                      {c.venue === 'DEEPCOIN' ? t('conn_deepcoin_option') : c.venue} ·{' '}
                      {enumLabel(NETWORK_LABELS, c.network, lang)}
                    </strong>
                    {c.label ? ` · ${c.label}` : ''}
                    {isTestConnectionLabel(c.label) ? (
                      <span
                        data-testid="conn-test-badge"
                        title={t('conn_test_badge_title')}
                        style={{
                          marginLeft: 6,
                          padding: '1px 6px',
                          border: '1px solid var(--border-soft)',
                          borderRadius: 4,
                          fontSize: 12,
                        }}
                      >
                        {t('conn_test_badge')}
                      </span>
                    ) : null}
                  </div>
                  <p className="small muted" style={{ margin: 0 }}>
                    {c.permissions} · {enumLabel(CONNECTION_STATUS_LABELS, c.status, lang)}
                    {c.statusReason
                      ? ` · ${connectionStatusReasonLabel(c.statusReason, lang)}`
                      : ''}
                    {c.lastError ? ` · ${c.lastError}` : ''}
                  </p>
                  {c.venue === 'DEEPCOIN' ? (
                    <p className="small muted" style={{ margin: 0 }} data-testid="conn-deepcoin-pending-note">
                      {t('conn_deepcoin_hint')}
                    </p>
                  ) : null}
                  {connActionsVisible ? (
                    <div className="account-actions" style={{ marginTop: 0, maxWidth: 'none' }}>
                      <button
                        className="btn btn-sm"
                        type="button"
                        disabled={connPending}
                        onClick={() => void onVerifyConnection(c.publicId)}
                      >
                        校验
                      </button>
                      <button
                        className="btn btn-sm btn-danger"
                        type="button"
                        disabled={connPending}
                        onClick={() => void onDeleteConnection(c)}
                      >
                        删除
                      </button>
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
          {connections.length > 1 ? (
            <button
              className="btn btn-sm btn-ghost"
              type="button"
              onClick={() => setShowAllConns((v) => !v)}
            >
              {showAllConns
                ? '收起'
                : `展开其余 ${connections.length - 1} 个连接`}
            </button>
          ) : null}

          {showConnModal && connActionsVisible ? (
            <div
              className="modal-backdrop is-open"
              role="presentation"
              onClick={(e) => {
                if (e.target === e.currentTarget) setShowConnModal(false);
              }}
            >
              <form
                className="modal login-fields"
                role="dialog"
                aria-label="新增交易所连接"
                onSubmit={onCreateConnection}
              >
                <h2>新增连接</h2>
                <div className="field">
                  <label htmlFor="ex-venue">venue</label>
                  <select
                    className="select"
                    id="ex-venue"
                    value={connForm.venue}
                    onChange={(e) =>
                      setConnForm((f) => ({
                        ...f,
                        venue: e.target.value as Venue,
                        passphrase: e.target.value.startsWith('OKX') ? f.passphrase : '',
                      }))
                    }
                  >
                    <option value="BINANCE">BINANCE</option>
                    <option value="OKX">OKX</option>
                    <option value="OKX_DEMO">OKX DEMO</option>
                    <option value="DEEPCOIN">{t('conn_deepcoin_option')}</option>
                  </select>
                  {connForm.venue === 'DEEPCOIN' ? (
                    <p className="small muted" style={{ margin: '8px 0 0' }}>
                      {t('conn_deepcoin_hint')}
                    </p>
                  ) : null}
                </div>
                <div className="field">
                  <label htmlFor="ex-network">network</label>
                  <select
                    className="select"
                    id="ex-network"
                    value={connForm.network}
                    onChange={(e) =>
                      setConnForm((f) => ({ ...f, network: e.target.value as Network }))
                    }
                  >
                    <option value="TESTNET">{optionWithCode(NETWORK_LABELS, 'TESTNET', lang)}</option>
                    <option value="MAINNET">{optionWithCode(NETWORK_LABELS, 'MAINNET', lang)}</option>
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="ex-label">label</label>
                  <input
                    className="input"
                    id="ex-label"
                    value={connForm.label}
                    onChange={(e) => setConnForm((f) => ({ ...f, label: e.target.value }))}
                    maxLength={128}
                  />
                </div>
                <div className="field">
                  <label htmlFor="ex-permissions">permissions</label>
                  <input
                    className="input"
                    id="ex-permissions"
                    value={connForm.permissions}
                    onChange={(e) => setConnForm((f) => ({ ...f, permissions: e.target.value }))}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="ex-apikey">apiKey</label>
                  <input
                    className="input"
                    id="ex-apikey"
                    type="password"
                    autoComplete="off"
                    value={connForm.apiKey}
                    onChange={(e) => setConnForm((f) => ({ ...f, apiKey: e.target.value }))}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="ex-apisecret">apiSecret</label>
                  <input
                    className="input"
                    id="ex-apisecret"
                    type="password"
                    autoComplete="off"
                    value={connForm.apiSecret}
                    onChange={(e) => setConnForm((f) => ({ ...f, apiSecret: e.target.value }))}
                    required
                  />
                </div>
                {connForm.venue.startsWith('OKX') ? (
                  <div className="field">
                    <label htmlFor="ex-passphrase">passphrase</label>
                    <input
                      className="input"
                      id="ex-passphrase"
                      type="password"
                      autoComplete="off"
                      value={connForm.passphrase}
                      onChange={(e) => setConnForm((f) => ({ ...f, passphrase: e.target.value }))}
                      required
                    />
                  </div>
                ) : null}
                <div className="modal-actions">
                  <button
                    className="btn"
                    type="button"
                    disabled={connPending}
                    onClick={() => setShowConnModal(false)}
                  >
                    取消
                  </button>
                  <button className="btn btn-primary" type="submit" disabled={connPending}>
                    {connPending ? '提交中…' : '添加连接'}
                  </button>
                </div>
              </form>
            </div>
          ) : null}
        </section>

        <details className="placeholder-panel" style={{ marginTop: 40, maxWidth: 560 }}>
          <summary className="small muted" style={{ cursor: 'pointer' }}>
            数据工具（CSV 导入 / 指标重算）
          </summary>
          <form style={{ marginTop: 16 }} onSubmit={onImport}>
            <h3 style={{ margin: '0 0 8px' }}>CSV 导入</h3>
            <p className="small muted">可选上传 instruments 与/或 candles（UTF-8，首行为头）。</p>
            <div className="field">
              <label htmlFor="csv-instruments">instruments.csv</label>
              <input
                id="csv-instruments"
                type="file"
                accept=".csv,text/csv"
                onChange={(e) => setInstrumentsFile(e.target.files?.[0] ?? null)}
              />
            </div>
            <div className="field">
              <label htmlFor="csv-candles">candles.csv</label>
              <input
                id="csv-candles"
                type="file"
                accept=".csv,text/csv"
                onChange={(e) => setCandlesFile(e.target.files?.[0] ?? null)}
              />
            </div>
            {importMsg ? <p className="small">{importMsg}</p> : null}
            <button className="btn btn-sm" type="submit" disabled={importing}>
              {importing ? '导入中…' : '上传导入'}
            </button>
          </form>

          <form style={{ marginTop: 28 }} onSubmit={onRecompute}>
            <h3 style={{ margin: '0 0 8px' }}>指标重算</h3>
            <p className="small muted">提交后轮询任务进度；全站同时仅允许有限 RUNNING job。</p>
            <div className="field">
              <label htmlFor="recompute-ac">assetClass</label>
              <select
                className="select"
                id="recompute-ac"
                value={recomputeAssetClass}
                onChange={(e) => setRecomputeAssetClass(e.target.value as AssetClass)}
              >
                <option value="CN_STOCK">CN_STOCK</option>
                <option value="CRYPTO">CRYPTO</option>
              </select>
            </div>
            <div className="field">
              <span className="muted small">intervals</span>
              <div className="toolbar-group" style={{ marginTop: 8 }}>
                {(['1m', '5m', '15m', '1h', '4h', '1d', '1w', '1M', '1y'] as const).map((iv) => (
                  <label key={iv} className="check-label">
                    <input
                      type="checkbox"
                      checked={recomputeIntervals.includes(iv)}
                      onChange={() => toggleInterval(iv)}
                    />
                    {iv}
                  </label>
                ))}
              </div>
            </div>
            {recomputeMsg ? <p className="small">{recomputeMsg}</p> : null}
            {job ? (
              <p className="small mono">
                {job.jobId} · {job.status} · {job.progressDone}/{job.progressTotal}
                {job.errorMessage ? ` · ${job.errorMessage}` : ''}
              </p>
            ) : null}
            <button className="btn btn-sm" type="submit">
              开始重算
            </button>
          </form>
        </details>
        <AccountStrategyLinks assetClass="CRYPTO" />
      </div>

    </AppShell>
  );
}
