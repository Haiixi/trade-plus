import { Link } from 'react-router-dom';
import { PickerShell } from './IndicatorPicker';
import { useI18n, type DictKey } from '../../../shared/i18n';
import type { AccountSummary } from '../../paper/types';
import type { PositionZoneOverlay, PositionZoneSeed, ZonePeriod } from '../positionZone';
import type { PositionZoneForm, ZoneCalcView, ZoneStaleSignal } from '../usePositionZone';

/**
 * 「策略仓位」下拉面板（需求 §15.2 P0 + §15.5 P1）：与主图/信号策略/副图同层级的第四个
 * PickerShell。纯展示组件——表单状态、账户加载、生成/自动刷新/保存为计划流程都在
 * usePositionZone 里，工具栏与全屏头的两份实例共享同一份状态。
 */

const TIERS: { value: ZonePeriod; labelKey: DictKey }[] = [
  { value: 'SCALP', labelKey: 'zone_tier_scalp' },
  { value: 'INTRADAY', labelKey: 'zone_tier_intraday' },
  { value: 'SWING', labelKey: 'zone_tier_swing' },
  { value: 'POSITION', labelKey: 'zone_tier_position' },
];

/** ISO 时间串 → 面板短文案（MM-DD HH:mm）。 */
function shortSignalTime(anchorTime: string | null): string {
  if (!anchorTime) return '';
  return anchorTime.slice(5, 16).replace('T', ' ');
}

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
      {(close) => (
        <div className="zone-panel">
          {staleSignal ? (
            <div className="zone-stale" data-testid="position-zone-stale" role="status">
              <span>
                {t('zone_stale_notice')}（{shortSignalTime(staleSignal.anchorTime)} · {staleSignal.direction}）
              </span>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                data-testid="position-zone-stale-update"
                onClick={onApplyStaleSignal}
              >
                {t('zone_update_now')}
              </button>
            </div>
          ) : null}
          <div className="zone-row" data-testid="position-zone-panel-direction">
            <label>{t('zone_direction')}</label>
            <div className="segmented">
              <button
                type="button"
                className={form.direction === 'LONG' ? 'is-active' : undefined}
                onClick={() => patchForm({ direction: 'LONG' })}
              >
                LONG
              </button>
              <button
                type="button"
                className={form.direction === 'SHORT' ? 'is-active' : undefined}
                onClick={() => patchForm({ direction: 'SHORT' })}
              >
                SHORT
              </button>
            </div>
          </div>
          <div className="zone-row">
            <label htmlFor="position-zone-entry">{t('zone_entry')}</label>
            <input
              id="position-zone-entry"
              className="input"
              data-testid="position-zone-panel-entry"
              inputMode="decimal"
              value={form.entry}
              onChange={(e) => patchForm({ entry: e.target.value })}
            />
          </div>
          <div className="zone-row">
            <label htmlFor="position-zone-stop">{t('zone_stop')}</label>
            <input
              id="position-zone-stop"
              className="input"
              data-testid="position-zone-panel-stop"
              inputMode="decimal"
              value={form.stop}
              onChange={(e) => patchForm({ stop: e.target.value })}
            />
          </div>
          <div className="zone-row">
            <label htmlFor="position-zone-target">{t('zone_target')}</label>
            <input
              id="position-zone-target"
              className="input"
              data-testid="position-zone-panel-target"
              inputMode="decimal"
              value={form.target}
              onChange={(e) => patchForm({ target: e.target.value })}
            />
          </div>
          {accounts.length > 0 ? (
            <>
              <div className="zone-row">
                <label htmlFor="position-zone-account">{t('zone_account')}</label>
                <select
                  id="position-zone-account"
                  className="select"
                  value={form.accountId}
                  onChange={(e) => patchForm({ accountId: e.target.value })}
                >
                  {accounts.map((a) => (
                    <option key={a.publicId} value={a.publicId}>
                      {a.name || a.publicId.slice(0, 8)} · {a.currency} · {a.cash}
                    </option>
                  ))}
                </select>
              </div>
              <div className="zone-row">
                <label htmlFor="position-zone-equity">{t('zone_equity')}</label>
                <input
                  id="position-zone-equity"
                  className="input"
                  inputMode="decimal"
                  value={form.equity}
                  onChange={(e) => patchForm({ equity: e.target.value })}
                />
              </div>
              <div className="zone-row">
                <label htmlFor="position-zone-leverage">{t('zone_leverage')}</label>
                <input
                  id="position-zone-leverage"
                  className="input"
                  inputMode="decimal"
                  value={form.leverage}
                  onChange={(e) => patchForm({ leverage: e.target.value })}
                />
              </div>
            </>
          ) : (
            <p className="muted small zone-hint">
              {t('zone_no_account')}{' '}
              <Link to="/paper" onClick={close}>
                {t('nav_paper')}
              </Link>
            </p>
          )}
          <div className="zone-row">
            <label htmlFor="position-zone-tier">{t('zone_period_tier')}</label>
            <select
              id="position-zone-tier"
              className="select"
              value={form.tier}
              onChange={(e) => patchForm({ tier: e.target.value as ZonePeriod })}
            >
              {TIERS.map((tier) => (
                <option key={tier.value} value={tier.value}>
                  {t(tier.labelKey)}
                </option>
              ))}
            </select>
          </div>
          {seeds.length > 1 ? (
            <>
              <div className="picker-section">{t('zone_signal_sources')}</div>
              <div className="zone-sources" data-testid="position-zone-sources">
                {seeds.map((seed) => {
                  const active = activeSeed != null && seed === activeSeed;
                  return (
                    <button
                      key={seed.studyId ?? seed.signalId ?? seed.anchorTime ?? 'default'}
                      type="button"
                      className={`zone-source${active ? ' is-active' : ''}`}
                      data-testid={`position-zone-source-${seed.studyId ?? seed.signalId ?? 'default'}`}
                      onClick={() => onSelectSeed(seed)}
                    >
                      <span className="zone-source-name">
                        {seed.signalName ?? seed.studyId ?? t('zone_note_manual')}
                      </span>
                      <span className="zone-source-meta mono">
                        {seed.direction === 'LONG' ? t('zone_side_long') : t('zone_side_short')}
                        {seed.anchorTime ? ` · ${shortSignalTime(seed.anchorTime)}` : ''}
                      </span>
                    </button>
                  );
                })}
              </div>
              <label className="zone-check">
                <input
                  type="checkbox"
                  data-testid="position-zone-show-overlays"
                  checked={showOverlays}
                  onChange={(e) => onShowOverlaysChange(e.target.checked)}
                />
                {t('zone_show_overlays')}
              </label>
            </>
          ) : null}
          <p className="muted small zone-hint" data-testid="position-zone-drag-hint">
            {t('zone_drag_hint')}
          </p>
          <label className="zone-check">
            <input
              type="checkbox"
              data-testid="position-zone-autofollow"
              checked={autoFollow}
              onChange={(e) => onAutoFollowChange(e.target.checked)}
            />
            {t('zone_autofollow')}
          </label>
          <div className="toolbar-group">
            <button
              type="button"
              className="btn btn-sm btn-primary"
              data-testid="position-zone-generate"
              disabled={generating}
              onClick={onGenerate}
            >
              {generating ? t('zone_generating') : t('zone_generate')}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              data-testid="position-zone-save-plan"
              disabled={!canSave || saveBusy}
              title={saveDisabledReason ?? undefined}
              onClick={onSavePlan}
            >
              {saveBusy ? '…' : t('zone_save_plan')}
            </button>
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              data-testid="position-zone-style"
              onClick={() => {
                close();
                onOpenStyle();
              }}
            >
              {t('tab_style')}
            </button>
            {overlay ? (
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                data-testid="position-zone-clear"
                onClick={() => {
                  onClear();
                  close();
                }}
              >
                {t('zone_clear')}
              </button>
            ) : null}
            <button type="button" className="btn btn-sm" onClick={close}>
              {t('done')}
            </button>
          </div>
          {saveDisabledReason ? <p className="muted small zone-hint">{saveDisabledReason}</p> : null}
          {calc?.allowed === false && canSave ? (
            <p className="warn small zone-hint" data-testid="position-zone-not-allowed-hint">
              {t('zone_not_allowed_hint')}
            </p>
          ) : null}
          {savedPlanId ? (
            <>
              <p className="success small zone-hint" data-testid="position-zone-saved">
                {t('zone_save_ok')}{' '}
                <Link to={`/position?account=${encodeURIComponent(form.accountId)}`} onClick={close}>
                  {t('zone_goto_position')}
                </Link>
              </p>
              {/* 自动执行扫单提示：限额自动 / 全自动账户下，草稿计划会在数秒内被自动执行一次。 */}
              <p className="muted small zone-hint" data-testid="position-zone-saved-auto-hint">
                {t('zone_save_auto_hint')}
              </p>
            </>
          ) : null}
          {saveError ? <p className="field-error">{saveError}</p> : null}
          {calcError ? <p className="field-error">{calcError}</p> : null}
          {calc ? (
            <div className="zone-result" data-testid="position-zone-result">
              <span>
                {t('zone_qty')}{' '}
                <strong
                  className="mono"
                  data-testid="position-zone-panel-qty"
                  title={calc.qty ?? undefined}
                >
                  {calc.qtyDisplay ?? '—'}
                </strong>
              </span>
              <span>
                {t('zone_notional')}{' '}
                <strong className="mono">{calc.notional ?? '—'}</strong>
              </span>
              <span>
                {t('zone_margin')}{' '}
                <strong className="mono" data-testid="position-zone-panel-margin">
                  {calc.margin ?? '—'}
                </strong>
              </span>
              <span>
                {t('zone_rr')}{' '}
                <strong className="mono" data-testid="position-zone-panel-rr">
                  {calc.rr ?? '—'}
                </strong>
              </span>
              {calc.allowed != null ? (
                <span className={calc.allowed ? 'success' : 'danger'}>
                  {calc.allowed ? t('zone_allowed') : t('zone_blocked')}
                </span>
              ) : null}
              {calc.failedChecks.length > 0 ? (
                <div className="zone-checks">
                  <div className="picker-section">{t('zone_risk_hint')}</div>
                  {calc.failedChecks.map((check) => (
                    <p
                      key={check.code}
                      className={`small ${check.blocking ? 'zone-check-blocking' : 'zone-check-warning'}`}
                    >
                      {check.detail}
                    </p>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      )}
    </PickerShell>
  );
}
