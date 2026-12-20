import { enumLabel, CONNECTION_STATUS_LABELS, NETWORK_LABELS } from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import {
  admissionCheckLabel,
  connectionStatusReasonLabel,
  realSubmitDisarmedNote,
} from '../executionFormat';
import type { RealExecutionEligibility } from '../types';
import '../trades.css';

type Props = {
  eligibility: RealExecutionEligibility | null;
  loading?: boolean;
  error?: boolean;
  /** 编辑交易且按已保存路由检查时提示：保存后重新生效。 */
  savedRouteNote?: boolean;
};

/**
 * 真实执行资格面板（新建 / 编辑弹窗与开启弹窗共用）：
 * 逐条显示准入检查项与后端 messageZh；总开关关闭时显示「本轮未开启真实下单」。
 */
export function RealEligibilityPanel({
  eligibility,
  loading = false,
  error = false,
  savedRouteNote = false,
}: Props) {
  const { lang, t } = useI18n();
  const channel = eligibility?.executionChannel === 'REAL' ? 'REAL' : 'SHADOW';
  const disarmedNote =
    channel === 'REAL' ? realSubmitDisarmedNote(eligibility?.realSubmitArmed, lang) : null;
  const checks = eligibility?.checks ?? [];
  const connection = eligibility?.connection ?? null;

  return (
    <div className="trade-eligibility" data-testid="real-eligibility-panel">
      <div className="trade-eligibility-head">
        <strong className="small">{t('trades_real_eligibility_title')}</strong>
        {eligibility ? (
          <span
            className={`badge ${eligibility.allowed ? 'badge-success' : 'badge-warn'}`}
            data-testid="real-eligibility-verdict"
          >
            {eligibility.allowed
              ? t('trades_real_eligibility_allowed')
              : t('trades_real_eligibility_blocked')}
          </span>
        ) : null}
      </div>
      {savedRouteNote ? <p className="small muted">{t('trades_real_eligibility_edit_note')}</p> : null}
      {loading ? <p className="small muted">{t('trades_real_eligibility_loading')}</p> : null}
      {!loading && error ? (
        <p className="small field-error" role="alert">
          {t('trades_real_eligibility_failed')}
        </p>
      ) : null}
      {!loading && !error && eligibility ? (
        <>
          {channel !== 'REAL' ? (
            <p className="small muted" data-testid="real-eligibility-not-real">
              {t('trades_real_eligibility_not_real')}
            </p>
          ) : null}
          {disarmedNote ? (
            <p className="small trade-real-disarmed" data-testid="real-eligibility-disarmed">
              {disarmedNote}
            </p>
          ) : null}
          <p className="small muted trade-eligibility-connection">
            {connection
              ? `${t('trades_real_connection_prefix')}：${connection.label?.trim() || connection.publicId} · ${connection.venue} · ${enumLabel(NETWORK_LABELS, connection.network, lang)} · ${enumLabel(CONNECTION_STATUS_LABELS, connection.status, lang)}${connection.statusReason ? ` · ${connectionStatusReasonLabel(connection.statusReason, lang)}` : ''}`
              : t('trades_real_connection_none')}
          </p>
          {checks.length === 0 ? (
            <p className="small muted">{t('trades_real_check_empty')}</p>
          ) : (
            <ul className="trade-eligibility-checks">
              {checks.map((check) => (
                <li
                  key={check.code}
                  className={`trade-eligibility-check${check.passed ? ' is-pass' : ' is-fail'}`}
                >
                  <span
                    className={`badge ${check.passed ? 'badge-success' : 'badge-danger'}`}
                  >
                    {check.passed
                      ? t('trades_real_check_passed')
                      : t('trades_real_check_failed')}
                  </span>
                  <div>
                    <div className="trade-eligibility-check-title">
                      {admissionCheckLabel(check.code, lang)}
                    </div>
                    {check.messageZh ? (
                      <div className="small muted">{check.messageZh}</div>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : null}
    </div>
  );
}
