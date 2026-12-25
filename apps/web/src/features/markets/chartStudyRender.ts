import { resolveObjectStyle, type LayerStyleOverrides, type ObjectStyleOverrides } from './chartObjectStyle.ts';
import type { UTCTimestamp } from 'lightweight-charts';
import type { BasicIndicatorConfig, BasicIndicatorKey } from './basicIndicatorConfig';
import type { ChartStudyEvent, ChartStudyObject as ChartStudyObjectState, ChartStudyPoint } from './chartStudiesApi';
import type { ChartStudySessionState } from './chartStudyState';
import type { ChartPreviewResponse } from './chartStudiesApi';
import { eventGroup, eventGroupVisible, sortEvents, studySourceKey } from './chartStudyState.ts';
import { candleColorsSig } from './chartStudySignature.ts';

/**
 * 图表渲染的纯变换：会话数据 → Lightweight Charts 数据。
 * 只允许 `import type` 引用 lightweight-charts——单元测试在没有 node_modules
 * 的环境（node --experimental-strip-types）下加载本模块。
 */

export type ChartLineDataPoint = { time: UTCTimestamp } | { time: UTCTimestamp; value: number };

function toSec(iso: string): UTCTimestamp {
  return Math.floor(new Date(iso).getTime() / 1000) as UTCTimestamp;
}

function cmpIso(a: string, b: string): number {
  // 服务端对外时间统一为整秒 UTC 字符串，字典序即时间序
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}


/**
 * 序列点 → 升序的 LineData / Whitespace 数组：
 * v 为 null 或转换后非有限值 → 空白点（折线在此断开）。
 */
export function toLineData(points: ChartStudyPoint[]): ChartLineDataPoint[] {
  const rows = [...points].sort((a, b) => cmpIso(a.t, b.t));
  const out: ChartLineDataPoint[] = [];
  for (const p of rows) {
    const time = toSec(p.t);
    const value = p.v == null ? null : Number(p.v);
    if (value == null || !Number.isFinite(value)) {
      out.push({ time });
    } else {
      out.push({ time, value });
    }
  }
  return out;
}

export type ChartRenderMarker = {
  time: UTCTimestamp;
  position: 'aboveBar' | 'belowBar';
  shape: 'arrowUp' | 'arrowDown' | 'circle' | 'square';
  color: string;
  textColor?: string;
  text?: string;
  size: number;
  id: string;
  /** 事件 kind（去重/调试用；库会忽略未知字段）。 */
  kind?: string;
  /** 预览层标记（AC-10）。 */
  preview?: boolean;
};

/**
 * 形状降级映射：库没有 label 形状，labelUp/labelDown → 箭头；
 * 未识别形状按圆点处理。
 */
const MARKER_SHAPE: Record<string, ChartRenderMarker['shape']> = {
  labelUp: 'arrowUp',
  labelDown: 'arrowDown',
  arrowUp: 'arrowUp',
  arrowDown: 'arrowDown',
  circle: 'circle',
  square: 'square',
};

/**
 * 尺寸降级映射：库的 marker.size 是相对倍数（clamp(barSpacing,12,30) × size）。
 * tiny 与 small 统一降为 small（=1），medium = 1.5，large = 2。
 */
const MARKER_SIZE: Record<string, number> = {
  tiny: 1,
  small: 1,
  medium: 1.5,
  large: 2,
};

/**
 * 事件 → 标记，按 (anchorTime, order, id) 升序。
 * 组开关按事件组泛化：`eventGroup(kind)` 认识的组都受开关影响（显隐缺省值由
 * `eventGroupVisible` 统一决定，SMC 的破前高/低与缺口默认隐藏）；组外事件
 * （`eventGroup` 返回 null 的指标事件）不受开关影响，照旧画出。
 * 无 marker 的事件不产出标记。
 */
export function toMarkers(
  events: ChartStudyEvent[],
  toggles: ChartStudiesDisplayToggles,
  owner: string,
): ChartRenderMarker[] {
  type Entry = { marker: ChartRenderMarker; order: number; kind: string };
  const entries: Entry[] = [];
  for (const ev of events) {
    const group = eventGroup(ev.kind);
    if (group && !eventGroupVisible(toggles, eventsDisplayKey(owner, group), group)) continue;
    const m = ev.marker;
    if (!m) continue;
    entries.push({
      order: ev.order,
      kind: ev.kind,
      marker: {
        time: toSec(ev.anchorTime),
        position: m.position === 'aboveBar' ? 'aboveBar' : 'belowBar',
        shape: MARKER_SHAPE[m.shape] ?? 'circle',
        color: m.color,
        textColor: m.textColor,
        text: m.text,
        size: MARKER_SIZE[m.size] ?? 1,
        id: ev.id,
        kind: ev.kind,
      },
    });
  }
  entries.sort((a, b) => {
    if (a.marker.time !== b.marker.time) return a.marker.time - b.marker.time;
    if (a.order !== b.order) return a.order - b.order;
    return cmpIso(a.marker.id, b.marker.id);
  });
  // 同一实例、同一根 bar 上完全相同的信号（同 kind/同文案/同形状/同颜色）只画一次：
  // 会话重复投递或脚本重复声明时，库会把它们竖直堆叠成一列。
  const seen = new Set<string>();
  const deduped: ChartRenderMarker[] = [];
  for (const entry of entries) {
    const m = entry.marker;
    const key = `${m.time}|${entry.kind}|${m.position}|${m.shape}|${m.color}|${m.text ?? ''}`;
    if (seen.has(key)) continue;
    seen.add(key);
    deduped.push(m);
  }
  return deduped;
}

/**
 * 视图级兜底去重：同一根 bar、同一侧、同文案/形状/颜色的标记只保留一条。
 * 用于「同源图层被重复挂载（s0 + m0）」这类跨实例重复——图面上它们本来就完全重叠，
 * 不去重会被库竖直堆成一列。
 */
export function dedupeMarkersByIdentity(markers: ChartRenderMarker[]): ChartRenderMarker[] {
  const seen = new Set<string>();
  const out: ChartRenderMarker[] = [];
  for (const m of markers) {
    const key = `${m.time}|${m.kind ?? ''}|${m.position}|${m.shape}|${m.color}|${m.text ?? ''}|${m.preview ? 1 : 0}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(m);
  }
  return out;
}

/**
 * 只保留落在蜡烛序列时间上的标记。
 * lightweight-charts 会把找不到的 marker.time 吸附到最近（越界则首/末）一根 K 线：
 * 历史页或会话窗口比页面 K 线更长时，多出来的事件会全部叠在首根上形成一列标记。
 * 这些标记在对应 K 线到达后自然会重新出现。
 */
export function filterMarkersToBars(
  markers: ChartRenderMarker[],
  barTimes: ReadonlySet<number>,
): ChartRenderMarker[] {
  return markers.filter((marker) => barTimes.has(marker.time as number));
}

export type ChartFillRun = {
  startTime: string;
  endTime: string;
  /** 该 run 覆盖的升序时间点（两侧同段且非空）。 */
  times: string[];
};

function pointValue(p: ChartStudyPoint | undefined): number | null {
  if (!p || p.v == null) return null;
  const n = Number(p.v);
  return Number.isFinite(n) ? n : null;
}

/**
 * 两条序列的可填充区段：两侧在同一时刻都有有效值，且各自 segmentId 与该 run 内
 * 上一时刻一致；任一侧出现 null、缺点或换段即结束当前 run。
 * 单点 run（无法构成面）不返回。
 */
export function fillRuns(pointsA: ChartStudyPoint[], pointsB: ChartStudyPoint[]): ChartFillRun[] {
  const mapA = new Map(pointsA.map((p) => [p.t, p] as const));
  const mapB = new Map(pointsB.map((p) => [p.t, p] as const));
  const times = [...new Set([...mapA.keys(), ...mapB.keys()])].sort(cmpIso);
  const runs: ChartFillRun[] = [];
  let open: { times: string[]; segA: string; segB: string } | null = null;
  const closeRun = () => {
    if (open && open.times.length >= 2) {
      runs.push({ startTime: open.times[0], endTime: open.times[open.times.length - 1], times: open.times });
    }
    open = null;
  };
  for (const t of times) {
    const va = pointValue(mapA.get(t));
    const vb = pointValue(mapB.get(t));
    if (va == null || vb == null) {
      closeRun();
      continue;
    }
    const segA = mapA.get(t)?.segmentId ?? '';
    const segB = mapB.get(t)?.segmentId ?? '';
    if (open && (segA !== open.segA || segB !== open.segB)) closeRun();
    if (!open) open = { times: [], segA, segB };
    open.times.push(t);
  }
  closeRun();
  return runs;
}

// ---- 层显隐开关的键 ----
// 第一个参数是「开关键前缀」：调用方传 studySourceKey(inst)（稳定的来源标识），键格式本身不变。

export type ChartStudiesDisplayToggles = Record<string, boolean>;

export function seriesDisplayKey(instanceId: string, seriesId: string): string {
  return `${instanceId}:s:${seriesId}`;
}

export function fillDisplayKey(instanceId: string, fillId: string): string {
  return `${instanceId}:f:${fillId}`;
}

export function eventsDisplayKey(instanceId: string, group: string): string {
  return `${instanceId}:g:${group}`;
}

/** 对象图层显隐：按类型分组（例如一次关掉全部 orderBlock）。 */
export function objectsDisplayKey(instanceId: string, objectType: string): string {
  return `${instanceId}:o:${objectType}`;
}

// ---- 视图模型（CandleChart 的 studies prop） ----

export type ChartStudySeriesView = {
  instanceId: string;
  seriesId: string;
  kind: 'line' | 'histogram';
  title: string;
  color: string;
  width: number;
  /** 服务端声明可见（隐藏序列不建库内 series，仅参与填充）。 */
  visible: boolean;
  /** 面板显隐开关。 */
  display: boolean;
  data: ChartLineDataPoint[];
  /** timeSec → 有限值（空白点不含）。图元按蜡烛 bar 时间查此表绘制，空白即断线。 */
  values: Map<number, number>;
  /** timeSec → 逐点段号；换段即断线（评审 E4）。 */
  segments: Map<number, string>;
  /** 预览层序列（AC-10）：未收盘 bar 的临时点。 */
  preview?: boolean;
};

export type ChartStudyFillView = {
  instanceId: string;
  fillId: string;
  color: string;
  opacity: number;
  display: boolean;
  /** timeSec → 两侧取值；仅落在 fillRuns 区段内的 bar。 */
  bars: Map<number, { a: number; b: number }>;
  /**
   * timeSec → 区段号（`r<runIndex>`）：同一填充的相邻 run 之间不得连线。
   * run 由两侧缺值与 segmentId 变化切分（见 fillRuns）。
   */
  segments: Map<number, string>;
};

/** 对象视图（AC-08）：band（{top,bottom}）或 level（{value}），带锚点与生命周期状态。 */
export type ChartStudyObjectView = {
  instanceId: string;
  id: string;
  type: string;
  direction: 'bullish' | 'bearish' | null;
  label: string;
  status: string;
  color: string;
  opacity: number;
  lineStyle: 'solid' | 'dashed' | 'dotted';
  /** 标签字号（对象 style.labelSize，缺省 small）。 */
  /** 线宽（用户「样式」覆盖，缺省 1）。 */
  lineWidth: number;
  labelSize: 'tiny' | 'small' | 'normal';
  /** 价格几何：band 有 top/bottom，level 只有 value。 */
  price: { top: number; bottom: number } | { value: number };
  anchorSec: number | null;
  /**
   * 首次可见时间（秒）：脚本声明的 firstVisibleTime（无前视语义），且仅当它
   * 晚于锚点时生效；null 表示直接从锚点起画。绘制起点用 `startSec ?? anchorSec`，
   * 排序仍按 anchorSec（签名另计入 startSec，首次可见时间变化必须重绘）。
   */
  startSec: number | null;
  /** 失效/撤除时间：画出右边界，null 表示仍是活的（画到最新一根）。 */
  endSec: number | null;
  display: boolean;
  /** 预览层对象（AC-10）。 */
  preview?: boolean;
  /** 单点枢轴标签（如 HH/HL/LH/LL）：不画水平线，仅在锚点绘制文字。 */
  pointOnly?: boolean;
  /** 水平线向右延伸至右侧留白区（如 MTF 高低线、Strong/Weak High/Low）。 */
  extendRight?: boolean;
  /** 区间矩形在右端基础上额外向右延伸的 K 线根数（如 FVG）。 */
  extendBars?: number;
  /** 水平线标签水平对齐方式。 */
  labelAlign?: 'left' | 'center' | 'right';
  /** 区间矩形标签位置。 */
  labelPos?: 'topCenter' | 'bottomCenter' | 'rightMiddle';
  /** 区间矩形在填充可见时隐藏边框（贴近 TradingView 观感）。 */
  borderless?: boolean;
  /** 隐藏对象标签（如订单块与 FVG）。 */
  hideLabel?: boolean;
};

export type ChartStudiesView = {
  series: ChartStudySeriesView[];
  fills: ChartStudyFillView[];
  markers: ChartRenderMarker[];
  /** anchorTime 秒 → 该 bar 上的事件（按 order, id）。 */
  eventsByTime: Map<number, ChartStudyEvent[]>;
  /** SMC/分析对象（AC-08）：按 anchorSec 升序，band 先画、level 后画。 */
  objects: ChartStudyObjectView[];
  /** 逐 bar 着色（AC-09）：timeSec → #RRGGBB。 */
  candleColors: Map<number, string>;
  /** 着色内容签名：CandleChart 用它判断是否需要重设蜡烛数据。 */
  candleColorsSig: string;
  /** 预览层（AC-10）：未收盘 bar 的点/事件/对象，收盘 patch 或重置后由调用方清空。 */
  preview: ChartPreviewLayer | null;
};

/**
 * 预览层：与已收盘数据同一条绘制路径，但颜色更淡、标题带「（预览）」、`preview: true`，
 * 便于整体替换/撤回（下一帧滚动时直接丢掉这一层即可）。
 */
export type ChartPreviewLayer = {
  series: ChartStudySeriesView[];
  markers: ChartRenderMarker[];
  objects: ChartStudyObjectView[];
};

/**
 * 点列表 → timeSec → segmentId。
 * 服务端逐点给出段号（v1 适配与 v2 worker 都填），渲染端必须保留：
 * 相邻有效点换段时必须断线，不能跨段连线（评审 E4）。
 * 缺点或未给出段号 → ''（视为与相邻点同段，保持库内既有行为）。
 */
export function pointSegments(points: ChartStudyPoint[]): Map<number, string> {
  const segments = new Map<number, string>();
  for (const p of points) {
    segments.set(toSec(p.t), p.segmentId ?? '');
  }
  return segments;
}

/**
 * 会话状态 + 显隐开关 → CandleChart 视图模型。
 * hidden（visible:false）序列不进 series，但其点值仍参与 fill。
 */
export function buildChartStudiesView(
  state: ChartStudySessionState | null,
  toggles: ChartStudiesDisplayToggles,
  preview?: ChartPreviewResponse | null,
  styleOverrides: ObjectStyleOverrides = {},
) : ChartStudiesView | null {
  if (!state) return null;
  const series: ChartStudySeriesView[] = [];
  const fills: ChartStudyFillView[] = [];
  const markerLists: ChartRenderMarker[][] = [];
  const eventsByTime = new Map<number, ChartStudyEvent[]>();
  const objects: ChartStudyObjectView[] = [];
  const candleColors = new Map<number, string>();
  /** instanceId → 开关键前缀（稳定的来源标识），供预览层复用同一套键。 */
  const ownerKeys: Record<string, string> = {};

  for (const inst of Object.values(state.studies)) {
    // 开关键基于稳定的来源标识（产物/指标），刷新或换序后仍对得上同一图层
    const owner = studySourceKey(inst);
    ownerKeys[inst.instanceId] = owner;
    // 每条序列的 timeSec → 值（hidden 序列也保留，供 fill 使用）
    const valuesBySeries = new Map<string, Map<number, number>>();
    const pointsBySeries = new Map<string, ChartStudyPoint[]>();
    for (const sState of Object.values(inst.series)) {
      const values = new Map<number, number>();
      for (const p of sState.points) {
        const v = p.v == null ? null : Number(p.v);
        if (v == null || !Number.isFinite(v)) continue;
        values.set(toSec(p.t), v);
      }
      valuesBySeries.set(sState.decl.id, values);
      pointsBySeries.set(sState.decl.id, sState.points);
      if (!sState.decl.visible) continue;
      const seriesValues = valuesBySeries.get(sState.decl.id) ?? new Map<number, number>();
      series.push({
        instanceId: inst.instanceId,
        seriesId: sState.decl.id,
        kind: sState.decl.kind,
        title: sState.decl.title ?? sState.decl.id,
        color: sState.decl.style?.color ?? '#7a6ff0',
        width: sState.decl.style?.width ?? 1,
        visible: true,
        display: toggles[seriesDisplayKey(owner, sState.decl.id)] ?? true,
        data: toLineData(sState.points),
        values: seriesValues,
        segments: pointSegments(sState.points),
      });
    }

    for (const fill of inst.fills) {
      const fillId = fill.id ?? `${fill.a}~${fill.b}`;
      const runs = fillRuns(pointsBySeries.get(fill.a) ?? [], pointsBySeries.get(fill.b) ?? []);
      const aVals = valuesBySeries.get(fill.a) ?? new Map<number, number>();
      const bVals = valuesBySeries.get(fill.b) ?? new Map<number, number>();
      const bars = new Map<number, { a: number; b: number }>();
      const segments = new Map<number, string>();
      if ((toggles[fillDisplayKey(owner, fillId)] ?? true) === true) {
        runs.forEach((run, runIndex) => {
          const runKey = `r${runIndex}`;
          for (const t of run.times) {
            const ta = toSec(t);
            const va = aVals.get(ta);
            const vb = bVals.get(ta);
            if (va == null || vb == null) continue;
            bars.set(ta, { a: va, b: vb });
            segments.set(ta, runKey);
          }
        });
      }
      fills.push({
        instanceId: inst.instanceId,
        fillId,
        color: fill.style?.color ?? '#7a6ff0',
        opacity: fill.style?.opacity ?? 0.1,
        display: toggles[fillDisplayKey(owner, fillId)] ?? true,
        bars,
        segments,
      });
    }

    const instEvents = Object.values(inst.events);
    markerLists.push(toMarkers(instEvents, toggles, owner).map((m) => ({
      ...m,
      id: `${inst.instanceId}:${m.id}`,
    })));
    for (const ev of sortEvents(instEvents)) {
      const t = toSec(ev.anchorTime);
      const list = eventsByTime.get(t);
      if (list) list.push(ev);
      else eventsByTime.set(t, [ev]);
    }

    for (const [openTime, color] of Object.entries(inst.candleColors ?? {})) {
      if (!color) continue;
      candleColors.set(toSec(openTime), color);
    }

    for (const obj of Object.values(inst.objects ?? {})) {
      if (obj.status === 'deleted' || !obj.price) continue;
      const view = toObjectView(obj, inst.instanceId, toggles, owner, styleOverrides[owner]);
      // 价格几何不合法（缺省/非有限/top<bottom）→ 丢弃该对象，不让坏数据打断整层绘制
      if (view) objects.push(view);
    }
  }

  // 各实例内已按 (time, order, id) 排好；跨实例按时间稳定归并，保持 bar 内顺序
  const markers = dedupeMarkersByIdentity(([] as ChartRenderMarker[]).concat(...markerLists));
  markers.sort((a, b) => a.time - b.time);
  // band 先画（大面积底色），level 后画（细线压在底色上）；同类按锚点时间升序
  const bandRank = (o: ChartStudyObjectView) => ('top' in o.price ? 0 : 1);
  objects.sort((a, b) => bandRank(a) - bandRank(b) || (a.anchorSec ?? 0) - (b.anchorSec ?? 0));
  const previewLayer = preview ? buildPreviewLayer(preview, toggles, series, ownerKeys) : null;
  if (previewLayer) {
    // 预览层与已收盘数据走同一条绘制路径（颜色更淡、带 preview 标记），
    // 撤回时整个对象被丢弃，下一次渲染就回到收盘数据。
    series.push(...previewLayer.series);
    markers.push(...previewLayer.markers);
    objects.push(...previewLayer.objects);
  }
  return { series, fills, markers, eventsByTime, objects, candleColors, preview: previewLayer, candleColorsSig: candleColorsSig(candleColors) };
}

/**
 * 预览层构建（AC-10）：把未收盘 bar 的点/事件/对象映射成与已收盘数据同形的视图，
 * 颜色更淡、标题带「（预览）」，并带 `preview: true`。
 * `ownerKeys`（instanceId → 开关键前缀）由 buildChartStudiesView 传入，保证预览层
 * 与已收盘数据查同一套显隐开关；单独调用时回退 instanceId。
 */
export function buildPreviewLayer(
  preview: ChartPreviewResponse,
  toggles: ChartStudiesDisplayToggles,
  baseSeries: ChartStudySeriesView[],
  ownerKeys?: Record<string, string>,
  styleOverrides: ObjectStyleOverrides = {},
): ChartPreviewLayer {
  const series: ChartStudySeriesView[] = [];
  const markers: ChartRenderMarker[] = [];
  const objects: ChartStudyObjectView[] = [];
  for (const study of preview.studies ?? []) {
    const owner = ownerKeys?.[study.instanceId] ?? study.instanceId;
    for (const s of study.series ?? []) {
      const base = baseSeries.find((b) => b.instanceId === study.instanceId && b.seriesId === s.id);
      const points = (s.points ?? []).map((p) => ({
        t: p.t,
        v: p.v,
        segmentId: p.segmentId ?? null,
      })) as ChartStudyPoint[];
      series.push({
        instanceId: study.instanceId,
        seriesId: s.id,
        kind: base?.kind ?? 'line',
        title: `${base?.title ?? s.id}（预览）`,
        color: base?.color ?? PREVIEW_COLOR,
        width: base?.width ?? 1,
        visible: true,
        display: true,
        data: toLineData(points),
        values: new Map(),
        segments: pointSegments(points),
        preview: true,
      });
    }
    const studyEvents = (study.events ?? []).map((e) => ({
      ...e,
      marker: e.marker
        ? { ...(e.marker as Record<string, unknown>), color: PREVIEW_COLOR }
        : { position: 'aboveBar', shape: 'circle', color: PREVIEW_COLOR },
    })) as unknown as ChartStudyEvent[];
    for (const marker of toMarkers(studyEvents, toggles, owner)) {
      markers.push({ ...marker, color: PREVIEW_COLOR, textColor: PREVIEW_COLOR, preview: true });
    }
    for (const raw of study.objects ?? []) {
      const view = toObjectView(raw as unknown as ChartStudyObjectState, study.instanceId, toggles, owner, styleOverrides[owner]);
      if (!view) continue;
      objects.push({
        ...view,
        color: PREVIEW_COLOR,
        opacity: Math.max(0.05, view.opacity * 0.6),
        lineStyle: 'dotted',
        preview: true,
      });
    }
  }
  return { series, markers, objects };
}

/** 预览层统一用淡紫色，和已收盘数据的配色明显区分。 */
export const PREVIEW_COLOR = '#9a9ad8';
/** 对象 → 视图：价格几何必须是有限数，否则丢弃该对象（不让坏数据打断整层绘制）。 */
function toObjectView(
  obj: ChartStudyObjectState,
  instanceId: string,
  toggles: ChartStudiesDisplayToggles,
  owner: string,
  styleOverrides: LayerStyleOverrides,
): ChartStudyObjectView | null {
  const price = obj.price;
  let geometry: { top: number; bottom: number } | { value: number } | null = null;
  if (price && 'top' in price) {
    const top = Number(price.top);
    const bottom = Number(price.bottom);
    if (Number.isFinite(top) && Number.isFinite(bottom) && top >= bottom) geometry = { top, bottom };
  } else if (price && 'value' in price) {
    const value = Number(price.value);
    if (Number.isFinite(value)) geometry = { value };
  }
  if (geometry == null) return null;
  const base = {
    color: obj.style?.color ?? defaultObjectColor(obj.direction),
    opacity: obj.style?.opacity ?? 0.12,
    lineStyle: obj.style?.lineStyle ?? ('dashed' as const),
    labelSize: obj.style?.labelSize ?? ('small' as const),
  };
  const style = resolveObjectStyle(obj.type, base, styleOverrides);
  const display = toggles[objectsDisplayKey(owner, obj.type)] ?? true;
  const meta = obj.meta;
  const pointOnly = meta?.pointOnly === true ? true : undefined;
  const extendRight = meta?.extendRight === true ? true : undefined;
  const extendBars =
    typeof meta?.extendBars === 'number' && Number.isFinite(meta.extendBars)
      ? meta.extendBars
      : undefined;
  const rawAlign = meta?.labelAlign;
  const labelAlign =
    rawAlign === 'left' || rawAlign === 'center' || rawAlign === 'right'
      ? rawAlign
      : undefined;
  const rawPos = meta?.labelPos;
  const labelPos =
    rawPos === 'topCenter' || rawPos === 'bottomCenter' || rawPos === 'rightMiddle'
      ? rawPos
      : undefined;
  const borderless = meta?.borderless === true ? true : undefined;
  const hideLabel = meta?.hideLabel === true ? true : undefined;
  return {
    instanceId,
    id: obj.id,
    type: obj.type,
    direction: obj.direction ?? null,
    label: obj.label ?? '',
    status: obj.status ?? 'active',
    color: style.color ?? base.color,
    opacity: style.opacity ?? base.opacity,
    lineStyle: style.lineStyle,
    lineWidth: style.lineWidth,
    labelSize: style.labelSize,
    price: geometry,
    anchorSec: obj.anchorTime ? toSec(obj.anchorTime) : null,
    startSec: objectStartSec(obj),
    endSec: obj.invalidateTime ? toSec(obj.invalidateTime) : null,
    display,
    ...(pointOnly ? { pointOnly } : {}),
    ...(extendRight ? { extendRight } : {}),
    ...(extendBars !== undefined ? { extendBars } : {}),
    ...(labelAlign ? { labelAlign } : {}),
    ...(labelPos ? { labelPos } : {}),
    ...(borderless ? { borderless } : {}),
    ...(hideLabel ? { hideLabel } : {}),
  };
}

/**
 * 对象的首次可见秒数：仅当脚本声明的 firstVisibleTime 存在且严格晚于锚点时生效，
 * 否则返回 null（从锚点起画）。无锚点的对象按 null 处理（绘制端会丢弃无锚对象）。
 */
export function objectStartSec(obj: ChartStudyObjectState): number | null {
  if (!obj.firstVisibleTime) return null;
  const anchorSec = obj.anchorTime ? toSec(obj.anchorTime) : null;
  if (anchorSec == null) return null;
  const firstVisibleSec = toSec(obj.firstVisibleTime);
  return firstVisibleSec > anchorSec ? firstVisibleSec : null;
}

/**
 * 对象横跨可视区的裁剪判定（纯函数，便于单测）：
 * 起点超出画布右边界、或失效点横坐标已在可视区左侧之外 → 整个对象不可见。
 */
export function objectOutsideViewport(startX: number, endX: number | null, canvasWidth: number): boolean {
  if (startX > canvasWidth) return true;
  if (endX != null && endX < 0) return true;
  return false;
}

/** Canvas 2D 线型虚线数组映射：solid → []，dashed → [5, 4]，dotted → [2, 2]。 */
export function lineDashPattern(lineStyle: 'solid' | 'dashed' | 'dotted' | undefined): number[] {
  if (lineStyle === 'solid') return [];
  if (lineStyle === 'dotted') return [2, 2];
  return [5, 4];
}

/** Lightweight Charts LineStyle 枚举数值映射：Solid=0, Dotted=1, Dashed=2。 */
export function toChartLineStyleCode(lineStyle: 'solid' | 'dashed' | 'dotted' | undefined): 0 | 1 | 2 {
  if (lineStyle === 'dotted') return 1;
  if (lineStyle === 'dashed') return 2;
  return 0;
}

export type ObjectHorizontalSpan = {
  x1: number;
  x2: number;
  pointOnly: boolean;
};

/**
 * 对象水平几何计算（纯函数）：
 * - 单点对象（pointOnly）：只算 x1，不延伸；
 * - 长跨度左侧裁剪：startTime < firstTime 且尚未在 firstTime 前失效 → x1 钳制到 0；
 * - extendRight 水平线：右端延伸至 lastX + max(56, barSpacing * 12)；
 * - extendRight 活跃区间（订单块）：对齐 TV box(..., extend = extend.right)，向右延伸至画布右缘；
 * - extendBars 活跃区间（FVG）：在右端基础上再向右延伸 extendBars * barSpacing。
 */
export function resolveObjectHorizontalSpan(
  obj: Pick<
    ChartStudyObjectView,
    'anchorSec' | 'startSec' | 'endSec' | 'pointOnly' | 'extendRight' | 'extendBars' | 'price'
  >,
  ctx: {
    firstTime: number;
    lastTime: number;
    barSpacing: number;
    canvasWidth: number;
    timeToX: (sec: number) => number | null;
  },
): ObjectHorizontalSpan | null {
  if (obj.anchorSec == null) return null;
  if (obj.startSec != null && obj.endSec != null && obj.startSec > obj.endSec) return null;
  const startTime = obj.startSec ?? obj.anchorSec;

  if (obj.pointOnly) {
    const x1 = ctx.timeToX(startTime);
    if (x1 == null) return null;
    if (x1 < -40 || x1 > ctx.canvasWidth + 40) return null;
    return { x1, x2: x1, pointOnly: true };
  }

  let x1 = ctx.timeToX(startTime);
  if (x1 == null) {
    if (startTime < ctx.firstTime && (obj.endSec == null || obj.endSec >= ctx.firstTime)) {
      x1 = 0;
    } else {
      return null;
    }
  }

  const rightTime = obj.endSec != null ? obj.endSec : ctx.lastTime;
  const x2raw = ctx.timeToX(rightTime);
  if (objectOutsideViewport(x1, obj.endSec != null ? (x2raw ?? null) : null, ctx.canvasWidth)) {
    return null;
  }

  const isBand = 'top' in obj.price;
  const barSpacing = Number.isFinite(ctx.barSpacing) && ctx.barSpacing > 0 ? ctx.barSpacing : 6;
  let x2: number;
  if (!isBand && obj.extendRight && obj.endSec == null) {
    const lastX = ctx.timeToX(ctx.lastTime);
    const extended = lastX != null ? lastX + Math.max(56, barSpacing * 12) : null;
    const maxRight = Math.max(x1 + 1, ctx.canvasWidth - 4);
    x2 = Math.min(maxRight, Math.max(x1 + 3, extended ?? x1 + 48));
  } else if (isBand && obj.extendRight && obj.endSec == null) {
    // 对齐 TV box(..., extend = extend.right)：活跃订单块向右延伸至画布右缘（贴近价格轴）
    x2 = Math.max(x1 + 3, ctx.canvasWidth);
  } else if (isBand && obj.extendBars != null && obj.extendBars > 0 && obj.endSec == null) {
    const baseRight = x2raw ?? x1;
    x2 = Math.max(x1 + 3, baseRight + obj.extendBars * barSpacing);
  } else {
    x2 = Math.max(x1 + 3, x2raw ?? x1 + 48);
  }

  if (x2 < 0) return null;
  return { x1, x2, pointOnly: false };
}

export type PriceRange = { from: number; to: number };

/**
 * 垂直拖拽价格区间平移（2D 自由拖动）：
 * 鼠标向下拖（dy > 0）→ 图表内容随手下移 → 可见价格区间上移（+deltaPrice）。
 */
export function shiftPriceRangeByDrag(
  startRange: PriceRange,
  dy: number,
  plotHeight: number,
): PriceRange {
  if (!Number.isFinite(dy) || !Number.isFinite(plotHeight) || plotHeight <= 0) {
    return startRange;
  }
  const span = startRange.to - startRange.from;
  if (!Number.isFinite(span) || span <= 0) return startRange;
  const deltaPrice = (dy / plotHeight) * span;
  return {
    from: startRange.from + deltaPrice,
    to: startRange.to + deltaPrice,
  };
}

/** 命中判定：落点是否位于主图绘制区（排除右侧价格轴与底部时间轴）。 */
export function isInsideMainPlotArea(
  x: number,
  y: number,
  width: number,
  height: number,
  priceScaleWidth = 64,
  timeScaleHeight = 28,
): boolean {
  return x >= 0 && y >= 0 && x < width - priceScaleWidth && y < height - timeScaleHeight;
}

export type ChartSizeMode = 'standard' | 'large';

export const CHART_DEFAULT_HEIGHT = 520;
export const CHART_MOBILE_HEIGHT = 340;
export const CHART_LARGE_HEIGHT = 740;
export const CHART_SUB_HEIGHT = 180;
export const CHART_MIN_HEIGHT = 360;
export const CHART_MAX_HEIGHT = 960;

/** 拖拽调高钳制（360px ~ 960px）。 */
export function clampChartHeight(height: number): number {
  if (!Number.isFinite(height)) return CHART_DEFAULT_HEIGHT;
  return Math.max(CHART_MIN_HEIGHT, Math.min(CHART_MAX_HEIGHT, Math.round(height)));
}

/** 非全屏主图高度计算：手工拖拽高度优先，其次标准/放大模式与移动端适配。 */
export function resolveNormalChartHeight(args: {
  sizeMode: ChartSizeMode;
  customHeight: number | null;
  viewportWidth: number;
}): number {
  if (args.customHeight != null) return clampChartHeight(args.customHeight);
  if (args.sizeMode === 'large') return CHART_LARGE_HEIGHT;
  return args.viewportWidth < 760 ? CHART_MOBILE_HEIGHT : CHART_DEFAULT_HEIGHT;
}

/**
 * 全屏模式主副图高度分配：
 * - 无副图：主图占满可用高度（最小 240px）；
 * - 有副图：主图约 74%、副图约 26%（副图保底 130px，主图保底 240px）。
 */
export function computeFullscreenPaneHeights(
  availableHeight: number,
  hasSub: boolean,
  gapPx = 12,
): { mainHeight: number; subHeight: number } {
  const safeAvail = Math.max(240, Math.floor(availableHeight));
  if (!hasSub) {
    return { mainHeight: safeAvail, subHeight: CHART_SUB_HEIGHT };
  }
  const usable = Math.max(240, safeAvail - gapPx);
  const minSub = 130;
  const minMain = 240;
  if (usable <= minMain + minSub) {
    const subHeight = Math.max(100, Math.floor(usable * 0.3));
    return { mainHeight: Math.max(140, usable - subHeight), subHeight };
  }
  const subHeight = Math.max(minSub, Math.round(usable * 0.26));
  const mainHeight = Math.max(minMain, usable - subHeight);
  return { mainHeight, subHeight: Math.max(minSub, usable - mainHeight) };
}

/** 基础指标动态图例/标题文案（如 MA(7/25/99)、BOLL(20, 2)、MACD(12, 26, 9)）。 */
export function formatBasicIndicatorTitle(
  key: BasicIndicatorKey,
  config?: BasicIndicatorConfig,
): string {
  const p = config?.params;
  switch (key) {
    case 'MA':
      return `MA(${p?.fast ?? 5}/${p?.mid ?? 10}/${p?.slow ?? 20})`;
    case 'EMA':
      return `EMA(${p?.fast ?? 5}/${p?.mid ?? 10}/${p?.slow ?? 20})`;
    case 'BOLL':
      return `BOLL(${p?.period ?? 20}, ${p?.mult ?? 2})`;
    case 'MACD':
      return `MACD(${p?.fast ?? 12}, ${p?.slow ?? 26}, ${p?.signal ?? 9})`;
    case 'KDJ':
      return `KDJ(${p?.period ?? 9}, ${p?.kSmooth ?? 3}, ${p?.dSmooth ?? 3})`;
    case 'RSI':
      return `RSI(${p?.period ?? 14})`;
  }
}

/**
 * 是否盘中周期（5m/15m/1h/4h…）：按最近几根 K 线的间隔判断，
 * 小于 20 小时视为盘中（时间轴显示 HH:mm），日线及以上只显示日期。
 * 时间轴的 timeVisible 必须跟着它走，否则盘中周期只会重复同一天的日期。
 */
export function isIntradayCandles(sorted: ReadonlyArray<{ openTime: string }>): boolean {
  if (sorted.length < 2) return false;
  const gaps: number[] = [];
  for (let i = sorted.length - 1; i > 0 && gaps.length < 5; i--) {
    const gap = toSec(sorted[i].openTime) - toSec(sorted[i - 1].openTime);
    if (gap > 0) gaps.push(gap);
  }
  if (gaps.length === 0) return false;
  gaps.sort((a, b) => a - b);
  return gaps[Math.floor(gaps.length / 2)] < 20 * 3600;
}

export const CHART_INITIAL_VISIBLE_BARS = 160;
export const CHART_DEFAULT_RIGHT_OFFSET = 16;
/** 图表顶部 OHLC + 右上控制按钮的避让高度（px）。 */
export const CHART_LABEL_TOP_SAFE_Y = 46;

/** 对象标签字号：tiny / small / normal → 像素（与 TV 的 tiny/small/normal 对齐）。 */
export function labelFontPx(size: 'tiny' | 'small' | 'normal' | undefined): number {
  if (size === 'tiny') return 8;
  if (size === 'normal') return 11;
  return 9;
}

/**
 * 首次加载或复位视图时的初始逻辑视口（类 TradingView 体验）：
 * - K 线超过 visibleBars（默认 160）根时，展示最新 visibleBars 根 + 右侧 rightOffset 根空白；
 * - 不足或等于 visibleBars 根时返回 null，交由调用方 fitContent()。
 */
export function computeInitialLogicalRange(
  barCount: number,
  visibleBars = CHART_INITIAL_VISIBLE_BARS,
  rightOffset = CHART_DEFAULT_RIGHT_OFFSET,
): { from: number; to: number } | null {
  if (!Number.isFinite(barCount) || barCount <= 0) return null;
  if (barCount <= visibleBars) return null;
  return {
    from: barCount - visibleBars,
    to: barCount - 1 + rightOffset,
  };
}

/**
 * 前插历史 K 线后的逻辑范围平移（带越界保护）：
 * 正常情况下整体右移 `prepended` 根以保持画面不动；若平移后左边界落到序列末段之外
 * （只剩不足 5 根可见 K 线），自动回退到清晰初始视口，避免首屏只露 1–2 根 K 线。
 */
export function computePrependedLogicalRange(
  prevRange: { from: number; to: number },
  prepended: number,
  totalBars: number,
  visibleBars = CHART_INITIAL_VISIBLE_BARS,
  rightOffset = CHART_DEFAULT_RIGHT_OFFSET,
): { from: number; to: number } {
  const shifted = {
    from: prevRange.from + prepended,
    to: prevRange.to + prepended,
  };
  if (totalBars > 0 && shifted.from >= totalBars - 5) {
    return (
      computeInitialLogicalRange(totalBars, visibleBars, rightOffset) ?? {
        from: 0,
        to: totalBars - 1 + rightOffset,
      }
    );
  }
  return shifted;
}

export type ObjectLabelPlacementInput = {
  x2: number;
  lineY: number;
  preferredX: number;
  preferredY: number;
  textWidth: number;
  canvasWidth: number;
  preferredAlign: 'left' | 'center' | 'right';
  preferredBaseline: 'top' | 'middle' | 'bottom';
  fontPx?: number;
  leftMargin?: number;
  rightMargin?: number;
  topSafeY?: number;
};

export type ObjectLabelPlacement = {
  x: number;
  y: number;
  textAlign: 'left' | 'center' | 'right';
  textBaseline: 'top' | 'middle' | 'bottom';
};

/**
 * SMC / 研究对象标签绘制定位（防价格轴右端裁切 + 防顶部 OHLC/按钮区碰撞）：
 * - 右侧空间不足的 left 对齐标签（如 MTF PDH/PWH/PMH、Equilibrium、band rightMiddle）：
 *   自动翻转为 right 对齐紧贴画布右缘内侧、画在水平线上方，绝不被价格轴截断；
 * - right / center 对齐标签也夹紧在 [leftMargin, canvasWidth - rightMargin] 内；
 * - 任何标签若最终 y 落入顶部保留区（y < topSafeY），翻转 textBaseline='top' 并下移至
 *   max(topSafeY, lineY + 4)，避开顶部 OHLC 栏与右上「右侧留白」等按钮。
 */
export function resolveObjectLabelPlacement(
  input: ObjectLabelPlacementInput,
): ObjectLabelPlacement {
  const leftMargin = input.leftMargin ?? 4;
  const rightMargin = input.rightMargin ?? 6;
  const topSafeY = input.topSafeY ?? CHART_LABEL_TOP_SAFE_Y;
  const fontPx = input.fontPx ?? 10;
  const textWidth = Math.max(0, Number.isFinite(input.textWidth) ? input.textWidth : 0);
  const maxRight = Math.max(leftMargin + 1, input.canvasWidth - rightMargin);

  let textAlign: 'left' | 'center' | 'right' = input.preferredAlign;
  let textBaseline: 'top' | 'middle' | 'bottom' = input.preferredBaseline;
  let x = input.preferredX;
  let y = input.preferredY;

  if (textAlign === 'left') {
    if (x + textWidth > maxRight) {
      textAlign = 'right';
      x = Math.max(Math.min(maxRight, leftMargin + textWidth), Math.min(input.x2, maxRight));
      if (textBaseline === 'middle') {
        textBaseline = 'bottom';
        y = input.lineY - 3;
      }
    } else {
      x = Math.max(leftMargin, x);
    }
  } else if (textAlign === 'right') {
    x = Math.min(x, maxRight);
    if (x - textWidth < leftMargin) {
      x = Math.min(maxRight, leftMargin + textWidth);
    }
  } else {
    const half = textWidth / 2;
    if (maxRight - leftMargin <= textWidth) {
      x = (leftMargin + maxRight) / 2;
    } else {
      x = Math.max(leftMargin + half, Math.min(maxRight - half, x));
    }
  }

  // 顶部防重叠：标签进入 OHLC/按钮区（topSafeY）时**贴着自己的线**翻到线下方绘制，
  // 不能把它挪到一个固定 y——那会让标签与价格线脱开（拖拽/平移后尤其明显）。
  // 线已经离开画布上方时不翻：标签保持在线附近，交给画布裁剪，绝不留下无主文字。
  const lineY = input.lineY;
  const hitsTopSafe =
    textBaseline === 'bottom'
      ? y - fontPx < topSafeY || y < topSafeY
      : textBaseline === 'middle'
        ? y - fontPx / 2 < topSafeY || y < topSafeY
        : y < topSafeY;
  if (hitsTopSafe && lineY >= 0) {
    if (textBaseline !== 'top' || y < lineY) {
      textBaseline = 'top';
      y = lineY + 3;
    }
  }

  // 画布上边缘硬裁剪：只做「保住贴线关系」的最小位移，文字盒不得越过 y=0。
  // 价格线本身已经离开画布（lineY < 0）时不做任何回拉——否则又会出现无主标签。
  if (lineY >= 0) {
    const textTop =
      textBaseline === 'top' ? y : textBaseline === 'middle' ? y - fontPx / 2 : y - fontPx;
    if (textTop < 0) y += -textTop;
  }

  return { x, y, textAlign, textBaseline };
}

function defaultObjectColor(direction?: 'bullish' | 'bearish'): string {
  if (direction === 'bullish') return '#00B883';
  if (direction === 'bearish') return '#E84A54';
  return '#7a6ff0';
}
