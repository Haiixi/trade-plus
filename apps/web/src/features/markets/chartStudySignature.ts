import type {
  ChartLineDataPoint,
  ChartStudyFillView,
  ChartStudyObjectView,
  ChartStudySeriesView,
} from './chartStudyRender.ts';

/**
 * 研究层内容签名：决定「内容没变就不碰图元、不 setData」。
 *
 * 签名必须是全量且逐字段的，不能用会互相抵消的聚合量——第 2 轮评审的填充
 * 缺陷就是只把两侧取值之和计入缓存：两界从 (9,13) 内收到 (10,12) 时总和
 * 22 不变，签名不变，图元不重绘，旧几何留在屏幕上（评审 E4）。
 *
 * 数值按 IEEE-754 的 8 个字节入签名（不是四舍五入到 1e-6），既保留任意
 * 可分辨的差异，也避免 1e-6 以内的不同取值碰撞。
 */

/** FNV-1a 32 位；只求稳定、廉价，不用于安全。 */
const FNV_PRIME = 16777619;
const FNV_OFFSET = 0x811c9dc5;

const scratch = new DataView(new ArrayBuffer(8));

function hashNumber(h: number, value: number): number {
  scratch.setFloat64(0, value);
  let out = h;
  for (let i = 0; i < 8; i++) {
    out = Math.imul(out ^ scratch.getUint8(i), FNV_PRIME) >>> 0;
  }
  return out;
}

function hashString(h: number, value: string): number {
  let out = h;
  for (let i = 0; i < value.length; i++) {
    out = Math.imul(out ^ value.charCodeAt(i), FNV_PRIME) >>> 0;
  }
  return Math.imul(out ^ value.length, FNV_PRIME) >>> 0;
}

function hex(h: number): string {
  return (h >>> 0).toString(16);
}

/** 折线/柱序列数据签名：时间升序逐点，含空白点（缺值 vs 有值必须可区分）。 */
export function studyDataSig(data: ChartLineDataPoint[]): string {
  let h = FNV_OFFSET;
  for (let i = 0; i < data.length; i++) {
    const p = data[i];
    h = hashNumber(h, p.time);
    const value = 'value' in p && p.value != null ? p.value : NaN;
    h = hashNumber(h, Number.isFinite(value) ? value : NaN);
  }
  return `${data.length}:${hex(h)}`;
}

/** timeSec → segmentId 的签名（换段必须触发重绘，即使数值不变）。 */
export function segmentsSig(segments: Map<number, string>): string {
  let h = FNV_OFFSET;
  for (const [time, seg] of segments) {
    h = hashNumber(h, time);
    h = hashString(h, seg);
  }
  return `${segments.size}:${hex(h)}`;
}

/** 折线图层签名：显隐、颜色、线宽、逐点段号与数据全部参与。 */
export function lineContentSig(view: ChartStudySeriesView): string {
  return [
    view.display ? '1' : '0',
    view.color,
    String(view.width),
    segmentsSig(view.segments),
    studyDataSig(view.data),
  ].join('|');
}

/**
 * 对象层签名：对象 id、状态、价格几何、锚点/首次可见/右边界、颜色/透明度/线型/线宽/字号/显隐
 * 及 TradingView 视觉元数据（pointOnly/extendRight/extendBars/labelAlign/labelPos/borderless/hideLabel）全部计入。
 * 对象是低频数据（几十条），逐条哈希即可；状态从 active→mitigated 或任一视觉字段变化必须重绘。
 */
export function objectContentSig(objects: ChartStudyObjectView[]): string {
  let h = FNV_OFFSET;
  for (const obj of objects) {
    h = hashString(h, obj.id);
    h = hashString(h, obj.status);
    h = hashString(h, obj.color);
    h = hashString(h, obj.lineStyle);
    h = hashNumber(h, obj.lineWidth ?? 1);
    h = hashString(h, obj.labelSize ?? 'small');
    h = hashString(h, obj.label);
    h = hashNumber(h, obj.opacity);
    h = hashNumber(h, obj.display ? 1 : 0);
    h = hashNumber(h, obj.pointOnly ? 1 : 0);
    h = hashNumber(h, obj.extendRight ? 1 : 0);
    h = hashNumber(h, obj.extendBars ?? -1);
    h = hashString(h, obj.labelAlign ?? '');
    h = hashString(h, obj.labelPos ?? '');
    h = hashNumber(h, obj.borderless ? 1 : 0);
    h = hashNumber(h, obj.hideLabel ? 1 : 0);
    h = hashNumber(h, obj.anchorSec ?? -1);
    h = hashNumber(h, obj.startSec ?? -1);
    h = hashNumber(h, obj.endSec ?? -1);
    if ('top' in obj.price) {
      h = hashNumber(h, obj.price.top);
      h = hashNumber(h, obj.price.bottom);
    } else {
      h = hashNumber(h, obj.price.value);
    }
  }
  return `${objects.length}|${hex(h)}`;
}

/** 填充图层签名：显隐、颜色（含透明度）、逐 bar 两侧取值与所属 run。 */
export function fillContentSig(view: ChartStudyFillView, alphaColor: string): string {
  let h = FNV_OFFSET;
  for (const [time, bar] of view.bars) {
    h = hashNumber(h, time);
    h = hashNumber(h, bar.a);
    h = hashNumber(h, bar.b);
    h = hashString(h, view.segments.get(time) ?? '');
  }
  return [
    view.display ? '1' : '0',
    String(view.bars.size),
    alphaColor,
    hex(h),
  ].join('|');
}

/**
 * 逐 bar 着色签名（AC-09）：time 与颜色都进哈希。
 * 着色只在颜色变化时才需要重设蜡烛数据；用它做 effect 依赖，避免每帧 view 重建都全量 setData。
 */
export function candleColorsSig(colors: Map<number, string> | undefined): string {
  if (!colors || colors.size === 0) return '0|';
  let h = FNV_OFFSET;
  for (const [time, color] of colors) {
    h = hashNumber(h, time);
    h = hashString(h, color);
  }
  return `${colors.size}|${hex(h)}`;
}