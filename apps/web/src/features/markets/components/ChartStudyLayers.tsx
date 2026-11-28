import { EVENT_GROUP_LABELS, eventCounts, type ChartEventGroup, type ChartStudySessionState } from '../chartStudyState';
import type { ChartStudiesStatus } from '../useChartStudies';
import {
  eventsDisplayKey,
  fillDisplayKey,
  seriesDisplayKey,
  type ChartStudiesDisplayToggles,
} from '../chartStudyRender';

/**
 * 图表层显隐面板：会话激活时列在工具栏下方。
 * 显隐只影响前端绘制，不影响服务端计算与会话。
 */

const GROUP_ORDER: ChartEventGroup[] = ['reversal', 'entry', 'exit'];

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
}: {
  state: ChartStudySessionState | null;
  status: ChartStudiesStatus;
  error: string | null;
  /** instanceId → 显示名。 */
  names: Record<string, string>;
  toggles: ChartStudiesDisplayToggles;
  onToggle: (key: string) => void;
  /** 会话之外还有更早的点/事件/对象（AC-07）：K 线侧到起点时用户仍能手动补更早的一页。 */
  hasMoreHistory?: boolean;
  onLoadOlder?: () => void;
  loadingOlder?: boolean;
}) {
  if (!state) return null;
  const counts = eventCounts(state);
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
            {loadingOlder ? '加载中…' : '加载更早'}
          </button>
        ) : null}
        {error ? <span className="field-error small">{error}</span> : null}
        {Object.values(state.studies).map((inst) => {
          const instCounts = counts[inst.instanceId];
          return (
            <div
              key={inst.instanceId}
              className="toolbar-group"
              style={{
                alignItems: 'center',
                gap: 6,
                padding: '4px 8px',
                border: '1px solid var(--border-soft)',
                borderRadius: 10,
              }}
            >
              <span className="small">{names[inst.instanceId] ?? inst.instanceId}</span>
              <span className={`badge ${inst.studyStatus === 'ready' ? '' : 'mono'}`}>
                {inst.studyStatus === 'ready' ? '就绪' : '预热中'}
              </span>
              {Object.values(inst.series)
                .filter((s) => s.decl.visible)
                .map((s) => {
                  const key = seriesDisplayKey(inst.instanceId, s.decl.id);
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
                      <input type="checkbox" checked={on} onChange={() => onToggle(key)} />
                      <span className="legend-line" style={{ background: color }} />
                      {s.decl.title ?? s.decl.id}
                    </label>
                  );
                })}
              {inst.fills.map((f) => {
                const fillId = f.id ?? `${f.a}~${f.b}`;
                const key = fillDisplayKey(inst.instanceId, fillId);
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
                    <input type="checkbox" checked={on} onChange={() => onToggle(key)} />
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
              {GROUP_ORDER.filter((g) => (instCounts?.[g] ?? 0) > 0).map((g) => {
                const key = eventsDisplayKey(inst.instanceId, g);
                const on = toggles[key] ?? true;
                return (
                  <label
                    key={g}
                    className="legend-item"
                    style={{ cursor: 'pointer', color: on ? 'var(--fg-2)' : 'var(--muted)', opacity: on ? 1 : 0.55 }}
                    data-testid={`chart-layer-events-${inst.instanceId}-${g}`}
                    title={on ? '隐藏该组标记' : '显示该组标记'}
                  >
                    <input type="checkbox" checked={on} onChange={() => onToggle(key)} />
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
