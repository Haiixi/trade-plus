import {
  enumLabel,
  TRADE_PAUSE_REASON_LABELS,
  TRADE_STATUS_LABELS,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { tradeStatusBadgeClass } from '../tradeFormat';
import type { TradeTaskView } from '../types';
import '../trades.css';

type Props = {
  task: Pick<TradeTaskView, 'status' | 'pauseReason'>;
  /** 影子运行时附一句醒目说明（列表与明细都要写明「影子运行，未真实下单」）。 */
  withShadowNote?: boolean;
};

/**
 * 交易状态徽标（需求 §5.4）：开关 × 运行状况合成一个标签——未开启 / 运行中 /
 * 已暂停（附原因）/ 影子运行（醒目标识「影子运行，未真实下单」）。
 */
export function TradeStatusBadge({ task, withShadowNote }: Props) {
  const { lang, t } = useI18n();
  const shadow = task.status === 'SHADOW';
  return (
    <span className="trade-status-cell">
      <span className={tradeStatusBadgeClass(task.status)} data-testid="trade-status-badge">
        {enumLabel(TRADE_STATUS_LABELS, task.status, lang)}
      </span>
      {task.status === 'PAUSED' && task.pauseReason ? (
        <span className="trade-pause-reason">
          {t('trades_pause_reason_prefix')}
          {enumLabel(TRADE_PAUSE_REASON_LABELS, task.pauseReason, lang)}
        </span>
      ) : null}
      {shadow && withShadowNote ? (
        <span className="badge badge-shadow" data-testid="trade-shadow-note">
          {t('trades_shadow_badge')}
        </span>
      ) : null}
    </span>
  );
}
