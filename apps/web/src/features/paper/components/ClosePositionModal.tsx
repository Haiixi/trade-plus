import { useMemo, useState, type FormEvent } from 'react';
import { apiErrorText } from '../../../shared/http/errors';
import { useI18n } from '../../../shared/i18n';
import { closePosition } from '../api';
import {
  formatAmount,
  formatPnl,
  formatPnlPct,
  formatPrice,
  formatQty,
  instrumentDisplayParts,
  isCnInstrument,
  toNumber,
} from '../positionMath';
import type { LivePositionView } from '../positionMath';
import type { Order } from '../types';

type ClosePositionModalProps = {
  accountPublicId: string;
  /** 被平仓的持仓行视图（含现价与本地盈亏）。 */
  view: LivePositionView;
  /** 币种后缀（可选，仅展示用）。 */
  currency?: string;
  onClose: () => void;
  /** 平仓单提交成功（NEW 状态，等撮合成交）。 */
  onSubmitted: (order: Order) => void;
};

/** 输入框默认值用「无千分位」的普通数字串，避免用户提交带逗号的文本。 */
function plainNumber(raw: string | number | null | undefined): string {
  const n = toNumber(raw);
  return n == null ? '' : String(n);
}

/**
 * 平仓弹窗（需求 §16.4 / §16.6）：
 * - 默认全部持仓、默认现价；A 股校验 100 股整数倍且不超过持仓；
 * - 实时显示预计回收金额与本次盈亏；模拟盘按填写的成交价成交；
 * - 失败用后端中文原因（messageZh）展示。
 */
export function ClosePositionModal({
  accountPublicId,
  view,
  currency,
  onClose,
  onSubmitted,
}: ClosePositionModalProps) {
  const { lang, t } = useI18n();
  const p = view.position;
  const isCn = isCnInstrument(p.instrumentId);
  const [qty, setQty] = useState(() => plainNumber(p.quantity));
  const [price, setPrice] = useState(() => plainNumber(view.markPrice));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  const avg = toNumber(p.avgPrice);
  const qtyNum = toNumber(qty);
  const priceNum = toNumber(price);
  const posQty = toNumber(p.quantity);

  // 实时预估：回收金额 = 平仓数量 × 成交价；本次盈亏 =（成交价 − 均价）× 数量（SHORT 反向）。
  const estimate = useMemo(() => {
    if (qtyNum == null || priceNum == null) return null;
    const proceeds = qtyNum * priceNum;
    const dir = p.side === 'SHORT' ? -1 : 1;
    const pnl = avg == null ? null : (priceNum - avg) * qtyNum * dir;
    const basis = avg != null && avg !== 0 ? avg * qtyNum : null;
    const pnlPct = pnl != null && basis != null ? (pnl / basis) * 100 : null;
    return { proceeds, pnl, pnlPct };
  }, [qtyNum, priceNum, avg, p.side]);

  function validate(): string {
    if (qtyNum == null || qtyNum <= 0) return t('paper_close_qty_not_positive');
    if (isCn && (!Number.isInteger(qtyNum) || qtyNum % 100 !== 0)) {
      return t('paper_close_qty_cn_lots');
    }
    if (posQty != null && qtyNum > posQty) return t('paper_close_qty_over');
    if (price !== '' && (priceNum == null || priceNum <= 0)) {
      return t('paper_close_price_not_positive');
    }
    return '';
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const invalid = validate();
    if (invalid) {
      setError(invalid);
      return;
    }
    setError('');
    setPending(true);
    try {
      // 空头 / 同标的多空并存：方向与资金桶必须传，后端据此定位具体持仓。
      // 旧后端（持仓没有 side）不传方向，保持请求体与改动前完全一致（契约缺省 LONG）。
      const order = await closePosition(accountPublicId, p.instrumentId, {
        quantity: qty.trim(),
        ...(price.trim() !== '' ? { price: price.trim() } : {}),
        ...(p.side ? { direction: p.side } : {}),
        ...(p.allocationPublicId ? { allocationPublicId: p.allocationPublicId } : {}),
      });
      onSubmitted(order);
    } catch (err) {
      setError(apiErrorText(err, lang));
    } finally {
      setPending(false);
    }
  }

  // 名称缺失或与编码相同时只显示编码一次（走查 F2）
  const instrumentDisplay = instrumentDisplayParts(p.instrumentId, p.instrumentName);
  const suffix = currency ? ` ${currency}` : '';

  return (
    <div className="modal-backdrop is-open" role="presentation" onClick={onClose}>
      <div
        className="modal panel"
        role="dialog"
        aria-labelledby="close-position-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="panel-head">
          <h2 id="close-position-title" className="panel-title">
            {t('paper_close_title')}
          </h2>
        </div>
        <form className="panel-body" onSubmit={(e) => void onSubmit(e)}>
          <div className="form-grid">
            <div className="field field-span-2">
              <span className="metric-label">{t('live_pos_col_instrument')}</span>
              <div>
                <strong>{instrumentDisplay.primary}</strong>
                {instrumentDisplay.secondary ? (
                  <span className="small muted mono" style={{ marginLeft: 8 }}>
                    {instrumentDisplay.secondary}
                  </span>
                ) : null}
              </div>
            </div>
            <div className="field">
              <span className="metric-label">{t('live_pos_col_qty')}</span>
              <div className="mono">{formatQty(p.quantity) ?? p.quantity}</div>
            </div>
            <div className="field">
              <span className="metric-label">{t('live_pos_col_mark_price')}</span>
              <div className="mono">
                {view.markPrice != null ? (formatPrice(view.markPrice) ?? '—') : '—'}
              </div>
            </div>
            <div className="field">
              <label htmlFor="close-position-qty">{t('paper_close_qty_label')}</label>
              <input
                id="close-position-qty"
                className="input mono"
                value={qty}
                onChange={(e) => setQty(e.target.value)}
                inputMode="decimal"
                required
              />
              <p className="small muted" style={{ marginTop: 4 }}>
                {isCn ? t('paper_close_qty_cn_lots') : t('paper_close_qty_hint')}
              </p>
            </div>
            <div className="field">
              <label htmlFor="close-position-price">{t('paper_close_price_label')}</label>
              <input
                id="close-position-price"
                className="input mono"
                value={price}
                onChange={(e) => setPrice(e.target.value)}
                inputMode="decimal"
                placeholder={view.markPrice != null ? plainNumber(view.markPrice) : ''}
              />
              <p className="small muted" style={{ marginTop: 4 }}>{t('paper_close_price_hint')}</p>
            </div>
            <div className="field field-span-2">
              <div className="metric-label">
                {t('paper_close_proceeds')}
                <span className="mono" style={{ marginLeft: 8 }}>
                  {estimate ? formatAmount(estimate.proceeds) : '—'}
                  {estimate ? suffix : ''}
                </span>
              </div>
              <div className="metric-label" style={{ marginTop: 4 }}>
                {t('paper_close_pnl')}
                {estimate?.pnl != null ? (
                  <span
                    className="mono"
                    style={{
                      marginLeft: 8,
                      color:
                        estimate.pnl > 0
                          ? 'var(--success)'
                          : estimate.pnl < 0
                            ? 'var(--danger)'
                            : undefined,
                    }}
                  >
                    {formatPnl(estimate.pnl)}
                    {suffix}
                    {estimate.pnlPct != null ? `（${formatPnlPct(estimate.pnlPct)}）` : ''}
                  </span>
                ) : (
                  <span className="mono" style={{ marginLeft: 8 }}>—</span>
                )}
              </div>
            </div>
            {error ? (
              <p className="field-error field-span-2">{error}</p>
            ) : null}
            <div className="field field-span-2" style={{ display: 'flex', gap: 8 }}>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={pending}
                data-testid="close-position-submit"
              >
                {pending ? t('paper_close_submitting') : t('paper_close_submit')}
              </button>
              <button type="button" className="btn" onClick={onClose} disabled={pending}>
                {t('cancel')}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
