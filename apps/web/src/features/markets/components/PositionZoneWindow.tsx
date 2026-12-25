import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { createPortal } from 'react-dom';
import { Link } from 'react-router-dom';
import { useI18n, type DictKey } from '../../../shared/i18n';
import type { AccountSummary } from '../../paper/types';
import type { CalculationResult } from '../../position/types';
import { isManualSeed, manualFormSeed, periodMinRr, seedDiffersFromForm, type PositionZoneOverlay, type PositionZoneSeed } from '../positionZone';
import {
  checkTitleKey,
  explainSeedPricing,
  formatPrice,
  isCnStockInstrument,
  explainSizing,
  humanizeDetail,
  renderTemplate,
  type ExplainParams,
  type ZoneExplainLabels,
} from '../positionZoneExplain';
import { clampWindowPos, readWindowPos, rememberWindowPos, type ZoneWindowPos } from '../positionZoneWindow';
import type { PositionZoneForm, ZoneCalcView, ZoneSeedDetailState, ZoneStaleSignal } from '../usePositionZone';
import { ZonePanelBody } from './ZonePanelBody';

/**
 * 「策略仓位」独立浮窗（需求 §16.1–16.3、16.5）：portal 挂 document.body、fixed 定位、
 * 无遮罩（z-index 1250：高于全屏图表 1200、低于设置弹窗遮罩 1400）。可拖动、可收起为
 * 悬浮胶囊、可关闭；关闭 / 收起不卸载页面级 usePositionZone 的状态，草稿参数保留。
 * 窄屏（< 640px）退化为底部抽屉，不做拖动。
 */

/** 浮窗 UI 状态：open 展开 / collapsed 收起成胶囊 / closed 关闭（不出胶囊）。 */
export type ZoneWindowUiState = 'open' | 'collapsed' | 'closed';

export function PositionZoneWindow({
  state,
  onStateChange,
  windowId,
  summary,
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
  resetChanged,
  resetTitle,
  onAdjust,
  calcResult,
  paramsChanged,
  instrumentId,
  seedDetail,
  loadSeedDetail,
  closeSeedDetail,
}: {
  state: ZoneWindowUiState;
  onStateChange: (next: ZoneWindowUiState) => void;
  windowId: string;
  /** 摘要文案（标题栏 / 胶囊共用）：如「LONG · 盈亏比 2.50」；未生成显示「无」。 */
  summary: string;
  /** 当前标的（M2：A 股数量单位切「股」措辞）。 */
  instrumentId: string;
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
  seeds: ReadonlyArray<PositionZoneSeed>;
  activeSeed: PositionZoneSeed | null;
  onSelectSeed: (seed: PositionZoneSeed) => void;
  showOverlays: boolean;
  onShowOverlaysChange: (next: boolean) => void;
  /** §16.2 重置（按钮禁用态由页面按 resolveResetTarget 算好传入）。 */
  onReset: () => void;
  resetChanged: boolean;
  resetTitle: string | null;
  /** §16.5 一键调整：写回表单并立即生成（hook 的 applyAdjustment）。 */
  onAdjust: (apply: Partial<{ leverage: string; stop: string; target: string }>) => void;
  calcResult: CalculationResult | null;
  /** 生成后表单被手改过：结论横幅标记过期并隐藏一键调整（§16.5 F2）。 */
  paramsChanged: boolean;
  seedDetail: ZoneSeedDetailState | null;
  loadSeedDetail: (seed: PositionZoneSeed) => Promise<void>;
  closeSeedDetail: () => void;
}) {
  const { t, lang } = useI18n();
  const renderItem = (item: { key?: string; params?: ExplainParams; text?: string }): string => {
    if (item.text != null) return item.text;
    if (!item.key) return '';
    return renderTemplate(t(item.key as DictKey), item.params);
  };
  const labels: ZoneExplainLabels = {
    sideLong: t('zone_side_long'),
    sideShort: t('zone_side_short'),
    tierLabel: t(`zone_tier_${form.tier.toLowerCase()}` as DictKey),
  };

  // ---- 位置 / 拖动 / 窄屏 ----
  const [pos, setPos] = useState<ZoneWindowPos | null>(() => readWindowPos());
  const posRef = useRef<ZoneWindowPos | null>(pos);
  posRef.current = pos;
  const [translucent, setTranslucent] = useState(false);
  const [dragging, setDragging] = useState(false);
  const winRef = useRef<HTMLElement | null>(null);
  const sourcesRef = useRef<HTMLDivElement | null>(null);
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef<{ pointerId: number; startX: number; startY: number; baseX: number; baseY: number } | null>(null);
  const [narrow, setNarrow] = useState(() =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(max-width: 639px)').matches
      : false,
  );
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(max-width: 639px)');
    const onChange = () => setNarrow(mq.matches);
    onChange();
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  // 打开时与窗口 resize 时把已保存位置夹回视口（至少标题栏可见）；CSS 默认位置无需夹取
  useEffect(() => {
    if (narrow) return;
    const clampToViewport = () => {
      setPos((prev) => {
        if (!prev) return prev;
        const el = winRef.current;
        const width = el?.offsetWidth ?? 380;
        const next = clampWindowPos(prev, window.innerWidth, window.innerHeight, width);
        return next.x === prev.x && next.y === prev.y ? prev : next;
      });
    };
    clampToViewport();
    window.addEventListener('resize', clampToViewport);
    return () => window.removeEventListener('resize', clampToViewport);
  }, [narrow, state]);

  // 键盘可达（修复 F6）：浮窗展开时把焦点移进浮窗；关闭 / 收起时把焦点还给
  // 触发的开关按钮（工具栏与全屏头各一个，取当前可见的那个）
  const wasOpenRef = useRef(false);
  useEffect(() => {
    const open = state === 'open';
    if (open && !wasOpenRef.current) {
      winRef.current?.focus();
    } else if (!open && wasOpenRef.current) {
      // 此时开关按钮的 aria-expanded 已随同一次提交变回 false，不能再按它筛选
      const toggles = document.querySelectorAll<HTMLElement>('[data-testid="position-zone-toggle"]');
      const visible = Array.from(toggles).find(
        (el) => el.getClientRects().length > 0 && el.offsetParent !== null,
      );
      visible?.focus();
    }
    wasOpenRef.current = open;
  }, [state]);

  const onHeadPointerDown = (e: ReactPointerEvent) => {
    if (narrow || e.button !== 0) return;
    // 标题栏上的按钮点击不启动拖动
    if ((e.target as HTMLElement).closest('button')) return;
    const el = winRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const base = posRef.current ?? { x: rect.left, y: rect.top };
    setPos(base);
    dragRef.current = { pointerId: e.pointerId, startX: e.clientX, startY: e.clientY, baseX: base.x, baseY: base.y };
    setDragging(true);
    // capture 设在标题栏上（事件处理器所在元素），后续 pointermove 才会持续派发到它
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };
  const onHeadPointerMove = (e: ReactPointerEvent) => {
    const d = dragRef.current;
    if (!d || d.pointerId !== e.pointerId) return;
    const el = winRef.current;
    const width = el?.offsetWidth ?? 380;
    const next = clampWindowPos(
      { x: d.baseX + e.clientX - d.startX, y: d.baseY + e.clientY - d.startY },
      window.innerWidth,
      window.innerHeight,
      width,
    );
    setPos(next);
  };
  const endDrag = (e: ReactPointerEvent) => {
    const d = dragRef.current;
    if (!d || d.pointerId !== e.pointerId) return;
    dragRef.current = null;
    setDragging(false);
    if (posRef.current) rememberWindowPos(posRef.current);
  };

  // ---- 详情子视图（§16.3）：面板 ↔ 详情，浮窗内切换 ----
  const [view, setView] = useState<'panel' | 'detail'>('panel');
  // 面板 ↔ 详情切换时把内容区滚回顶部（修复 H4）：详情的「返回」和第一个小标题不被滚出可视区
  useEffect(() => {
    bodyRef.current?.scrollTo({ top: 0 });
  }, [view]);
  const openSeedDetail = (seed: PositionZoneSeed) => {
    void loadSeedDetail(seed);
    setView('detail');
  };
  const openCalcDetail = () => {
    // 只有表单与策略 seed 完全一致时才看 seed 的定价解释；
    // 否则用表单当前三价构造手动点位，保证“计算详情”算的就是屏幕上的价格。
    const seedForForm = activeSeed && !seedDiffersFromForm(activeSeed, form) ? activeSeed : null;
    const seed = seedForForm ?? manualFormSeed({
      direction: form.direction,
      entry: form.entry,
      stop: form.stop,
      target: form.target,
      minRr: periodMinRr(form.tier),
    });
    if (seed) void loadSeedDetail(seed);
    setView('detail');
  };
  // §16.5 调整动作分发：换点位 → 回面板并让来源列表获得焦点；放弃 → 清除区域；其余 → 应用补丁
  const handleAdjustment = (kind: string, apply?: Partial<{ leverage: string; stop: string; target: string }>) => {
    if (kind === 'SWITCH_SOURCE') {
      setView('panel');
      requestAnimationFrame(() => sourcesRef.current?.focus());
      return;
    }
    if (kind === 'GIVE_UP') {
      onClear();
      return;
    }
    if (apply) onAdjust(apply);
  };

  // 活动点位的币种（金额后缀）；无账户 → null
  const currency = accounts.find((a) => a.publicId === form.accountId)?.currency ?? null;

  if (state === 'closed') return null;
  return createPortal(
    <>
      {state === 'collapsed' ? (
        <button
          type="button"
          className="zone-window-capsule"
          data-testid="position-zone-collapsed"
          aria-label={t('zone_window_expand')}
          onClick={() => onStateChange('open')}
        >
          <span className="zone-window-title">{t('pane_position')}</span>
          <span className="zone-window-summary mono">· {summary}</span>
        </button>
      ) : null}
      {state === 'open' ? (
        <section
          ref={winRef}
          id={windowId}
          className={`zone-window${translucent ? ' is-translucent' : ''}${dragging ? ' is-dragging' : ''}`}
          role="dialog"
          aria-modal={false}
          aria-label={t('pane_position')}
          tabIndex={-1}
          data-testid="position-zone-window"
          style={narrow || !pos ? undefined : { left: pos.x, top: pos.y, right: 'auto' }}
          onKeyDown={(e) => {
            // Escape 只在焦点位于浮窗内时关闭（事件从浮窗内部冒泡到这里）
            if (e.key === 'Escape') onStateChange('closed');
          }}
        >
          <header
            className="zone-window-head"
            onPointerDown={onHeadPointerDown}
            onPointerMove={onHeadPointerMove}
            onPointerUp={endDrag}
            onPointerCancel={endDrag}
          >
            <span className="zone-window-title">{t('pane_position')}</span>
            <span className="zone-window-summary mono">{summary}</span>
            <button
              type="button"
              className="zone-window-btn"
              aria-pressed={translucent}
              data-testid="position-zone-translucent"
              title={t('zone_window_translucent')}
              onClick={() => setTranslucent((v) => !v)}
            >
              {t('zone_window_translucent')}
            </button>
            <button
              type="button"
              className="zone-window-btn"
              data-testid="position-zone-collapse"
              title={t('zone_window_collapse')}
              onClick={() => onStateChange('collapsed')}
            >
              {t('zone_window_collapse')}
            </button>
            <button
              type="button"
              className="zone-window-btn"
              data-testid="position-zone-close"
              aria-label={t('zone_window_close')}
              title={t('zone_window_close')}
              onClick={() => onStateChange('closed')}
            >
              ✕
            </button>
          </header>
          <div className="zone-window-body" ref={bodyRef}>
            {view === 'panel' || !seedDetail ? (
              <ZonePanelBody
                form={form}
                patchForm={patchForm}
                accounts={accounts}
                calc={calc}
                calcError={calcError}
                generating={generating}
                overlay={overlay}
                onGenerate={onGenerate}
                onClear={onClear}
                autoFollow={autoFollow}
                onAutoFollowChange={onAutoFollowChange}
                staleSignal={staleSignal}
                onApplyStaleSignal={onApplyStaleSignal}
                onOpenStyle={onOpenStyle}
                canSave={canSave}
                saveDisabledReason={saveDisabledReason}
                saveBusy={saveBusy}
                savedPlanId={savedPlanId}
                saveError={saveError}
                onSavePlan={onSavePlan}
                seeds={seeds}
                activeSeed={activeSeed}
                onSelectSeed={(seed) => {
                  onSelectSeed(seed);
                  closeSeedDetail();
                }}
                showOverlays={showOverlays}
                onShowOverlaysChange={onShowOverlaysChange}
                onReset={onReset}
                resetChanged={resetChanged}
                resetTitle={resetTitle}
                onAdjustment={handleAdjustment}
                onOpenSeedDetail={openSeedDetail}
                onOpenCalcDetail={openCalcDetail}
                calcResult={calcResult}
                paramsChanged={paramsChanged}
                instrumentId={instrumentId}
                sourcesRef={sourcesRef}
              />
            ) : (
              <div className="zone-detail" data-testid="position-zone-detail-view">
                <button
                  type="button"
                  className="btn btn-sm"
                  data-testid="position-zone-detail-back"
                  onClick={() => {
                    closeSeedDetail();
                    setView('panel');
                  }}
                >
                  ← {t('zone_detail_back')}
                </button>
                <section className="zone-detail-section">
                  <h4>{t('zone_detail_origin')}</h4>
                  {(() => {
                    // 仅手动点位（manualFormSeed 显式标记，修复 N5b）：三个价格是手动填写的，
                    // 显示当前值不出公式；默认 seed（无信号回退）保留原有的公式解释
                    if (isManualSeed(seedDetail.seed)) {
                      return (
                        <p className="muted small" data-testid="position-zone-detail-manual-levels">
                          {renderTemplate(t('zone_detail_manual_levels'), {
                            entry: formatPrice(form.entry),
                            stop: formatPrice(form.stop),
                            target: formatPrice(form.target),
                          })}
                        </p>
                      );
                    }
                    return (
                      <ul className="zone-explain-list">
                        {(() => {
                          const pricing = explainSeedPricing(seedDetail.seed, labels);
                          return [pricing.entry, pricing.stop, pricing.target].map((item, i) => (
                            <li key={i}>{renderItem(item)}</li>
                          ));
                        })()}
                      </ul>
                    );
                  })()}
                  {(() => {
                    // 活动点位被手改 / 拖过：第一段按 seed 原始点位解释，与下方按改后值算的
                    // 手数不一致，补一行说明（修复 F5）。A 股措辞切「数量」（M7）；
                    // 价格按 6 位有效数字显示，与详情里其它价格一致（修复 M5）
                    if (seedDetail.seed !== activeSeed) return null;
                    // 与「当初写进表单的值」（roundField 后）比较，而不是与 seed 原始浮点比（修复 Q1）
                    const differs = seedDiffersFromForm(seedDetail.seed, form);
                    if (!differs) return null;
                    const manualKey = isCnStockInstrument(instrumentId)
                      ? 'zone_detail_manual_edit_cn'
                      : 'zone_detail_manual_edit';
                    return (
                      <p className="warn small zone-detail-manual" data-testid="position-zone-detail-manual">
                        {renderTemplate(t(manualKey), {
                          entry: formatPrice(form.entry),
                          stop: formatPrice(form.stop),
                          target: formatPrice(form.target),
                        })}
                      </p>
                    );
                  })()}
                </section>
                <section className="zone-detail-section">
                  <h4>{t(isCnStockInstrument(instrumentId) ? 'zone_detail_sizing_cn' : 'zone_detail_sizing')}</h4>
                  {seedDetail.status === 'loading' ? (
                    <p className="muted small">{t('zone_detail_loading')}</p>
                  ) : null}
                  {seedDetail.status === 'no-account' ? (
                    <p className="muted small">
                      {t('zone_detail_no_account')}{' '}
                      <Link to="/paper">{t('zone_detail_goto_paper')}</Link>
                    </p>
                  ) : null}
                  {seedDetail.status === 'error' ? (
                    <p className="field-error">
                      {t('zone_detail_failed')}
                      {seedDetail.error ? ` ${seedDetail.error}` : ''}
                    </p>
                  ) : null}
                  {seedDetail.status === 'done' && seedDetail.result ? (
                    <ul className="zone-explain-list">
                      {explainSizing(seedDetail.result, currency).items.map((item, i) => (
                        <li key={i}>{renderItem(item)}</li>
                      ))}
                    </ul>
                  ) : null}
                </section>
                {seedDetail.status === 'done' && seedDetail.result ? (
                  <section className="zone-detail-section">
                    <h4>{t('zone_detail_rules')}</h4>
                    {(() => {
                      const failed = seedDetail.result.verdict.checks.filter((ch) => !ch.pass);
                      if (failed.length === 0) {
                        return <p className="muted small">{t('zone_detail_rules_none')}</p>;
                      }
                      return (
                        <ul className="zone-explain-list">
                          {failed.map((ch) => (
                            <li key={ch.code} className={ch.blocking ? 'zone-cond-bad' : 'zone-cond-warn'} data-code={ch.code}>
                              {renderItem({ key: checkTitleKey(ch.code) })}
                              {ch.detail ? `（${humanizeDetail(ch.detail, lang)}）` : ''}
                            </li>
                          ))}
                        </ul>
                      );
                    })()}
                  </section>
                ) : null}
              </div>
            )}
          </div>
        </section>
      ) : null}
    </>,
    document.body,
  );
}
