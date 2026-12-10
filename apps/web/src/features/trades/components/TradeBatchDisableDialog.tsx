import { useState } from 'react';

import { useI18n } from '../../../shared/i18n';
import { fillTemplate } from '../tradeFormat';
import '../trades.css';

type Props = {
  /** 将要关闭的交易数量。 */
  count: number;
  pending: boolean;
  onClose: () => void;
  /** closePositions = 同时平掉模拟持仓（需求 §5.4 T10）。 */
  onConfirm: (closePositions: boolean) => void;
};

/**
 * 批量关闭确认（需求 §5.4 / T10）：账户页「关闭全部」使用。
 * 逐条关闭，失败的交易保持原状态，结果由调用方提示。
 */
export function TradeBatchDisableDialog({ count, pending, onClose, onConfirm }: Props) {
  const { t } = useI18n();
  const [closePositions, setClosePositions] = useState(false);
  return (
    <div className="modal-backdrop is-open" role="presentation" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-labelledby="trade-batch-disable-title"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="trade-batch-disable-title">{t('trades_batch_disable_title')}</h2>
        <p className="small" style={{ fontWeight: 600 }}>
          {fillTemplate(t('trades_batch_disable_body'), { count })}
        </p>
        <label
          className="checkbox-row small"
          style={{ display: 'flex', gap: 8, alignItems: 'center' }}
        >
          <input
            type="checkbox"
            checked={closePositions}
            disabled={pending}
            onChange={(e) => setClosePositions(e.target.checked)}
          />
          <span>
            {t('trades_disable_close_positions')}
            <span className="muted" style={{ display: 'block' }}>
              {t('trades_disable_close_positions_hint')}
            </span>
          </span>
        </label>
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={pending}>
            {t('cancel')}
          </button>
          <button
            type="button"
            className="btn btn-danger"
            disabled={pending}
            onClick={() => onConfirm(closePositions)}
          >
            {pending ? t('trades_switch_busy') : t('trades_batch_disable_confirm')}
          </button>
        </div>
      </div>
    </div>
  );
}
