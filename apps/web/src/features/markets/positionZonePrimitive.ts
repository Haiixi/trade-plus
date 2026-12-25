import {
  LineStyle,
  type IChartApi,
  type IPriceLine,
  type IPrimitivePaneRenderer,
  type IPrimitivePaneView,
  type ISeriesApi,
  type ISeriesPrimitive,
  type UTCTimestamp,
} from 'lightweight-charts';
import { chartPalette as P } from './chartTheme';
import {
  CHART_LABEL_TOP_SAFE_Y,
  labelFontPx,
  resolveObjectLabelPlacement,
} from './chartStudyRender';
import {
  clampDragPrice,
  pickZoneLine,
  zoneGeometry,
  type PositionZoneOverlay,
  type ZoneDragField,
} from './positionZone.ts';

/**
 * 「策略仓位」区图元（需求 §15.2 P0 + P2）：入场实线（带价格轴标签）+ 止损/止盈半透明
 * 矩形（虚线边界）+ 区域标签 + 右缘 R:R。几何全部来自 positionZone.zoneGeometry
 * 纯函数；颜色默认取图表主题的 up / down，可经 positionZone.colors 注入（P1 预留）。
 * 与 studies.objects 分离：渲染预算降级只影响研究图层，不隐藏仓位区。
 *
 * P2：`ghost` 叠加层（其它策略的本地推导区）弱化绘制、左上标签、不可拖；
 * 活动区三条水平线可拖拽（host 注入图表容器，attached() 注册监听，detached() 解绑；
 * lightweight-charts 5.2.0 的 attached 参数不含容器元素，因此容器由调用方传入）。
 */

export type PositionZonePrimitiveState = {
  model: PositionZoneOverlay['model'] | null;
  /** 信号锚点 K 线时间（秒）；null → 从最后一根 K 线起画。 */
  anchorSec: number | null;
  colors: PositionZoneOverlay['colors'] | null;
  /** 只读叠加层（其它策略区）：弱化样式、不可拖、左上标签。 */
  ghost?: boolean;
  /** 叠加层左上标签（「策略显示名 · 做多 / 做空」）。 */
  label?: string;
  /** 拖拽回调（不传 = 不可拖；叠加层图元不传）。 */
  onDrag?: (field: ZoneDragField, price: number) => void;
  onDragEnd?: (field: ZoneDragField, price: number) => void;
};

/** #RRGGBB → rgba(...,alpha)；无法解析时原样返回（与 CandleChart.withAlpha 同式）。 */
function withAlpha(hex: string, alpha: number): string {
  const m = /^#([0-9a-fA-F]{6})$/.exec(hex);
  if (!m) return hex;
  const v = parseInt(m[1], 16);
  return `rgba(${(v >> 16) & 255},${(v >> 8) & 255},${v & 255},${alpha})`;
}

const ZONE_FILL_ALPHA = 0.13;
const ZONE_BORDER_ALPHA = 0.65;
/** ghost 叠加层的弱化透明度（可区分于活动区）。 */
const GHOST_FILL_ALPHA = 0.07;
const GHOST_BORDER_ALPHA = 0.4;
/** 标签底衬：图表背景色半透明垫底，避免文字压在 K 线/网格上不可读。 */
const ZONE_LABEL_PLATE_ALPHA = 0.85;
/** 底衬四周内边距（px）。 */
const ZONE_LABEL_PAD = 3;
/** 标签字号与图表对象标签一致（normal = 11px，共用 labelFontPx）。 */
const ZONE_FONT_PX = labelFontPx('normal');
/** 虚线边界样式（与研究对象 band 的 dashed 一致）。 */
const ZONE_DASH: number[] = [5, 4];
/** 拖拽命中容差（CSS px）。 */
const DRAG_HIT_TOLERANCE = 6;

/** 图元返回值：ISeriesPrimitive 之外追加 requestRepaint（attached 参数里的 requestUpdate）。 */
export type PositionZonePrimitive = ISeriesPrimitive & { requestRepaint: () => void };

export function makePositionZonePrimitive(
  chart: IChartApi,
  candleSeries: ISeriesApi<'Candlestick'>,
  state: { current: PositionZonePrimitiveState },
  /** 图表容器（坐标换算与事件监听挂载点）；缺省 = 不可拖。 */
  host?: HTMLElement | null,
): PositionZonePrimitive {
  let requestUpdate: (() => void) | null = null;
  // 入场价格线（价格轴标签）：模型入场价变化时替换，卸载时移除
  let appliedPriceLine: { entry: number; line: IPriceLine } | null = null;

  const removePriceLine = () => {
    if (!appliedPriceLine) return;
    try {
      candleSeries.removePriceLine(appliedPriceLine.line);
    } catch {
      /* disposed */
    }
    appliedPriceLine = null;
  };

  const syncPriceLine = (entry: number) => {
    if (appliedPriceLine && appliedPriceLine.entry === entry) return;
    removePriceLine();
    try {
      appliedPriceLine = {
        entry,
        line: candleSeries.createPriceLine({
          price: entry,
          color: state.current.colors?.entry ?? P.text,
          lineWidth: 1,
          lineStyle: LineStyle.Solid,
          axisLabelVisible: true,
          title: '',
        }),
      };
    } catch {
      appliedPriceLine = null;
    }
  };

  // ---- P2 拖拽：字段 + 指针偏移 + 拖动中的价格（图元内部实时重画） ----
  let drag: { field: ZoneDragField; offsetY: number } | null = null;
  let dragPrice: number | null = null;
  let dragTempLine: IPriceLine | null = null;
  let detachDragListeners: (() => void) | null = null;

  /** 与 draw 相同的横向起点（信号锚点 K 线；滚出左缘贴 0）。 */
  const resolveXStart = (): { xStart: number; xEnd: number } | null => {
    const timeScale = chart.timeScale();
    const data = candleSeries.data();
    if (data.length === 0) return null;
    const firstTime = data[0].time as number;
    const lastTime = data[data.length - 1].time as number;
    const canvasWidth = timeScale.width();
    const { anchorSec } = state.current;
    let xStart: number | null = null;
    if (anchorSec != null) {
      const xAnchor = timeScale.timeToCoordinate(anchorSec as UTCTimestamp);
      if (xAnchor != null) xStart = xAnchor;
      else if (anchorSec < firstTime) xStart = 0;
    }
    if (xStart == null) {
      const xLast = timeScale.timeToCoordinate(lastTime as UTCTimestamp);
      xStart = xLast ?? canvasWidth;
    }
    return { xStart, xEnd: canvasWidth };
  };

  /** 命中检测：指针（pane 内坐标）距哪条水平线最近且在容差内、横向在区域范围内。 */
  const hitTest = (clientX: number, clientY: number): ZoneDragField | null => {
    const s = state.current;
    if (!host || !s.model || s.ghost || !s.onDrag) return null;
    const rect = host.getBoundingClientRect();
    const span = resolveXStart();
    if (!span) return null;
    const px = clientX - rect.left;
    if (px < span.xStart - DRAG_HIT_TOLERANCE || px > span.xEnd) return null;
    const py = clientY - rect.top;
    const lines: Array<{ field: ZoneDragField; y: number }> = [];
    for (const field of ['entry', 'stop', 'target'] as const) {
      const y = candleSeries.priceToCoordinate(s.model[field]);
      if (y != null) lines.push({ field, y });
    }
    return pickZoneLine(lines, py, DRAG_HIT_TOLERANCE);
  };

  const setCursor = (cursor: string) => {
    if (host && host.style.cursor !== cursor) host.style.cursor = cursor;
  };

  const onPointerDown = (e: PointerEvent) => {
    if (!(e.target instanceof HTMLCanvasElement)) return;
    const s = state.current;
    if (!s.model || !s.onDrag || drag) return;
    const field = hitTest(e.clientX, e.clientY);
    if (!field) return;
    // 不让图表把这次按下当作横向平移的起点
    e.preventDefault();
    e.stopPropagation();
    e.stopImmediatePropagation();
    const rect = host!.getBoundingClientRect();
    const grabY = e.clientY - rect.top;
    const lineY = candleSeries.priceToCoordinate(s.model[field]);
    drag = { field, offsetY: grabY - (lineY ?? grabY) };
    dragPrice = s.model[field];
    // 浏览器兼容鼠标事件（mousedown/mousemove/mouseup）与 pointer 事件是独立派发的：
    // 只拦 pointerdown 的话，图表的横向平移与 PickerShell 的「点外关菜单」仍会被
    // 后续 mousedown 触发。拖动期间在 document capture 阶段统一吞掉鼠标事件，
    // pointerup / pointercancel 后移除拦截。
    const swallow = (ev: Event) => {
      ev.stopPropagation();
      ev.preventDefault();
    };
    document.addEventListener('mousedown', swallow, true);
    document.addEventListener('mousemove', swallow, true);
    document.addEventListener('mouseup', swallow, true);
    // 两个一次性监听互为兜底：任一触发时把另一个也摘掉，避免正常松手后
    // pointercancel 监听随拖动次数累积
    const stopSwallow = () => {
      window.removeEventListener('pointerup', stopSwallow);
      window.removeEventListener('pointercancel', stopSwallow);
      document.removeEventListener('mousedown', swallow, true);
      document.removeEventListener('mousemove', swallow, true);
      document.removeEventListener('mouseup', swallow, true);
    };
    window.addEventListener('pointerup', stopSwallow, { once: true });
    window.addEventListener('pointercancel', stopSwallow, { once: true });
    // 止损 / 止盈拖动期间临时建价格线显示当前价格标签，松手移除
    if (field !== 'entry') {
      const color = field === 'stop' ? s.colors?.down ?? P.down : s.colors?.up ?? P.up;
      try {
        dragTempLine = candleSeries.createPriceLine({
          price: dragPrice,
          color,
          lineWidth: 1,
          lineStyle: LineStyle.Dotted,
          axisLabelVisible: true,
          title: '',
        });
      } catch {
        dragTempLine = null;
      }
    } else {
      appliedPriceLine?.line.applyOptions({ price: dragPrice });
    }
    window.addEventListener('pointermove', onWindowPointerMove);
    window.addEventListener('pointerup', onWindowPointerUp);
    window.addEventListener('pointercancel', onWindowPointerUp);
  };

  const onWindowPointerMove = (e: PointerEvent) => {
    if (!drag || !host) return;
    const s = state.current;
    if (!s.model) return;
    const rect = host.getBoundingClientRect();
    const price = candleSeries.coordinateToPrice(e.clientY - rect.top - drag.offsetY);
    if (price == null) return;
    const clamped = clampDragPrice(drag.field, s.model.direction, s.model.entry, s.model.stop, s.model.target, price);
    if (clamped === dragPrice) return;
    dragPrice = clamped;
    // 拖动中的价格实时反映到价格轴标签
    if (drag.field === 'entry') appliedPriceLine?.line.applyOptions({ price: dragPrice });
    else dragTempLine?.applyOptions({ price: dragPrice });
    requestUpdate?.();
    s.onDrag?.(drag.field, dragPrice);
  };

  const onWindowPointerUp = () => {
    if (!drag) return;
    const field = drag.field;
    const price = dragPrice;
    if (dragTempLine) {
      try {
        candleSeries.removePriceLine(dragTempLine);
      } catch {
        /* disposed */
      }
      dragTempLine = null;
    }
    drag = null;
    dragPrice = null;
    requestUpdate?.();
    // 松手后轴标签回到模型值（外部 onDragEnd 会重新生成并同步模型）
    if (field === 'entry' && appliedPriceLine && state.current.model) {
      appliedPriceLine.line.applyOptions({ price: state.current.model.entry });
    }
    if (price != null) state.current.onDragEnd?.(field, price);
  };

  const onHostPointerMove = (e: PointerEvent) => {
    if (drag) return;
    const hoverField = e.target instanceof HTMLCanvasElement ? hitTest(e.clientX, e.clientY) : null;
    setCursor(hoverField ? 'ns-resize' : '');
  };

  const onHostPointerLeave = () => {
    if (!drag) setCursor('');
  };

  const renderer: IPrimitivePaneRenderer = {
    draw(target) {
      const { model, anchorSec } = state.current;
      if (!model) {
        removePriceLine();
        return;
      }
      const ghost = state.current.ghost === true;
      const colors = {
        up: state.current.colors?.up ?? P.up,
        down: state.current.colors?.down ?? P.down,
        entry: state.current.colors?.entry ?? P.text,
      };
      if (!ghost) syncPriceLine(model.entry);
      const timeScale = chart.timeScale();
      const data = candleSeries.data();
      if (data.length === 0) return;
      const canvasWidth = timeScale.width();
      const plotHeight = chart.paneSize().height;

      // 横向起点：信号锚点 K 线；滚出左缘时贴 0，锚点晚于最后一根时贴最后一根
      let xStart: number | null = null;
      if (anchorSec != null) {
        const xAnchor = timeScale.timeToCoordinate(anchorSec as UTCTimestamp);
        if (xAnchor != null) {
          xStart = xAnchor;
        } else if (anchorSec < firstTime(data)) {
          xStart = 0;
        }
      }
      if (xStart == null) {
        const xLast = timeScale.timeToCoordinate(lastTime(data) as UTCTimestamp);
        xStart = xLast ?? canvasWidth;
      }
      const xEnd = canvasWidth;

      // 拖动中的字段用拖动价格实时重画（模型不变，绘制前替换）
      const dragging = drag != null && dragPrice != null;
      const effectiveModel = dragging
        ? {
            ...model,
            entry: drag!.field === 'entry' ? dragPrice! : model.entry,
            stop: drag!.field === 'stop' ? dragPrice! : model.stop,
            target: drag!.field === 'target' ? dragPrice! : model.target,
          }
        : model;
      const geo = zoneGeometry(
        effectiveModel,
        (price) => candleSeries.priceToCoordinate(price),
        xStart,
        xEnd,
      );
      if (geo.entryY == null) return;
      const entryY = geo.entryY;

      target.useMediaCoordinateSpace(({ context: ctx }) => {
        const drawRect = (rect: { x: number; y: number; width: number; height: number }, color: string) => {
          ctx.fillStyle = withAlpha(color, ghost ? GHOST_FILL_ALPHA : ZONE_FILL_ALPHA);
          ctx.fillRect(rect.x, rect.y, rect.width, rect.height);
          ctx.strokeStyle = withAlpha(color, ghost ? GHOST_BORDER_ALPHA : ZONE_BORDER_ALPHA);
          ctx.lineWidth = 1;
          ctx.setLineDash(ZONE_DASH);
          ctx.strokeRect(rect.x + 0.5, rect.y + 0.5, rect.width - 1, rect.height - 1);
        };
        if (geo.stopRect) drawRect(geo.stopRect, colors.down);
        if (geo.targetRect) drawRect(geo.targetRect, colors.up);

        // 被拖的线加粗高亮
        const draggingLine = dragging && dragPrice != null ? drag!.field : null;
        // 入场实线（价格轴标签由 createPriceLine 提供；ghost 用虚线且无轴标签）
        ctx.strokeStyle = withAlpha(colors.entry, ghost ? GHOST_BORDER_ALPHA : 0.9);
        ctx.lineWidth = draggingLine === 'entry' ? 2 : 1;
        ctx.setLineDash(ghost ? ZONE_DASH : []);
        ctx.beginPath();
        ctx.moveTo(xStart, entryY + 0.5);
        ctx.lineTo(xEnd, entryY + 0.5);
        ctx.stroke();
        // 止损 / 止盈边界线在拖动中加粗（矩形边界之上再描一条实线更醒目）
        const strokeActiveLine = (y: number, color: string) => {
          ctx.strokeStyle = color;
          ctx.lineWidth = 2;
          ctx.setLineDash([]);
          ctx.beginPath();
          ctx.moveTo(xStart, y + 0.5);
          ctx.lineTo(xEnd, y + 0.5);
          ctx.stroke();
        };
        if (draggingLine === 'stop' && dragPrice != null) {
          const y = candleSeries.priceToCoordinate(dragPrice);
          if (y != null) strokeActiveLine(y, withAlpha(colors.down, 1));
        } else if (draggingLine === 'target' && dragPrice != null) {
          const y = candleSeries.priceToCoordinate(dragPrice);
          if (y != null) strokeActiveLine(y, withAlpha(colors.up, 1));
        }

        // 区域标签：先铺一层背景色底衬（K 线/网格不切过文字），再画不透明区域色文字
        const drawZoneLabel = (
          label: string,
          color: string,
          anchor: { x: number; y: number; baseline: 'top' | 'middle' | 'bottom' } | null,
          lineY: number,
          align: 'left' | 'right',
        ) => {
          if (!anchor) return;
          // 底缘防裁切：外侧锚点贴到画布底时翻到区块内侧（贴线），避免被时间轴截断
          let preferred = anchor;
          if (anchor.baseline === 'top' && anchor.y + ZONE_FONT_PX > plotHeight) {
            preferred = { x: anchor.x, y: anchor.y - 6, baseline: 'bottom' };
          }
          ctx.font = `${ZONE_FONT_PX}px sans-serif`;
          const textWidth = ctx.measureText(label).width;
          const placed = resolveObjectLabelPlacement({
            x2: xEnd,
            lineY,
            preferredX: preferred.x,
            preferredY: preferred.y,
            textWidth,
            canvasWidth,
            preferredAlign: align,
            preferredBaseline: preferred.baseline,
            fontPx: ZONE_FONT_PX,
            topSafeY: CHART_LABEL_TOP_SAFE_Y,
          });
          // 文字盒（随 align / baseline 折算）→ 外扩内边距铺底衬
          const boxLeft =
            placed.textAlign === 'left'
              ? placed.x
              : placed.textAlign === 'right'
                ? placed.x - textWidth
                : placed.x - textWidth / 2;
          const boxTop =
            placed.textBaseline === 'top'
              ? placed.y
              : placed.textBaseline === 'middle'
                ? placed.y - ZONE_FONT_PX / 2
                : placed.y - ZONE_FONT_PX;
          ctx.setLineDash([]);
          ctx.fillStyle = withAlpha(P.background, ZONE_LABEL_PLATE_ALPHA);
          ctx.fillRect(boxLeft - ZONE_LABEL_PAD, boxTop - ZONE_LABEL_PAD, textWidth + ZONE_LABEL_PAD * 2, ZONE_FONT_PX + ZONE_LABEL_PAD * 2);
          ctx.fillStyle = color;
          ctx.textAlign = placed.textAlign;
          ctx.textBaseline = placed.textBaseline;
          ctx.fillText(label, placed.x, placed.y);
        };

        if (ghost) {
          // 叠加层：左上两行标签（来源名 · 方向，第二行本地 R:R），中性色
          const top = Math.min(
            geo.stopRect ? geo.stopRect.y : entryY,
            geo.targetRect ? geo.targetRect.y : entryY,
          );
          const labelColor = P.text;
          drawZoneLabel(state.current.label ?? '', labelColor, { x: xStart + 6, y: top + 3, baseline: 'top' }, top, 'left');
          drawZoneLabel(effectiveModel.rrLabel, labelColor, { x: xStart + 6, y: top + 3 + ZONE_FONT_PX + 2, baseline: 'top' }, top + ZONE_FONT_PX + 2, 'left');
          return;
        }
        drawZoneLabel(
          model.stopLabel,
          colors.down,
          geo.stopLabel,
          geo.stopRect
            ? model.direction === 'LONG'
              ? geo.stopRect.y + geo.stopRect.height
              : geo.stopRect.y
            : entryY,
          'left',
        );
        drawZoneLabel(
          model.targetLabel,
          colors.up,
          geo.targetLabel,
          geo.targetRect
            ? model.direction === 'LONG'
              ? geo.targetRect.y
              : geo.targetRect.y + geo.targetRect.height
            : entryY,
          'left',
        );
        // R:R：区域右缘、止损/止盈两块合计高度的垂直中点（几何来自 zoneGeometry，
        // 避开入场实线）；右对齐防价格轴裁切
        if (geo.rr) {
          drawZoneLabel(model.rrLabel, colors.entry, geo.rr, geo.rr.y, 'right');
        }
      });
    },
  };
  const paneView: IPrimitivePaneView = {
    zOrder: () => 'normal',
    renderer: () => renderer,
  };
  return {
    paneViews: () => [paneView],
    attached(param) {
      requestUpdate = param.requestUpdate;
      // P2 拖拽监听：容器 pointerdown（capture）+ hover；拖动期间 window move/up。
      // 需要 host 与拖拽回调都存在；ghost 叠加层与无回调图元不可拖。
      if (!host || detachDragListeners) return;
      host.addEventListener('pointerdown', onPointerDown, true);
      host.addEventListener('pointermove', onHostPointerMove);
      host.addEventListener('pointerleave', onHostPointerLeave);
      detachDragListeners = () => {
        host.removeEventListener('pointerdown', onPointerDown, true);
        host.removeEventListener('pointermove', onHostPointerMove);
        host.removeEventListener('pointerleave', onHostPointerLeave);
        window.removeEventListener('pointermove', onWindowPointerMove);
        window.removeEventListener('pointerup', onWindowPointerUp);
        window.removeEventListener('pointercancel', onWindowPointerUp);
        setCursor('');
      };
    },
    detached() {
      requestUpdate = null;
      removePriceLine();
      detachDragListeners?.();
      detachDragListeners = null;
    },
    updateAllViews() {},
    requestRepaint() {
      requestUpdate?.();
    },
  };
}

/** draw 用的首/末根时间取值小助手（避免在闭包里重复转型）。 */
function firstTime(data: ReadonlyArray<{ time: unknown }>): number {
  return data[0].time as number;
}
function lastTime(data: ReadonlyArray<{ time: unknown }>): number {
  return data[data.length - 1].time as number;
}
