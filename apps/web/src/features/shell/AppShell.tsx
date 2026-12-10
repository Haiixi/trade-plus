import { useEffect, useId, useState } from 'react';
import { Link, NavLink, useLocation, useParams } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { useI18n, type Bilingual } from '../../shared/i18n';
import { lastMarket, rememberMarket } from '../markets/recentInstruments';
import { RecentInstrumentsBar } from '../markets/components/RecentInstrumentsBar';

type NavKey =
  | 'market'
  | 'watchlists'
  | 'strategy'
  | 'indicator'
  | 'books'
  | 'paper'
  | 'trades'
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
  /** 已是 `t('nav_*')` 取好的单语文案；桌面侧栏与抽屉共用。 */
  label: string;
  icon: string;
  section?: 'research' | 'run';
};

export function AppShell({ children, activeNav, marketId }: AppShellProps) {
  const { user } = useAuth();
  const { lang, toggleLang, t } = useI18n();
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
    { key: 'market', to: `/markets/${effectiveMarket}`, label: t('nav_market'), icon: '⌁', section: 'research' },
    { key: 'watchlists', to: '/watchlists', label: t('nav_watchlists'), icon: '☆', section: 'research' },
    { key: 'indicator', to: '/indicators', label: t('nav_indicators'), icon: '∿', section: 'research' },
    { key: 'strategy', to: '/strategies', label: t('nav_strategies'), icon: 'ƒ', section: 'research' },
    { key: 'books', to: '/books', label: t('nav_books'), icon: '∑', section: 'research' },
    { key: 'paper', to: `/paper?ac=${paperAc}`, label: t('nav_paper'), icon: '◈', section: 'run' },
    // 需求 §5.1（Q-10）：交易管理放「运行」分组、「账户」之后
    { key: 'trades', to: '/trades', label: t('nav_trades'), icon: '⇄', section: 'run' },
    { key: 'position', to: '/position', label: t('nav_position'), icon: '▤', section: 'run' },
    { key: 'alerts', to: '/alerts', label: t('nav_alerts'), icon: '✉', section: 'run' },
    { key: 'tasks', to: '/tasks', label: t('nav_tasks'), icon: '◷', section: 'run' },
    { key: 'account', to: '/account', label: t('nav_account'), icon: '◎', section: 'run' },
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
            aria-label={menuOpen ? t('close_menu') : t('open_menu')}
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
              {t('market_cn')}
            </Link>
            <Link
              to={marketLink('crypto')}
              className={effectiveMarket === 'crypto' ? 'is-active' : undefined}
            >
              {t('market_crypto')}
            </Link>
          </div>
        </div>
        <div className="topbar-actions">
          <button
            type="button"
            className="lang-switch"
            data-testid="lang-switch"
            aria-label={t('lang_switch_aria')}
            title={t('lang_switch_aria')}
            onClick={toggleLang}
          >
            {lang === 'zh' ? '中 / EN' : '中 / EN'}
          </button>
          <Link className="avatar-btn user-chip" to="/account" aria-label={t('nav_account')}>
            {avatar}
          </Link>
        </div>
      </header>

      <aside className="sidebar desktop-sidebar">
        <div className="nav-label">{t('nav_research')}</div>
        {renderNavLinks(research)}
        <div className="nav-spacer" />
        <div className="nav-label">{t('nav_run')}</div>
        {renderNavLinks(run)}
        <div className="sidebar-foot">
          <strong>{t('sidebar_foot_title')}</strong>
          <div className="small muted">{t('sidebar_foot_note')}</div>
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
        <div className="nav-label">{t('nav_research')}</div>
        {renderNavLinks(research, () => setMenuOpen(false))}
        <div className="nav-spacer" />
        <div className="nav-label">{t('nav_run')}</div>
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

      <nav className="mobile-tabbar" aria-label={t('nav_research')}>
        {(
          [
            { ...navItems.find((i) => i.key === 'market')!, short: { zh: '行情', en: 'Markets' } },
            { ...navItems.find((i) => i.key === 'watchlists')!, short: { zh: '自选', en: 'Lists' } },
            { ...navItems.find((i) => i.key === 'strategy')!, short: { zh: '策略', en: 'Strat' } },
            // 需求 §4.5：移动端标签统一为「账户」（与 i18n tab_paper 同步）
            { ...navItems.find((i) => i.key === 'paper')!, short: { zh: '账户', en: 'Accounts' } },
            // 设置页短标签让出「账户」二字，避免底部两个同名标签
            { ...navItems.find((i) => i.key === 'account')!, short: { zh: '设置', en: 'Settings' } },
          ] as (NavItem & { short: Bilingual })[]
        ).map((item) => (
          <NavLink
            key={item.key}
            className={`mobile-tab${activeNav === item.key ? ' is-active' : ''}`}
            to={item.to}
          >
            <span className="mobile-tab-icon">{item.icon}</span>
            <span>{item.short[lang]}</span>
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
