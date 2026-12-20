import { useI18n } from '../../../shared/i18n';
import {
  executionChannelLabel,
  executionChannelOf,
  realSubmitDisarmedNote,
} from '../executionFormat';
import type { TradeTaskView } from '../types';
import '../trades.css';

type Props = {
  task: Pick<TradeTaskView, 'executionChannel' | 'realSubmitArmed'>;
  /** 列表页按需从 eligibility 补取的总开关状态；显式传入时覆盖 task.realSubmitArmed。 */
  realSubmitArmed?: boolean | null;
};

/**
 * 执行通道徽标（规格 §6）：
 * SHADOW / 字段为空 →「影子」；REAL →「真实执行 · Deepcoin 永续」；
 * realSubmitArmed === false 时附「本轮未开启真实下单」。
 * 只依赖执行通道字段，绝不因账户是 LIVE 就显示真实下单文案。
 */
export function TradeExecutionBadge({ task, realSubmitArmed }: Props) {
  const { lang } = useI18n();
  const channel = executionChannelOf(task.executionChannel);
  const label = executionChannelLabel(task.executionChannel, lang);
  const armed = realSubmitArmed !== undefined ? realSubmitArmed : task.realSubmitArmed;
  const disarmedNote =
    channel === 'REAL' ? realSubmitDisarmedNote(armed, lang) : null;
  return (
    <span className="trade-execution-cell">
      <span
        className={`badge ${channel === 'REAL' ? 'badge-warn' : 'badge-shadow'}`}
        data-testid="trade-execution-badge"
        data-channel={channel}
      >
        {label}
      </span>
      {disarmedNote ? (
        <span
          className="badge badge-warn"
          data-testid="trade-real-disarmed"
          title={disarmedNote}
        >
          {disarmedNote}
        </span>
      ) : null}
    </span>
  );
}
