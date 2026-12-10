import { useState } from 'react';

import { useI18n } from '../../../shared/i18n';
import { fillTemplate } from '../tradeFormat';
import type { TradeTaskView } from '../types';
import '../trades.css';

type Props = {
  task: TradeTaskView;
  /** 请求进行中：确认按钮禁用并显示「处理中」。 */
  pending: boolean;
  onClose: () => void;
  /** 确认关闭；第二个参数为「同时平仓」（需求 §5.4 T10）。 */
  onConfirm: (task: TradeTaskView, closePositions: boolean) => void;
};

/**
 * 关闭交易确认弹窗（需求 §5.4，任务 FE-2）。
 * 文案写明：已有持仓保留、未成交挂单撤销；模拟账户可勾选同时平仓。
 */
export function TradeDisableDialog({ task, pending, onClose, onConfirm }: Props) {
  const { t } = useI18n();
  const [closePositions, setClosePositions] = useState(false);
  return (
    <div className="modal-backdrop is-open" role="presentation" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-labelledby="trade-disable-title"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="trade-disable-title">{t('trades_disable_confirm_title')}</h2>
        <p className="small" style={{ fontWeight: 600 }}>
          {fillTemplate(t('trades_disable_confirm_body'), {
            name: task.name || task.publicId.slice(0, 8),
          })}
        </p>
        {task.accountMode === 'PAPER' ? (
          <label className="checkbox-row small" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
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
        ) : null}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={pending}>
            {t('cancel')}
          </button>
          <button
            type="button"
            className="btn btn-danger"
            disabled={pending}
            onClick={() => onConfirm(task, closePositions)}
          >
            {pending ? t('trades_switch_busy') : t('trades_switch_disable')}
          </button>
        </div>
      </div>
    </div>
  );
}
