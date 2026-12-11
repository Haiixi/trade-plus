import type { UTCTimestamp } from 'lightweight-charts';
import type { ChartStudyEvent } from './chartStudiesApi';
import type {
  ChartRenderMarker,
  ChartStudiesView,
  ChartStudyObjectView,
} from './chartStudyRender';
import type { ChartSignal } from './signalsApi';
import type { ZoneView } from './zonesApi';

/**
 * 后端区域 / 信号 → 图表视图（B36/B37）。
 *
 * 图表优先使用后端 zones 与 signals：区域画成 band 对象，信号画成箭头并写入
 * `eventsByTime`，复用现有「悬停 K 线 → 图表 legend」通道展示 thesis。
 * 本地研究层仍可通过 `buildChartStudiesView` 提供预览对象，两者按 id 去重后合并。
 */

export const BACKEND_ZONE_INSTANCE = 'backend-zones';
export const BACKEND_SIGNAL_INSTANCE = 'backend-signals';

const BULL_COLOR = '#26a69a';
const BEAR_COLOR = '#ef5350';
const MUTED_COLOR = '#9aa0aa';

function toSec(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? Math.floor(ms / 1000) : null;
}

function finitePrice(value: string | number | null | undefined): number | null {
  if (value == null || value === '') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/** 区域失效价：需求区（BULL）跌破下沿、供给区（BEAR）涨破上沿。 */
export function zoneInvalidationPrice(zone: Pick<ZoneView, 'direction' | 'top' | 'bottom'>): number | null {
  const top = finitePrice(zone.top);
  const bottom = finitePrice(zone.bottom);
  if (top == null || bottom == null) return null;
  return zone.direction === 'BEAR' ? top : bottom;
}

/** 区域剩余有效期（毫秒）；无 expiresAt 或已过期返回 null / 0。 */
export function zoneRemainingMs(
  zone: Pick<ZoneView, 'expiresAt'>,
  nowMs: number = Date.now(),
): number | null {
  const expires = toSec(zone.expiresAt);
  if (expires == null) return null;
  return Math.max(0, expires * 1000 - nowMs);
}

export function formatCountdown(ms: number | null): string {
  if (ms == null) return '—';
  if (ms <= 0) return '00:00:00';
  const total = Math.floor(ms / 1000);
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  const hh = String(hours).padStart(2, '0');
  const mm = String(minutes).padStart(2, '0');
  const ss = String(seconds).padStart(2, '0');
  return days > 0 ? `${days}d ${hh}:${mm}:${ss}` : `${hh}:${mm}:${ss}`;
}

function zoneColor(zone: ZoneView): string {
  if (zone.status === 'INVALIDATED' || zone.status === 'EXPIRED') return MUTED_COLOR;
  if (zone.status === 'MITIGATED') return MUTED_COLOR;
  return zone.direction === 'BEAR' ? BEAR_COLOR : BULL_COLOR;
}

function zoneLabel(zone: ZoneView): string {
  const type = zone.zoneType.replace(/_/g, ' ');
  const arrow = zone.direction === 'BEAR' ? '↓' : '↑';
  return `${arrow} ${type} · ${zone.status}`;
}

/** 单个后端区域 → 图表 band 对象。价格几何非法时返回 null。 */
export function zoneToObject(zone: ZoneView): ChartStudyObjectView | null {
  const top = finitePrice(zone.top);
  const bottom = finitePrice(zone.bottom);
  if (top == null || bottom == null || top < bottom) return null;
  const anchorSec = toSec(zone.anchorTime);
  const confirmedSec = toSec(zone.confirmedAt);
  const endSec = toSec(zone.invalidatedAt) ?? toSec(zone.expiresAt);
  const active = zone.status === 'ACTIVE' || zone.status === 'PROVISIONAL';
  return {
    instanceId: BACKEND_ZONE_INSTANCE,
    id: `zone:${zone.publicId}`,
    type: zone.zoneType || 'zone',
    direction: zone.direction === 'BEAR' ? 'bearish' : 'bullish',
    label: zoneLabel(zone),
    status: zone.status,
    color: zoneColor(zone),
    opacity: active ? 0.1 : 0.06,
    lineStyle: active ? 'dashed' : 'dotted',
    lineWidth: 1,
    labelSize: 'small',
    price: { top, bottom },
    anchorSec,
    startSec: confirmedSec ?? anchorSec,
    endSec,
    display: true,
    labelPos: 'rightMiddle',
  };
}

export function zonesToObjects(zones: readonly ZoneView[]): ChartStudyObjectView[] {
  return zones
    .map(zoneToObject)
    .filter((item): item is ChartStudyObjectView => item != null);
}

/** 信号 thesis：优先 payload.thesis，其次 reason/note，最后空串。 */
export function signalThesis(signal: ChartSignal): string {
  const payload = signal.payload ?? {};
  const candidates = [payload.thesis, payload.reason, payload.note];
  for (const value of candidates) {
    if (typeof value === 'string' && value.trim() !== '') return value.trim();
  }
  return '';
}

export function signalKind(signal: ChartSignal): 'openLong' | 'openShort' {
  return signal.side === 'SELL' ? 'openShort' : 'openLong';
}

/** 后端信号 → 图表箭头。时间非法时返回 null。 */
export function signalToMarker(signal: ChartSignal): ChartRenderMarker | null {
  const sec = toSec(signal.barTime);
  if (sec == null) return null;
  const short = signal.side === 'SELL';
  return {
    time: sec as UTCTimestamp,
    position: short ? 'aboveBar' : 'belowBar',
    shape: short ? 'arrowDown' : 'arrowUp',
    color: short ? BEAR_COLOR : BULL_COLOR,
    textColor: short ? BEAR_COLOR : BULL_COLOR,
    text: short ? 'S' : 'B',
    size: 1,
    id: `backend-signal:${signal.id}`,
    kind: signalKind(signal),
  };
}

/** 后端信号 → 悬停事件；title 进入图表 legend 的 thesis 展示。 */
export function signalToEvent(signal: ChartSignal): ChartStudyEvent | null {
  const anchorSec = toSec(signal.barTime);
  if (anchorSec == null) return null;
  return {
    id: `backend-signal:${signal.id}`,
    kind: signalKind(signal),
    order: 0,
    anchorTime: signal.barTime,
    observedAt: signal.createdAt ?? null,
    confirmedAt: signal.createdAt ?? signal.barTime,
    state: 'confirmed',
    marker: null,
    title: signalThesis(signal) || null,
  };
}

export function emptyStudiesView(): ChartStudiesView {
  return {
    series: [],
    fills: [],
    markers: [],
    eventsByTime: new Map(),
    objects: [],
    candleColors: new Map(),
    candleColorsSig: '',
    preview: null,
  };
}

function compareEvents(a: ChartStudyEvent, b: ChartStudyEvent): number {
  return a.order - b.order || a.id.localeCompare(b.id);
}

/**
 * 将后端区域/信号合并进现有图表研究视图。`base` 为 null 时创建空视图，
 * 保证没有任何本地脚本时也能看到后端 zones 与 signal 箭头。
 */
export function mergeBackendOverlays(
  base: ChartStudiesView | null,
  zones: readonly ZoneView[],
  signals: readonly ChartSignal[],
): ChartStudiesView {
  const view = base ?? emptyStudiesView();
  const objects = view.objects.slice();
  const objectIds = new Set(objects.map((item) => `${item.instanceId}:${item.id}`));
  for (const item of zonesToObjects(zones)) {
    const key = `${item.instanceId}:${item.id}`;
    if (objectIds.has(key)) continue;
    objectIds.add(key);
    objects.push(item);
  }
  const bandRank = (o: ChartStudyObjectView) => ('top' in o.price ? 0 : 1);
  objects.sort((a, b) => bandRank(a) - bandRank(b) || (a.anchorSec ?? 0) - (b.anchorSec ?? 0));

  const markers = view.markers.slice();
  const markerIds = new Set(markers.map((m) => m.id));
  for (const signal of signals) {
    const marker = signalToMarker(signal);
    if (!marker || markerIds.has(marker.id)) continue;
    markerIds.add(marker.id);
    markers.push(marker);
  }
  markers.sort((a, b) => Number(a.time) - Number(b.time) || a.id.localeCompare(b.id));

  const eventsByTime = new Map<number, ChartStudyEvent[]>();
  for (const [ts, events] of view.eventsByTime) {
    eventsByTime.set(ts, events.slice());
  }
  const eventIds = new Set<string>();
  for (const events of eventsByTime.values()) {
    for (const ev of events) eventIds.add(ev.id);
  }
  for (const signal of signals) {
    const ev = signalToEvent(signal);
    if (!ev || eventIds.has(ev.id)) continue;
    eventIds.add(ev.id);
    const ts = toSec(ev.anchorTime);
    if (ts == null) continue;
    const list = eventsByTime.get(ts);
    if (list) list.push(ev);
    else eventsByTime.set(ts, [ev]);
  }
  for (const events of eventsByTime.values()) events.sort(compareEvents);

  return { ...view, objects, markers, eventsByTime };
}
