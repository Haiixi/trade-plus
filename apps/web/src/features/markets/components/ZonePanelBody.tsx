import type { RefObject } from 'react';
import { Link } from 'react-router-dom';
import { useI18n, type DictKey } from '../../../shared/i18n';
import type { AccountSummary } from '../../paper/types';
import type { CalculationResult } from '../../position/types';
import { localRr, mirrorZoneSides, periodMinRr, positionZoneSeedKey, seedLevelsMatchForm, type PositionZoneOverlay, type PositionZoneSeed, type ZoneDirection, type ZonePeriod } from '../positionZone';
import {
  checkTitleKey,
  explainZoneResult,
  humanizeDetail,
  isCnStockInstrument,
  renderTemplate,
  type ExplainParams,
} from '../positionZoneExplain';
import type { PositionZoneForm, ZoneCalcView, ZoneStaleSignal } from '../usePositionZone';

/**
 * 「策略仓位」面板内容（需求 §15.2 P0 + §15.5 P1 + §16.2/16.3/16.5）：
 * 纯展示组件——表单状态、账户加载、生成 / 重置 / 自动刷新 / 保存为计划 / 详情懒加载
 * 流程都在 usePositionZone 里。既被独立浮窗（PositionZoneWindow）使用，也被旧下拉
 * 壳（PositionZonePicker，联调页用）复用；容器差异（点按钮顺手收起）经 onClose 注入。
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

export function ZonePanelBody({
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
  onReset,
  resetChanged = false,
  resetTitle = null,
  onAdjustment,
  onOpenSeedDetail,
  onOpenCalcDetail,
  calcResult,
  paramsChanged = false,
  onClose,
  sourcesRef,
  instrumentId,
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
  /** §16.2 重置：提供时显示「重置」按钮（旧下拉壳不传则隐藏）。 */
  onReset?: (() => void) | null;
  resetChanged?: boolean;
  resetTitle?: string | null;
  /** §16.5 调整建议：提供时渲染一键调整按钮（旧下拉壳不传则只显示降级文本）。 */
  onAdjustment?: ((kind: string, apply?: Partial<{ leverage: string; stop: string; target: string }>) => void) | null;
  /** §16.3 详情：提供时来源行 / 结果区显示「详情」入口（旧下拉壳不传则隐藏）。 */
  onOpenSeedDetail?: ((seed: PositionZoneSeed) => void) | null;
  onOpenCalcDetail?: (() => void) | null;
  /** 最近一次计算的完整结果（结果解释用；ZoneCalcView 只有展示字段）。 */
  calcResult?: CalculationResult | null;
  /** 生成后表单被手改过：结论横幅标记「数字是修改前的」并隐藏一键调整（§16.5 F2）。 */
  paramsChanged?: boolean;
  /** 当前标的（M2：A 股数量单位切「股」措辞；旧下拉壳不传按加密处理保持现状）。 */
  instrumentId?: string;
  /** 容器差异：旧下拉壳传入（点「样式 / 清除 / 链接」顺手收起菜单），浮窗不传。 */
  onClose?: () => void;
  /** 浮窗「换一个入场点」的焦点容器（来源列表高亮 / 键盘可达）。 */
  sourcesRef?: RefObject<HTMLDivElement | null>;
}) {
  const { t, lang } = useI18n();
  const renderItem = (item: { key?: string; params?: ExplainParams; text?: string }): string => {
    if (item.text != null) return item.text;
    if (!item.key) return '';
    return renderTemplate(t(item.key as DictKey), item.params);
  };
  // A 股的 qty 是股数，标签切「数量（股）」（M2）
  const qtyLabelKey: DictKey = isCnStockInstrument(instrumentId) ? 'zone_qty_cn' : 'zone_qty';
  // 切方向时把止损 / 止盈沿入场价镜像到另一侧（保持止损距离与盈亏比，H8）；
  // 任一价格无效时只切方向，不改价格
  const switchDirection = (next: ZoneDirection) => {
    if (form.direction === next) return;
    const mirrored = mirrorZoneSides({ entry: form.entry, stop: form.stop, target: form.target });
    patchForm(mirrored ? { direction: next, stop: mirrored.stop, target: mirrored.target } : { direction: next });
  };
  // §16.5 结果解释：区域生成后才展示（overlay 为空 = 还没生成过）
  // 只有入场/止损仍是策略原始点位时，才把区域止损作为当前方案的解释；
  // 用户改过点位后按手动方案解释，避免 UI 宣称一个并未用于计划的止损。
  const explainedSeed = activeSeed && seedLevelsMatchForm(activeSeed, form) ? activeSeed : null;
  const explanation = overlay
    ? explainZoneResult({
        seed: explainedSeed,
        direction: form.direction,
        result: calcResult ?? null,
        localRr: calcResult ? null : localRr(overlay.model.entry, overlay.model.stop, overlay.model.target),
        minRr: periodMinRr(form.tier),
        hasOtherSeeds: seeds.length > 1,
        labels: {
          sideLong: t('zone_side_long'),
          sideShort: t('zone_side_short'),
          tierLabel: t(`zone_tier_${form.tier.toLowerCase()}` as DictKey),
        },
        lang,
        t: (key: string) => t(key as DictKey),
      })
    : null;
  return (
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
            onClick={() => switchDirection('LONG')}
          >
            LONG
          </button>
          <button
            type="button"
            className={form.direction === 'SHORT' ? 'is-active' : undefined}
            onClick={() => switchDirection('SHORT')}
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
          <Link to="/paper" onClick={() => onClose?.()}>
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
          <div className="zone-sources" data-testid="position-zone-sources" ref={sourcesRef} tabIndex={-1}>
            {seeds.map((seed) => {
              const active = activeSeed != null && seed === activeSeed;
              const seedKey = positionZoneSeedKey(seed);
              return (
                <div className="zone-source-line" key={seedKey}>
                  <button
                    type="button"
                    className={`zone-source${active ? ' is-active' : ''}`}
                    data-testid={`position-zone-source-${seedKey}`}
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
                  {onOpenSeedDetail ? (
                    <button
                      type="button"
                      className="btn btn-sm zone-source-detail"
                      data-testid={`position-zone-detail-${seedKey}`}
                      onClick={() => onOpenSeedDetail(seed)}
                    >
                      {t('zone_detail_seed')}
                    </button>
                  ) : null}
                </div>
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
        {onReset ? (
          <button
            type="button"
            className="btn btn-sm"
            data-testid="position-zone-reset"
            disabled={!resetChanged}
            title={resetTitle ?? undefined}
            onClick={onReset}
          >
            {t('zone_reset')}
          </button>
        ) : null}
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
            onOpenStyle();
            onClose?.();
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
              onClose?.();
            }}
          >
            {t('zone_clear')}
          </button>
        ) : null}
        {onClose ? (
          <button type="button" className="btn btn-sm" onClick={onClose}>
            {t('done')}
          </button>
        ) : null}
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
            <Link to={`/position?account=${encodeURIComponent(form.accountId)}`} onClick={() => onClose?.()}>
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
          {/* 结论横幅置顶（修复 H2）：先给结论与可点的调整，再看数字明细 */}
          {explanation ? (
            <div
              className={`zone-explanation is-${explanation.outcome}${paramsChanged ? ' is-stale' : ''}`}
              data-testid="position-zone-explanation"
            >
              {paramsChanged ? (
                <p className="warn small zone-explanation-stale" data-testid="position-zone-explanation-stale">
                  {t('zone_explanation_stale')}
                </p>
              ) : null}
              <p className="zone-explanation-headline" data-testid="position-zone-explanation-headline">
                {renderItem(explanation.headline)}
              </p>
              {explanation.conditions.length > 0 ? (
                <details className="zone-explain-why" open={explanation.outcome === 'blocked'}>
                  <summary>{t('zone_result_why')}</summary>
                  <ul className="zone-explain-list">
                    {explanation.conditions.map((cond, i) => (
                      <li
                        key={i}
                        className={cond.tone === 'ok' ? 'zone-cond-ok' : cond.tone === 'warn' ? 'zone-cond-warn' : 'zone-cond-bad'}
                      >
                        {renderItem(cond)}
                      </li>
                    ))}
                  </ul>
                </details>
              ) : null}
              {/* 参数已改：一键调整按过期结论改参数有误导，隐藏（修复 F2）；降级文本保留 */}
              {onAdjustment && !paramsChanged && explanation.adjustments.length > 0 ? (
                <div className="zone-adjustments">
                  {explanation.adjustments.map((adj) => (
                    <button
                      key={adj.kind}
                      type="button"
                      className="btn btn-sm"
                      data-testid={`position-zone-adjust-${adj.kind}`}
                      onClick={() => onAdjustment(adj.kind, adj.apply)}
                    >
                      {renderItem(adj)}
                      {adj.apply ? ` · ${t('zone_adjust_apply')}` : ''}
                    </button>
                  ))}
                </div>
              ) : null}
              {explanation.suggestions.length > 0 ? (
                <div className="zone-suggestions">
                  <div className="picker-section">{t('zone_result_adjust')}</div>
                  {explanation.suggestions.map((s, i) => (
                    <p key={i} className="small zone-suggestion">
                      {s}
                    </p>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
          <span>
            {t(qtyLabelKey)}{' '}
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
          {onOpenCalcDetail && seeds.length <= 1 ? (
            <button
              type="button"
              className="btn btn-sm zone-result-detail"
              data-testid="position-zone-detail"
              onClick={onOpenCalcDetail}
            >
              {t('zone_detail')}
            </button>
          ) : null}
          {/* 横幅已包含拦截项与警告项；只有不渲染横幅时（旧下拉壳 / 无 overlay）才显示旧列表（修复 H3） */}
          {!explanation && calc.failedChecks.length > 0 ? (
            <div className="zone-checks">
              <div className="picker-section">{t('zone_risk_hint')}</div>
              {calc.failedChecks.map((check) => (
                <p
                  key={check.code}
                  className={`small ${check.blocking ? 'zone-check-blocking' : 'zone-check-warning'}`}
                  data-code={check.code}
                >
                  {renderItem({ key: checkTitleKey(check.code) })}
                  {check.detail ? <span>（{humanizeDetail(check.detail, lang)}）</span> : null}
                </p>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
