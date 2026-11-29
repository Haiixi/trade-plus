import { useEffect, useId, useState } from 'react';
import { Link, NavLink, useLocation, useParams } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { lastMarket, rememberMarket } from '../markets/recentInstruments';
import { RecentInstrumentsBar } from '../markets/components/RecentInstrumentsBar';

type NavKey =
  | 'market'
  | 'watchlists'
  | 'strategy'
  | 'indicator'
  | 'books'
  | 'paper'
  | 'position'
  | 'alerts'
  | 'tasks'
  | 'account';

type AppShellProps = {
  children: React.ReactNode;
  activeNav: NavKey;
  marketId?: string;
};

type NavItem = {
  key: NavKey;
  to: string;
  label: string;
  icon: string;
  section?: 'research' | 'run';
};

export function AppShell({ children, activeNav, marketId }: AppShellProps) {
  const { user } = useAuth();
  const location = useLocation();
  const params = useParams();
  const routeMarket = params.marketId;
  const effectiveMarket = routeMarket ?? marketId ?? lastMarket();
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    rememberMarket(effectiveMarket);
  }, [effectiveMarket]);
  const drawerId = useId();
  const avatar = user?.email?.slice(0, 1)?.toUpperCase() || '研';
  const paperAc = effectiveMarket === 'crypto' ? 'CRYPTO' : 'CN_STOCK';
  const marketLink = (target: 'cn-stock' | 'crypto') =>
    activeNav === 'paper'
      ? `/paper?ac=${target === 'crypto' ? 'CRYPTO' : 'CN_STOCK'}`
      : `/markets/${target}`;

  const navItems: NavItem[] = [
    { key: 'market', to: `/markets/${effectiveMarket}`, label: '行情', icon: '⌁', section: 'research' },
    { key: 'watchlists', to: '/watchlists', label: '自选', icon: '☆', section: 'research' },
    { key: 'indicator', to: '/indicators', label: '指标', icon: '∿', section: 'research' },
    { key: 'strategy', to: '/strategies', label: '策略', icon: 'ƒ', section: 'research' },
    { key: 'books', to: '/books', label: '策略组合', icon: '∑', section: 'research' },
    { key: 'paper', to: `/paper?ac=${paperAc}`, label: '模拟盘', icon: '◈', section: 'run' },
    { key: 'position', to: '/position', label: '仓位风控', icon: '▤', section: 'run' },
    { key: 'alerts', to: '/alerts', label: '提醒', icon: '✉', section: 'run' },
    { key: 'account', to: '/account', label: '账户', icon: '◎', section: 'run' },
  ];

  useEffect(() => {
    setMenuOpen(false);
  }, [location.pathname, location.search]);

  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    window.addEventListener('keydown', onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      window.removeEventListener('keydown', onKey);
      document.body.style.overflow = prev;
    };
  }, [menuOpen]);

  const research = navItems.filter((i) => i.section === 'research');
  const run = navItems.filter((i) => i.section === 'run');

  const renderNavLinks = (items: NavItem[], onNavigate?: () => void) =>
    items.map((item) => (
      <NavLink
        key={item.key}
        className={`nav-link${activeNav === item.key ? ' is-active' : ''}`}
        to={item.to}
        onClick={onNavigate}
      >
        <span className="nav-icon">{item.icon}</span>
        <span>{item.label}</span>
      </NavLink>
    ));

  return (
    <div className={`app-shell${menuOpen ? ' is-nav-open' : ''}`}>
      <header className="topbar">
        <div className="topbar-start">
          <button
            type="button"
            className="icon-btn menu-toggle"
            aria-label={menuOpen ? '关闭菜单' : '打开菜单'}
            aria-expanded={menuOpen}
            aria-controls={drawerId}
            onClick={() => setMenuOpen((v) => !v)}
          >
            {menuOpen ? '✕' : '☰'}
          </button>
          <Link className="brand" to={`/markets/${effectiveMarket}`}>
            <span className="brand-mark">QS</span>
            <span>Quant Studio</span>
          </Link>
        </div>
        <div className="topbar-center">
          <div className="market-switch" aria-label="市场切换">
            <Link
              to={marketLink('cn-stock')}
              className={effectiveMarket === 'cn-stock' ? 'is-active' : undefined}
            >
              A 股
            </Link>
            <Link
              to={marketLink('crypto')}
              className={effectiveMarket === 'crypto' ? 'is-active' : undefined}
            >
              加密货币
            </Link>
          </div>
        </div>
        <div className="topbar-actions">
          <Link className="avatar-btn user-chip" to="/account" aria-label="账户">
            {avatar}
          </Link>
        </div>
      </header>

      <aside className="sidebar desktop-sidebar">
        <div className="nav-label">研究</div>
        {renderNavLinks(research)}
        <div className="nav-spacer" />
        <div className="nav-label">运行</div>
        {renderNavLinks(run)}
        <div className="sidebar-foot">
          <strong>P1–P4 · 交易与 Agent</strong>
          <div className="small muted">策略组合、LIVE 与 AI 助手已接入。</div>
        </div>
      </aside>

      <div
        className={`nav-scrim${menuOpen ? ' is-open' : ''}`}
        role="presentation"
        onClick={() => setMenuOpen(false)}
      />
      <aside
        id={drawerId}
        className={`nav-drawer${menuOpen ? ' is-open' : ''}`}
        aria-hidden={!menuOpen}
      >
        <div className="nav-label">研究</div>
        {renderNavLinks(research, () => setMenuOpen(false))}
        <div className="nav-spacer" />
        <div className="nav-label">运行</div>
        {renderNavLinks(run, () => setMenuOpen(false))}
      </aside>

      <main className="main">
        <div className="main-recent">
          <RecentInstrumentsBar
            currentMarketId={effectiveMarket}
            currentInstrumentId={
              params.instrumentId ? decodeURIComponent(params.instrumentId) : undefined
            }
          />
        </div>
        {children}
      </main>

      <nav className="mobile-tabbar" aria-label="主导航">
        {(
          [
            { ...navItems.find((i) => i.key === 'market')!, short: '行情' },
            { ...navItems.find((i) => i.key === 'watchlists')!, short: '自选' },
            { ...navItems.find((i) => i.key === 'strategy')!, short: '策略' },
            { ...navItems.find((i) => i.key === 'paper')!, short: '模拟' },
            { ...navItems.find((i) => i.key === 'account')!, short: '账户' },
          ] as (NavItem & { short: string })[]
        ).map((item) => (
          <NavLink
            key={item.key}
            className={`mobile-tab${activeNav === item.key ? ' is-active' : ''}`}
            to={item.to}
          >
            <span className="mobile-tab-icon">{item.icon}</span>
            <span>{item.short}</span>
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
