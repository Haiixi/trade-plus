import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { enumLabel, TRADE_ENABLE_FAILURE_LABELS } from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { fetchRealExecutionEligibility } from '../api';
import { canConfirmRealEnable, tradeEnableFailureTitle } from '../executionFormat';
import { RealEligibilityPanel } from './RealEligibilityPanel';
import type {
  RealExecutionEligibility,
  TradeEnableFailure,
  TradeTaskView,
} from '../types';
import '../trades.css';

type Props = {
  task: TradeTaskView;
  /** null = 还没提交（实盘确认视图）；非 null = 校验失败列表视图（422 响应体）。 */
  failures: TradeEnableFailure[] | null;
  onClose: () => void;
  /** 确认视图点「确认开启」：带风险声明结果，由父组件调用开启接口。 */
  onConfirm: (acknowledgedRisk: boolean) => void;
  /** 金额 / 市场 / 数据类失败项 → 打开编辑弹窗改交易。 */
  onOpenEdit: (task: TradeTaskView) => void;
};

/** 账户类失败项：跳转 /paper?account=<accountPublicId>。 */
const ACCOUNT_JUMP_CODES = new Set(['ACCOUNT_FROZEN', 'ACCOUNT_CIRCUIT_BREAKER', 'AUTH_REQUIRED', 'AUTH_INVALID']);
/** 策略类失败项：跳转策略页。 */
const STRATEGY_JUMP_CODES = new Set(['STRATEGY_UNAVAILABLE']);
/** 金额 / 市场 / K 线类失败项：打开编辑弹窗。 */
const EDIT_JUMP_CODES = new Set([
  'AMOUNT_EXCEEDS_BUCKET',
  'ALLOCATION_OVER_BUDGET',
  'ASSET_CLASS_MISMATCH',
  'NO_CANDLE_DATA',
]);

/**
 * 开启交易弹窗（需求 §5.4 / §5.5 / §5.10、Q-11）：
 * - 实盘账户先弹确认框，必须勾选风险声明（传 acknowledgedRisk: true）；
 * - 校验失败（422，普通响应体）逐条列出 messageZh / hintZh，并按 code 给跳转：
 *   账户类 → 账户页；策略类 → 策略页；金额 / 市场 / 数据类 → 打开编辑。
 */
export function TradeEnableDialog({ task, failures, onClose, onConfirm, onOpenEdit }: Props) {
  const { lang, t } = useI18n();
  const [ack, setAck] = useState(false);
  const isReal = task.executionChannel === 'REAL';
  const [eligibility, setEligibility] = useState<RealExecutionEligibility | null>(null);
  const [eligibilityLoading, setEligibilityLoading] = useState(false);
  const [eligibilityError, setEligibilityError] = useState(false);

  useEffect(() => {
    if (!isReal) {
      setEligibility(null);
      setEligibilityLoading(false);
      setEligibilityError(false);
      return;
    }
    let cancelled = false;
    setEligibilityLoading(true);
    setEligibilityError(false);
    fetchRealExecutionEligibility({ tradeTaskPublicId: task.publicId })
      .then((res) => {
        if (!cancelled) setEligibility(res);
      })
      .catch(() => {
        if (!cancelled) {
          setEligibility(null);
          setEligibilityError(true);
        }
      })
      .finally(() => {
        if (!cancelled) setEligibilityLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [isReal, task.publicId]);

  if (failures === null) {
    return (
      <div className="modal-backdrop is-open" role="presentation" onClick={onClose}>
        <div
          className="modal"
          role="dialog"
          aria-labelledby="trade-enable-title"
          onClick={(e) => e.stopPropagation()}
        >
          <h2 id="trade-enable-title">
            {isReal ? t('trades_enable_real_title') : t('trades_enable_confirm_title')}
          </h2>
          <p className="small muted">{t('trades_enable_confirm_body')}</p>
          <p className="small" style={{ fontWeight: 600 }}>
            {task.name || task.publicId.slice(0, 8)}
          </p>
          {isReal ? (
            <>
              <p className="small muted">{t('trades_enable_real_note')}</p>
              <RealEligibilityPanel
                eligibility={eligibility}
                loading={eligibilityLoading}
                error={eligibilityError}
              />
            </>
          ) : (
            <p className="small muted">{t('trades_enable_shadow_note')}</p>
          )}
          <label className="check-label" style={{ marginTop: 12 }}>
            <input
              type="checkbox"
              checked={ack}
              onChange={(e) => setAck(e.target.checked)}
              data-testid="trade-risk-ack"
            />
            {t('trades_enable_risk_ack')}
          </label>
          <div className="modal-actions">
            <button type="button" className="btn" onClick={onClose}>
              {t('cancel')}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={
                !canConfirmRealEnable({
                  ack,
                  isReal,
                  eligibility,
                  loading: eligibilityLoading,
                  error: eligibilityError,
                })
              }
              onClick={() => onConfirm(true)}
            >
              {t('confirm')}
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="modal-backdrop is-open" role="presentation" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-labelledby="trade-enable-failures-title"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="trade-enable-failures-title">{t('trades_enable_failed_title')}</h2>
        {isReal ? (
          <RealEligibilityPanel
            eligibility={eligibility}
            loading={eligibilityLoading}
            error={eligibilityError}
          />
        ) : null}
        <div className="trade-failures" data-testid="trade-enable-failures">
          {failures.length === 0 ? (
            <p className="small muted">{t('trades_enable_error_generic')}</p>
          ) : (
            failures.map((failure, index) => (
              <div className="trade-failure-item" key={`${failure.code}-${index}`}>
                <span className="trade-failure-title" title={failure.code}>
                  {tradeEnableFailureTitle(failure.code, lang) ||
                    enumLabel(TRADE_ENABLE_FAILURE_LABELS, failure.code, lang)}
                </span>
                <span className="small">{failure.messageZh || failure.code}</span>
                {failure.hintZh ? (
                  <span className="trade-failure-hint">
                    {t('trades_enable_hint_prefix')}：{failure.hintZh}
                  </span>
                ) : null}
                {ACCOUNT_JUMP_CODES.has(failure.code) && task.accountPublicId ? (
                  <span className="trade-failure-actions">
                    <Link
                      className="btn btn-sm btn-ghost"
                      to={`/paper?account=${encodeURIComponent(task.accountPublicId)}`}
                    >
                      {t('trades_enable_fix_account')}
                    </Link>
                  </span>
                ) : null}
                {STRATEGY_JUMP_CODES.has(failure.code) && task.strategyPublicId ? (
                  <span className="trade-failure-actions">
                    <Link
                      className="btn btn-sm btn-ghost"
                      to={`/strategies?id=${encodeURIComponent(task.strategyPublicId)}`}
                    >
                      {t('trades_enable_fix_strategy')}
                    </Link>
                  </span>
                ) : null}
                {EDIT_JUMP_CODES.has(failure.code) ? (
                  <span className="trade-failure-actions">
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      onClick={() => onOpenEdit(task)}
                    >
                      {t('trades_enable_fix_edit')}
                    </button>
                  </span>
                ) : null}
              </div>
            ))
          )}
        </div>
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>
            {t('cancel')}
          </button>
        </div>
      </div>
    </div>
  );
}
