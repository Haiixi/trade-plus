import {
  enumLabel,
  ACCOUNT_AUTH_STATUS_LABELS,
  ACCOUNT_CATEGORY_LABELS,
  ACCOUNT_STATUS_LABELS,
  EXEC_ENV_LABELS,
} from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import type { AccountAuthStatus, AccountCategory, AccountMode, AccountStatus } from '../types';

type Props = {
  category?: AccountCategory | null;
  mode?: AccountMode | null;
  status?: AccountStatus | null;
  /** 仅实盘账户显示授权状态徽标。 */
  authStatus?: AccountAuthStatus | null;
  /** compact：列表行用，显示类别 ·（实盘时）实盘 · 状态 ·（实盘时）授权；完整模式另带模拟/实盘模式。 */
  compact?: boolean;
};

/**
 * 账户状态徽标（需求 §4.5 列表 / 详情头部）：
 * 类别（自有 / 币圈 / A 股）+ 实盘 / 模拟 + 状态（正常 / 冻结）+ 授权状态（仅实盘）。
 * 枚举文案统一走 shared/enumLabels.ts；旧后端缺字段由调用方先归一化。
 */
export function AccountStatusBadge({ category, mode, status, authStatus, compact }: Props) {
  const { lang } = useI18n();
  const live = (mode ?? 'PAPER') === 'LIVE';
  const frozen = (status ?? 'ACTIVE') === 'FROZEN';

  if (compact) {
    // 列表行（需求 §4.5）：类别 ·（实盘时）实盘 · 状态 ·（实盘时）授权状态
    return (
      <span className="acct-row-badges">
        {category ? (
          <span className="badge">{enumLabel(ACCOUNT_CATEGORY_LABELS, category, lang)}</span>
        ) : null}
        {live ? <span className="badge badge-warn">{enumLabel(EXEC_ENV_LABELS, 'LIVE', lang)}</span> : null}
        <span className={`badge${frozen ? ' badge-danger' : ' badge-success'}`}>
          {enumLabel(ACCOUNT_STATUS_LABELS, frozen ? 'FROZEN' : 'ACTIVE', lang)}
        </span>
        {live && authStatus ? (
          <span
            className={`badge${
              authStatus === 'ACTIVE'
                ? ' badge-success'
                : authStatus === 'PENDING'
                  ? ' badge-warn'
                  : ' badge-danger'
            }`}
          >
            {enumLabel(ACCOUNT_AUTH_STATUS_LABELS, authStatus, lang)}
          </span>
        ) : null}
      </span>
    );
  }

  return (
    <span className="acct-row-badges">
      {category ? (
        <span className="badge">{enumLabel(ACCOUNT_CATEGORY_LABELS, category, lang)}</span>
      ) : null}
      <span className={`badge${live ? ' badge-warn' : ''}`}>
        {enumLabel(EXEC_ENV_LABELS, live ? 'LIVE' : 'PAPER', lang)}
      </span>
      <span className={`badge${frozen ? ' badge-danger' : ' badge-success'}`}>
        {enumLabel(ACCOUNT_STATUS_LABELS, frozen ? 'FROZEN' : 'ACTIVE', lang)}
      </span>
      {live && authStatus ? (
        <span
          className={`badge${
            authStatus === 'ACTIVE'
              ? ' badge-success'
              : authStatus === 'PENDING'
                ? ' badge-warn'
                : ' badge-danger'
          }`}
        >
          {enumLabel(ACCOUNT_AUTH_STATUS_LABELS, authStatus, lang)}
        </span>
      ) : null}
    </span>
  );
}
