import { PickerShell } from './IndicatorPicker';
import { ZonePanelBody } from './ZonePanelBody';
import { useI18n } from '../../../shared/i18n';
import type { AccountSummary } from '../../paper/types';
import type { PositionZoneOverlay, PositionZoneSeed } from '../positionZone';
import type { PositionZoneForm, ZoneCalcView, ZoneStaleSignal } from '../usePositionZone';

/**
 * 「策略仓位」下拉壳（联调页 bench/positionZoneHarness 专用）：与主图/信号策略/副图
 * 同层级的第四个 PickerShell。面板内容统一在 ZonePanelBody（§16 起，页面用独立浮窗
 * PositionZoneWindow，本组件只保留下拉形态供无头验证）；状态与流程都在 usePositionZone。
 */
export function PositionZonePicker({
  form,
  patchForm,
  accounts,
  calc,
  calcError,
  generating,
  overlay,
  onGenerate,
  onClear,
  autoFollow,
  onAutoFollowChange,
  staleSignal,
  onApplyStaleSignal,
  onOpenStyle,
  canSave,
  saveDisabledReason,
  saveBusy,
  savedPlanId,
  saveError,
  onSavePlan,
  seeds,
  activeSeed,
  onSelectSeed,
  showOverlays,
  onShowOverlaysChange,
}: {
  form: PositionZoneForm;
  patchForm: (patch: Partial<PositionZoneForm>) => void;
  accounts: AccountSummary[];
  calc: ZoneCalcView | null;
  calcError: string | null;
  generating: boolean;
  overlay: PositionZoneOverlay | null;
  onGenerate: () => void;
  onClear: () => void;
  autoFollow: boolean;
  onAutoFollowChange: (next: boolean) => void;
  staleSignal: ZoneStaleSignal | null;
  onApplyStaleSignal: () => void;
  onOpenStyle: () => void;
  canSave: boolean;
  saveDisabledReason: string | null;
  saveBusy: boolean;
  savedPlanId: string | null;
  saveError: string | null;
  onSavePlan: () => void;
  /** P2 多策略：全部信号来源与当前活动项（仅 >1 个时展示列表）。 */
  seeds: ReadonlyArray<PositionZoneSeed>;
  activeSeed: PositionZoneSeed | null;
  onSelectSeed: (seed: PositionZoneSeed) => void;
  showOverlays: boolean;
  onShowOverlaysChange: (next: boolean) => void;
}) {
  const { t } = useI18n();
  const summary = overlay
    ? `${overlay.model.direction} · ${overlay.model.rrLabel}`
    : t('none');
  return (
    <PickerShell label={t('pane_position')} summary={summary} menuClassName="picker-menu-zone">
      {(close) => <ZonePanelBody {...{
        form,
        patchForm,
        accounts,
        calc,
        calcError,
        generating,
        overlay,
        onGenerate,
        onClear,
        autoFollow,
        onAutoFollowChange,
        staleSignal,
        onApplyStaleSignal,
        onOpenStyle,
        canSave,
        saveDisabledReason,
        saveBusy,
        savedPlanId,
        saveError,
        onSavePlan,
        seeds,
        activeSeed,
        onSelectSeed,
        showOverlays,
        onShowOverlaysChange,
        onClose: close,
      }} />}
    </PickerShell>
  );
}
