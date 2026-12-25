import { useState } from 'react';
import {
  EVENT_GROUP_LABELS,
  EVENT_GROUP_ORDER,
  eventCounts,
  eventGroupVisible,
  objectGroupCounts,
  objectGroupOf,
  objectGroupTitle,
  OBJECT_GROUPS,
  studySourceKey,
  type ChartStudySessionState,
} from '../chartStudyState';
import type { ChartStudiesStatus } from '../useChartStudies';
import {
  STYLE_LABEL_SIZES,
  STYLE_LINE_STYLES,
  STYLE_LINE_WIDTHS,
  VISIBILITY_INTERVALS,
  type LayerStyleOverrides,
  type ObjectStyleOverrides,
} from '../chartObjectStyle';
import {
  eventsDisplayKey,
  fillDisplayKey,
  objectsDisplayKey,
  seriesDisplayKey,
  type ChartStudiesDisplayToggles,
} from '../chartStudyRender';
import { useI18n } from '../../../shared/i18n';
import { formatStudySeriesTitle } from '../paramDisplay';

/**
 * 图表层显隐面板：会话激活时列在工具栏下方。
 * 显隐只影响前端绘制，不影响服务端计算与会话。
 * 开关键的存储键基于稳定来源标识（studySourceKey），data-testid 仍用 instanceId。
 * onToggle 接收「键 → 新值」映射：对象类别开关一次要写该类别下全部 type 的键。
 * 「⚙ 设置」按钮把该 study 的 TV 风格配置弹窗交给页面（onConfigure）。
 */

const STATUS_KEYS = {
  idle: 'status_idle',
  loading: 'status_loading',
  live: 'status_live',
  error: 'status_error',
} as const;

/** 事件组的英文名（chartStudyState 的表是中文；这里补英文对齐）。 */
export const EVENT_GROUP_EN: Record<string, string> = {
  reversal: 'Pattern in/out',
  entry: 'Entry',
  exit: 'Exit',
  structure: 'Structure',
  orderBlock: 'Order blocks',
  equal: 'Equal H/L',
  levelBreak: 'Level break',
  gap: 'FVG',
};

/** 对象类别的英文名（chartStudyState 的 title 是中文；这里补英文对齐）。 */
export const OBJECT_GROUP_EN: Record<string, string> = {
  swing: 'Swings',
  structure: 'Structure',
  orderBlock: 'Order blocks',
  fvg: 'FVG',
  equal: 'Equal H/L',
  zone: 'Premium/Discount',
  prevLevel: 'Prev D/W/M H/L',
  prevLevelPreview: 'Prev D/W/M H/L (preview)',
};

/** 中英对象类别标题（未知类别回退原标题）。 */
function groupTitleBilingual(key: string, fallback: string, lang: 'zh' | 'en'): string {
  if (lang === 'en') return OBJECT_GROUP_EN[key] ?? fallback;
  return fallback;
}

export function ChartStudyLayers({
  state,
  status,
  error,
  names,
  toggles,
  onToggle,
  hasMoreHistory = false,
  onLoadOlder,
  loadingOlder = false,
  objectStyles = {},
  onObjectStyleChange,
  hiddenIntervals = {},
  onHiddenIntervalsChange,
  currentInterval,
  onConfigure,
  historical = false,
}: {
  state: ChartStudySessionState | null;
  status: ChartStudiesStatus;
  error: string | null;
  /** instanceId → 显示名。 */
  names: Record<string, string>;
  toggles: ChartStudiesDisplayToggles;
  onToggle: (keys: ChartStudiesDisplayToggles) => void;
  /** 会话之外还有更早的点/事件/对象（AC-07）：K 线侧到起点时用户仍能手动补更早的一页。 */
  hasMoreHistory?: boolean;
  onLoadOlder?: () => void;
  loadingOlder?: boolean;
  /** 「样式」页签：逐图层逐元素的线型/字号覆盖。 */
  objectStyles?: ObjectStyleOverrides;
  onObjectStyleChange?: (next: ObjectStyleOverrides) => void;
  /** 「可见范围」页签：图层在哪些周期上隐藏。 */
  hiddenIntervals?: Record<string, string[]>;
  onHiddenIntervalsChange?: (next: Record<string, string[]>) => void;
  currentInterval?: string;
  /** 「⚙ 设置」：请求页面打开该 study 的统一 TV 风格配置弹窗。 */
  onConfigure?: (instanceId: string) => void;
  /** 历史回放会话：状态显示为「回放」，不显示「实时」。 */
  historical?: boolean;
}) {
  const { t, lang } = useI18n();
  // 「样式 / 可见范围」默认收起，只留标题行；按实例记住展开状态。
  const [extrasOpen, setExtrasOpen] = useState<Record<string, boolean>>({});
  // 图层条默认收起，把图表空间让出来；展开状态记忆在本地。
  const [collapsed, setCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem('tp_chart_layers_collapsed') !== '0';
    } catch {
      return true;
    }
  });
  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('tp_chart_layers_collapsed', next ? '1' : '0');
      } catch {
        /* 忽略 */
      }
      return next;
    });
  };

  if (!state) return null;
  const counts = eventCounts(state);
  const objCounts = objectGroupCounts(state);
  return (
    <div className="study-layers" data-testid="chart-study-layers">
      <div className="study-layers-head">
        <button
          type="button"
          className="study-layers-toggle"
          aria-expanded={!collapsed}
          onClick={toggleCollapsed}
          data-testid="chart-study-layers-toggle"
        >
          <span className={`study-dot ${status}`} />
          <span className="study-layers-label">{lang === 'zh' ? '研究图层' : 'Study layers'}</span>
          <span className="study-layers-count">{Object.keys(state.studies).length}</span>
          <span className="study-layers-caret">{collapsed ? '▸' : '▾'}</span>
        </button>
        <span className="small muted" data-testid="chart-study-status">
          {historical ? (lang === 'zh' ? '回放' : 'Replay') : t(STATUS_KEYS[status])}
        </span>
        <div className="study-layers-actions">
          {error ? <span className="field-error small">{error}</span> : null}
          {hasMoreHistory && onLoadOlder ? (
            <button
              type="button"
              className="btn btn-ghost small"
              data-testid="chart-studies-load-older"
              disabled={loadingOlder}
              onClick={onLoadOlder}
              title={lang === 'zh' ? '加载更早的图层数据（点/事件/对象）' : 'Load older layer data (points/events/objects)'}
            >
              {loadingOlder ? t('loading_ellipsis') : t('load_older')}
            </button>
          ) : null}
        </div>
      </div>
      {!collapsed ? (
      <div className="study-layers-body">
        {Object.values(state.studies).map((inst) => {
          const instCounts = counts[inst.instanceId];
          const instObjCounts = objCounts[inst.instanceId] ?? {};
          const owner = studySourceKey(inst);
          // 对象类别开关：已知类别（OBJECT_GROUPS 表）按表顺序在前、数量 > 0 才渲染；
          // 表外 type 以自身为类别键（objectGroupOf），按首次出现顺序排在后面，
          // 否则其它脚本里的未知对象类型在面板上仍然关不掉。
          const knownGroupKeys = new Set(OBJECT_GROUPS.map((g) => g.key));
          const objectToggles: Array<{ key: string; title: string; keys: string[]; total: number }> = [];
          for (const group of OBJECT_GROUPS) {
            const total = instObjCounts[group.key] ?? 0;
            if (total <= 0) continue;
            objectToggles.push({
              key: group.key,
              title: groupTitleBilingual(group.key, objectGroupTitle(group.key), lang),
              keys: group.types.map((t2) => objectsDisplayKey(owner, t2)),
              total,
            });
          }
          for (const [key, total] of Object.entries(instObjCounts)) {
            if (knownGroupKeys.has(key)) continue;
            // 未知类别的显示名回退到该类别第一个对象的 label，再回退类别键
            const label = Object.values(inst.objects).find((o) => objectGroupOf(o.type) === key)?.label;
            objectToggles.push({
              key,
              title: objectGroupTitle(key, label),
              keys: [objectsDisplayKey(owner, key)],
              total,
            });
          }
          return (
            <div key={inst.instanceId} className="layer-card">
                <div className="layer-head">
                  <div className="layer-title">
                    <span className="layer-name">{names[inst.instanceId] ?? inst.instanceId}</span>
                    <span className={`badge ${inst.studyStatus === 'ready' ? '' : 'mono'}`}>
                      {inst.studyStatus === 'ready' ? t('ready') : t('warming_up')}
                    </span>
                  </div>
                  <div className="layer-head-actions">
                    {onConfigure ? (
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost layer-gear"
                        data-testid={`chart-layer-config-${inst.instanceId}`}
                        title={t('settings')}
                        onClick={() => onConfigure(inst.instanceId)}
                      >
                        ⚙ {t('settings')}
                      </button>
                    ) : null}
                    {onObjectStyleChange || onHiddenIntervalsChange ? (
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost layer-more"
                        data-testid={`chart-layer-more-${inst.instanceId}`}
                        aria-expanded={!!extrasOpen[inst.instanceId]}
                        title={t('style_and_visibility')}
                        onClick={() =>
                          setExtrasOpen((prev) => ({ ...prev, [inst.instanceId]: !prev[inst.instanceId] }))
                        }
                      >
                        {t('style_and_visibility')}
                        {extrasOpen[inst.instanceId] ? ' ▴' : ' ▾'}
                      </button>
                    ) : null}
                  </div>
                </div>

                <div className="layer-body">
                  {Object.values(inst.series).some((x) => x.decl.visible) ? (
                    <div className="layer-section">
                      <span className="layer-section-title">{lang === 'zh' ? '序列' : 'Series'}</span>
                      <div className="layer-chips">
                        {Object.values(inst.series)
                          .filter((x) => x.decl.visible)
                          .map((x) => {
                            const key = seriesDisplayKey(owner, x.decl.id);
                            const on = toggles[key] ?? true;
                            const color = x.decl.style?.color ?? '#7a6ff0';
                            return (
                              <label
                                key={x.decl.id}
                                className="legend-item"
                                style={{ cursor: 'pointer', color: on ? color : 'var(--muted)', opacity: on ? 1 : 0.55 }}
                                data-testid={`chart-layer-series-${inst.instanceId}-${x.decl.id}`}
                                title={on ? (lang === 'zh' ? '隐藏该图层' : 'Hide layer') : lang === 'zh' ? '显示该图层' : 'Show layer'}
                              >
                                <input type="checkbox" checked={on} onChange={() => onToggle({ [key]: !on })} />
                                <span className="legend-line" style={{ background: color }} />
                                {formatStudySeriesTitle(x.decl.title ?? x.decl.id, lang)}
                              </label>
                            );
                          })}
                      </div>
                    </div>
                  ) : null}

                  {objectToggles.length > 0 ? (
                    <div className="layer-section">
                      <span className="layer-section-title">{lang === 'zh' ? '对象' : 'Objects'}</span>
                      <div className="layer-chips">
                        {objectToggles.map((group) => {
                          const on = group.keys.every((k) => (toggles[k] ?? true) === true);
                          return (
                            <label
                              key={group.key}
                              className="legend-item"
                              style={{ cursor: 'pointer', color: on ? 'var(--fg-2)' : 'var(--muted)', opacity: on ? 1 : 0.55 }}
                              data-testid={`chart-layer-object-${inst.instanceId}-${group.key}`}
                              title={on ? (lang === 'zh' ? '隐藏该类别对象' : 'Hide object group') : lang === 'zh' ? '显示该类别对象' : 'Show object group'}
                            >
                              <input
                                type="checkbox"
                                checked={on}
                                onChange={() => onToggle(Object.fromEntries(group.keys.map((k) => [k, !on])))}
                              />
                              {group.title}
                              <span className="badge mono">{group.total}</span>
                            </label>
                          );
                        })}
                      </div>
                    </div>
                  ) : null}

                  {inst.fills.length > 0 ? (
                    <div className="layer-section">
                      <span className="layer-section-title">{lang === 'zh' ? '填充' : 'Fill'}</span>
                      <div className="layer-chips">
                        {inst.fills.map((f) => {
                          const fillId = f.id ?? `${f.a}~${f.b}`;
                          const key = fillDisplayKey(owner, fillId);
                          const on = toggles[key] ?? true;
                          const color = f.style?.color ?? '#7a6ff0';
                          return (
                            <label
                              key={fillId}
                              className="legend-item"
                              style={{ cursor: 'pointer', color: on ? color : 'var(--muted)', opacity: on ? 1 : 0.55 }}
                              data-testid={`chart-layer-fill-${inst.instanceId}-${fillId}`}
                              title={`${t('layer_fill')} ${f.a} ↔ ${f.b}`}
                            >
                              <input type="checkbox" checked={on} onChange={() => onToggle({ [key]: !on })} />
                              <span
                                className="legend-line"
                                style={{ background: `linear-gradient(to top, ${color}, transparent)` }}
                              />
                              {t('layer_fill')}
                            </label>
                          );
                        })}
                      </div>
                    </div>
                  ) : null}

                  {EVENT_GROUP_ORDER.filter((g) => (instCounts?.[g] ?? 0) > 0).length > 0 ? (
                    <div className="layer-section">
                      <span className="layer-section-title">{lang === 'zh' ? '事件' : 'Events'}</span>
                      <div className="layer-chips">
                        {EVENT_GROUP_ORDER.filter((g) => (instCounts?.[g] ?? 0) > 0).map((g) => {
                          const key = eventsDisplayKey(owner, g);
                          const on = eventGroupVisible(toggles, key, g);
                          return (
                            <label
                              key={g}
                              className="legend-item"
                              style={{ cursor: 'pointer', color: on ? 'var(--fg-2)' : 'var(--muted)', opacity: on ? 1 : 0.55 }}
                              data-testid={`chart-layer-events-${inst.instanceId}-${g}`}
                              title={on ? (lang === 'zh' ? '隐藏该组标记' : 'Hide markers') : lang === 'zh' ? '显示该组标记' : 'Show markers'}
                            >
                              <input type="checkbox" checked={on} onChange={() => onToggle({ [key]: !on })} />
                              {lang === 'zh' ? EVENT_GROUP_LABELS[g] : EVENT_GROUP_EN[g] ?? EVENT_GROUP_LABELS[g]}
                              <span className="badge mono">{instCounts?.[g] ?? 0}</span>
                            </label>
                          );
                        })}
                      </div>
                    </div>
                  ) : null}
                </div>

                {onObjectStyleChange || onHiddenIntervalsChange ? (
                  <div className="layer-extra" hidden={!extrasOpen[inst.instanceId]}>
                    {onObjectStyleChange ? (
                      <span className="layer-styles" data-testid={`chart-layer-style-${inst.instanceId}`}>
                        <span className="mono small layer-block-title">{t('tab_style')}</span>
                        {objectToggles.map((group) => {
                          const layer: LayerStyleOverrides = objectStyles[owner] ?? {};
                          const entry = layer[group.key] ?? {};
                          const update = (patch: Record<string, unknown>) => {
                            const nextLayer: LayerStyleOverrides = {
                              ...layer,
                              [group.key]: { ...entry, ...patch },
                            };
                            onObjectStyleChange({ ...objectStyles, [owner]: nextLayer });
                          };
                          return (
                            <span key={group.key} className="layer-style-item" title={group.title}>
                              <span className="small layer-style-name">{group.title}</span>
                              <select
                                className="input small"
                                data-testid={`chart-style-${inst.instanceId}-${group.key}-line`}
                                value={entry.lineStyle ?? 'dashed'}
                                onChange={(e) => update({ lineStyle: e.target.value })}
                              >
                                {STYLE_LINE_STYLES.map((style) => (
                                  <option key={style} value={style}>
                                    {style === 'solid'
                                      ? t('style_solid')
                                      : style === 'dashed'
                                        ? t('style_dashed')
                                        : t('style_dotted')}
                                  </option>
                                ))}
                              </select>
                              <select
                                className="input small"
                                data-testid={`chart-style-${inst.instanceId}-${group.key}-width`}
                                value={String(entry.lineWidth ?? 1)}
                                onChange={(e) => update({ lineWidth: Number(e.target.value) })}
                              >
                                {STYLE_LINE_WIDTHS.map((width) => (
                                  <option key={width} value={width}>
                                    {width}px
                                  </option>
                                ))}
                              </select>
                              <select
                                className="input small"
                                data-testid={`chart-style-${inst.instanceId}-${group.key}-size`}
                                value={entry.labelSize ?? 'small'}
                                onChange={(e) => update({ labelSize: e.target.value })}
                              >
                                {STYLE_LABEL_SIZES.map((size) => (
                                  <option key={size} value={size}>
                                    {size === 'tiny' ? t('size_tiny') : size === 'small' ? t('size_small') : t('size_normal')}
                                  </option>
                                ))}
                              </select>
                            </span>
                          );
                        })}
                      </span>
                    ) : null}
                    {onHiddenIntervalsChange ? (
                      <span className="layer-visible" data-testid={`chart-layer-visibility-${inst.instanceId}`}>
                        <span className="mono small layer-block-title">{t('tab_visibility')}</span>
                        {VISIBILITY_INTERVALS.map((interval) => {
                          const hidden = (hiddenIntervals[owner] ?? []).includes(interval);
                          const active = currentInterval === interval;
                          return (
                            <label
                              key={interval}
                              className="legend-item"
                              style={{ opacity: active ? 1 : 0.75 }}
                              title={hidden ? `${lang === 'zh' ? '在' : 'Hidden on '}${interval}${lang === 'zh' ? ' 上隐藏' : ''}` : `${lang === 'zh' ? '在' : 'Shown on '}${interval}${lang === 'zh' ? ' 上显示' : ''}`}
                            >
                              <input
                                type="checkbox"
                                data-testid={`chart-visible-${inst.instanceId}-${interval}`}
                                checked={!hidden}
                                onChange={(e) => {
                                  const list = new Set(hiddenIntervals[owner] ?? []);
                                  if (e.target.checked) list.delete(interval);
                                  else list.add(interval);
                                  const nextList = VISIBILITY_INTERVALS.filter((iv) => list.has(iv));
                                  onHiddenIntervalsChange({ ...hiddenIntervals, [owner]: nextList });
                                }}
                              />
                              {interval}
                            </label>
                          );
                        })}
                      </span>
                    ) : null}
                  </div>
                ) : null}
              </div>
          );
        })}
      </div>
      ) : null}
    </div>
  );
}
