import { useState, type FormEvent } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { useAuth } from '../AuthContext';
import { isRememberEnabled } from '../session';

export function RegisterPage() {
  const { register, user, ready } = useAuth();
  const navigate = useNavigate();
  const [account, setAccount] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [remember, setRemember] = useState(isRememberEnabled());
  const [accountError, setAccountError] = useState('');
  const [passwordError, setPasswordError] = useState('');
  const [confirmError, setConfirmError] = useState('');
  const [formError, setFormError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  if (ready && user) {
    return <Navigate to="/markets/cn-stock" replace />;
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    let valid = true;
    const email = account.trim();

    if (!email || !email.includes('@')) {
      setAccountError('请输入有效邮箱');
      valid = false;
    } else {
      setAccountError('');
    }

    if (!password || password.length < 6) {
      setPasswordError('密码至少 6 位');
      valid = false;
    } else {
      setPasswordError('');
    }

    if (password !== confirmPassword) {
      setConfirmError('两次输入的密码不一致');
      valid = false;
    } else {
      setConfirmError('');
    }

    if (!valid) return;

    setPending(true);
    try {
      await register(email, password, remember);
      navigate('/markets/cn-stock', { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setFormError(`${err.code}: ${err.message}`);
      } else {
        setFormError('注册失败，请检查网络后重试');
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
          <h1>从零开始，搭建你的研究台。</h1>
          <p>创建账号后即可进入 Quant Studio：浏览行情壳、管理会话，并随阶段接入策略与回测。</p>
        </div>
        <div className="login-data" aria-label="注册说明">
          <span>邮箱注册</span>
          <span>密码 ≥ 6</span>
          <span>无需验证邮件</span>
        </div>
      </section>

      <section className="login-form-side">
        <form className="login-card" onSubmit={onSubmit} noValidate>
          <div className="eyebrow">创建账户</div>
          <h2>注册研究工作台</h2>
          <p>使用邮箱作为登录账号，注册成功后直接进入工作台。</p>
          <div className="login-fields">
            <div className="field">
              <label htmlFor="register-account">邮箱</label>
              <input
                className={`input${accountError ? ' is-error' : ''}`}
                id="register-account"
                name="account"
                type="email"
                autoComplete="username"
                placeholder="name@example.com"
                value={account}
                onChange={(e) => setAccount(e.target.value)}
              />
              <div className="field-error" aria-live="polite">
                {accountError}
              </div>
            </div>
            <div className="field">
              <label htmlFor="register-password">密码</label>
              <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0,1fr) auto', gap: 8 }}>
                <input
                  className={`input${passwordError ? ' is-error' : ''}`}
                  id="register-password"
                  name="password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="new-password"
                  placeholder="至少 6 位"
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
            <div className="field">
              <label htmlFor="register-confirm">确认密码</label>
              <input
                className={`input${confirmError ? ' is-error' : ''}`}
                id="register-confirm"
                name="confirmPassword"
                type={showPassword ? 'text' : 'password'}
                autoComplete="new-password"
                placeholder="再次输入密码"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
              />
              <div className="field-error" aria-live="polite">
                {confirmError}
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
              <span className="small muted">注册后自动登录</span>
            </div>
            {formError ? <p className="field-error">{formError}</p> : null}
            <button className="btn btn-primary" type="submit" disabled={pending}>
              {pending ? '注册中…' : '创建账户并进入'}
            </button>
            <Link className="btn btn-ghost" to="/login">
              已有账号？去登录
            </Link>
          </div>
        </form>
      </section>
    </main>
  );
}
