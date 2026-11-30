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

/**
 * 图表层显隐面板：会话激活时列在工具栏下方。
 * 显隐只影响前端绘制，不影响服务端计算与会话。
 * 开关键的存储键基于稳定来源标识（studySourceKey），data-testid 仍用 instanceId。
 * onToggle 接收「键 → 新值」映射：对象类别开关一次要写该类别下全部 type 的键。
 */

const STATUS_LABELS: Record<ChartStudiesStatus, string> = {
  idle: '未挂载',
  loading: '加载中',
  live: '实时',
  error: '错误',
};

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
}) {
  // 「样式 / 可见范围」默认收起，只留标题行；按实例记住展开状态。
  const [extrasOpen, setExtrasOpen] = useState<Record<string, boolean>>({});

  if (!state) return null;
  const counts = eventCounts(state);
  const objCounts = objectGroupCounts(state);
  return (
    <div className="toolbar" style={{ marginTop: 8 }} data-testid="chart-study-layers">
      <div className="toolbar-group" style={{ alignItems: 'flex-start' }}>
        <span className="badge mono" data-testid="chart-study-status">
          {STATUS_LABELS[status]}
        </span>
        {hasMoreHistory && onLoadOlder ? (
          <button
            type="button"
            className="btn btn-ghost small"
            data-testid="chart-studies-load-older"
            disabled={loadingOlder}
            onClick={onLoadOlder}
            title="加载更早的图层数据（点/事件/对象）"
          >
            {loadingOlder ? '加载中… / Loading' : '加载更早 / Older'}
          </button>
        ) : null}
        {error ? <span className="field-error small">{error}</span> : null}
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
              title: objectGroupTitle(group.key),
              keys: group.types.map((t) => objectsDisplayKey(owner, t)),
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
              <span className="small">{names[inst.instanceId] ?? inst.instanceId}</span>
              <span className={`badge ${inst.studyStatus === 'ready' ? '' : 'mono'}`}>
                {inst.studyStatus === 'ready' ? '就绪' : '预热中'}
              </span>
              {Object.values(inst.series)
                .filter((s) => s.decl.visible)
                .map((s) => {
                  const key = seriesDisplayKey(owner, s.decl.id);
                  const on = toggles[key] ?? true;
                  const color = s.decl.style?.color ?? '#7a6ff0';
                  return (
                    <label
                      key={s.decl.id}
                      className="legend-item"
                      style={{ cursor: 'pointer', color: on ? color : 'var(--muted)', opacity: on ? 1 : 0.55 }}
                      data-testid={`chart-layer-series-${inst.instanceId}-${s.decl.id}`}
                      title={on ? '隐藏该图层' : '显示该图层'}
                    >
                      <input type="checkbox" checked={on} onChange={() => onToggle({ [key]: !on })} />
                      <span className="legend-line" style={{ background: color }} />
                      {s.decl.title ?? s.decl.id}
                    </label>
                  );
                })}
              {objectToggles.map((group) => {
                // 一个类别开关同时控制该类别下所有 type：全部可见才算打开，
                // 点击时对该类别每个 type 的键写入同一个新值（显隐语义仍按 type 存键）。
                const on = group.keys.every((k) => (toggles[k] ?? true) === true);
                return (
                  <label
                    key={group.key}
                    className="legend-item"
                    style={{ cursor: 'pointer', color: on ? 'var(--fg-2)' : 'var(--muted)', opacity: on ? 1 : 0.55 }}
                    data-testid={`chart-layer-object-${inst.instanceId}-${group.key}`}
                    title={on ? '隐藏该类别对象' : '显示该类别对象'}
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
              {onObjectStyleChange || onHiddenIntervalsChange ? (
                <>
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost layer-more"
                    data-testid={`chart-layer-more-${inst.instanceId}`}
                    aria-expanded={!!extrasOpen[inst.instanceId]}
                    title="样式与可见范围"
                    onClick={() =>
                      setExtrasOpen((prev) => ({ ...prev, [inst.instanceId]: !prev[inst.instanceId] }))
                    }
                  >
                    样式 / 可见范围{extrasOpen[inst.instanceId] ? ' ▴' : ' ▾'}
                  </button>
                  <div className="layer-extra" hidden={!extrasOpen[inst.instanceId]}>
              {onObjectStyleChange ? (
                <span className="layer-styles" data-testid={`chart-layer-style-${inst.instanceId}`}>
                  <span className="mono small layer-block-title">样式 / Style</span>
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
                              {style === 'solid' ? '实线' : style === 'dashed' ? '虚线' : '点线'}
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
                              {size === 'tiny' ? '极小' : size === 'small' ? '小' : '正常'}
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
                  <span className="mono small layer-block-title">可见范围 / Visible</span>
                  {VISIBILITY_INTERVALS.map((interval) => {
                    const hidden = (hiddenIntervals[owner] ?? []).includes(interval);
                    const active = currentInterval === interval;
                    return (
                      <label
                        key={interval}
                        className="legend-item"
                        style={{ opacity: active ? 1 : 0.75 }}
                        title={hidden ? `在 ${interval} 上隐藏` : `在 ${interval} 上显示`}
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
                </>
              ) : null}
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
                    title={`填充 ${f.a} ↔ ${f.b}`}
                  >
                    <input type="checkbox" checked={on} onChange={() => onToggle({ [key]: !on })} />
                    <span
                      className="legend-line"
                      style={{
                        background: `linear-gradient(to top, ${color}, transparent)`,
                      }}
                    />
                    填充
                  </label>
                );
              })}
              {EVENT_GROUP_ORDER.filter((g) => (instCounts?.[g] ?? 0) > 0).map((g) => {
                const key = eventsDisplayKey(owner, g);
                const on = eventGroupVisible(toggles, key, g);
                return (
                  <label
                    key={g}
                    className="legend-item"
                    style={{ cursor: 'pointer', color: on ? 'var(--fg-2)' : 'var(--muted)', opacity: on ? 1 : 0.55 }}
                    data-testid={`chart-layer-events-${inst.instanceId}-${g}`}
                    title={on ? '隐藏该组标记' : '显示该组标记'}
                  >
                    <input type="checkbox" checked={on} onChange={() => onToggle({ [key]: !on })} />
                    {EVENT_GROUP_LABELS[g]}
                    <span className="badge mono">{instCounts?.[g] ?? 0}</span>
                  </label>
                );
              })}
            </div>
          );
        })}
      </div>
    </div>
  );
}
