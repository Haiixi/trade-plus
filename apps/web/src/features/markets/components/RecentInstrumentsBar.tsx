import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useI18n } from '../../../shared/i18n';
import { analysisPath } from '../marketId';
import { clearRecent, listRecent, type RecentInstrument } from '../recentInstruments';

type Props = {
  currentMarketId?: string;
  /** 当前正在看的标的：固定在最左侧，并随行情切换高亮。 */
  currentInstrumentId?: string;
};

/**
 * 最近浏览栏：记住点开过的标的，随时一键切回。
 *
 * <p>顺序稳定——新标的追加在末尾，点击已有标的不会重排；当前标的一直钉在最前面。
 */
export function RecentInstrumentsBar({ currentMarketId, currentInstrumentId }: Props) {
  const { t } = useI18n();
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

  const ordered = items;

  return (
    <div className="recent-bar" aria-label={t('recent_bar_label')}>
      <span className="recent-label">{t('recent_label')}</span>
      <div className="recent-chips">
        {ordered.map((item) => {
          const isActive = item.instrumentId === currentInstrumentId;
          const otherMarket = currentMarketId != null && item.marketId !== currentMarketId;
          const className = [
            'recent-chip',
            isActive ? 'is-active' : '',
            otherMarket && !isActive ? 'is-other-market' : '',
          ]
            .filter(Boolean)
            .join(' ');
          return (
            <Link
              key={item.instrumentId}
              to={analysisPath(item.marketId, item.instrumentId)}
              className={className}
              aria-current={isActive ? 'page' : undefined}
              title={item.instrumentId}
            >
              {isActive && <span className="recent-pin" aria-hidden="true">●</span>}
              {item.name}
            </Link>
          );
        })}
      </div>
      <button className="recent-clear" type="button" onClick={() => clearRecent()}>
        {t('clear')}
      </button>
    </div>
  );
}
