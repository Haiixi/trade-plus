import { useState } from 'react';

import { useI18n } from '../../../shared/i18n';
import { fillTemplate } from '../tradeFormat';
import '../trades.css';

type Props = {
  /** 将要开启的交易数量。 */
  count: number;
  /** 其中实盘账户的数量：大于 0 时必须勾选风险声明。 */
  liveCount: number;
  pending: boolean;
  onClose: () => void;
  onConfirm: (acknowledgedRisk: boolean) => void;
};

/**
 * 批量开启确认（需求 §5.4 / T10）：账户页「全部开启」使用。
 * 逐条走单个开启校验，失败的任务保持原状态；实盘任务必须勾选风险声明。
 */
export function TradeBatchEnableDialog({
  count,
  liveCount,
  pending,
  onClose,
  onConfirm,
}: Props) {
  const { t } = useI18n();
  const [ack, setAck] = useState(false);
  const needAck = liveCount > 0;
  return (
    <div className="modal-backdrop is-open" role="presentation" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-labelledby="trade-batch-enable-title"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="trade-batch-enable-title">{t('trades_batch_enable_title')}</h2>
        <p className="small" style={{ fontWeight: 600 }}>
          {fillTemplate(t('trades_batch_enable_body'), { count })}
        </p>
        {needAck ? (
          <label
            className="checkbox-row small"
            style={{ display: 'flex', gap: 8, alignItems: 'center' }}
          >
            <input
              type="checkbox"
              checked={ack}
              disabled={pending}
              onChange={(e) => setAck(e.target.checked)}
            />
            <span>
              {t('trades_enable_risk_ack')}
              <span className="muted" style={{ display: 'block' }}>
                {fillTemplate(t('trades_batch_enable_live_hint'), { count: liveCount })}
              </span>
            </span>
          </label>
        ) : null}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={pending}>
            {t('cancel')}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={pending || (needAck && !ack)}
            onClick={() => onConfirm(needAck ? ack : false)}
          >
            {pending ? t('trades_switch_busy') : t('trades_batch_enable_confirm')}
          </button>
        </div>
      </div>
    </div>
  );
}
