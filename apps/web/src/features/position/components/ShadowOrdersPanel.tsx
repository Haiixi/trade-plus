import { enumLabel, formatLocaleDateTime } from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import type { ShadowOrder, ShadowOrderList, ShadowOrderStatus } from '../types';
import {
  SHADOW_CLOSE_REASON_LABELS,
  SHADOW_PERIOD_LABELS,
  SHADOW_SIDE_LABELS,
  SHADOW_STATUS_LABELS,
  shadowReasonLabel,
} from '../shadowLabels';
import {
  formatReturnPct,
  formatSignedAmount,
  formatWinRate,
  pnlTone,
  shadowTotalPages,
  truncateReasonDetail,
} from '../shadowFormat';

/**
 * 影子订单面板（需求 §15.3 Q7 / D6 / D7）：纯展示组件，全部数据与状态由 props 驱动，
 * 拉数据与分页状态由页面的接线层负责（PositionPage 里的 ShadowOrdersSection）——
 * 这样 bench harness 可以注入假数据做无头取证，不发任何后端请求。
 */

export type ShadowFilter = 'ALL' | ShadowOrderStatus;

const FILTERS: { value: ShadowFilter; labelKey: 'shadow_filter_all' | 'shadow_filter_open' | 'shadow_filter_closed' | 'shadow_filter_replaced' }[] = [
  { value: 'ALL', labelKey: 'shadow_filter_all' },
  { value: 'OPEN', labelKey: 'shadow_filter_open' },
  { value: 'CLOSED', labelKey: 'shadow_filter_closed' },
  { value: 'REPLACED', labelKey: 'shadow_filter_replaced' },
];

type ShadowOrdersPanelProps = {
  data: ShadowOrderList | null;
  loading: boolean;
  error: string | null;
  filter: ShadowFilter;
  page: number;
  onFilterChange: (filter: ShadowFilter) => void;
  onPageChange: (page: number) => void;
  onRefresh: () => void;
};

const cardStyle: React.CSSProperties = {
  border: '1px solid var(--border, #333)',
  borderRadius: 8,
  padding: 12,
};

const summaryItemStyle: React.CSSProperties = {
  background: 'rgba(255,255,255,0.03)',
  padding: 8,
  borderRadius: 6,
  minWidth: 72,
};

function toneColor(tone: 'win' | 'loss' | 'flat'): string | undefined {
  if (tone === 'win') return 'var(--success)';
  if (tone === 'loss') return 'var(--danger)';
  return undefined;
}

/** 汇总 7 项：null 显示「—」；胜率按百分数（0.5 → 50%）。 */
function ShadowSummary({ summary }: { summary: ShadowOrderList['summary'] | null }) {
  const { t } = useI18n();
  const totalPnlTone = pnlTone(summary?.totalPnl ?? null);
  const items: { label: string; value: string; color?: string }[] = [
    { label: t('shadow_summary_open'), value: summary ? String(summary.open) : '—' },
    { label: t('shadow_summary_closed'), value: summary ? String(summary.closed) : '—' },
    { label: t('shadow_summary_wins'), value: summary ? String(summary.wins) : '—' },
    { label: t('shadow_summary_losses'), value: summary ? String(summary.losses) : '—' },
    { label: t('shadow_summary_win_rate'), value: formatWinRate(summary?.winRate ?? null) },
    {
      label: t('shadow_summary_total_pnl'),
      value: formatSignedAmount(summary?.totalPnl ?? null),
      color: toneColor(totalPnlTone),
    },
    { label: t('shadow_summary_avg_return'), value: formatReturnPct(summary?.avgReturnPct ?? null) },
  ];
  return (
    <div data-testid="shadow-summary" style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
      {items.map((item) => (
        <div key={item.label} style={summaryItemStyle}>
          <div style={{ fontSize: 12, opacity: 0.7 }}>{item.label}</div>
          <div style={{ fontSize: 14, fontWeight: 600, color: item.color }}>{item.value}</div>
        </div>
      ))}
    </div>
  );
}

function ShadowRow({ order }: { order: ShadowOrder }) {
  const { lang } = useI18n();
  const detail = truncateReasonDetail(order.reasonDetail);
  const tone = pnlTone(order.pnl);
  const pnlColor = toneColor(tone);
  // 周期档双语标签（未知值回退原码；period 为空时不显示小字）
  const periodTier = enumLabel(SHADOW_PERIOD_LABELS, order.period, lang);
  return (
    <tr>
      <td style={{ padding: '6px 8px 6px 0', whiteSpace: 'nowrap' }}>
        {formatLocaleDateTime(order.openedAt, lang)}
      </td>
      <td className="mono" style={{ padding: '6px 8px 6px 0' }}>
        {order.instrumentId}
      </td>
      <td style={{ padding: '6px 8px 6px 0' }} title={order.barInterval}>
        {order.barInterval || '—'}
        {periodTier && <div style={{ fontSize: 11, opacity: 0.7 }}>{periodTier}</div>}
      </td>
      <td style={{ padding: '6px 8px 6px 0' }}>
        {enumLabel(SHADOW_SIDE_LABELS, order.side, lang)}
      </td>
      <td className="mono" style={{ padding: '6px 8px 6px 0', textAlign: 'right' }}>
        {order.entryPrice ?? '—'}
      </td>
      <td className="mono" style={{ padding: '6px 8px 6px 0', textAlign: 'right' }}>
        {order.stopPrice ?? '—'}
      </td>
      <td className="mono" style={{ padding: '6px 8px 6px 0', textAlign: 'right' }}>
        {order.targetPrice ?? '—'}
      </td>
      <td className="mono" style={{ padding: '6px 8px 6px 0', textAlign: 'right' }}>
        {order.quantity ?? '—'}
      </td>
      <td style={{ padding: '6px 8px 6px 0' }} title={order.reasonDetail ?? undefined}>
        {shadowReasonLabel(order.reason, order.reasonDetail, lang)}
        {detail && (
          <div style={{ fontSize: 11, opacity: 0.7, maxWidth: 200 }}>{detail}</div>
        )}
      </td>
      <td style={{ padding: '6px 8px 6px 0' }}>
        {enumLabel(SHADOW_STATUS_LABELS, order.status, lang)}
      </td>
      <td style={{ padding: '6px 8px 6px 0' }}>
        {order.closeReason
          ? enumLabel(SHADOW_CLOSE_REASON_LABELS, order.closeReason, lang)
          : '—'}
      </td>
      <td
        className="mono"
        style={{ padding: '6px 8px 6px 0', textAlign: 'right', color: pnlColor }}
      >
        {formatSignedAmount(order.pnl)}
      </td>
      <td
        className="mono"
        style={{ padding: '6px 8px 6px 0', textAlign: 'right', color: pnlColor }}
      >
        {formatReturnPct(order.returnPct)}
      </td>
    </tr>
  );
}

export function ShadowOrdersPanel({
  data,
  loading,
  error,
  filter,
  page,
  onFilterChange,
  onPageChange,
  onRefresh,
}: ShadowOrdersPanelProps) {
  const { t } = useI18n();
  const total = data?.total ?? 0;
  const size = data?.size ?? 20;
  const totalPages = shadowTotalPages(total, size);
  const items = data?.items ?? [];
  const pageInfo = t('shadow_page_info')
    .replace('{page}', String(page + 1))
    .replace('{totalPages}', String(totalPages))
    .replace('{total}', String(total));

  return (
    <section style={cardStyle} aria-label={t('shadow_title')}>
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          flexWrap: 'wrap',
          marginBottom: 4,
        }}
      >
        <strong style={{ fontSize: 14 }}>{t('shadow_title')}</strong>
        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          style={{ padding: '4px 10px', fontSize: 12 }}
        >
          {t('shadow_refresh')}
        </button>
      </div>
      <p style={{ margin: '0 0 10px', fontSize: 12, opacity: 0.7 }}>{t('shadow_subtitle')}</p>

      <ShadowSummary summary={data?.summary ?? null} />

      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', margin: '10px 0' }}>
        {FILTERS.map((item) => {
          const active = filter === item.value;
          return (
            <button
              key={item.value}
              type="button"
              onClick={() => onFilterChange(item.value)}
              disabled={loading}
              style={{
                padding: '4px 12px',
                fontSize: 12,
                borderRadius: 999,
                border: '1px solid var(--border, #333)',
                background: active ? 'rgba(255,255,255,0.12)' : 'transparent',
                fontWeight: active ? 600 : 400,
                cursor: 'pointer',
              }}
            >
              {t(item.labelKey)}
            </button>
          );
        })}
      </div>

      {error && (
        <div
          role="alert"
          style={{
            padding: 10,
            borderRadius: 6,
            background: '#4a1f1f',
            color: '#ffd9d9',
            fontSize: 12,
            marginBottom: 8,
          }}
        >
          {error}
        </div>
      )}
      {loading && (
        <div style={{ fontSize: 12, opacity: 0.7, marginBottom: 8 }}>{t('shadow_loading')}</div>
      )}

      {!loading && !error && items.length === 0 ? (
        <div
          style={{
            border: '1px dashed var(--border, #333)',
            borderRadius: 8,
            padding: 24,
            fontSize: 13,
            opacity: 0.7,
          }}
        >
          {t('shadow_empty')}
        </div>
      ) : null}

      {items.length > 0 && (
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', fontSize: 12, borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ opacity: 0.7, textAlign: 'left' }}>
                <th style={{ padding: '4px 8px 4px 0' }}>{t('shadow_col_time')}</th>
                <th style={{ padding: '4px 8px 4px 0' }}>{t('shadow_col_instrument')}</th>
                <th style={{ padding: '4px 8px 4px 0' }}>{t('shadow_col_period')}</th>
                <th style={{ padding: '4px 8px 4px 0' }}>{t('shadow_col_side')}</th>
                <th align="right" style={{ padding: '4px 8px' }}>{t('shadow_col_entry')}</th>
                <th align="right" style={{ padding: '4px 8px' }}>{t('shadow_col_stop')}</th>
                <th align="right" style={{ padding: '4px 8px' }}>{t('shadow_col_target')}</th>
                <th align="right" style={{ padding: '4px 8px' }}>{t('shadow_col_qty')}</th>
                <th style={{ padding: '4px 8px 4px 0' }}>{t('shadow_col_reason')}</th>
                <th style={{ padding: '4px 8px 4px 0' }}>{t('shadow_col_status')}</th>
                <th style={{ padding: '4px 8px 4px 0' }}>{t('shadow_col_close_reason')}</th>
                <th align="right" style={{ padding: '4px 8px' }}>{t('shadow_col_pnl')}</th>
                <th align="right" style={{ padding: '4px 8px 4px 0' }}>{t('shadow_col_return')}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((order) => (
                <ShadowRow key={order.publicId} order={order} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {total > 0 && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            flexWrap: 'wrap',
            marginTop: 10,
            fontSize: 12,
          }}
        >
          <button
            type="button"
            onClick={() => onPageChange(page - 1)}
            disabled={loading || page <= 0}
            style={{ padding: '4px 10px', fontSize: 12 }}
          >
            {t('shadow_prev_page')}
          </button>
          <button
            type="button"
            onClick={() => onPageChange(page + 1)}
            disabled={loading || page >= totalPages - 1}
            style={{ padding: '4px 10px', fontSize: 12 }}
          >
            {t('shadow_next_page')}
          </button>
          <span data-testid="shadow-page-info">{pageInfo}</span>
        </div>
      )}
    </section>
  );
}
