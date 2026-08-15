import { Link, NavLink } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';

type NavKey =
  | 'market'
  | 'watchlists'
  | 'strategy'
  | 'books'
  | 'agent'
  | 'paper'
  | 'tasks'
  | 'account';

type AppShellProps = {
  children: React.ReactNode;
  activeNav: NavKey;
  marketId: string;
};

export function AppShell({ children, activeNav, marketId }: AppShellProps) {
  const { user } = useAuth();
  const avatar = user?.email?.slice(0, 1)?.toUpperCase() || '研';
  const paperAc = marketId === 'crypto' ? 'CRYPTO' : 'CN_STOCK';
  const marketLink = (target: 'cn-stock' | 'crypto') =>
    activeNav === 'paper'
      ? `/paper?ac=${target === 'crypto' ? 'CRYPTO' : 'CN_STOCK'}`
      : `/markets/${target}`;

  return (
    <div className="app-shell">
      <header className="topbar">
        <Link className="brand" to={`/markets/${marketId}`}>
          <span className="brand-mark">QS</span>
          <span>Quant Studio</span>
        </Link>
        <div className="topbar-center">
          <div className="market-switch" aria-label="市场切换">
            <Link
              to={marketLink('cn-stock')}
              className={marketId === 'cn-stock' ? 'is-active' : undefined}
              style={{
                padding: '8px 12px',
                borderRadius: 999,
                background: marketId === 'cn-stock' ? 'var(--fg)' : 'transparent',
                color: marketId === 'cn-stock' ? 'var(--surface)' : 'inherit',
              }}
            >
              A 股
            </Link>
            <Link
              to={marketLink('crypto')}
              className={marketId === 'crypto' ? 'is-active' : undefined}
              style={{
                padding: '8px 12px',
                borderRadius: 999,
                background: marketId === 'crypto' ? 'var(--fg)' : 'transparent',
                color: marketId === 'crypto' ? 'var(--surface)' : 'inherit',
              }}
            >
              加密货币
            </Link>
          </div>
          <label className="global-search">
            <span className="sr-only">全局搜索</span>
            <input placeholder="搜索代码、名称或交易对" disabled />
            <span className="search-key">⌘ K</span>
          </label>
        </div>
        <div className="topbar-actions">
          <Link
            className="icon-btn task-dot"
            to="/tasks"
            aria-label="任务中心"
            title="任务中心"
          >
            ◷
          </Link>
          <Link className="avatar-btn user-chip" to="/account" aria-label="账户">
            {avatar}
          </Link>
        </div>
      </header>

      <aside className="sidebar">
        <div className="nav-label">研究</div>
        <NavLink
          className={`nav-link${activeNav === 'market' ? ' is-active' : ''}`}
          to={`/markets/${marketId}`}
        >
          <span className="nav-icon">⌁</span>
          <span>行情</span>
        </NavLink>
        <NavLink
          className={`nav-link${activeNav === 'watchlists' ? ' is-active' : ''}`}
          to="/watchlists"
        >
          <span className="nav-icon">☆</span>
          <span>自选</span>
        </NavLink>
        <NavLink
          className={`nav-link${activeNav === 'strategy' ? ' is-active' : ''}`}
          to="/strategies"
        >
          <span className="nav-icon">ƒ</span>
          <span>策略</span>
        </NavLink>
        <NavLink
          className={`nav-link${activeNav === 'books' ? ' is-active' : ''}`}
          to="/books"
        >
          <span className="nav-icon">∑</span>
          <span>策略组合</span>
        </NavLink>
        <NavLink
          className={`nav-link${activeNav === 'agent' ? ' is-active' : ''}`}
          to="/agent"
        >
          <span className="nav-icon">›_</span>
          <span>AI 工作台</span>
        </NavLink>
        <div className="nav-spacer" />
        <div className="nav-label">运行</div>
        <NavLink
          className={`nav-link${activeNav === 'paper' ? ' is-active' : ''}`}
          to={`/paper?ac=${paperAc}`}
        >
          <span className="nav-icon">◈</span>
          <span>模拟盘</span>
        </NavLink>
        <NavLink
          className={`nav-link${activeNav === 'tasks' ? ' is-active' : ''}`}
          to="/tasks"
        >
          <span className="nav-icon">◷</span>
          <span>任务中心</span>
        </NavLink>
        <div className="sidebar-foot">
          <strong>P1–P4 · 交易与 Agent</strong>
          <div className="small muted">策略组合、LIVE、AI 工作台与任务中心已接入。</div>
        </div>
      </aside>

      <main className="main">{children}</main>
    </div>
  );
}
