import { useState, type FormEvent } from 'react';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { useAuth } from '../AuthContext';
import { isRememberEnabled } from '../session';

export function LoginPage() {
  const { login, user, ready } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [account, setAccount] = useState('guojiawei@tradepulse.local');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [remember, setRemember] = useState(isRememberEnabled());
  const [accountError, setAccountError] = useState('');
  const [passwordError, setPasswordError] = useState('');
  const [formError, setFormError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  if (ready && user) {
    return <Navigate to={params.get('next') || '/markets/cn-stock'} replace />;
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    let valid = true;
    if (!account.trim()) {
      setAccountError('请输入账号');
      valid = false;
    } else {
      setAccountError('');
    }
    if (!password) {
      setPasswordError('请输入密码');
      valid = false;
    } else {
      setPasswordError('');
    }
    if (!valid) return;

    setPending(true);
    try {
      await login(account.trim(), password, remember);
      navigate(params.get('next') || '/markets/cn-stock', { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setFormError(`${err.code}: ${err.message}`);
      } else {
        setFormError('登录失败，请检查网络后重试');
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <main className="login-page">
      <section className="login-visual">
        <Link className="brand" to="/login" aria-label="Quant Studio">
          <span className="brand-mark">QS</span>
          <span>Quant Studio</span>
        </Link>
        <div className="login-copy">
          <div className="eyebrow">Research workspace</div>
          <h1>把市场噪声，整理成研究结论。</h1>
          <p>
            统一查看 A 股与加密货币现货，验证 Python 策略，并让 Codex 基于任务上下文生成可追溯报告。
          </p>
        </div>
        <div className="login-data" aria-label="平台范围">
          <span>A 股 / 现货</span>
          <span>日 · 周 · 月 · 年</span>
          <span>Codex CLI</span>
        </div>
      </section>

      <section className="login-form-side">
        <form className="login-card" onSubmit={onSubmit} noValidate>
          <div className="eyebrow">欢迎回来</div>
          <h2>登录研究工作台</h2>
          <p>账号使用注册邮箱。种子账号见 README。</p>
          <div className="login-fields">
            <div className="field">
              <label htmlFor="account">账号</label>
              <input
                className={`input${accountError ? ' is-error' : ''}`}
                id="account"
                name="account"
                autoComplete="username"
                placeholder="请输入账号（邮箱）"
                value={account}
                onChange={(e) => setAccount(e.target.value)}
              />
              <div className="field-error" aria-live="polite">
                {accountError}
              </div>
            </div>
            <div className="field">
              <label htmlFor="password">密码</label>
              <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0,1fr) auto', gap: 8 }}>
                <input
                  className={`input${passwordError ? ' is-error' : ''}`}
                  id="password"
                  name="password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  placeholder="请输入密码"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
                <button
                  className="btn"
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                >
                  {showPassword ? '隐藏' : '显示'}
                </button>
              </div>
              <div className="field-error" aria-live="polite">
                {passwordError}
              </div>
            </div>
            <div className="check-row">
              <label className="check-label">
                <input
                  type="checkbox"
                  checked={remember}
                  onChange={(e) => setRemember(e.target.checked)}
                />
                记住登录状态
              </label>
              <span className="small muted">会话由服务端管理</span>
            </div>
            {formError ? <p className="field-error">{formError}</p> : null}
            <button className="btn btn-primary" type="submit" disabled={pending || !ready}>
              {!ready ? '检查会话…' : pending ? '登录中…' : '进入工作台'}
            </button>
          </div>
        </form>
      </section>
    </main>
  );
}
