import { useState } from 'react';
import { apiErrorText } from '../../../shared/http/errors';
import {
  enumLabel,
  POSITION_SIDE_LABELS,
  POSITION_SOURCE_LABELS,
} from '../../../shared/enumLabels';
import { useI18n, type UiLang } from '../../../shared/i18n';
import { forceDeletePosition } from '../api';
import {
  formatAmount,
  formatIsoDate,
  formatPnl,
  formatPnlPct,
  formatPrice,
  formatQty,
  instrumentDisplayParts,
  positionDirection,
  positionRowKey,
  sumPresent,
  toNumber,
} from '../positionMath';
import type { LivePositionView } from '../positionMath';
import {
  hasPositionOwnershipInfo,
  positionIdOf,
  positionOwnerLabel,
} from '../positionOwnership';
import { useLivePositions } from '../useLivePositions';
import { ClosePositionModal } from './ClosePositionModal';

type LivePositionsPanelProps = {
  accountPublicId: string;
  /** 外部在下单 / 平仓后 +1，触发快速轮询。 */
  refreshToken: number;
  /** 仅测试账户显示「强制删除」入口（需求 §16.6）。 */
  testAccount: boolean;
  /** 币种后缀（可选，仅合计展示用）。 */
  currency?: string;
  /** 持仓变化（平仓单提交 / 强删成功）后通知父页面刷新自己的数据。 */
  onChanged?: () => void;
};

// 走查 F2b：source 缺失（旧后端）时「来源」格的悬停说明；内联双语，避免本轮动 shared/i18n.tsx
const SOURCE_MISSING_TITLE: Record<UiLang, string> = {
  zh: '升级后端后可显示持仓来源（成交累积 / 历史数据）',
  en: 'Position source (fills / history) appears after the backend is upgraded',
};

/**
 * 实时持仓面板（需求 §16.4 / §16.6）：
 * - 三态齐全：空状态 / 加载中 / 失败重试；底部合计市值与浮盈；
 * - 所有账户都能「平仓」；测试账户额外有「强制删除」（二次确认）；
 * - 现价缺失按来源给出悬停解释（后端未升级时不报错、显示「—」）。
 */
export function LivePositionsPanel({
  accountPublicId,
  refreshToken,
  testAccount,
  currency,
  onChanged,
}: LivePositionsPanelProps) {
  const { lang, t } = useI18n();
  const { loading, error, rows, reload } = useLivePositions(
    accountPublicId,
    refreshToken,
    Boolean(accountPublicId),
  );
  const [closing, setClosing] = useState<LivePositionView | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [acting, setActing] = useState(false);

  async function onForceDelete(view: LivePositionView) {
    const p = view.position;
    // 确认文案里的标的：名称缺失或与编码相同时只显示编码一次（走查 F2）
    const label = instrumentDisplayParts(p.instrumentId, p.instrumentName).primary;
    // 二次确认：说明只删除持仓记录、不结算现金
    if (!window.confirm(t('paper_force_delete_pos_confirm').replace('{instrument}', label))) {
      return;
    }
    setActing(true);
    setActionError(null);
    try {
      // 同标的多空并存：带方向与资金桶定位具体持仓；旧后端没有 side 时不带参数（请求与改动前一致）。
      await forceDeletePosition(accountPublicId, p.instrumentId, {
        ...(p.side ? { direction: positionDirection(p.side) } : {}),
        allocationPublicId: p.allocationPublicId ?? null,
        positionId: positionIdOf(p),
      });
      setNotice(t('paper_force_delete_ok'));
      reload();
      onChanged?.();
    } catch (err) {
      setActionError(apiErrorText(err, lang));
    } finally {
      setActing(false);
    }
  }

  function onCloseSubmitted() {
    setClosing(null);
    setNotice(t('paper_close_ok'));
    // 触发快速轮询：平仓单成交后持仓立刻消失
    reload();
    onChanged?.();
  }

  if (!accountPublicId) {
    return (
      <div className="live-positions" data-testid="live-positions">
        <p className="small muted">{t('live_pos_no_account')}</p>
      </div>
    );
  }

  const totalMarketValue = sumPresent(rows.map((r) => r.marketValue));
  const totalPnl = sumPresent(rows.map((r) => r.unrealizedPnl));
  // 做空与杠杆增强字段：任一持仓带新字段才显示这几列，旧后端布局完全不变。
  const showMarginColumns = rows.some((r) => {
    const p = r.position;
    return (
      p.leverage != null ||
      p.margin != null ||
      p.liquidationPrice != null ||
      p.marginReturnPct != null
    );
  });

  return (
    <div className="live-positions" data-testid="live-positions">
      {notice ? <p className="small success">{notice}</p> : null}
      {actionError ? <p className="field-error">{actionError}</p> : null}
      {rows.length > 0 ? (
        <>
          {/* 已有数据时轮询瞬时失败不顶掉表格：一行小字提示显示的是上一次的数据（验收 G1） */}
          {error ? (
            <p className="field-error" data-testid="live-positions-stale-error">
              {t('live_pos_stale_error').replace('{reason}', error)}{' '}
              <button type="button" className="btn btn-sm" onClick={() => reload()}>
                {t('live_pos_retry')}
              </button>
            </p>
          ) : null}
          <div className="table-wrap">
            <table className="data-table responsive-cards">
              <thead>
                <tr>
                  <th>{t('live_pos_col_instrument')}</th>
                  <th>{t('live_pos_col_side')}</th>
                  <th>{t('live_pos_col_qty')}</th>
                  <th>{t('live_pos_col_avg_price')}</th>
                  <th>{t('live_pos_col_mark_price')}</th>
                  {showMarginColumns ? (
                    <>
                      <th>{t('live_pos_col_leverage')}</th>
                      <th>{t('live_pos_col_margin')}</th>
                      <th>{t('live_pos_col_liquidation')}</th>
                      <th>{t('live_pos_col_margin_return')}</th>
                    </>
                  ) : null}
                  <th>{t('live_pos_col_pnl')}</th>
                  <th>{t('live_pos_col_sl_tp')}</th>
                  <th>{t('live_pos_col_source')}</th>
                  <th>{t('live_pos_col_actions')}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((view) => {
                  const p = view.position;
                  // 同一标的可能多空并存：行 key / testid 带方向
                  const rowKey = positionRowKey(p);
                  // 名称缺失或与编码相同时只显示编码一次（走查 F2）
                  const instrumentDisplay = instrumentDisplayParts(p.instrumentId, p.instrumentName);
                  const pnl = view.unrealizedPnl;
                  const pnlTone =
                    pnl == null
                      ? undefined
                      : pnl > 0
                        ? 'pnl-pos'
                        : pnl < 0
                          ? 'pnl-neg'
                          : undefined;
                  const sideLabel = p.side
                    ? enumLabel(POSITION_SIDE_LABELS, p.side, lang)
                    : '—';
                  const sourceMissing = p.source == null;
                  const sourceTitle =
                    p.source === 'FILLS'
                      ? t('live_pos_source_fills_title')
                          .replace('{count}', String(p.sourceFillCount ?? 0))
                          .replace('{date}', formatIsoDate(p.lastFillAt))
                      : p.source === 'LEGACY'
                        ? t('live_pos_source_legacy_title')
                        : undefined;
                  const markTitle =
                    view.markPriceSource === 'AVG_PRICE'
                      ? t('live_pos_mark_avg_title')
                      : view.markPriceSource == null
                        ? t('live_pos_mark_na_title')
                        : view.markPriceSource === 'CANDLE'
                          ? t('live_pos_mark_candle_title')
                          : undefined;
                  return (
                    <tr key={rowKey} data-testid={`live-position-${rowKey}`}>
                      <td data-label={t('live_pos_col_instrument')}>
                        <div>{instrumentDisplay.primary}</div>
                        {instrumentDisplay.secondary ? (
                          <div className="small muted mono">{instrumentDisplay.secondary}</div>
                        ) : null}
                        {hasPositionOwnershipInfo(p) ? (
                          <div
                            className="small muted"
                            data-testid={`live-position-owner-${rowKey}`}
                          >
                            {positionOwnerLabel(p, lang)}
                          </div>
                        ) : null}
                      </td>
                      <td data-label={t('live_pos_col_side')}>{sideLabel}</td>
                      <td className="mono" data-label={t('live_pos_col_qty')}>
                        {formatQty(p.quantity) ?? p.quantity}
                      </td>
                      <td className="mono" data-label={t('live_pos_col_avg_price')}>
                        {formatPrice(p.avgPrice) ?? '—'}
                      </td>
                      <td className="mono" data-label={t('live_pos_col_mark_price')}>
                        <span title={markTitle}>
                          {view.markPrice != null ? (formatPrice(view.markPrice) ?? '—') : '—'}
                          {view.markPriceSource === 'AVG_PRICE' ? ' *' : ''}
                        </span>
                      </td>
                      {showMarginColumns ? (
                        <>
                          <td
                            className="mono"
                            data-label={t('live_pos_col_leverage')}
                            data-testid={`live-position-leverage-${rowKey}`}
                          >
                            {p.leverage != null ? `${p.leverage}×` : '—'}
                          </td>
                          <td
                            className="mono"
                            data-label={t('live_pos_col_margin')}
                            data-testid={`live-position-margin-${rowKey}`}
                          >
                            {formatAmount(p.margin) ?? '—'}
                          </td>
                          <td
                            className="mono"
                            data-label={t('live_pos_col_liquidation')}
                            data-testid={`live-position-liquidation-${rowKey}`}
                          >
                            {p.liquidationPrice != null && p.liquidationPrice !== ''
                              ? (formatPrice(p.liquidationPrice) ?? '—')
                              : '—'}
                          </td>
                          <td
                            className={`mono ${
                              toNumber(p.marginReturnPct) != null
                                ? (toNumber(p.marginReturnPct) as number) > 0
                                  ? 'pnl-pos'
                                  : (toNumber(p.marginReturnPct) as number) < 0
                                    ? 'pnl-neg'
                                    : ''
                                : ''
                            }`}
                            data-label={t('live_pos_col_margin_return')}
                            data-testid={`live-position-margin-return-${rowKey}`}
                          >
                            {formatPnlPct(toNumber(p.marginReturnPct))}
                          </td>
                        </>
                      ) : null}
                      <td
                        data-label={t('live_pos_col_pnl')}
                        data-testid={`live-position-pnl-${rowKey}`}
                      >
                        <span className={`mono ${pnlTone ?? ''}`}>{formatPnl(pnl)}</span>
                        <div className={`small mono ${pnlTone ?? 'muted'}`}>
                          {formatPnlPct(view.unrealizedPnlPct)}
                        </div>
                      </td>
                      <td className="mono" data-label={t('live_pos_col_sl_tp')}>
                        {p.stopPrice != null || p.targetPrice != null
                          ? `${formatPrice(p.stopPrice) ?? '—'} / ${formatPrice(p.targetPrice) ?? '—'}`
                          : (
                            <span title={t('live_pos_sl_tp_none_title')}>—</span>
                          )}
                      </td>
                      <td data-label={t('live_pos_col_source')}>
                        {sourceMissing ? (
                          // 走查 F2b：旧后端没有 source 字段，与其它缺失列同风格（— + 悬停说明）
                          <span title={SOURCE_MISSING_TITLE[lang]}>—</span>
                        ) : (
                          <span className="badge" title={sourceTitle}>
                            {enumLabel(POSITION_SOURCE_LABELS, p.source, lang)}
                          </span>
                        )}
                      </td>
                      <td data-label="" className="card-actions">
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          data-testid={`position-close-${rowKey}`}
                          onClick={() => {
                            setNotice(null);
                            setActionError(null);
                            setClosing(view);
                          }}
                        >
                          {t('live_pos_close')}
                        </button>
                        {testAccount ? (
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm btn-danger"
                            data-testid={`position-force-delete-${rowKey}`}
                            disabled={acting}
                            onClick={() => void onForceDelete(view)}
                          >
                            {t('live_pos_force_delete')}
                          </button>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="small muted live-pos-totals">
            {t('live_pos_total_market_value')}
            <span className="mono" style={{ marginLeft: 6 }}>
              {formatAmount(totalMarketValue) ?? '—'}
              {currency ? ` ${currency}` : ''}
            </span>
            <span style={{ margin: '0 10px' }}>·</span>
            {t('live_pos_total_pnl')}
            <span
              className={`mono${totalPnl != null && totalPnl > 0 ? ' pnl-pos' : totalPnl != null && totalPnl < 0 ? ' pnl-neg' : ''}`}
              style={{ marginLeft: 6 }}
            >
              {formatPnl(totalPnl)}
              {currency ? ` ${currency}` : ''}
            </span>
          </p>
        </>
      ) : loading ? (
        <p className="small muted">{t('live_pos_loading')}</p>
      ) : error ? (
        <p className="field-error">
          {t('live_pos_load_failed')}：{error}{' '}
          <button type="button" className="btn btn-sm" onClick={() => reload()}>
            {t('live_pos_retry')}
          </button>
        </p>
      ) : (
        <p className="small muted" data-testid="live-positions-empty">
          {t('live_pos_empty')}
        </p>
      )}
      {closing ? (
        <ClosePositionModal
          accountPublicId={accountPublicId}
          view={closing}
          currency={currency}
          onClose={() => setClosing(null)}
          onSubmitted={onCloseSubmitted}
        />
      ) : null}
    </div>
  );
}
