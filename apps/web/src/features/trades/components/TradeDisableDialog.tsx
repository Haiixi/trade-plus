import { useI18n } from '../../../shared/i18n';
import { fillTemplate } from '../tradeFormat';
import type { TradeTaskView } from '../types';
import '../trades.css';

type Props = {
  task: TradeTaskView;
  /** 请求进行中：确认按钮禁用并显示「处理中…」。 */
  pending: boolean;
  onClose: () => void;
  /** 确认关闭：由父组件调用 disable 接口（已有持仓保留、未成交挂单撤销）。 */
  onConfirm: (task: TradeTaskView) => void;
};

/**
 * 关闭交易确认弹窗（需求 §5.4，任务 FE-2）：
 * 文案写明「已有持仓保留，未成交挂单会被撤销」；交易管理页与账户页「关联交易」共用。
 */
export function TradeDisableDialog({ task, pending, onClose, onConfirm }: Props) {
  const { t } = useI18n();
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
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={pending}>
            {t('cancel')}
          </button>
          <button
            type="button"
            className="btn btn-danger"
            disabled={pending}
            onClick={() => onConfirm(task)}
          >
            {pending ? t('trades_switch_busy') : t('trades_switch_disable')}
          </button>
        </div>
      </div>
    </div>
  );
}
