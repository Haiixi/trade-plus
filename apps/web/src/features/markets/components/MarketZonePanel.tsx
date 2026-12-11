import { useEffect, useMemo, useState } from 'react';
import { useI18n, type DictKey } from '../../../shared/i18n';
import {
  formatCountdown,
  zoneInvalidationPrice,
  zoneRemainingMs,
} from '../backendOverlays';
import type { PermissionStateView } from '../permissionsApi';
import type { ZoneView } from '../zonesApi';

/**
 * 区域面板（B38）：展示后端 zones 的状态、锚点、有效期倒计时与失效价。
 * 数据与图表 band 同源（/api/v1/zones），本地研究层只负责预览，不参与面板判定。
 */

const STATUS_RANK: Record<string, number> = {
  ACTIVE: 0,
  PROVISIONAL: 1,
  MITIGATED: 2,
  EXPIRED: 3,
  INVALIDATED: 4,
};

const STATUS_KEY: Record<string, DictKey> = {
  PROVISIONAL: 'market_zone_status_provisional',
  ACTIVE: 'market_zone_status_active',
  MITIGATED: 'market_zone_status_mitigated',
  INVALIDATED: 'market_zone_status_invalidated',
  EXPIRED: 'market_zone_status_expired',
};

const TYPE_KEY: Record<string, DictKey> = {
  ORDER_BLOCK: 'market_zone_type_order_block',
  FVG: 'market_zone_type_fvg',
  SWING: 'market_zone_type_swing',
  STRUCTURE: 'market_zone_type_structure',
};

const PERMISSION_KEY: Record<string, DictKey> = {
  LONG_ONLY: 'permission_state_long_only',
  SHORT_ONLY: 'permission_state_short_only',
  OBSERVE: 'permission_state_observe',
  BOTH_REDUCED: 'permission_state_both_reduced',
  RANGE_BOUND: 'permission_state_range_bound',
  VETO_LONG: 'permission_state_veto_long',
  VETO_SHORT: 'permission_state_veto_short',
};

function permissionTone(state: string): string {
  if (state === 'VETO_LONG' || state === 'VETO_SHORT' || state === 'OBSERVE') return 'is-blocked';
  if (state === 'BOTH_REDUCED' || state === 'RANGE_BOUND') return 'is-reduced';
  if (state === 'SHORT_ONLY') return 'is-short';
  return 'is-long';
}

function statusColor(status: string): string {
  switch (status) {
    case 'ACTIVE':
      return '#26a69a';
    case 'PROVISIONAL':
      return '#f0b90b';
    case 'MITIGATED':
      return '#9aa0aa';
    case 'INVALIDATED':
      return '#ef5350';
    default:
      return '#787b86';
  }
}

function formatPrice(value: string): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return value;
  return n.toLocaleString(undefined, { maximumFractionDigits: 8 });
}

function formatTime(iso: string | null, lang: 'zh' | 'en'): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

type Props = {
  zones: ZoneView[];
  permissions?: PermissionStateView[];
  loading?: boolean;
  error?: string | null;
};

export function MarketZonePanel({
  zones,
  permissions = [],
  loading = false,
  error = null,
}: Props) {
  const { t, lang } = useI18n();
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const ordered = useMemo(
    () =>
      zones.slice().sort((a, b) => {
        const rank = (STATUS_RANK[a.status] ?? 9) - (STATUS_RANK[b.status] ?? 9);
        if (rank !== 0) return rank;
        const at = Date.parse(a.confirmedAt ?? a.anchorTime);
        const bt = Date.parse(b.confirmedAt ?? b.anchorTime);
        return (Number.isFinite(bt) ? bt : 0) - (Number.isFinite(at) ? at : 0);
      }),
    [zones],
  );

  return (
    <section className="market-zone-panel" data-testid="market-zone-panel">
      <div className="market-zone-head">
        <span className="market-zone-title">{t('market_zone_panel_title')}</span>
        <span className="badge mono">
          {ordered.length} {t('market_zone_count')}
        </span>
        {loading ? <span className="muted small">{t('market_zone_loading')}</span> : null}
        {error ? <span className="field-error">{`${t('market_zone_error')}: ${error}`}</span> : null}
      </div>
      {permissions.length > 0 ? (
        <div className="market-permission-bar" data-testid="market-permission-bar">
          <span className="market-zone-title">{t('permission_title')}</span>
          {permissions.map((permission) => {
            const stateKey = PERMISSION_KEY[permission.state];
            return (
              <span
                key={`${permission.ownerKey}:${permission.instrumentId}:${permission.interval}`}
                className={`market-permission-chip ${permissionTone(permission.state)}`}
                title={permission.reason ?? undefined}
                data-testid={`market-permission-${permission.ownerKey}`}
              >
                {permission.strategyName ?? permission.ownerKey}
                {' · '}
                {stateKey ? t(stateKey) : permission.state}
                {' · '}
                {t('permission_size')} x{permission.sizeMultiplier}
              </span>
            );
          })}
        </div>
      ) : null}
      {!loading && !error && ordered.length === 0 ? (
        <div className="market-zone-empty">{t('market_zone_empty')}</div>
      ) : null}
      {ordered.length > 0 ? (
        <div className="market-zone-list">
          {ordered.map((zone) => {
            const bullish = zone.direction !== 'BEAR';
            const remaining = zoneRemainingMs(zone, now);
            const expired = remaining === 0 || zone.status === 'EXPIRED' || zone.status === 'INVALIDATED';
            const invalidation = zoneInvalidationPrice(zone);
            const typeKey = TYPE_KEY[zone.zoneType];
            const statusKey = STATUS_KEY[zone.status];
            return (
              <article
                key={zone.publicId}
                className={`market-zone-card${bullish ? ' is-bull' : ' is-bear'}${expired ? ' is-dead' : ''}`}
                data-testid={`market-zone-${zone.publicId}`}
              >
                <div className="market-zone-card-head">
                  <span className={`market-zone-direction ${bullish ? 'is-bull' : 'is-bear'}`}>
                    {bullish ? t('market_zone_demand') : t('market_zone_supply')}
                  </span>
                  <span className="market-zone-type">
                    {typeKey ? t(typeKey) : zone.zoneType}
                  </span>
                  <span
                    className="market-zone-status"
                    style={{ color: statusColor(zone.status), borderColor: statusColor(zone.status) }}
                  >
                    {statusKey ? t(statusKey) : zone.status}
                  </span>
                </div>
                <div className="market-zone-price mono">
                  {formatPrice(zone.bottom)} – {formatPrice(zone.top)}
                </div>
                <dl className="market-zone-meta">
                  <div>
                    <dt>{t('market_zone_anchor')}</dt>
                    <dd className="mono">{formatTime(zone.anchorTime, lang)}</dd>
                  </div>
                  <div>
                    <dt>{t('market_zone_expires_in')}</dt>
                    <dd className="mono" data-testid={`market-zone-countdown-${zone.publicId}`}>
                      {zone.expiresAt ? formatCountdown(remaining) : t('market_zone_no_expiry')}
                    </dd>
                  </div>
                  <div>
                    <dt>{t('market_zone_invalidation')}</dt>
                    <dd className="mono">
                      {invalidation == null ? '—' : formatPrice(String(invalidation))}
                    </dd>
                  </div>
                  <div>
                    <dt>{t('market_zone_source')}</dt>
                    <dd>{zone.source ?? '—'}</dd>
                  </div>
                </dl>
              </article>
            );
          })}
        </div>
      ) : null}
    </section>
  );
}
