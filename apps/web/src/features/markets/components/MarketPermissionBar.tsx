import { useI18n, type DictKey } from '../../../shared/i18n';
import type { PermissionStateView } from '../permissionsApi';

/**
 * 入场权限状态条（B30）：展示当前标的/周期下各策略的最新权限与仓位乘数。
 * 状态由后端 `permission_states` 持久化，权限变化会另发提醒。
 */

const PERMISSION_KEY: Record<string, DictKey> = {
  LONG_ONLY: 'permission_state_long_only',
  SHORT_ONLY: 'permission_state_short_only',
  OBSERVE: 'permission_state_observe',
  BOTH_REDUCED: 'permission_state_both_reduced',
  RANGE_BOUND: 'permission_state_range_bound',
  VETO_LONG: 'permission_state_veto_long',
  VETO_SHORT: 'permission_state_veto_short',
};

function permissionTone(state: string): string {
  if (state === 'VETO_LONG' || state === 'VETO_SHORT' || state === 'OBSERVE') return 'is-blocked';
  if (state === 'BOTH_REDUCED' || state === 'RANGE_BOUND') return 'is-reduced';
  if (state === 'SHORT_ONLY') return 'is-short';
  return 'is-long';
}

export function MarketPermissionBar({ permissions }: { permissions: PermissionStateView[] }) {
  const { t } = useI18n();
  if (permissions.length === 0) return null;
  return (
    <div className="market-permission-bar" data-testid="market-permission-bar">
      <span className="market-permission-title">{t('permission_title')}</span>
      {permissions.map((permission) => {
        const stateKey = PERMISSION_KEY[permission.state];
        return (
          <span
            key={`${permission.ownerKey}:${permission.instrumentId}:${permission.interval}`}
            className={`market-permission-chip ${permissionTone(permission.state)}`}
            title={permission.reason ?? undefined}
            data-testid={`market-permission-${permission.ownerKey}`}
          >
            {permission.strategyName ?? permission.ownerKey}
            {' · '}
            {stateKey ? t(stateKey) : permission.state}
            {' · '}
            {t('permission_size')} x{permission.sizeMultiplier}
          </span>
        );
      })}
    </div>
  );
}
