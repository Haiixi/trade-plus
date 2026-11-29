import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { analysisPath } from '../marketId';
import { clearRecent, listRecent, type RecentInstrument } from '../recentInstruments';

/**
 * 最近浏览栏：记住点开过的标的，随时一键切回（跨市场也保留）。
 */
export function RecentInstrumentsBar({ currentMarketId }: { currentMarketId?: string }) {
  const [items, setItems] = useState<RecentInstrument[]>(() => listRecent());

  useEffect(() => {
    const refresh = () => setItems(listRecent());
    window.addEventListener('tp-recent-changed', refresh);
    window.addEventListener('storage', refresh);
    return () => {
      window.removeEventListener('tp-recent-changed', refresh);
      window.removeEventListener('storage', refresh);
    };
  }, []);

  if (items.length === 0) {
    return null;
  }

  return (
    <div className="recent-bar" aria-label="最近浏览">
      <span className="recent-label">最近</span>
      <div className="recent-chips">
        {items.map((item) => {
          const otherMarket = currentMarketId != null && item.marketId !== currentMarketId;
          return (
            <Link
              key={item.instrumentId}
              to={analysisPath(item.marketId, item.instrumentId)}
              className={otherMarket ? 'recent-chip is-other-market' : 'recent-chip'}
              title={otherMarket ? '来自另一个市场' : item.instrumentId}
            >
              {item.name}
            </Link>
          );
        })}
      </div>
      <button className="recent-clear" type="button" onClick={() => clearRecent()}>
        清空
      </button>
    </div>
  );
}
