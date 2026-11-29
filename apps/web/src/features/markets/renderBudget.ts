import type { ChartStudiesView } from './chartStudyRender.ts';

/**
 * 渲染预算分档（AC-03）。同屏对象数按「每根 bar 的图层元素」计：
 * 可见线的有效点 + 填充覆盖的 bar + 事件标记。它是绘制成本的可测代理，
 * 与设计文档的 L0/L1/L2 阈值（200 / 900）对齐。
 *
 * 全局档位（按 total 分档）只管事件标记与序列间填充：
 * - L0（≤200）：全量绘制，交互中也不降级。
 * - L1（201–900）：交互中隐藏事件标记、序列填充留白，交互结束恢复。
 * - L2（≥901）：常态即隐藏事件标记、不画序列填充（只保留线条，level 水平线照画），
 *   并显示提示条；提示条可关闭整个研究图层。
 *
 * 对象图层（SMC/分析对象的标签与 band 色带填充）按对象自身数量
 * （countObjects().objects）单独分档，同一套 resolveRenderPolicy、同一套阈值，
 * 不随事件标记等全局总数连带降级。
 */

export type RenderTier = 'L0' | 'L1' | 'L2';

export const L0_MAX_OBJECTS = 200;
export const L1_MAX_OBJECTS = 900;
/** 交互结束后恢复的等待时间：太短会在惯性滚动中反复重绘，太长会让用户觉得卡。 */
export const INTERACTION_SETTLE_MS = 140;

export type RenderPolicy = {
  tier: RenderTier;
  /** 是否画事件标记。对象标签不随此开关：对象图层按对象自身数量单独分档。 */
  showLabels: boolean;
  /** 是否画序列间填充。band 色带填充随对象图层自身分档，不随此开关。 */
  showFills: boolean;
  /** 是否显示预算提示条。 */
  showHint: boolean;
};

export type ChartStudiesObjectCounts = {
  markers: number;
  lineSegments: number;
  fillRuns: number;
  /** SMC/分析对象（AC-08）个数。 */
  objects: number;
  total: number;
};

export function tierFor(objects: number): RenderTier {
  if (objects <= L0_MAX_OBJECTS) return 'L0';
  if (objects <= L1_MAX_OBJECTS) return 'L1';
  return 'L2';
}

function distinctSegments(segments: Map<number, string>): number {
  if (segments.size === 0) return 0;
  const seen = new Set<string>();
  for (const seg of segments.values()) seen.add(seg);
  return seen.size;
}

/**
 * 统计视图里的同屏**绘制对象**：事件标记（带文字，最贵）+ 折线段数 + 填充块数。
 * 不按逐 bar 的数据格计——可见窗口内的图元本来就被裁剪，格数是有限且便宜的；
 * 设计文档的 200/900 阈值针对的是标记、矩形、标签、线段这类离散对象。
 */
export function countObjects(view: ChartStudiesView | null | undefined): ChartStudiesObjectCounts {
  if (!view) return { markers: 0, lineSegments: 0, fillRuns: 0, objects: 0, total: 0 };
  let lineSegments = 0;
  for (const s of view.series) lineSegments += Math.max(1, distinctSegments(s.segments));
  let fillRuns = 0;
  for (const f of view.fills) {
    if (f.display) fillRuns += distinctSegments(f.segments);
  }
  // SMC/分析对象（AC-08）：每个可见对象计一个绘制对象，参与同一套预算分档
  let objects = 0;
  for (const obj of view.objects ?? []) {
    if (obj.display) objects += 1;
  }
  const markers = view.markers.length;
  return {
    markers,
    lineSegments,
    fillRuns,
    objects,
    total: markers + lineSegments + fillRuns + objects,
  };
}

/**
 * 分档 → 绘制策略。交互中（滚轮/拖拽未结束）只降级 L1/L2；L0 永远全量，
 * 避免小图在拖动时闪一下标记。
 */
export function resolveRenderPolicy(objects: number, interacting: boolean): RenderPolicy {
  const tier = tierFor(objects);
  if (tier === 'L0') {
    return { tier, showLabels: true, showFills: true, showHint: false };
  }
  if (tier === 'L1') {
    return interacting
      ? { tier, showLabels: false, showFills: false, showHint: false }
      : { tier, showLabels: true, showFills: true, showHint: false };
  }
  // L2：事件标记与序列填充常态关闭，只保留线条骨架；提示条常驻。
  // 对象图层的标签/色带填充由调用方按对象自身数量另行分档，不由此开关决定。
  return { tier, showLabels: false, showFills: false, showHint: true };
}
