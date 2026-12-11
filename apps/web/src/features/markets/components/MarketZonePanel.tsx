import { useEffect, useMemo, useState } from 'react';
import { useI18n, type DictKey } from '../../../shared/i18n';
import {
  ZONE_DIRECTION_LABELS,
  ZONE_STATUS_LABELS,
  ZONE_TYPE_LABELS,
  enumLabel,
  formatLocaleDateTime,
} from '../../../shared/enumLabels';
import { formatPrice } from '../marketId';
import {
  MARKET_ZONE_STORAGE_KEYS,
  effectiveZoneStatus,
  readStoredZoneFlag,
  resolveZoneSource,
  sortZonesForPanel,
  splitCountdown,
  writeStoredZoneFlag,
  zoneCountdown,
  zoneInvalidationPrice,
  type MarketZonesStatus,
  type ZoneSource,
} from '../marketZoneModel';
import type { MarketZone } from '../marketZonesApi';
import '../marketZones.css';

/**
 * 区域面板（B36 / B38）：图表旁的折叠面板。
 *
 * - 头部常驻：标题、数量、数据来源徽标、展开/折叠；
 * - 展开后：显示开关、本地预览开关（仅来源为后端）、失败重试、区域列表；
 * - 每行显示类型、方向、状态、价格区间、锚点时间、有效期倒计时与失效价；
 * - 倒计时每秒刷新，只在展开且存在未过期区域时启动；
 * - 开关与展开状态持久化到 localStorage（键名见 MARKET_ZONE_STORAGE_KEYS）。
 */

const SOURCE_KEYS: Record<ZoneSource, DictKey> = {
  backend: 'market_zone_source_backend',
  'local-loading': 'market_zone_source_loading',
  'local-empty': 'market_zone_source_empty',
  'local-error': 'market_zone_source_error',
};

type ZoneCountdownText = {
  kind: 'none' | 'active' | 'expired';
  text: string;
};

/** 倒计时文案：按天/时/分/秒组合；空有效期 → 无有效期，已到期 → 已过期。 */
function countdownText(
  zone: MarketZone,
  nowMs: number,
  t: (key: DictKey) => string,
): ZoneCountdownText {
  const countdown = zoneCountdown(zone.expiresAt, nowMs);
  if (countdown.kind === 'none') return { kind: 'none', text: t('market_zone_no_expiry') };
  if (countdown.kind === 'expired') return { kind: 'expired', text: t('market_zone_expired') };
  const parts = splitCountdown(countdown.ms);
  const fmt = (key: DictKey, n: number) => t(key).replace('{n}', String(n));
  const segments: string[] = [];
  if (parts.days > 0) {
    segments.push(fmt('market_zone_countdown_days', parts.days));
    segments.push(fmt('market_zone_countdown_hours', parts.hours));
    segments.push(fmt('market_zone_countdown_minutes', parts.minutes));
  } else if (parts.hours > 0) {
    segments.push(fmt('market_zone_countdown_hours', parts.hours));
    segments.push(fmt('market_zone_countdown_minutes', parts.minutes));
    segments.push(fmt('market_zone_countdown_seconds', parts.seconds));
  } else if (parts.minutes > 0) {
    segments.push(fmt('market_zone_countdown_minutes', parts.minutes));
    segments.push(fmt('market_zone_countdown_seconds', parts.seconds));
  } else {
    segments.push(fmt('market_zone_countdown_seconds', parts.seconds));
  }
  return { kind: 'active', text: segments.join(' ') };
}

export function MarketZonePanel({
  status,
  zones,
  total,
  showZones,
  localPreview,
  nowMs: pageNowMs,
  onShowZonesChange,
  onLocalPreviewChange,
  onRetry,
}: {
  status: MarketZonesStatus;
  zones: MarketZone[];
  total: number;
  showZones: boolean;
  localPreview: boolean;
  /** 页面时钟：面板折叠时内部 tick 不跑，过期判断取 tick 与页面时钟中较新的一个。 */
  nowMs: number;
  onShowZonesChange: (value: boolean) => void;
  onLocalPreviewChange: (value: boolean) => void;
  onRetry: () => void;
}) {
  const { t, lang } = useI18n();
  const [expanded, setExpanded] = useState<boolean>(() =>
    readStoredZoneFlag(MARKET_ZONE_STORAGE_KEYS.expanded, false),
  );
  /** 每秒递增：倒计时只在展开时依赖它刷新。 */
  const [tickMs, setTickMs] = useState(() => Date.now());

  // 折叠时 tick 不跑：来源、排序与倒计时都以「内部 tick / 页面时钟」里较新的为准。
  const nowMs = Math.max(tickMs, pageNowMs);
  const source = resolveZoneSource(status, zones, nowMs);
  const rows = useMemo(() => sortZonesForPanel(zones, nowMs), [zones, nowMs]);
  const hasCountingZone = useMemo(
    () => rows.some((zone) => zoneCountdown(zone.expiresAt, nowMs).kind === 'active'),
    [rows, nowMs],
  );

  useEffect(() => {
    if (!expanded || !hasCountingZone) return;
    const timer = window.setInterval(() => setTickMs(() => Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [expanded, hasCountingZone]);

  const toggleExpanded = () => {
    const next = !expanded;
    setExpanded(next);
    writeStoredZoneFlag(MARKET_ZONE_STORAGE_KEYS.expanded, next);
    if (next) setTickMs(Date.now());
  };

  const empty = status === 'ready' && rows.length === 0;

  return (
    <section className="market-zone-panel" data-testid="market-zone-panel">
      <div className="market-zone-head">
        <button
          type="button"
          className="market-zone-toggle"
          data-testid="market-zone-toggle"
          aria-expanded={expanded}
          onClick={toggleExpanded}
          title={expanded ? t('market_zone_collapse') : t('market_zone_expand')}
        >
          <span className="market-zone-caret">{expanded ? '▾' : '▸'}</span>
          <span className="market-zone-title">{t('market_zone_title')}</span>
          <span className="market-zone-count">{t('market_zone_count_label').replace('{n}', String(rows.length))}</span>
        </button>
        <span
          className={`market-zone-source is-${source}`}
          data-testid="market-zone-source"
          data-source={source}
        >
          {t(SOURCE_KEYS[source])}
        </span>
      </div>

      {expanded ? (
        <div className="market-zone-body">
          <div className="market-zone-switches">
            <label className="market-zone-switch" data-testid="market-zone-show">
              <input
                type="checkbox"
                checked={showZones}
                onChange={(event) => onShowZonesChange(event.target.checked)}
              />
              <span>{t('market_zone_show')}</span>
            </label>
            {source === 'backend' ? (
              <label className="market-zone-switch" data-testid="market-zone-local-preview">
                <input
                  type="checkbox"
                  checked={localPreview}
                  onChange={(event) => onLocalPreviewChange(event.target.checked)}
                />
                <span>{t('market_zone_local_preview')}</span>
              </label>
            ) : null}
            {status === 'error' ? (
              <button
                type="button"
                className="btn btn-sm market-zone-retry"
                data-testid="market-zone-retry"
                onClick={onRetry}
              >
                {t('market_zone_retry')}
              </button>
            ) : null}
          </div>

          {source === 'backend' && localPreview ? (
            <p className="market-zone-note muted small">{t('market_zone_local_preview_hint')}</p>
          ) : null}
          {source === 'local-empty' ? (
            <p className="market-zone-note muted small">{t('market_zone_local_algorithm_notice')}</p>
          ) : null}
          {source === 'local-error' ? (
            <p className="market-zone-note field-error small">{t('market_zone_fallback_notice')}</p>
          ) : null}

          {status === 'ready' && total > rows.length ? (
            <p className="market-zone-note muted small">
              {t('market_zone_partial_notice')
                .replace('{shown}', String(rows.length))
                .replace('{total}', String(total))}
            </p>
          ) : null}

          {empty ? (
            <p className="market-zone-empty muted small" data-testid="market-zone-empty">
              {t('market_zone_empty')}
            </p>
          ) : null}

          {rows.length > 0 ? (
            <>
              <div className="market-zone-table" role="table">
                <div className="market-zone-row market-zone-header" role="row">
                  <span role="columnheader">{t('market_zone_col_type')}</span>
                  <span role="columnheader">{t('market_zone_col_direction')}</span>
                  <span role="columnheader">{t('market_zone_col_status')}</span>
                  <span role="columnheader">{t('market_zone_col_range')}</span>
                  <span role="columnheader">{t('market_zone_col_anchor')}</span>
                  <span role="columnheader">{t('market_zone_col_countdown')}</span>
                  <span role="columnheader">{t('market_zone_col_invalidation')}</span>
                </div>
                {rows.map((zone) => {
                  const statusKey = effectiveZoneStatus(zone, nowMs);
                  const countdown = countdownText(zone, nowMs, t);
                  const invalidation = zoneInvalidationPrice(zone);
                  const top = Number(zone.top);
                  const bottom = Number(zone.bottom);
                  return (
                    <div
                      className="market-zone-row"
                      role="row"
                      key={zone.publicId}
                      data-testid="market-zone-row"
                      data-zone-id={zone.publicId}
                    >
                      <span role="cell" data-label={t('market_zone_col_type')}>
                        <span data-testid="market-zone-type">
                          {enumLabel(ZONE_TYPE_LABELS, zone.zoneType, lang)}
                        </span>
                      </span>
                      <span role="cell" data-label={t('market_zone_col_direction')}>
                        <span data-testid="market-zone-direction">
                          {enumLabel(ZONE_DIRECTION_LABELS, zone.direction, lang)}
                        </span>
                      </span>
                      <span role="cell" data-label={t('market_zone_col_status')}>
                        <span className={`market-zone-status is-${statusKey.toLowerCase()}`} data-testid="market-zone-status">
                          {enumLabel(ZONE_STATUS_LABELS, statusKey, lang)}
                        </span>
                      </span>
                      <span role="cell" data-label={t('market_zone_col_range')}>
                        <span className="mono" data-testid="market-zone-range">
                          {Number.isFinite(bottom) ? formatPrice(String(bottom)) : zone.bottom}
                          {' – '}
                          {Number.isFinite(top) ? formatPrice(String(top)) : zone.top}
                        </span>
                      </span>
                      <span role="cell" data-label={t('market_zone_col_anchor')}>
                        <span className="mono" data-testid="market-zone-anchor">
                          {formatLocaleDateTime(zone.anchorTime, lang)}
                        </span>
                      </span>
                      <span role="cell" data-label={t('market_zone_col_countdown')}>
                        <span className={`mono market-zone-countdown is-${countdown.kind}`} data-testid="market-zone-countdown">
                          {countdown.text}
                        </span>
                      </span>
                      <span role="cell" data-label={t('market_zone_col_invalidation')}>
                        <span
                          className="mono"
                          data-testid="market-zone-invalidation"
                          title={t('market_zone_invalidation_hint')}
                        >
                          {invalidation != null ? formatPrice(String(invalidation)) : '—'}
                        </span>
                      </span>
                    </div>
                  );
                })}
              </div>
              <p className="market-zone-note muted small">{t('market_zone_invalidation_hint')}</p>
            </>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
