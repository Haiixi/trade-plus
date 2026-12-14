import {
  CandlestickSeries,
  ColorType,
  createChart,
  CrosshairMode,
  createSeriesMarkers,
  HistogramSeries,
  LineSeries,
  TickMarkType,
  type IChartApi,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type ISeriesPrimitive,
  type IPrimitivePaneRenderer,
  type IPrimitivePaneView,
  LineStyle,
  type LineWidth,
  type Logical,
  type LogicalRange,
  type MouseEventParams,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import { chartPalette as P } from '../chartTheme';
import { useCallback, useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { useI18n, type DictKey } from '../../../shared/i18n';
import {
  enumLabel,
  SIDE_LABELS,
  ZONE_STATUS_LABELS,
  ZONE_TYPE_LABELS,
} from '../../../shared/enumLabels';
import { signalThesisLines, type SignalThesisLine } from '../marketSignalModel';
import { formatPrice } from '../marketId';
import { formatStudySeriesTitle } from '../paramDisplay';
import type {
  Candle,
  CustomIndicatorPoint,
  CustomIndicatorSeriesSpec,
  IndicatorSeries,
  MainIndicatorKind,
  SubIndicatorKind,
} from '../types';
import type { ChartStudyEvent } from '../chartStudiesApi';
import type { MarketSignal } from '../marketSignalsApi';
import type { PositionZoneOverlay } from '../positionZone';
import {
  makePositionZonePrimitive,
  type PositionZonePrimitive,
  type PositionZonePrimitiveState,
} from '../positionZonePrimitive';
import type {
  ChartRenderMarker,
  ChartSizeMode,
  ChartStudiesView,
  ChartStudyFillView,
  ChartStudyObjectView,
  ChartStudySeriesView,
} from '../chartStudyRender';
import {
  CHART_DEFAULT_HEIGHT,
  CHART_DEFAULT_RIGHT_OFFSET,
  CHART_INITIAL_VISIBLE_BARS,
  CHART_SUB_HEIGHT,
  clampChartHeight,
  computeFullscreenPaneHeights,
  computeInitialLogicalRange,
  computePrependedLogicalRange,
  filterMarkersToBars,
  formatBasicIndicatorTitle,
  isInsideMainPlotArea,
  isIntradayCandles,
  labelFontPx,
  lineDashPattern,
  resolveNormalChartHeight,
  resolveObjectHorizontalSpan,
  resolveObjectLabelPlacement,
  shiftPriceRangeByDrag,
  toChartLineStyleCode,
} from '../chartStudyRender';
import type { BasicIndicatorConfigs, BasicIndicatorKey } from '../basicIndicatorConfig';
import { syncCrosshairToChart } from './crosshairSync';
import {
  countObjects,
  INTERACTION_SETTLE_MS,
  resolveRenderPolicy,
} from '../renderBudget';
import {
  fillContentSig,
  lineContentSig,
  objectContentSig,
  studyDataSig,
} from '../chartStudySignature';

type SubIndicator = SubIndicatorKind;
type SubKind = 'MACD' | 'KDJ' | 'RSI' | 'placeholder' | 'off' | `custom:${string}`;

/** 自定义指标序列（主图叠加或副图通用渲染）。 */
export type CustomChartSeries = {
  id: string;
  name: string;
  specs: CustomIndicatorSeriesSpec[];
  points?: CustomIndicatorPoint[];
};

type CandleChartProps = {
  candles: Candle[];
  mainIndicators: readonly MainIndicatorKind[];
  subIndicator: SubIndicator;
  maSeries?: IndicatorSeries;
  emaSeries?: IndicatorSeries;
  bollSeries?: IndicatorSeries;
  macdSeries?: IndicatorSeries;
  kdjSeries?: IndicatorSeries;
  rsiSeries?: IndicatorSeries;
  /** 主图叠加的自定义指标（共享价格轴）。 */
  customMainSeries?: CustomChartSeries[];
  /** 副图自定义指标（复用单一副图窗格，line/histogram 通用渲染）。 */
  customSubSeries?: CustomChartSeries | null;
  /** 图表会话研究层（线/填充/标记 + 事件），未挂载会话时为 undefined。 */
  studies?: ChartStudiesView;
  /**
   * 后端信号（B37）：`markers` 是不受渲染预算降级影响的信号箭头，
   * `signalsByTime` 供悬停时在信号图例里展示 thesis。未加载时为 undefined。
   */
  marketSignals?: {
    markers: ChartRenderMarker[];
    signalsByTime: Map<number, MarketSignal[]>;
  };
  /**
   * 「策略仓位」区（需求 §15.2 P0）：独立于研究图层的入场线 + 止损/止盈区域。
   * 不进 studies.objects——渲染预算降级会隐藏对象标签与填充，不该连累仓位区。
   */
  positionZone?: PositionZoneOverlay;
  /** P2 拖拽回调：活动区水平线拖动中（实时价格）与松手（夹取后的最终价格）。 */
  onZoneDrag?: (field: 'entry' | 'stop' | 'target', price: number) => void;
  onZoneDragEnd?: (field: 'entry' | 'stop' | 'target', price: number) => void;
  /**
   * 基础指标配置（需求 #8）：MA/EMA/BOLL/MACD/KDJ/RSI 的参数 / 序列样式 / 可见范围。
   * 实时驱动主图与副图序列显隐、颜色、线宽、线型及动态图例参数文案。
   */
  basicIndicatorConfig?: BasicIndicatorConfigs;
  /** 全屏模式顶部紧凑工具条内容（标的/周期/指标/语言切换）。 */
  fullscreenHeader?: ReactNode;
  /** Change when instrument/interval resets — triggers fitContent. */
  resetKey?: string;
  /** 回放播放中：追加 K 线时让视口跟随最新一根，而不是停在旧窗口。 */
  followTail?: boolean;
  /** Fired when user scrolls near the left edge and older bars may exist. */
  onNeedOlderData?: () => void;
};

type LinePoint = { time: UTCTimestamp; value: number };
type HistPoint = { time: UTCTimestamp; value: number; color: string };
type Timed = { time: UTCTimestamp };

type MainSeriesBundle = {
  candles: ISeriesApi<'Candlestick'>;
  ma: ISeriesApi<'Line'>[];
  ema: ISeriesApi<'Line'>[];
  boll: ISeriesApi<'Line'>[];
};

type AnySeries = ISeriesApi<'Line'> | ISeriesApi<'Histogram'>;

type SubSeriesBundle = {
  kind: SubKind;
  series: AnySeries[];
};

// ---- 图表会话研究层（CandleChart 的 studies prop 渲染所需） ----

type StudyAnySeries = AnySeries;

/** 图元返回值：ISeriesPrimitive 之外追加 requestRepaint（attached 参数里的 requestUpdate）。 */
type StudyPrimitive<TimeT = Time> = ISeriesPrimitive<TimeT> & { requestRepaint: () => void };

/**
 * 研究层折线改由挂在蜡烛序列上的图元直接绘制（按蜡烛 bar 时间查值表，空白即断开，
 * 孤立单点画圆点；坐标与库内序列一致，同一价格刻度）。选型依据：
 * 1) 本仓库安装的 lightweight-charts 5.2.0 没有 LineType.WithSegments，单个
 *    LineSeries 会把空白点两侧的有效点直连（跨缺口连线，第 1 轮评审实测）；
 * 2) 图元让每条折线保持单一绘制路径，不随段数增长库内序列（段数随趋势翻转增加，
 *    与后续渲染预算工作相关），且空值断线语义确定。「每段一个独立 LineSeries」
 *    是可行的备选（颜色正确时对重复 setData 稳定，见批次 evidence/iter-002/e4/
 *    lwc-repro/），本次未采用。
 */
type StudySeriesEntry = { kind: 'histogram'; series: StudyAnySeries; sig: string; optSig: string };

/**
 * 折线的「量程载体」：lineVisible=false 的库内 LineSeries，携带完整数据
 * （值 + 空白点）。库的价格刻度 autoScale 只统计库内序列，图元不参与——
 * 没有载体时，叠加值（如 10.0）会落在蜡烛量程之外而不可见。载体不画线
 * （lineVisible=false），可见折线本身由图元绘制。
 */
type LineCarrierEntry = { series: StudyAnySeries; sig: string; optSig: string };

type LinePrimitiveState = {
  values: Map<number, number>;
  /** timeSec → 段号：换段即断线，相邻有效点不得跨段连线（评审 E4）。 */
  segments: Map<number, string>;
  color: string;
  width: number;
  display: boolean;
};

type LinePrimitiveEntry = {
  primitive: StudyPrimitive;
  state: { current: LinePrimitiveState; sig: string };
  sig: string;
};

type FillPrimitiveState = {
  bars: Map<number, { a: number; b: number }>;
  /** timeSec → run 号：不同 run 之间不连面（缺值与换段都切分 run）。 */
  segments: Map<number, string>;
  color: string;
};

type FillPrimitiveEntry = {
  primitive: StudyPrimitive;
  state: { current: FillPrimitiveState; sig: string };
  sig: string;
};

/** #RRGGBB → rgba(...,alpha)；无法解析时原样返回。 */
function withAlpha(hex: string, alpha: number): string {
  const m = /^#([0-9a-fA-F]{6})$/.exec(hex);
  if (!m) return hex;
  const v = parseInt(m[1], 16);
  return `rgba(${(v >> 16) & 255},${(v >> 8) & 255},${v & 255},${alpha})`;
}

/**
 * 填充图元：挂在蜡烛序列上、画在蜡烛后面（drawBackground + zOrder bottom）。
 * 两侧 y 坐标统一用蜡烛序列的 priceToCoordinate（主图同一价格刻度），
 * 因此填充另一侧即使是不建库内序列的隐藏序列（如 hl2）也能画出。
 */
function makeFillPrimitive(
  chart: IChartApi,
  candleSeries: ISeriesApi<'Candlestick'>,
  state: { current: FillPrimitiveState; sig: string },
): StudyPrimitive {
  const renderer: IPrimitivePaneRenderer = {
    draw() {
      // 带状区域只在 drawBackground 绘制；库对每个渲染器都会调用 draw()，必须存在
    },
    drawBackground(target) {
      const current = state.current;
      if (current.bars.size === 0) return;
      const timeScale = chart.timeScale();
      const range = timeScale.getVisibleLogicalRange();
      if (!range) return;
      const data = candleSeries.data();
      const from = Math.max(0, Math.floor(range.from) - 1);
      const to = Math.min(data.length - 1, Math.ceil(range.to) + 1);
      if (from > to) return;
      target.useMediaCoordinateSpace(({ context: ctx }) => {
        ctx.fillStyle = current.color;
        ctx.beginPath();
        let open = false;
        let lastSeg = '';
        const tops: number[] = [];
        const closeSeg = () => {
          for (let k = tops.length - 2; k >= 0; k -= 2) ctx.lineTo(tops[k], tops[k + 1]);
          ctx.closePath();
          ctx.fill();
          ctx.beginPath();
        };
        for (let i = from; i <= to; i++) {
          const bar = data[i] as { time: UTCTimestamp } | undefined;
          if (!bar) continue;
          const vals = current.bars.get(bar.time as number);
          if (!vals) {
            if (open) {
              closeSeg();
              open = false;
            }
            continue;
          }
          const x = timeScale.logicalToCoordinate(i as Logical);
          const ya = candleSeries.priceToCoordinate(vals.a);
          const yb = candleSeries.priceToCoordinate(vals.b);
          if (x == null || ya == null || yb == null) continue;
          const seg = current.segments.get(bar.time as number) ?? '';
          if (open && seg !== lastSeg) {
            // 换段（另一条 fillRun）：不跨段连面，各自成面
            closeSeg();
            open = false;
          }
          if (!open) {
            ctx.moveTo(x, yb);
            open = true;
            lastSeg = seg;
            tops.length = 0;
          }
          ctx.lineTo(x, yb);
          tops.push(x, ya);
        }
        if (open) closeSeg();
      });
    },
  };
  const paneView: IPrimitivePaneView = {
    zOrder: () => 'bottom',
    renderer: () => renderer,
  };
  let requestUpdate: (() => void) | null = null;
  return {
    paneViews: () => [paneView],
    attached(param) {
      requestUpdate = param.requestUpdate;
    },
    detached() {
      requestUpdate = null;
    },
    updateAllViews() {},
    requestRepaint() {
      requestUpdate?.();
    },
  };
}

/**
 * 研究层折线图元：挂在蜡烛序列上（zOrder normal，画在蜡烛之后、标记之前）。
 * 逐蜡烛 bar 查 state.values：有值 → 折线点；空白 → 断开段；两侧都空白的孤立
 * 值 → 圆点。y 坐标用蜡烛序列的 priceToCoordinate（与库内序列同一价格刻度），
 * x 坐标用 logicalToCoordinate，与填充图元同一套坐标路径。
 */
function makeLinePrimitive(
  chart: IChartApi,
  candleSeries: ISeriesApi<'Candlestick'>,
  state: { current: LinePrimitiveState; sig: string },
): StudyPrimitive {
  const renderer: IPrimitivePaneRenderer = {
    draw(target) {
      const current = state.current;
      if (!current.display || current.values.size === 0) return;
      const timeScale = chart.timeScale();
      const range = timeScale.getVisibleLogicalRange();
      if (!range) return;
      const data = candleSeries.data();
      const from = Math.max(0, Math.floor(range.from) - 1);
      const to = Math.min(data.length - 1, Math.ceil(range.to) + 1);
      if (from > to) return;
      target.useMediaCoordinateSpace(({ context: ctx }) => {
        ctx.strokeStyle = current.color;
        ctx.fillStyle = current.color;
        ctx.lineWidth = current.width;
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';
        const pointRadius = current.width / 2 + 2;
        const hasValue = (bar?: { time: UTCTimestamp }) => bar != null && current.values.get(bar.time as number) != null;
        ctx.beginPath();
        let open = false;
        let lastSeg = '';
        for (let i = from; i <= to; i++) {
          const bar = data[i] as { time: UTCTimestamp } | undefined;
          if (!bar) continue;
          const v = current.values.get(bar.time as number);
          const x = timeScale.logicalToCoordinate(i as Logical);
          if (v == null || x == null) {
            if (open) {
              ctx.stroke();
              ctx.beginPath();
              open = false;
            }
            continue;
          }
          const y = candleSeries.priceToCoordinate(v);
          if (y == null) {
            // 坐标不可换算（如量程外）：按空值处理，结束当前路径，避免跨点连线
            if (open) {
              ctx.stroke();
              ctx.beginPath();
              open = false;
            }
            continue;
          }
          const seg = current.segments.get(bar.time as number) ?? '';
          if (!hasValue(data[i - 1] as { time: UTCTimestamp } | undefined)
            && !hasValue(data[i + 1] as { time: UTCTimestamp } | undefined)) {
            // 孤立单点：两侧无相邻有效值，画圆点（保证可见）
            if (open) {
              ctx.stroke();
              ctx.beginPath();
              open = false;
            }
            ctx.arc(x, y, pointRadius, 0, Math.PI * 2);
            ctx.fill();
            ctx.beginPath();
            continue;
          }
          if (open && seg !== lastSeg) {
            // 换段：相邻有效点属于不同区段，各自成段，不画跨段的斜线（评审 E4）
            ctx.stroke();
            ctx.beginPath();
            open = false;
          }
          if (!open) {
            ctx.moveTo(x, y);
            open = true;
            lastSeg = seg;
          } else {
            ctx.lineTo(x, y);
          }
        }
        if (open) ctx.stroke();
      });
    },
  };
  const paneView: IPrimitivePaneView = {
    zOrder: () => 'normal',
    renderer: () => renderer,
  };
  let requestUpdate: (() => void) | null = null;
  return {
    paneViews: () => [paneView],
    attached(param) {
      // attached 参数提供 requestUpdate：图元状态变化后用它请求重绘，不触碰序列数据
      requestUpdate = param.requestUpdate;
    },
    detached() {
      requestUpdate = null;
    },
    updateAllViews() {},
    requestRepaint() {
      requestUpdate?.();
    },
  };
}

// ---------------------------------------------------------------------------
// 对象图元（AC-08）：SMC/分析对象画在蜡烛之上（zOrder normal）。
// band → 半透明矩形 + 虚线边框（左界=锚点，右界=失效时间或最新一根）；
// level → 从左界到右界的虚线水平线；有 label 时在左上方画小字。
// 只用 timeToCoordinate/priceToCoordinate，不插入任何假蜡烛或假时间点。
// ---------------------------------------------------------------------------

type ObjectPrimitiveState = {
  objects: ChartStudyObjectView[];
  /** 渲染策略镜像（AC-03）：对象标签与 band 填充跟随对象层自身分档的 showLabels / showFills。 */
  showLabels: boolean;
  showFills: boolean;
};

function makeObjectPrimitive(
  chart: IChartApi,
  candleSeries: ISeriesApi<'Candlestick'>,
  state: { current: ObjectPrimitiveState },
): StudyPrimitive {
  const renderer: IPrimitivePaneRenderer = {
    draw(target) {
      const { objects, showLabels, showFills } = state.current;
      if (objects.length === 0) return;
      const timeScale = chart.timeScale();
      const data = candleSeries.data();
      if (data.length === 0) return;
      const firstTime = data[0].time as number;
      const lastTime = data[data.length - 1].time as number;
      const canvasWidth = timeScale.width();
      const barSpacing = timeScale.options().barSpacing;
      const timeToX = (sec: number) => timeScale.timeToCoordinate(sec as UTCTimestamp);
      target.useMediaCoordinateSpace(({ context: ctx }) => {
        const drawLabel = (
          label: string,
          color: string,
          labelSize: ChartStudyObjectView['labelSize'],
          opts: {
            x2: number;
            lineY: number;
            preferredX: number;
            preferredY: number;
            preferredAlign: 'left' | 'center' | 'right';
            preferredBaseline: 'top' | 'middle' | 'bottom';
          },
        ) => {
          const fontPx = labelFontPx(labelSize);
          ctx.setLineDash([]);
          ctx.fillStyle = withAlpha(color, 0.95);
          ctx.font = `${fontPx}px sans-serif`;
          const textWidth = ctx.measureText(label).width;
          const placed = resolveObjectLabelPlacement({
            x2: opts.x2,
            lineY: opts.lineY,
            preferredX: opts.preferredX,
            preferredY: opts.preferredY,
            textWidth,
            canvasWidth,
            preferredAlign: opts.preferredAlign,
            preferredBaseline: opts.preferredBaseline,
            fontPx,
          });
          ctx.textAlign = placed.textAlign;
          ctx.textBaseline = placed.textBaseline;
          ctx.fillText(label, placed.x, placed.y);
        };

        for (const obj of objects) {
          if (!obj.display || obj.anchorSec == null) continue;
          const span = resolveObjectHorizontalSpan(obj, {
            firstTime,
            lastTime,
            barSpacing,
            canvasWidth,
            timeToX,
          });
          if (!span) continue;
          const { x1, x2, pointOnly } = span;
          ctx.save();
          if (pointOnly) {
            // 单点枢轴标签（HH/HL/LH/LL）：不画水平线，仅在锚点居中绘制标签
            const anchorPrice = 'value' in obj.price ? obj.price.value : obj.price.top;
            const y = candleSeries.priceToCoordinate(anchorPrice);
            if (y != null && showLabels && !obj.hideLabel && obj.label) {
              const isLow = obj.type === 'swingLow';
              drawLabel(obj.label, obj.color, obj.labelSize, {
                x2: x1,
                lineY: y,
                preferredX: x1,
                preferredY: isLow ? y + 3 : y - 3,
                preferredAlign: 'center',
                preferredBaseline: isLow ? 'top' : 'bottom',
              });
            }
          } else if ('top' in obj.price) {
            const yTop = candleSeries.priceToCoordinate(obj.price.top);
            const yBottom = candleSeries.priceToCoordinate(obj.price.bottom);
            if (yTop == null || yBottom == null) {
              ctx.restore();
              continue;
            }
            const y = Math.min(yTop, yBottom);
            const height = Math.max(1, Math.abs(yBottom - yTop));
            const width = Math.max(2, x2 - x1);
            // 降级（L2 常态 / L1 交互中）只画边框，不上半透明填充
            if (showFills) {
              ctx.fillStyle = withAlpha(obj.color, obj.opacity);
              ctx.fillRect(x1, y, width, height);
            }
            // borderless 且填充开启时不画边框（贴近 TV 观感）；降级无填充时保留细边框以可见
            if (!obj.borderless || !showFills) {
              ctx.strokeStyle = withAlpha(obj.color, Math.min(1, obj.opacity + 0.35));
              ctx.lineWidth = obj.lineWidth ?? 1;
              ctx.setLineDash(lineDashPattern(obj.lineStyle));
              ctx.strokeRect(x1 + 0.5, y + 0.5, width - 1, height - 1);
            }
            if (showLabels && !obj.hideLabel && obj.label) {
              if (obj.labelPos === 'topCenter') {
                drawLabel(obj.label, obj.color, obj.labelSize, {
                  x2,
                  lineY: y,
                  preferredX: (x1 + x2) / 2,
                  preferredY: y - 3,
                  preferredAlign: 'center',
                  preferredBaseline: 'bottom',
                });
              } else if (obj.labelPos === 'bottomCenter') {
                drawLabel(obj.label, obj.color, obj.labelSize, {
                  x2,
                  lineY: y + height,
                  preferredX: (x1 + x2) / 2,
                  preferredY: y + height + 3,
                  preferredAlign: 'center',
                  preferredBaseline: 'top',
                });
              } else if (obj.labelPos === 'rightMiddle') {
                drawLabel(obj.label, obj.color, obj.labelSize, {
                  x2,
                  lineY: y + height / 2,
                  preferredX: x2 + 4,
                  preferredY: y + height / 2,
                  preferredAlign: 'left',
                  preferredBaseline: 'middle',
                });
              } else {
                drawLabel(obj.label, obj.color, obj.labelSize, {
                  x2,
                  lineY: y,
                  preferredX: x1 + 3,
                  preferredY: y - 1,
                  preferredAlign: 'left',
                  preferredBaseline: 'bottom',
                });
              }
            }
          } else {
            const y = candleSeries.priceToCoordinate(obj.price.value);
            if (y == null) {
              ctx.restore();
              continue;
            }
            ctx.strokeStyle = withAlpha(obj.color, Math.min(1, obj.opacity + 0.5));
            ctx.lineWidth = obj.lineWidth ?? 1;
            ctx.setLineDash(lineDashPattern(obj.lineStyle));
            ctx.beginPath();
            ctx.moveTo(x1, y + 0.5);
            ctx.lineTo(x2, y + 0.5);
            ctx.stroke();
            if (showLabels && !obj.hideLabel && obj.label) {
              if (obj.labelAlign === 'center') {
                const cx = (x1 + x2) / 2;
                const placeBelow =
                  obj.type === 'equalLows'
                    ? true
                    : obj.type === 'equalHighs'
                      ? false
                      : obj.direction === 'bearish';
                drawLabel(obj.label, obj.color, obj.labelSize, {
                  x2,
                  lineY: y,
                  preferredX: cx,
                  preferredY: placeBelow ? y + 3 : y - 3,
                  preferredAlign: 'center',
                  preferredBaseline: placeBelow ? 'top' : 'bottom',
                });
              } else if (obj.labelAlign === 'right') {
                if (obj.id === 'trailing-high' || obj.type === 'swingHigh') {
                  drawLabel(obj.label, obj.color, obj.labelSize, {
                    x2,
                    lineY: y,
                    preferredX: x2,
                    preferredY: y - 3,
                    preferredAlign: 'right',
                    preferredBaseline: 'bottom',
                  });
                } else if (obj.id === 'trailing-low' || obj.type === 'swingLow') {
                  drawLabel(obj.label, obj.color, obj.labelSize, {
                    x2,
                    lineY: y,
                    preferredX: x2,
                    preferredY: y + 3,
                    preferredAlign: 'right',
                    preferredBaseline: 'top',
                  });
                } else {
                  drawLabel(obj.label, obj.color, obj.labelSize, {
                    x2,
                    lineY: y,
                    preferredX: x2 + 4,
                    preferredY: y,
                    preferredAlign: 'left',
                    preferredBaseline: 'middle',
                  });
                }
              } else {
                drawLabel(obj.label, obj.color, obj.labelSize, {
                  x2,
                  lineY: y,
                  preferredX: x1 + 3,
                  preferredY: y - 1,
                  preferredAlign: 'left',
                  preferredBaseline: 'bottom',
                });
              }
            }
          }
          ctx.restore();
        }
      });
    },
  };
  const paneView: IPrimitivePaneView = {
    zOrder: () => 'normal',
    renderer: () => renderer,
  };
  let requestUpdate: (() => void) | null = null;
  return {
    paneViews: () => [paneView],
    attached(param) {
      requestUpdate = param.requestUpdate;
    },
    detached() {
      requestUpdate = null;
    },
    updateAllViews() {},
    requestRepaint() {
      requestUpdate?.();
    },
  };
}
const EVENT_KIND_LABELS: Record<string, { zh: string; en: string }> = {
  openLong: { zh: '开多', en: 'Open Long' },
  openShort: { zh: '开空', en: 'Open Short' },
  closeLong: { zh: '平多', en: 'Close Long' },
  closeShort: { zh: '平空', en: 'Close Short' },
  reversalUp: { zh: '形态进', en: 'Pattern In' },
  reversalDown: { zh: '形态出', en: 'Pattern Out' },
};

/**
 * 事件提示文案：优先用脚本事件声明里的 title，拿不到声明 title 时回退内置 kind
 * 双语映射，再回退事件自带的标记文本（marker.text），最后回退 kind 原文。
 */
function eventKindLabel(ev: ChartStudyEvent, lang: 'zh' | 'en'): string {
  const declared = typeof ev.title === 'string' ? ev.title.trim() : '';
  if (declared) return declared;
  const markerText = typeof ev.marker?.text === 'string' ? ev.marker.text.trim() : '';
  return EVENT_KIND_LABELS[ev.kind]?.[lang] ?? (markerText || ev.kind);
}

/** 后端信号 thesis 行 → 图例左侧标签（B37）。 */
const SIGNAL_THESIS_LABEL_KEYS: Record<string, DictKey> = {
  'trend.exec': 'market_signal_thesis_trend_exec',
  'trend.htf': 'market_signal_thesis_trend_htf',
  'trigger.type': 'market_signal_thesis_trigger',
  'zone.type': 'market_signal_thesis_zone_type',
  'zone.status': 'market_signal_thesis_zone_status',
};

/** ISO 时间串 → 秒时间戳；同一批 bar 的 openTime 在每次更新中重复出现，缓存后 O(1)。 */
const TS_CACHE = new Map<string, number>();

function toTs(iso: string): UTCTimestamp {
  const hit = TS_CACHE.get(iso);
  if (hit !== undefined) return hit as UTCTimestamp;
  const value = Math.floor(new Date(iso).getTime() / 1000);
  if (TS_CACHE.size > 200_000) TS_CACHE.clear();
  TS_CACHE.set(iso, value);
  return value as UTCTimestamp;
}

type CandleSeriesDatum = {
  time: UTCTimestamp;
  open: number;
  high: number;
  low: number;
  close: number;
  /** 逐 bar 着色（AC-09）：有值时同时用于实体、边框与影线。 */
  color?: string;
  borderColor?: string;
  wickColor?: string;
};

/** 前缀是否完全一致（只比较除末根外的所有点）——决定能否只 update 末根。 */
function sameCandlePrefix(a: CandleSeriesDatum[], b: CandleSeriesDatum[]): boolean {
  for (let i = 0; i < a.length - 1; i++) {
    const x = a[i];
    const y = b[i];
    if (
      x.time !== y.time ||
      x.open !== y.open ||
      x.high !== y.high ||
      x.low !== y.low ||
      x.close !== y.close ||
      (x.color ?? "") !== (y.color ?? "")
    ) {
      return false;
    }
  }
  return true;
}

function shanghaiParts(sec: number): {
  y: string;
  m: string;
  d: string;
  hh: string;
  mm: string;
  ss: string;
} {
  const fmt = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  });
  const bag: Record<string, string> = {};
  for (const part of fmt.formatToParts(new Date(sec * 1000))) {
    if (part.type !== 'literal') bag[part.type] = part.value;
  }
  return {
    y: bag.year ?? '',
    m: bag.month ?? '',
    d: bag.day ?? '',
    hh: bag.hour ?? '',
    mm: bag.minute ?? '',
    ss: bag.second ?? '',
  };
}

/** Asia/Shanghai axis labels (A-share session times; crypto shown in CST). */
function formatTickMark(time: Time, tickMarkType: TickMarkType): string {
  const sec = typeof time === 'number' ? time : null;
  if (sec == null) return '';
  const parts = shanghaiParts(sec);
  switch (tickMarkType) {
    case TickMarkType.Year:
      return parts.y;
    case TickMarkType.Month:
      return `${parts.y}-${parts.m}`;
    case TickMarkType.DayOfMonth:
      return `${parts.m}-${parts.d}`;
    case TickMarkType.Time:
      return `${parts.hh}:${parts.mm}`;
    case TickMarkType.TimeWithSeconds:
      return `${parts.hh}:${parts.mm}:${parts.ss}`;
    default:
      return `${parts.y}-${parts.m}-${parts.d}`;
  }
}

function formatCrosshairTime(time: Time): string {
  const sec = typeof time === 'number' ? time : null;
  if (sec == null) return '';
  const p = shanghaiParts(sec);
  return `${p.y}-${p.m}-${p.d} ${p.hh}:${p.mm}`;
}

function num(v: string | undefined): number | null {
  if (v == null || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function sortedCandles(candles: Candle[]): Candle[] {
  // 服务端下发本就升序：先 O(n) 检查，已有序就不再付排序 + 逐次 Date 解析的成本
  //（2,000 根末根更新时这一步曾占掉大半帧预算）。比较用 ISO 字典序，与时间序等价。
  let alreadySorted = true;
  for (let i = 1; i < candles.length; i++) {
    if (candles[i - 1].openTime > candles[i].openTime) {
      alreadySorted = false;
      break;
    }
  }
  const copy = [...candles];
  if (alreadySorted) return copy;
  return copy.sort((a, b) => (a.openTime < b.openTime ? -1 : a.openTime > b.openTime ? 1 : 0));
}

function candleTimes(sorted: Candle[]): UTCTimestamp[] {
  return sorted.map((c) => toTs(c.openTime));
}

function dataSignature(sorted: Candle[]): string {
  if (sorted.length === 0) return '0';
  return `${sorted.length}:${sorted[0].openTime}:${sorted[sorted.length - 1].openTime}`;
}

function alignLine(
  times: UTCTimestamp[],
  points: IndicatorPointLike[] | undefined,
  key: string,
): (LinePoint | Timed)[] {
  const byTime = new Map<number, number>();
  for (const p of points ?? []) {
    const v = num(p.values[key]);
    if (v != null) byTime.set(toTs(p.openTime), v);
  }
  return times.map((time) => {
    const value = byTime.get(time);
    return value == null ? { time } : { time, value };
  });
}

type IndicatorPointLike = { openTime: string; values: Record<string, string> };

function alignHist(
  times: UTCTimestamp[],
  points: IndicatorPointLike[] | undefined,
  key: string,
  colors?: { up: string; down: string },
): (HistPoint | Timed)[] {
  const byTime = new Map<number, number>();
  for (const p of points ?? []) {
    const v = num(p.values[key]);
    if (v != null) byTime.set(toTs(p.openTime), v);
  }
  const up = colors?.up ?? P.up;
  const down = colors?.down ?? P.down;
  return times.map((time) => {
    const value = byTime.get(time);
    if (value == null) return { time };
    return { time, value, color: value >= 0 ? up : down };
  });
}

function clearSub(sub: IChartApi, bundle: SubSeriesBundle | null) {
  if (!bundle) return;
  for (const s of bundle.series) {
    try {
      sub.removeSeries(s);
    } catch {
      /* disposed */
    }
  }
}

function resolveSubKind(
  subIndicator: SubIndicator,
  macdSeries?: IndicatorSeries,
  kdjSeries?: IndicatorSeries,
  rsiSeries?: IndicatorSeries,
  customSubSeries?: CustomChartSeries | null,
): SubKind {
  if (subIndicator === 'off') return 'off';
  if (subIndicator === 'MACD') {
    return macdSeries && macdSeries.points.length > 0 ? 'MACD' : 'placeholder';
  }
  if (subIndicator === 'KDJ') {
    return kdjSeries && kdjSeries.points.length > 0 ? 'KDJ' : 'placeholder';
  }
  if (subIndicator === 'RSI') {
    return rsiSeries && rsiSeries.points.length > 0 ? 'RSI' : 'placeholder';
  }
  if (subIndicator.startsWith('custom:')) {
    return customSubSeries && (customSubSeries.points?.length ?? 0) > 0
      ? (subIndicator as SubKind)
      : 'placeholder';
  }
  return 'off';
}

const CHART_SIZE_MODE_STORAGE_KEY = 'tradepulse.chartSizeMode';

function loadChartSizeMode(): ChartSizeMode {
  if (typeof localStorage === 'undefined') return 'standard';
  try {
    return localStorage.getItem(CHART_SIZE_MODE_STORAGE_KEY) === 'large' ? 'large' : 'standard';
  } catch {
    return 'standard';
  }
}

function saveChartSizeMode(mode: ChartSizeMode): void {
  if (typeof localStorage === 'undefined') return;
  try {
    localStorage.setItem(CHART_SIZE_MODE_STORAGE_KEY, mode);
  } catch {
    /* ignore storage failures */
  }
}

/**
 * 按蜡烛时间窗定位视口：用目标图自身的 timeToIndex 换算逻辑索引。
 * 研究层承载序列的时间跨度可能更长，会撑长逻辑索引域，按根数算出的索引会落到没有 K 线的区域。
 */
function applyCandleWindow(
  chart: IChartApi,
  fromTime: UTCTimestamp,
  lastTime: UTCTimestamp,
  padRight: number,
): boolean {
  const ts = chart.timeScale();
  const fromIdx = ts.timeToIndex(fromTime, true);
  const toIdx = ts.timeToIndex(lastTime, true);
  if (fromIdx == null || toIdx == null) return false;
  ts.setVisibleLogicalRange({ from: fromIdx, to: toIdx + padRight } as unknown as LogicalRange);
  return true;
}

/** 把源图可见时间窗映射到目标图自身的逻辑索引域：两图序列跨度不同时逻辑索引不能直接拷贝。 */
function mapVisibleTimeToLogical(
  target: IChartApi,
  source: IChartApi,
): { from: number; to: number } | null {
  const srcTs = source.timeScale();
  const vr = srcTs.getVisibleRange();
  const lr = srcTs.getVisibleLogicalRange();
  if (!vr || !lr || typeof vr.from !== 'number' || typeof vr.to !== 'number') return null;
  const tgtTs = target.timeScale();
  const fromIdx = tgtTs.timeToIndex(vr.from as UTCTimestamp, true);
  const toIdx = tgtTs.timeToIndex(vr.to as UTCTimestamp, true);
  if (fromIdx == null || toIdx == null) return null;
  const srcFromIdx = srcTs.timeToIndex(vr.from as UTCTimestamp, true);
  const srcToIdx = srcTs.timeToIndex(vr.to as UTCTimestamp, true);
  // 保留边界的小数偏移（拖拽到半根位置、右侧空白），否则两图会差零点几根。
  const leftPad = lr.from - (srcFromIdx ?? lr.from);
  const rightPad = lr.to - (srcToIdx ?? lr.to);
  return { from: fromIdx + leftPad, to: toIdx + rightPad };
}

function syncVisibleByTime(target: IChartApi, source: IChartApi): boolean {
  const mapped = mapVisibleTimeToLogical(target, source);
  if (!mapped) return false;
  target.timeScale().setVisibleLogicalRange(mapped as unknown as LogicalRange);
  return true;
}

function resolveLegendColor(
  configs: BasicIndicatorConfigs | undefined,
  key: BasicIndicatorKey,
  seriesKeys: readonly string[],
  fallback: string,
): string {
  const styles = configs?.[key]?.style;
  if (!styles) return fallback;
  for (const sk of seriesKeys) {
    const st = styles[sk];
    if (st && st.visible) return st.color;
  }
  return styles[seriesKeys[0]]?.color ?? fallback;
}

export function CandleChart({
  candles,
  mainIndicators,
  subIndicator,
  maSeries,
  emaSeries,
  bollSeries,
  macdSeries,
  kdjSeries,
  rsiSeries,
  customMainSeries,
  customSubSeries,
  studies,
  marketSignals,
  positionZone,
  onZoneDrag,
  onZoneDragEnd,
  basicIndicatorConfig,
  fullscreenHeader,
  resetKey = '',
  followTail = false,
  onNeedOlderData,
}: CandleChartProps) {
  const { t, lang } = useI18n();
  const mainRef = useRef<HTMLDivElement>(null);
  const subRef = useRef<HTMLDivElement>(null);
  const stackRef = useRef<HTMLDivElement>(null);
  const panesRef = useRef<HTMLDivElement>(null);
  /** 交互中（滚轮/拖拽未落定）：L1/L2 在这段时间降级绘制。 */
  const [interacting, setInteracting] = useState(false);
  /** L2 提示条上的「关闭图层」：关闭后整层研究内容不画，可恢复。 */
  const [budgetClosed, setBudgetClosed] = useState(false);
  const crosshairBridgeRef = useRef<HTMLDivElement>(null);
  /** 右侧留白：默认打开（放开 fixRightEdge），支持自由向右拖进空白未来区。 */
  const [freeRight, setFreeRight] = useState(true);
  /** 标准 / 放大高度切换（持久化至 localStorage）。 */
  const [sizeMode, setSizeMode] = useState<ChartSizeMode>(loadChartSizeMode);
  /** 底部拖拽调高覆盖值（360px ~ 960px），点击标准/放大按钮时重置为 null。 */
  const [customHeight, setCustomHeight] = useState<number | null>(null);
  /** 全屏看图模式。 */
  const [isFullscreen, setIsFullscreen] = useState(false);
  /** 当前视口宽度（用于移动端默认主图高度 340px 判定）。 */
  const [viewportWidth, setViewportWidth] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth : 1280,
  );
  /** 全屏下由 ResizeObserver 动态分配的主/副图高度。 */
  const [fullscreenHeights, setFullscreenHeights] = useState<{
    mainHeight: number;
    subHeight: number;
  } | null>(null);
  const mainChart = useRef<IChartApi | null>(null);
  const subChart = useRef<IChartApi | null>(null);
  const mainBundle = useRef<MainSeriesBundle | null>(null);
  const customMainBundle = useRef<Map<string, AnySeries[]>>(new Map());
  const customSpecSigRef = useRef<Map<string, string>>(new Map());
  const subBundle = useRef<SubSeriesBundle | null>(null);
  const syncing = useRef(false);
  const syncingCrosshair = useRef(false);
  /** 副图用户交互截止时间：只有用户操作副图时才允许它反向驱动主图视口。 */
  const subDriveUntilRef = useRef(0);
  /** 刚计算出的初始时间窗：轻量图表异步应用区间，短期内按时间窗重定位，避免后续 effect 读回旧逻辑区间。 */
  const fittedWindowRef = useRef<{ fromTime: UTCTimestamp; lastTime: UTCTimestamp; until: number } | null>(null);
  const fittedFor = useRef<string>('');
  const barCountRef = useRef(0);
  const onNeedOlderRef = useRef(onNeedOlderData);
  onNeedOlderRef.current = onNeedOlderData;
  const prevLenRef = useRef(0);
  /** 上一轮实际绘制的数据范围（首/尾 openTime + 根数）——用于识别"同一序列"的追加/前插。 */
  const prevSeriesSpanRef = useRef<{ first: string; last: string; len: number } | null>(null);
  /** 上一次真正写进蜡烛序列的数据：用来判断「只有末根在动」，只 update 末根。 */
  const candleDataRef = useRef<CandleSeriesDatum[] | null>(null);
  /** resetKey 切换瞬间 props 里的旧周期数据签名：新周期数据到来前不 fit（两者可能有相同的 openTime）。 */
  const staleSigRef = useRef<string | null>(null);
  const candleByTimeRef = useRef<Map<number, Candle>>(new Map());
  /** 蜡烛序列的时间集合：只有落在这些时间上的标记才交给库（库会把越界标记吸附到首/末根）。 */
  const candleTimeSetRef = useRef<Set<number>>(new Set());
  /** 主副图当前是否按盘中周期显示 HH:mm（日线及以上只显示日期）。 */
  const timeVisibleRef = useRef<boolean | null>(null);
  const [hover, setHover] = useState<{ candle: Candle; ts: number; events: ChartStudyEvent[] } | null>(null);
  /** 蜡烛时间集合变化（首/末根或数量变化）时自增：标记过滤依赖它，保证历史 K 线到达后重新上图。 */
  const [candleTimesVersion, setCandleTimesVersion] = useState(0);
  const candleTimesSigRef = useRef('');

  // ---- 图表会话研究层的库内对象（histogram series / 折线量程载体与图元 / markers 控制器） ----
  const studySeriesBundle = useRef<Map<string, StudySeriesEntry>>(new Map());
  const lineCarriers = useRef<Map<string, LineCarrierEntry>>(new Map());
  const linePrimitives = useRef<Map<string, LinePrimitiveEntry>>(new Map());
  const fillPrimitives = useRef<Map<string, FillPrimitiveEntry>>(new Map());
  /** 对象图元（AC-08）：整层一个图元，状态整体替换；sig 决定是否请求重绘。 */
  const objectPrimitive = useRef<{ primitive: StudyPrimitive; state: { current: ObjectPrimitiveState }; sig: string } | null>(
    null,
  );
  const markersApiRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  /** 这些库内对象所属的图表实例；实例重建（如 StrictMode 双挂载）后整体作废重建。 */
  const studyOwnerRef = useRef<IChartApi | null>(null);
  const studiesRef = useRef<ChartStudiesView | undefined>(undefined);
  studiesRef.current = studies;
  // ---- 「策略仓位」区图元（§15.2 P0）：与研究对象同挂蜡烛序列，但独立于渲染预算 ----
  const positionZonePrimitive = useRef<{
    primitive: PositionZonePrimitive;
    state: { current: PositionZonePrimitiveState };
    sig: string;
  } | null>(null);
  const positionZoneOwnerRef = useRef<IChartApi | null>(null);
  /** P2 叠加层图元（index → 图元 + 状态 + 内容签名）。 */
  const positionZoneOverlayPrimitives = useRef<Map<number, { primitive: ReturnType<typeof makePositionZonePrimitive>; state: { current: PositionZonePrimitiveState }; sig: string }>>(new Map());
  /** 拖拽回调经 ref 转发，图元 state 里的包装保持稳定、不随渲染重建。 */
  const zoneDragRef = useRef<{ onDrag?: typeof onZoneDrag; onDragEnd?: typeof onZoneDragEnd }>({});
  zoneDragRef.current = { onDrag: onZoneDrag, onDragEnd: onZoneDragEnd };

  const activeMainHeight =
    isFullscreen && fullscreenHeights
      ? fullscreenHeights.mainHeight
      : resolveNormalChartHeight({ sizeMode, customHeight, viewportWidth });
  const activeSubHeight =
    isFullscreen && fullscreenHeights ? fullscreenHeights.subHeight : CHART_SUB_HEIGHT;
  const activeMainHeightRef = useRef(activeMainHeight);
  activeMainHeightRef.current = activeMainHeight;
  const activeSubHeightRef = useRef(activeSubHeight);
  activeSubHeightRef.current = activeSubHeight;
  /** 记录上一轮写入副图的时间轴签名，用于判断是否需要清理 crosshair 避免 lightweight-charts 跨序列重排索引触发 hitTest 崩溃。 */
  const prevSubTimesSigRef = useRef<string>('');

  const applyInitialViewport = useCallback(
    (barCount: number): { fromTime: UTCTimestamp; lastTime: UTCTimestamp } | null => {
      const main = mainChart.current;
      const sub = subChart.current;
      if (!main || !sub) return null;
      syncing.current = true;
      try {
        main.timeScale().applyOptions({ rightOffset: CHART_DEFAULT_RIGHT_OFFSET });
        sub.timeScale().applyOptions({ rightOffset: CHART_DEFAULT_RIGHT_OFFSET });
        const data = candleDataRef.current;
        if (data && data.length > CHART_INITIAL_VISIBLE_BARS) {
          const len = data.length;
          const fromTime = data[len - CHART_INITIAL_VISIBLE_BARS].time;
          const lastTime = data[len - 1].time;
          const applied = applyCandleWindow(main, fromTime, lastTime, CHART_DEFAULT_RIGHT_OFFSET);
          try {
            applyCandleWindow(sub, fromTime, lastTime, CHART_DEFAULT_RIGHT_OFFSET);
          } catch {
            // 副图数据尚未落定时忽略，后续复核会再对齐
          }
          if (applied) return { fromTime, lastTime };
        }
        const initialRange = computeInitialLogicalRange(barCount);
        if (initialRange) {
          main.timeScale().setVisibleLogicalRange(initialRange);
          sub.timeScale().setVisibleLogicalRange(initialRange);
        } else {
          main.timeScale().fitContent();
          sub.timeScale().fitContent();
        }
        return null;
      } finally {
        syncing.current = false;
      }
    },
    [],
  );

  const resetView = useCallback(() => {
    mainChart.current?.priceScale('right').applyOptions({ autoScale: true });
    const timeWindow = applyInitialViewport(barCountRef.current);
    fittedWindowRef.current = timeWindow ? { ...timeWindow, until: performance.now() + 1000 } : null;
  }, [applyInitialViewport]);

  useEffect(() => {
    if (!mainRef.current || !subRef.current) return;
    const mainHost = mainRef.current;
    const subHost = subRef.current;

    const common = {
      layout: {
        background: { type: ColorType.Solid, color: P.background },
        textColor: P.text,
      },
      grid: {
        vertLines: { color: P.grid },
        horzLines: { color: P.grid },
      },
      rightPriceScale: { borderColor: P.border },
      localization: {
        locale: 'zh-CN',
        timeFormatter: formatCrosshairTime,
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: {
          color: P.crosshair,
          style: LineStyle.Dashed,
          width: 1,
          labelVisible: true,
        },
        // Horizontal guide + price label: hovering shows the price under the cursor.
        horzLine: {
          visible: true,
          color: P.crosshair,
          style: LineStyle.Dashed,
          width: 1,
          labelVisible: true,
        },
      },
      timeScale: {
        borderColor: P.border,
        rightOffset: CHART_DEFAULT_RIGHT_OFFSET,
        // Free panning: the user may drag past the first or the last bar (blank space).
        fixLeftEdge: false,
        fixRightEdge: false,
        minBarSpacing: 2,
        // 盘中周期显示 HH:mm；日线及以上不显示时间（下面按实际 K 线间隔动态切换）。
        timeVisible: false,
        secondsVisible: false,
        tickMarkFormatter: formatTickMark,
      },
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: true,
      },
      handleScale: {
        mouseWheel: true,
        pinch: true,
        axisPressedMouseMove: true,
        axisDoubleClickReset: true,
      },
    } as const;

    // 显式关闭 autoSize，完全由 ResizeObserver + height effect 通过 chart.resize(w, h) 控制尺寸，
    // 消除 lightweight-charts v5 autoSize 冲突告警并避免 chart.applyOptions 级联触发 series._internal_applyOptions。
    const main = createChart(mainHost, {
      ...common,
      width: mainHost.clientWidth || 800,
      height: activeMainHeightRef.current || CHART_DEFAULT_HEIGHT,
      autoSize: false,
    });
    const sub = createChart(subHost, {
      ...common,
      width: subHost.clientWidth || 800,
      height: activeSubHeightRef.current || CHART_SUB_HEIGHT,
      autoSize: false,
    });
    // 开发期调试钩子：E2E 用它精确读取可视区间（生产构建不注入）
    if (import.meta.env.DEV) {
      (globalThis as unknown as { __chartDebug?: unknown }).__chartDebug = {
        main,
        sub,
        range: () => main.timeScale().getVisibleLogicalRange(),
      };
    }
    mainChart.current = main;
    subChart.current = sub;
    fittedFor.current = '';
    prevLenRef.current = 0;

    mainBundle.current = {
      candles: main.addSeries(CandlestickSeries, {
        upColor: P.up,
        downColor: P.down,
        borderVisible: false,
        wickUpColor: P.upWick,
        wickDownColor: P.downWick,
      }),
      ma: [],
      ema: [],
      boll: [],
    };
    subBundle.current = { kind: 'off', series: [] };
    customMainBundle.current.clear();
    customSpecSigRef.current.clear();

    // ---- 主图垂直自由拖动（与库原生水平拖动并存，实现 TradingView 2D 任意方向平移） ----
    let vDrag: {
      startY: number;
      plotHeight: number;
      startRange: { from: number; to: number };
      moved: boolean;
    } | null = null;

    const endVerticalDrag = () => {
      if (!vDrag) return;
      vDrag = null;
      mainHost.style.cursor = 'grab';
    };

    const onMainMouseDown = (ev: MouseEvent) => {
      if (ev.button !== 0) return;
      const rect = mainHost.getBoundingClientRect();
      const localX = ev.clientX - rect.left;
      const localY = ev.clientY - rect.top;
      const psWidth = Math.max(64, main.priceScale('right').width() || 64);
      if (!isInsideMainPlotArea(localX, localY, rect.width, rect.height, psWidth, 28)) {
        return;
      }
      const startRange = main.priceScale('right').getVisibleRange();
      if (!startRange) return;
      vDrag = {
        startY: ev.clientY,
        plotHeight: Math.max(1, rect.height - 28),
        startRange: { from: startRange.from, to: startRange.to },
        moved: false,
      };
      mainHost.style.cursor = 'grabbing';
    };

    const onWindowMouseMove = (ev: MouseEvent) => {
      if (!vDrag) return;
      const dy = ev.clientY - vDrag.startY;
      if (!vDrag.moved && Math.abs(dy) >= 3) {
        vDrag.moved = true;
        main.priceScale('right').applyOptions({ autoScale: false });
      }
      if (vDrag.moved) {
        const next = shiftPriceRangeByDrag(vDrag.startRange, dy, vDrag.plotHeight);
        main.priceScale('right').setVisibleRange(next);
      }
    };

    mainHost.style.cursor = 'grab';
    mainHost.addEventListener('mousedown', onMainMouseDown);
    window.addEventListener('mousemove', onWindowMouseMove);
    window.addEventListener('mouseup', endVerticalDrag);
    window.addEventListener('blur', endVerticalDrag);

    const markSubDrive = () => {
      subDriveUntilRef.current = performance.now() + 600;
    };
    const onSubPointerMove = (ev: PointerEvent) => {
      if (ev.buttons !== 0) markSubDrive();
    };
    subHost.addEventListener('pointerdown', markSubDrive);
    subHost.addEventListener('pointermove', onSubPointerMove);
    subHost.addEventListener('wheel', markSubDrive, { passive: true });

    const applyRange = (target: IChartApi, source: IChartApi) => {
      syncing.current = true;
      try {
        // 两图序列跨度可能不同（研究层/历史层），逻辑索引不能直接复制；
        // 用可见时间窗映射到目标图自己的索引域，保留两侧留白宽度。
        // 映射失败（目标图还没数据）时直接跳过，交给后续复核。
        syncVisibleByTime(target, source);
      } finally {
        syncing.current = false;
      }
    };

    const onMainRange = (range: LogicalRange | null) => {
      if (!range || syncing.current) return;
      applyRange(sub, main);
      // Near left edge → ask parent to prepend older history (only after initial viewport is ready).
      if (range.from < 8 && fittedFor.current !== '' && barCountRef.current > 0) {
        onNeedOlderRef.current?.();
      }
    };
    const onSubRange = (range: LogicalRange | null) => {
      if (!range || syncing.current) return;
      // setData 期间副图会短暂落在自身的 fit 区间（空序列时甚至是负数区间），
      // 这类程序性变化不能反向写入主图，否则切换周期后视口会贴到最左。
      if (performance.now() > subDriveUntilRef.current) return;
      applyRange(main, sub);
      if (range.from < 8 && fittedFor.current !== '' && barCountRef.current > 0) {
        onNeedOlderRef.current?.();
      }
    };
    main.timeScale().subscribeVisibleLogicalRangeChange(onMainRange);
    sub.timeScale().subscribeVisibleLogicalRangeChange(onSubRange);

    const hideCrosshairBridge = () => {
      if (crosshairBridgeRef.current) {
        crosshairBridgeRef.current.style.display = 'none';
      }
    };

    const updateCrosshairBridge = (
      sourceRef: RefObject<HTMLDivElement | null>,
      point?: { x: number; y: number },
    ) => {
      const bridge = crosshairBridgeRef.current;
      const stack = stackRef.current;
      const mainHostEl = mainRef.current;
      const subHost = subRef.current;
      if (!bridge || !stack || !mainHostEl || !subHost || !point) {
        hideCrosshairBridge();
        return;
      }

      const stackRect = stack.getBoundingClientRect();
      const sourceRect = sourceRef.current?.getBoundingClientRect();
      const mainRect = mainHostEl.getBoundingClientRect();
      const subRect = subHost.getBoundingClientRect();
      if (!sourceRect || stackRect.width <= 0) {
        hideCrosshairBridge();
        return;
      }

      const gapTop = mainRect.bottom - stackRect.top;
      const gapHeight = subRect.top - mainRect.bottom;
      if (gapHeight <= 0) {
        hideCrosshairBridge();
        return;
      }

      bridge.style.display = 'block';
      bridge.style.left = `${sourceRect.left - stackRect.left + point.x}px`;
      bridge.style.top = `${gapTop}px`;
      bridge.style.height = `${gapHeight}px`;
    };

    /** 主图/副图任一 crosshair 移动都驱动浮动 legend（无命中回落到最后一根）。 */
    const updateHover = (param: MouseEventParams<Time>) => {
      if (param.time == null) {
        setHover(null);
        return;
      }
      const ts = param.time as number;
      const found = candleByTimeRef.current.get(ts);
      const events = studiesRef.current?.eventsByTime.get(ts) ?? [];
      setHover(found ? { candle: found, ts, events } : null);
    };

    const onMainCrosshair = (param: MouseEventParams<Time>) => {
      updateHover(param);
      if (syncingCrosshair.current) return;
      const targetBundle = subBundle.current;
      const targetSeries = targetBundle?.series[0];
      if (!targetSeries) {
        sub.clearCrosshairPosition();
        hideCrosshairBridge();
        return;
      }
      syncingCrosshair.current = true;
      let synced = false;
      try {
        synced = syncCrosshairToChart(sub, targetSeries, param);
      } finally {
        syncingCrosshair.current = false;
      }
      if (synced) updateCrosshairBridge(mainRef, param.point);
      else hideCrosshairBridge();
    };

    const onSubCrosshair = (param: MouseEventParams<Time>) => {
      updateHover(param);
      if (syncingCrosshair.current) return;
      const sourceSeries = mainBundle.current?.candles;
      if (!sourceSeries) return;
      syncingCrosshair.current = true;
      let synced = false;
      try {
        synced = syncCrosshairToChart(main, sourceSeries, param);
      } finally {
        syncingCrosshair.current = false;
      }
      if (synced) updateCrosshairBridge(subRef, param.point);
      else hideCrosshairBridge();
    };
    main.subscribeCrosshairMove(onMainCrosshair);
    sub.subscribeCrosshairMove(onSubCrosshair);

    const syncSizes = () => {
      const mainW = mainHost.clientWidth;
      if (mainW > 0) main.resize(mainW, activeMainHeightRef.current);
      const subW = subHost.clientWidth;
      if (subW > 0) sub.resize(subW, activeSubHeightRef.current);
    };

    let sizeObserver: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      sizeObserver = new ResizeObserver(syncSizes);
      sizeObserver.observe(mainHost);
      sizeObserver.observe(subHost);
    }

    const onResize = () => {
      setViewportWidth(window.innerWidth);
      if (!sizeObserver) syncSizes();
    };
    window.addEventListener('resize', onResize);

    return () => {
      sizeObserver?.disconnect();
      mainHost.removeEventListener('mousedown', onMainMouseDown);
      subHost.removeEventListener('pointerdown', markSubDrive);
      subHost.removeEventListener('pointermove', onSubPointerMove);
      subHost.removeEventListener('wheel', markSubDrive);
      window.removeEventListener('mousemove', onWindowMouseMove);
      window.removeEventListener('mouseup', endVerticalDrag);
      window.removeEventListener('blur', endVerticalDrag);
      window.removeEventListener('resize', onResize);
      main.timeScale().unsubscribeVisibleLogicalRangeChange(onMainRange);
      sub.timeScale().unsubscribeVisibleLogicalRangeChange(onSubRange);
      main.unsubscribeCrosshairMove(onMainCrosshair);
      sub.unsubscribeCrosshairMove(onSubCrosshair);
      main.remove();
      sub.remove();
      mainChart.current = null;
      subChart.current = null;
      mainBundle.current = null;
      subBundle.current = null;
      prevSubTimesSigRef.current = '';
    };
  }, []);

  /** 同步全局语言到 lightweight-charts 本地化设置。 */
  useEffect(() => {
    const locale = lang === 'en' ? 'en-US' : 'zh-CN';
    for (const chart of [mainChart.current, subChart.current]) {
      chart?.applyOptions({ localization: { locale, timeFormatter: formatCrosshairTime } });
    }
  }, [lang]);

  /** 持久化标准/放大高度模式。 */
  useEffect(() => {
    saveChartSizeMode(sizeMode);
  }, [sizeMode]);

  /** 全屏模式：锁定 body 滚动、添加 body.tp-chart-fullscreen 隐藏主站顶栏/侧栏并支持 Esc 退出。 */
  useEffect(() => {
    if (!isFullscreen) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    document.body.classList.add('tp-chart-fullscreen');
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key !== 'Escape') return;
      if (document.querySelector('.study-modal-overlay')) return;
      setIsFullscreen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.classList.remove('tp-chart-fullscreen');
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [isFullscreen]);

  /** 全屏容器尺寸监听：动态计算并分配主图/副图高度，铺满整个视口。 */
  useEffect(() => {
    if (!isFullscreen) {
      setFullscreenHeights(null);
      return;
    }
    const panes = panesRef.current;
    if (!panes) return;
    const hasSub = subIndicator !== 'off';
    const measure = () => {
      const totalH = panes.clientHeight;
      if (totalH <= 0) return;
      // 每个 .chart-shell 在全屏下的上下 padding + border 约 18px，主副图间距 8px
      const shellChrome = hasSub ? 36 : 18;
      const gap = 8;
      setFullscreenHeights(computeFullscreenPaneHeights(totalH - shellChrome, hasSub, gap));
    };
    measure();
    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(measure);
      ro.observe(panes);
    }
    window.addEventListener('resize', measure);
    return () => {
      ro?.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [isFullscreen, subIndicator]);

  /** 同步最新高度到主副图实例（统一使用 chart.resize，零 autoSize 警告）。 */
  useEffect(() => {
    if (mainChart.current) {
      const w = mainRef.current?.clientWidth || 800;
      mainChart.current.resize(w, activeMainHeight);
    }
    if (subChart.current) {
      const w = subRef.current?.clientWidth || 800;
      subChart.current.resize(w, activeSubHeight);
    }
  }, [activeMainHeight, activeSubHeight, isFullscreen, subIndicator]);

  /** 底部拖拽调高手柄：支持 360px ~ 960px 自由拖拽主图高度。 */
  const onResizeHandleMouseDown = useCallback(
    (ev: React.MouseEvent<HTMLDivElement>) => {
      if (isFullscreen) return;
      ev.preventDefault();
      const startY = ev.clientY;
      const startH = activeMainHeight;
      const prevSelect = document.body.style.userSelect;
      document.body.style.userSelect = 'none';
      const onMove = (moveEv: MouseEvent) => {
        setCustomHeight(clampChartHeight(startH + (moveEv.clientY - startY)));
      };
      const onUp = () => {
        document.body.style.userSelect = prevSelect;
        window.removeEventListener('mousemove', onMove);
        window.removeEventListener('mouseup', onUp);
      };
      window.addEventListener('mousemove', onMove);
      window.addEventListener('mouseup', onUp);
    },
    [activeMainHeight, isFullscreen],
  );

  /** 右侧留白开关：只在切换时改 timeScale 的 fixRightEdge，不动数据与默认视口。 */
  useEffect(() => {
    for (const chart of [mainChart.current, subChart.current]) {
      chart?.timeScale().applyOptions({ fixRightEdge: !freeRight });
    }
  }, [freeRight]);
  useEffect(() => {
    // 切换标的/周期时恢复价格轴自动缩放
    mainChart.current?.priceScale('right').applyOptions({ autoScale: true });
    // 记录切换瞬间 props 里的旧数据签名：新周期的数据与旧数据可能共享部分 openTime
    // （例如 1d 的 00:00 也是 5m 的 00:00），仅凭 openTime 判序列身份会误判，
    // 故先用签名拦住旧数据，等真正的新周期数据到达后再 fit。
    // candles 有意保持非响应式：这里只采样"切换瞬间"的旧数据，不随 candles 变化重跑。
    staleSigRef.current = dataSignature(sortedCandles(candles));
    fittedFor.current = '';
    prevLenRef.current = 0;
    prevSeriesSpanRef.current = null;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resetKey]);

  useEffect(() => {
    const main = mainChart.current;
    const sub = subChart.current;
    const mb = mainBundle.current;
    if (!main || !sub || !mb) return;

    const sorted = sortedCandles(candles);
    const times = candleTimes(sorted);
    const sig = dataSignature(sorted);
    const mainRangeBefore = main.timeScale().getVisibleLogicalRange();
    // resetKey 已切换但 props 里仍是旧周期的数据（新数据尚未到达）：不 fit、不记录，
    // 保持上一周期的内容；新数据到达（sig 变化）后才走首次绘制分支。
    // 空数据是例外：必须继续走 setData([]) 把旧周期画布清掉，否则回放会话加载中
    // 会留下上一段实时 K 线，看起来像“回放里出现了未来数据”。
    if (
      sorted.length > 0 &&
      fittedFor.current === '' &&
      staleSigRef.current !== null &&
      sig === staleSigRef.current
    ) {
      return;
    }
    barCountRef.current = sorted.length;
    const byTime = new Map<number, Candle>();
    for (const c of sorted) byTime.set(toTs(c.openTime), c);
    candleByTimeRef.current = byTime;
    candleTimeSetRef.current = new Set(byTime.keys());
    // 盘中周期时间轴显示 HH:mm（否则 5m/15m 轴上只会重复同一天的日期）；
    // 日线及以上保持只显示日期。两条时间轴必须用同一套格式。
    const intraday = isIntradayCandles(sorted);
    if (timeVisibleRef.current !== intraday) {
      timeVisibleRef.current = intraday;
      main.timeScale().applyOptions({ timeVisible: intraday, secondsVisible: false });
      sub.timeScale().applyOptions({ timeVisible: intraday, secondsVisible: false });
    }
    // 标记只在「时间能对上已加载 K 线」时上图；首/末根或数量变化后要让标记重新过滤一次，
    // 否则历史页补进来的 K 线到达时，先前被过滤掉的标记不会自己回来。
    const timesSig =
      sorted.length === 0
        ? ''
        : `${sorted.length}:${sorted[0].openTime}:${sorted[sorted.length - 1].openTime}`;
    if (timesSig !== candleTimesSigRef.current) {
      candleTimesSigRef.current = timesSig;
      setCandleTimesVersion((version) => version + 1);
    }

    const showMa = mainIndicators.includes('MA');
    const showEma = mainIndicators.includes('EMA');
    const showBoll = mainIndicators.includes('BOLL');

    const colorMap = studies?.candleColors;
    const seriesData = sorted.map((c) => {
      const time = toTs(c.openTime);
      const color = colorMap?.get(time);
      if (color) {
        return {
          time,
          open: Number(c.open),
          high: Number(c.high),
          low: Number(c.low),
          close: Number(c.close),
          color,
          borderColor: color,
          wickColor: color,
        };
      }
      return {
        time,
        open: Number(c.open),
        high: Number(c.high),
        low: Number(c.low),
        close: Number(c.close),
      };
    });
    // 盘中最常见的是「只有末根在动」：同长度、前缀完全一致时只 update 末根，
    // 不整段 setData（2,000 根时全量重设一次约 20ms，超过 16ms 预算）。
    const prevData = candleDataRef.current;
    const isLastBarOnlyUpdate =
      prevData !== null &&
      prevData.length === seriesData.length &&
      seriesData.length > 0 &&
      sameCandlePrefix(prevData, seriesData);

    const basicLineOpts = (
      indKey: BasicIndicatorKey,
      seriesKey: string,
      fallbackColor: string,
      fallbackWidth: 1 | 2 | 3 = 1,
      fallbackLineStyle: 'solid' | 'dashed' | 'dotted' = 'solid',
    ) => {
      const st = basicIndicatorConfig?.[indKey]?.style?.[seriesKey];
      return {
        visible: st?.visible ?? true,
        color: st?.color ?? fallbackColor,
        lineWidth: (st?.lineWidth ?? fallbackWidth) as LineWidth,
        lineStyle: toChartLineStyleCode(st?.lineStyle ?? fallbackLineStyle) as LineStyle,
      };
    };

    // 整个多序列 setData 期间保持 syncing=true，防止 setData 引发主副图相互回写 logicalRange
    // 或误触 onNeedOlderData；并且全量重设前清理 crosshair、先 setData 后 applyOptions，
    // 根治 lightweight-charts 5.x 在多序列重排索引瞬间由 _internal_updateCrosshair →
    // hitTestPane → _internal__updateOptions → SeriesBarColorer.Histogram 触发 ensureNotNull 崩溃。
    syncing.current = true;
    try {
      if (isLastBarOnlyUpdate) {
        mb.candles.update(seriesData[seriesData.length - 1]);
      } else {
        main.clearCrosshairPosition();
        mb.candles.setData(seriesData);
      }
      candleDataRef.current = seriesData;

      if (showMa && maSeries) {
        const keys = ['ma5', 'ma10', 'ma20'] as const;
        const colors = ['#b46a46', '#c88735', '#5a4b43'] as const;
        const widths = [1, 1, 2] as const;
        if (mb.ma.length === 0) {
          // 颜色与后端 BuiltinIndicatorCatalog 目录互为镜像——改任一处需同步另一处
          keys.forEach((key, i) => {
            mb.ma.push(
              main.addSeries(LineSeries, {
                ...basicLineOpts('MA', key, colors[i], widths[i], 'solid'),
                priceLineVisible: false,
                lastValueVisible: false,
              }),
            );
          });
        }
        mb.ma.forEach((line, i) => {
          line.setData(alignLine(times, maSeries?.points, keys[i]));
        });
        mb.ma.forEach((line, i) => {
          line.applyOptions(basicLineOpts('MA', keys[i], colors[i], widths[i], 'solid'));
        });
      } else if (mb.ma.length > 0) {
        for (const s of mb.ma) {
          try {
            main.removeSeries(s);
          } catch {
            /* disposed */
          }
        }
        mb.ma = [];
      }

      if (showEma && emaSeries) {
        const keys = ['ema5', 'ema10', 'ema20'] as const;
        const colors = ['#7c5cbf', '#2f6fed', '#b5496c'] as const;
        const widths = [1, 1, 2] as const;
        if (mb.ema.length === 0) {
          keys.forEach((key, i) => {
            mb.ema.push(
              main.addSeries(LineSeries, {
                ...basicLineOpts('EMA', key, colors[i], widths[i], 'solid'),
                priceLineVisible: false,
                lastValueVisible: false,
              }),
            );
          });
        }
        mb.ema.forEach((line, i) => {
          line.setData(alignLine(times, emaSeries?.points, keys[i]));
        });
        mb.ema.forEach((line, i) => {
          line.applyOptions(basicLineOpts('EMA', keys[i], colors[i], widths[i], 'solid'));
        });
      } else if (mb.ema.length > 0) {
        for (const s of mb.ema) {
          try {
            main.removeSeries(s);
          } catch {
            /* disposed */
          }
        }
        mb.ema = [];
      }

      if (showBoll && bollSeries) {
        const keys = ['upper', 'mid', 'lower'] as const;
        const colors = ['#8a7a70', '#b46a46', '#8a7a70'] as const;
        const styles = ['solid', 'dashed', 'solid'] as const;
        if (mb.boll.length === 0) {
          keys.forEach((key, i) => {
            mb.boll.push(
              main.addSeries(LineSeries, {
                ...basicLineOpts('BOLL', key, colors[i], 1, styles[i]),
                priceLineVisible: false,
                lastValueVisible: false,
              }),
            );
          });
        }
        mb.boll.forEach((line, i) => {
          line.setData(alignLine(times, bollSeries?.points, keys[i]));
        });
        mb.boll.forEach((line, i) => {
          line.applyOptions(basicLineOpts('BOLL', keys[i], colors[i], 1, styles[i]));
        });
      } else if (mb.boll.length > 0) {
        for (const s of mb.boll) {
          try {
            main.removeSeries(s);
          } catch {
            /* disposed */
          }
        }
        mb.boll = [];
      }

      // ---- 自定义指标：主图叠加（按 id 增删 series；histogram 用独立底部轴，避免量纲压扁价格轴） ----
      const specSignature = (specs: CustomIndicatorSeriesSpec[]) =>
        specs.map((s) => `${s.key}:${s.type}`).join(',');
      const wantedCustom = new Map(
        (customMainSeries ?? []).map((c) => [c.id, c] as const),
      );
      for (const [id, seriesArr] of [...customMainBundle.current.entries()]) {
        const want = wantedCustom.get(id);
        const specsChanged =
          want !== undefined &&
          customSpecSigRef.current.get(id) !== specSignature(want.specs);
        if (!want || specsChanged) {
          for (const s of seriesArr) {
            try {
              main.removeSeries(s);
            } catch {
              /* disposed */
            }
          }
          customMainBundle.current.delete(id);
          if (specsChanged) customSpecSigRef.current.set(id, specSignature(want!.specs));
        }
      }
      for (const [id, custom] of wantedCustom) {
        let seriesArr = customMainBundle.current.get(id);
        if (!seriesArr) {
          seriesArr = custom.specs.map((spec) =>
            spec.type === 'histogram'
              ? main.addSeries(HistogramSeries, {
                  color: spec.color ?? '#7a6ff0',
                  priceScaleId: 'custom-overlay', // 独立覆盖轴（成交量式）
                  priceLineVisible: false,
                  lastValueVisible: false,
                })
              : main.addSeries(LineSeries, {
                  color: spec.color ?? '#7a6ff0',
                  lineWidth: 1,
                  priceLineVisible: false,
                  lastValueVisible: false,
                }),
          );
          customMainBundle.current.set(id, seriesArr);
          customSpecSigRef.current.set(id, specSignature(custom.specs));
          try {
            // priceScale(id) 会对不存在的自定义刻度直接抛错（例如只有 line 系列、
            // 从未创建 custom-overlay 时），不能让它中断整个数据效果。
            const overlayScale = main.priceScale('custom-overlay');
            if (overlayScale) {
              overlayScale.applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
            }
          } catch {
            /* custom-overlay 刻度不存在（本系列无 histogram）时忽略 */
          }
        }
        custom.specs.forEach((spec, i) => {
          const s = seriesArr![i];
          if (!s) return;
          s.setData(
            spec.type === 'histogram'
              ? alignHist(times, custom.points, spec.key, {
                  up: spec.color ?? '#7a6ff0',
                  down: spec.color ?? '#7a6ff0',
                })
              : alignLine(times, custom.points, spec.key),
          );
        });
      }

      const nextKind = resolveSubKind(subIndicator, macdSeries, kdjSeries, rsiSeries, customSubSeries);
      let sb = subBundle.current;
      let subRebuilt = false;

      if (!sb || sb.kind !== nextKind) {
        subRebuilt = true;
        sub.clearCrosshairPosition();
        clearSub(sub, sb);
        if (nextKind === 'MACD') {
          sb = {
            kind: 'MACD',
            series: [
              sub.addSeries(LineSeries, { color: '#b46a46', lineWidth: 1 }),
              sub.addSeries(LineSeries, { color: '#c88735', lineWidth: 1 }),
              sub.addSeries(HistogramSeries, { color: P.up }),
            ],
          };
        } else if (nextKind === 'KDJ') {
          sb = {
            kind: 'KDJ',
            series: (['#b46a46', '#c88735', '#5a4b43'] as const).map((color) =>
              sub.addSeries(LineSeries, { color, lineWidth: 1 }),
            ),
          };
        } else if (nextKind === 'RSI') {
          const rsiLine = sub.addSeries(LineSeries, { color: '#7c5cbf', lineWidth: 1 });
          // 超买/超卖参考线（30/70）
          rsiLine.createPriceLine({
            price: 70,
            color: 'rgba(138,122,112,0.6)',
            lineWidth: 1,
            lineStyle: LineStyle.Dashed,
            axisLabelVisible: true,
            title: '70',
          });
          rsiLine.createPriceLine({
            price: 30,
            color: 'rgba(138,122,112,0.6)',
            lineWidth: 1,
            lineStyle: LineStyle.Dashed,
            axisLabelVisible: true,
            title: '30',
          });
          sb = { kind: 'RSI', series: [rsiLine] };
        } else if (nextKind.startsWith('custom:')) {
          // 自定义指标按 specs 通用渲染：line → LineSeries；histogram → HistogramSeries
          sb = {
            kind: nextKind,
            series: (customSubSeries?.specs ?? []).map((spec) =>
              spec.type === 'histogram'
                ? sub.addSeries(HistogramSeries, { color: spec.color ?? '#7a6ff0' })
                : sub.addSeries(LineSeries, {
                    color: spec.color ?? '#7a6ff0',
                    lineWidth: 1,
                  }),
            ),
          };
        } else if (nextKind === 'placeholder') {
          sb = {
            kind: 'placeholder',
            series: [
              sub.addSeries(LineSeries, {
                color: 'rgba(0,0,0,0)',
                lastValueVisible: false,
                priceLineVisible: false,
                crosshairMarkerVisible: false,
              }),
            ],
          };
        } else {
          sb = { kind: 'off', series: [] };
        }
        subBundle.current = sb;
      }

      sb = subBundle.current!;
      if (subRebuilt || prevSubTimesSigRef.current !== sig) {
        sub.clearCrosshairPosition();
      }
      if (sb.kind === 'MACD' && sb.series.length >= 3) {
        const histStyle = basicIndicatorConfig?.MACD?.style?.hist;
        const histUpColor = histStyle?.color ?? P.up;
        // 必须先完成全部 series.setData 再 applyOptions，避免第一个 setData 重排索引时
        // 已标记 _optionsInvalidated 的 HistogramSeries 在 hitTest 阶段查不到旧索引而抛错。
        sb.series[0].setData(alignLine(times, macdSeries?.points, 'dif'));
        sb.series[1].setData(alignLine(times, macdSeries?.points, 'dea'));
        sb.series[2].setData(
          alignHist(times, macdSeries?.points, 'hist', { up: histUpColor, down: P.down }),
        );
        (sb.series[0] as ISeriesApi<'Line'>).applyOptions(
          basicLineOpts('MACD', 'dif', '#b46a46', 2, 'solid'),
        );
        (sb.series[1] as ISeriesApi<'Line'>).applyOptions(
          basicLineOpts('MACD', 'dea', '#c88735', 1, 'solid'),
        );
        (sb.series[2] as ISeriesApi<'Histogram'>).applyOptions({
          visible: histStyle?.visible ?? true,
          color: histUpColor,
        });
      } else if (sb.kind === 'KDJ' && sb.series.length >= 3) {
        const keys = ['k', 'd', 'j'] as const;
        const colors = ['#b46a46', '#c88735', '#5a4b43'] as const;
        const widths = [2, 1, 1] as const;
        const styles = ['solid', 'solid', 'dashed'] as const;
        sb.series.forEach((s, i) => {
          s.setData(alignLine(times, kdjSeries?.points, keys[i]));
        });
        sb.series.forEach((s, i) => {
          (s as ISeriesApi<'Line'>).applyOptions(
            basicLineOpts('KDJ', keys[i], colors[i], widths[i], styles[i]),
          );
        });
      } else if (sb.kind === 'RSI' && sb.series[0]) {
        sb.series[0].setData(alignLine(times, rsiSeries?.points, 'rsi'));
        (sb.series[0] as ISeriesApi<'Line'>).applyOptions(
          basicLineOpts('RSI', 'rsi', '#7c5cbf', 2, 'solid'),
        );
      } else if (sb.kind.startsWith('custom:') && customSubSeries) {
        customSubSeries.specs.forEach((spec, i) => {
          const s = sb!.series[i];
          if (!s) return;
          s.setData(
            spec.type === 'histogram'
              ? alignHist(times, customSubSeries.points, spec.key, {
                  up: spec.color ?? '#7a6ff0',
                  down: spec.color ?? '#7a6ff0',
                })
              : alignLine(times, customSubSeries.points, spec.key),
          );
        });
      } else if (sb.kind === 'placeholder' && sb.series[0]) {
        sb.series[0].setData(times.map((time) => ({ time })));
      }
      prevSubTimesSigRef.current = sig;
    } finally {
      syncing.current = false;
    }

    const fitBoth = () => {
      const timeWindow = applyInitialViewport(sorted.length);
      fittedWindowRef.current = timeWindow ? { ...timeWindow, until: performance.now() + 1000 } : null;
      fittedFor.current = sig;
      prevLenRef.current = sorted.length;
      prevSeriesSpanRef.current = sorted.length
        ? { first: sorted[0].openTime, last: sorted[sorted.length - 1].openTime, len: sorted.length }
        : null;
      // 「右侧留白」（fixRightEdge=false）下，首帧写入的初始区间会被随后的选项/重排推进到
      // 未来空白区（画面只剩最左一根 K 线、右侧一片空白）。这里在下一帧与 300ms 后各复核一次：
      // 若视口右界明显越过「最后一根 + rightOffset」，说明被推走，重新落到初始区间。
      const reassert = () => {
        const main = mainChart.current;
        const sub = subChart.current;
        if (!main) return;
        const ts = main.timeScale();
        syncing.current = true;
        try {
          if (timeWindow) {
            // 时间窗目标：不论研究层把索引域撑多长，都落回「最后 N 根 K 线 + 右侧留白」。
            const targetTo = ts.timeToIndex(timeWindow.lastTime, true);
            const current = ts.getVisibleLogicalRange();
            if (targetTo == null || !current || current.to <= targetTo + 2) return;
            applyCandleWindow(main, timeWindow.fromTime, timeWindow.lastTime, CHART_DEFAULT_RIGHT_OFFSET);
            if (sub) {
              try {
                applyCandleWindow(sub, timeWindow.fromTime, timeWindow.lastTime, CHART_DEFAULT_RIGHT_OFFSET);
              } catch {
                /* disposed */
              }
            }
            return;
          }
          // 数据不足一屏（fitContent 分支）：沿用按根数的复核。
          const latest = computeInitialLogicalRange(barCountRef.current);
          if (!latest) return;
          const current = ts.getVisibleLogicalRange();
          if (!current || current.to <= latest.to + 2) return;
          ts.setVisibleLogicalRange(latest);
          sub?.timeScale().setVisibleLogicalRange(latest);
        } catch {
          /* disposed */
        } finally {
          syncing.current = false;
        }
      };
      requestAnimationFrame(reassert);
      window.setTimeout(reassert, 300);
    };

    // 序列身份判定：上一轮绘制的数据范围在新数据中的落点决定视口策略。
    // 真正的向左翻页（历史前插）里旧bars的相对顺序不变且跨度 == prevLen（前插数 = idxFirst）；
    // 追加新bar时跨度停在开头；而切换周期/标的会替换整个序列（旧首bar找不到或跨度对不上），
    // 此时必须按"首次绘制"重新应用清晰初始视口。
    const prevSpan = prevSeriesSpanRef.current;
    let sameSeries = false;
    let prepended = 0;
    // len >= 12: a degenerate 1-2 bar overlap (period-switch transient) proves nothing —
    // only a meaningful previous viewport is worth keeping stable.
    if (prevSpan && prevSpan.len >= 12 && sorted.length > 0) {
      const idxFirst = sorted.findIndex((c) => c.openTime === prevSpan.first);
      if (idxFirst >= 0) {
        const idxLast = sorted.findIndex((c) => c.openTime === prevSpan.last);
        if (idxLast >= idxFirst && idxLast - idxFirst + 1 === prevSpan.len) {
          sameSeries = true;
          prepended = idxFirst;
        }
      }
    }

    if (!sameSeries || fittedFor.current === '') {
      // First paint for this resetKey (or the series was replaced)
      staleSigRef.current = null;
      if ((mainRef.current?.clientWidth ?? 0) < 40) {
        requestAnimationFrame(() => requestAnimationFrame(fitBoth));
      } else {
        fitBoth();
      }
      return;
    }

    // Prepended older bars: shift logical range so the viewport stays put.
    if (prepended > 0 && mainRangeBefore) {
      const shifted = computePrependedLogicalRange(mainRangeBefore, prepended, sorted.length);
      syncing.current = true;
      try {
        main.timeScale().setVisibleLogicalRange(shifted);
        sub.timeScale().setVisibleLogicalRange(shifted);
      } finally {
        syncing.current = false;
      }
      fittedFor.current = sig;
      prevLenRef.current = sorted.length;
      prevSeriesSpanRef.current = sorted.length
        ? { first: sorted[0].openTime, last: sorted[sorted.length - 1].openTime, len: sorted.length }
        : null;
      return;
    }

    const win =
      fittedWindowRef.current && performance.now() < fittedWindowRef.current.until
        ? fittedWindowRef.current
        : null;
    const keep = mainRangeBefore ?? main.timeScale().getVisibleLogicalRange();
    // 初次加载时分批到达的 K 线（先 300 根、后补齐更多）：上一轮视口还贴在最后一根
    // （含 rightOffset 余量）时继续跟随尾部，否则保持原位（用户已经在看历史）。
    const prevLastIndex = prevSpan ? prevSpan.len - 1 + CHART_DEFAULT_RIGHT_OFFSET : -1;
    const appended = prevSpan ? sorted.length - prevSpan.len : 0;
    const followedTail =
      keep != null && appended > 0 && keep.to >= prevLastIndex - 2;
    if (followTail && keep != null && appended > 0) {
      // 回放播放：追加 K 线时平移同一段逻辑区间，保持缩放比例并始终看到最新一根，
      // 避免旧视口停在已推进过去的区间、最新 K 线跑到画布外。
      syncing.current = true;
      try {
        const next = { from: keep.from + appended, to: keep.to + appended };
        main.timeScale().setVisibleLogicalRange(next);
        sub.timeScale().setVisibleLogicalRange(next);
        main.priceScale('right').applyOptions({ autoScale: true });
      } finally {
        syncing.current = false;
      }
    } else if (followedTail) {
      applyInitialViewport(sorted.length);
    } else if (win) {
      syncing.current = true;
      try {
        applyCandleWindow(main, win.fromTime, win.lastTime, CHART_DEFAULT_RIGHT_OFFSET);
        try {
          applyCandleWindow(sub, win.fromTime, win.lastTime, CHART_DEFAULT_RIGHT_OFFSET);
        } catch {
          /* 副图数据尚未落定 */
        }
      } finally {
        syncing.current = false;
      }
    } else if (keep) {
      syncing.current = true;
      try {
        main.timeScale().setVisibleLogicalRange(keep);
        sub.timeScale().setVisibleLogicalRange(keep);
      } finally {
        syncing.current = false;
      }
    }
    fittedFor.current = sig;
    prevLenRef.current = sorted.length;
    prevSeriesSpanRef.current = sorted.length
      ? { first: sorted[0].openTime, last: sorted[sorted.length - 1].openTime, len: sorted.length }
      : null;
  }, [
    candles,
    studies?.candleColorsSig,
    mainIndicators,
    subIndicator,
    maSeries,
    emaSeries,
    bollSeries,
    macdSeries,
    kdjSeries,
    rsiSeries,
    customMainSeries,
    customSubSeries,
    basicIndicatorConfig,
    followTail,
    applyInitialViewport,
  ]);

  // 主副图数据更新后复核一次视口：setData 期间主副图同步被抑制（syncing=true），
  // 副图可能停在它自己的 fit 结果上，于是主图/副图时间轴错开（主图 11-28、副图 12-03）。
  // 延后一帧再比较：effect 提交时 setData 可能尚未落定，立即读取会拿到中间的旧区间。
  useEffect(() => {
    const raf = requestAnimationFrame(() => {
      const main = mainChart.current;
      const sub = subChart.current;
      if (!main || !sub) return;
      const target = mapVisibleTimeToLogical(sub, main);
      const s = sub.timeScale().getVisibleLogicalRange();
      if (!target || !s) return;
      if (Math.abs(target.from - s.from) <= 2 && Math.abs(target.to - s.to) <= 2) return;
      syncing.current = true;
      try {
        sub.timeScale().setVisibleLogicalRange(target as unknown as LogicalRange);
      } catch {
        /* disposed */
      } finally {
        syncing.current = false;
      }
    });
    return () => cancelAnimationFrame(raf);
  }, [candles, macdSeries, kdjSeries, rsiSeries, customSubSeries, subIndicator]);

  // ---- 图表会话研究层：线 / 填充 / 标记（独立效果，避免牵动主图 setData） ----
  // 渲染预算：同屏对象数决定档位；交互中 L1/L2 隐藏标签与填充，落定后恢复。
  const budgetCounts = countObjects(studies);
  const policy = resolveRenderPolicy(budgetCounts.total, interacting);
  // 对象图层单独分档：按对象自身数量（而非含事件标记的全局总数）判定其标签/色带
  // 填充的显隐——事件标记再多也不该连带隐藏只有几十个的对象图层。
  // 事件标记与序列间填充仍跟随上面的全局 policy。
  const objectPolicy = resolveRenderPolicy(budgetCounts.objects, interacting);

  useEffect(() => {
    const el = stackRef.current;
    if (!el) return;
    let timer: number | undefined;
    const begin = () => {
      fittedWindowRef.current = null;
      setInteracting(true);
      if (timer) window.clearTimeout(timer);
      timer = window.setTimeout(() => setInteracting(false), INTERACTION_SETTLE_MS);
    };
    const onPointerMove = (ev: PointerEvent) => {
      if (ev.buttons !== 0) begin();
    };
    el.addEventListener('wheel', begin, { passive: true });
    el.addEventListener('pointerdown', begin);
    el.addEventListener('pointermove', onPointerMove);
    el.addEventListener('pointerup', begin);
    return () => {
      if (timer) window.clearTimeout(timer);
      el.removeEventListener('wheel', begin);
      el.removeEventListener('pointerdown', begin);
      el.removeEventListener('pointermove', onPointerMove);
      el.removeEventListener('pointerup', begin);
    };
  }, []);

  useEffect(() => {
    const main = mainChart.current;
    const mb = mainBundle.current;
    if (!main || !mb) return;
    if (studyOwnerRef.current !== main) {
      // 图表实例已重建：旧实例上的层对象全部作废（随旧图销毁），直接重建
      studyOwnerRef.current = main;
      studySeriesBundle.current.clear();
      lineCarriers.current.clear();
      linePrimitives.current.clear();
      fillPrimitives.current.clear();
      markersApiRef.current = null;
    }
    // 预算降级：L2 常态、L1 交互中隐藏标签与填充；提示条关闭后整层不画。
    const view = budgetClosed ? null : studies;
    const showLabels = policy.showLabels && !budgetClosed;
    const showFills = policy.showFills && !budgetClosed;
    // 对象层用对象自身数量的分档（objectPolicy）；事件标记/序列填充仍用全局 showLabels/showFills。
    const objectShowLabels = objectPolicy.showLabels && !budgetClosed;
    const objectShowFills = objectPolicy.showFills && !budgetClosed;
    const asHist = (entry: StudySeriesEntry) => entry.series as ISeriesApi<'Histogram'>;

    // 研究层库内序列只保留「当前已加载 K 线」的时间点：否则更长的研究历史会把
    // 主图时间域撑长，逻辑索引与蜡烛错位（切周期后画面只剩对象、K 线被挤到视口外）。
    const withinCandles = (points: ChartStudySeriesView['data']): ChartStudySeriesView['data'] => {
      const times = candleTimeSetRef.current;
      if (times.size === 0) return points;
      const filtered = points.filter((p) => times.has(p.time as number));
      return filtered.length === points.length ? points : filtered;
    };

    // ---- 柱序列（histogram）：库内 series；折线（line）：图元绘制 ----
    // hidden 序列不进 view.series。折线不建库内 LineSeries——库没有按空白点断线的
    // 线型（5.2.0 无 WithSegments，单个序列会跨缺口连线）；每段独立 LineSeries 是
    // 可行备选（颜色正确时对重复 setData 稳定），本次未采用。图元按 bar 查值表绘制，
    // 空白即断开、孤立单点画圆点（见 makeLinePrimitive）。
    const wantedHist = new Map<string, ChartStudySeriesView>();
    for (const s of view?.series ?? []) {
      if (s.kind === 'histogram') wantedHist.set(`${s.instanceId}:${s.seriesId}`, s);
    }
    for (const [key, entry] of [...studySeriesBundle.current.entries()]) {
      if (!wantedHist.has(key)) {
        try {
          main.removeSeries(entry.series);
        } catch {
          /* disposed */
        }
        studySeriesBundle.current.delete(key);
      }
    }
    let addedHistogram = false;
    for (const [key, s] of wantedHist) {
      const chartData = withinCandles(s.data);
      const dataSig = studyDataSig(chartData);
      const optSig = `${s.color}|${s.display}`;
      let entry = studySeriesBundle.current.get(key);
      if (!entry) {
        main.clearCrosshairPosition();
        const series = main.addSeries(HistogramSeries, {
          color: s.color,
          priceScaleId: 'custom-overlay', // 独立覆盖轴，避免柱状量纲压扁价格轴
          priceLineVisible: false,
          lastValueVisible: false,
          visible: s.display,
        });
        entry = { kind: 'histogram', series, sig: dataSig, optSig };
        addedHistogram = true;
        try {
          asHist(entry).setData(chartData);
        } catch {
          /* disposed */
        }
        studySeriesBundle.current.set(key, entry);
      } else {
        try {
          if (entry.sig !== dataSig) {
            main.clearCrosshairPosition();
            asHist(entry).setData(chartData);
            entry.sig = dataSig;
          }
          if (entry.optSig !== optSig) {
            asHist(entry).applyOptions({ color: s.color, visible: s.display });
            entry.optSig = optSig;
          }
        } catch {
          /* disposed */
        }
      }
    }
    if (addedHistogram) {
      try {
        const overlayScale = main.priceScale('custom-overlay');
        if (overlayScale) overlayScale.applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      } catch {
        /* disposed */
      }
    }

    // ---- 折线图元：key = instanceId:seriesId，挂在蜡烛序列上（画在蜡烛之后） ----
    // lineSig 与 fillSig 同理：内容未变时不触碰图元状态、不触发重绘。
    const wantedLines = new Map<string, ChartStudySeriesView>();
    for (const s of view?.series ?? []) {
      if (s.kind === 'line') wantedLines.set(`${s.instanceId}:${s.seriesId}`, s);
    }
    for (const [key, entry] of [...linePrimitives.current.entries()]) {
      if (!wantedLines.has(key)) {
        try {
          mb.candles.detachPrimitive(entry.primitive);
        } catch {
          /* disposed */
        }
        linePrimitives.current.delete(key);
      }
    }
    let linesTouched = false;
    for (const [key, s] of wantedLines) {
      const chartData = withinCandles(s.data);
      const dataSig = studyDataSig(chartData);
      const carrierOpts = `${s.color}|${s.display}`;
      let carrier = lineCarriers.current.get(key);
      if (!carrier) {
        main.clearCrosshairPosition();
        const series = main.addSeries(LineSeries, {
          color: s.color,
          lastValueVisible: false,
          priceLineVisible: false,
          crosshairMarkerVisible: false,
          lineVisible: false, // 只承载量程（autoScale），不画线；折线由图元绘制
          visible: s.display, // 跟随图层显隐：隐藏的折线不参与价格刻度量程
        });
        carrier = { series, sig: dataSig, optSig: carrierOpts };
        try {
          (carrier.series as ISeriesApi<'Line'>).setData(chartData);
        } catch {
          /* disposed */
        }
        lineCarriers.current.set(key, carrier);
      } else {
        try {
          if (carrier.sig !== dataSig) {
            main.clearCrosshairPosition();
            (carrier.series as ISeriesApi<'Line'>).setData(chartData);
            carrier.sig = dataSig;
          }
          if (carrier.optSig !== carrierOpts) {
            (carrier.series as ISeriesApi<'Line'>).applyOptions({ color: s.color, visible: s.display });
            carrier.optSig = carrierOpts;
          }
        } catch {
          /* disposed */
        }
      }
      // 全量内容签名（数值 + 逐点段号 + 颜色/线宽/显隐）：内容一变才更新，避免无谓的重设
      const lineSig = lineContentSig(s);
      const entry = linePrimitives.current.get(key);
      if (entry) {
        if (entry.sig !== lineSig) {
          entry.sig = lineSig;
          entry.state.current = {
            values: s.values,
            segments: s.segments,
            color: s.color,
            width: s.width,
            display: s.display,
          };
          linesTouched = true;
        }
      } else {
        const stateBox = {
          current: {
            values: s.values,
            segments: s.segments,
            color: s.color,
            width: s.width,
            display: s.display,
          },
          sig: lineSig,
        };
        const primitive = makeLinePrimitive(main, mb.candles, stateBox);
        try {
          mb.candles.attachPrimitive(primitive);
          linePrimitives.current.set(key, { primitive, state: stateBox, sig: lineSig });
          linesTouched = true;
        } catch {
          /* disposed */
        }
      }
    }
    // 清理不再存在的折线的量程载体
    for (const [key, carrier] of [...lineCarriers.current.entries()]) {
      if (!wantedLines.has(key)) {
        try {
          main.removeSeries(carrier.series);
        } catch {
          /* disposed */
        }
        lineCarriers.current.delete(key);
      }
    }
    if (addedHistogram) {
      try {
        const overlayScale = main.priceScale('custom-overlay');
        if (overlayScale) overlayScale.applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      } catch {
        /* disposed */
      }
    }

    // ---- 填充图元：key = instanceId:fillId，挂在蜡烛序列上（画在蜡烛后面） ----
    // fillSig：填充可视状态签名。内容未变时不得触碰图元状态、更不能 candles.setData——
    // 本次实施中，「内容不变的序列」反复 setData 与像素断言失败相关（根因未隔离），
    // 因此内容未变时不再触碰序列数据。
    const wantedFills = new Map<string, ChartStudyFillView>();
    if (showFills) {
      for (const f of view?.fills ?? []) wantedFills.set(`${f.instanceId}:${f.fillId}`, f);
    }

    for (const [key, entry] of [...fillPrimitives.current.entries()]) {
      if (!wantedFills.has(key)) {
        try {
          mb.candles.detachPrimitive(entry.primitive);
        } catch {
          /* disposed */
        }
        fillPrimitives.current.delete(key);
      }
    }
    let fillsTouched = false;
    for (const [key, f] of wantedFills) {
      const bars = f.display ? f.bars : new Map();
      const segments = f.display ? f.segments : new Map();
      const view: ChartStudyFillView = { ...f, bars, segments };
      // 全量内容签名：逐 bar 的 a、b 与所属 run 都参与（两界同向内收、
      // 总和不变时也要重绘），再加颜色（含透明度）/显隐。
      const fillSig = fillContentSig(view, withAlpha(f.color, f.opacity));
      const nextState: FillPrimitiveState = {
        bars,
        segments,
        color: withAlpha(f.color, f.opacity),
      };
      const entry = fillPrimitives.current.get(key);
      if (entry) {
        if (entry.sig !== fillSig) {
          entry.sig = fillSig;
          entry.state.current = nextState;
          fillsTouched = true;
        }
      } else {
        const stateBox = { current: nextState, sig: fillSig };
        const primitive = makeFillPrimitive(main, mb.candles, stateBox);
        try {
          mb.candles.attachPrimitive(primitive);
          fillPrimitives.current.set(key, { primitive, state: stateBox, sig: fillSig });
          fillsTouched = true;
        } catch {
          /* disposed */
        }
      }
    }

    // ---- 标记：一个控制器挂蜡烛序列，可见标记列表整体替换 ----
    try {
      if (!markersApiRef.current) markersApiRef.current = createSeriesMarkers(mb.candles, []);
      // 只把「时间能对上某根已加载 K 线」的标记交给库：库会把不存在的 time 吸附到最近一根
      // （越界则首/末根），历史页/会话窗口比页面 K 线更长时，多出来的事件会叠在首根成一列。
      const markers = filterMarkersToBars(
        showLabels ? view?.markers ?? [] : [],
        candleTimeSetRef.current,
      );
      // 后端信号箭头独立于渲染预算（B37）：预算降级只隐藏本地研究层标记，信号仍然显示，
      // 同样过滤到已加载的 K 线上；库按时间顺序摆放标记，合并后统一排序。
      const signalMarkers = filterMarkersToBars(
        marketSignals?.markers ?? [],
        candleTimeSetRef.current,
      );
      const merged = [...markers, ...signalMarkers].sort((a, b) => a.time - b.time);
      markersApiRef.current.setMarkers(merged as SeriesMarker<Time>[]);
    } catch {
      /* disposed */
    }
    if (typeof window !== 'undefined' && (window as unknown as { __TP_CHART_DEBUG?: boolean }).__TP_CHART_DEBUG) {
      (window as unknown as { __tpStudyDebug?: unknown }).__tpStudyDebug = {
        main: !!main,
        bundle: !!mb,
        series: studies?.series.length ?? 0,
        fills: studies?.fills.length ?? 0,
        markers: studies?.markers.length ?? 0,
        linePrimitives: linePrimitives.current.size,
        fillPrimitives: fillPrimitives.current.size,
        carriers: lineCarriers.current.size,
        markersApi: !!markersApiRef.current,
        candles: mb.candles.data().length,
      };
    }

    // ---- 对象层（AC-08）：整层一个图元，内容签名变化才换状态并请求重绘 ----
    // 签名 = 对象内容 + 对象层自身分档的开关（objectShowLabels/objectShowFills）：
    // 进入交互（隐藏标签/填充）与落定（140ms）恢复都会换状态重绘，
    // 内容与开关都没变的帧不会触碰图元。
    let objectsTouched = false;
    try {
      const objects = view?.objects ?? [];
      const objectsSig = `${objectContentSig(objects)}|${objectShowLabels ? 'L' : ''}${objectShowFills ? 'F' : ''}`;
      const existing = objectPrimitive.current;
      if (objects.length === 0) {
        if (existing) {
          try {
            mb.candles.detachPrimitive(existing.primitive);
          } catch {
            /* disposed */
          }
          objectPrimitive.current = null;
          objectsTouched = true;
        }
      } else if (!existing) {
        const stateBox = { current: { objects, showLabels: objectShowLabels, showFills: objectShowFills } };
        const primitive = makeObjectPrimitive(main, mb.candles, stateBox);
        mb.candles.attachPrimitive(primitive);
        objectPrimitive.current = { primitive, state: stateBox, sig: objectsSig };
        objectsTouched = true;
      } else if (existing.sig !== objectsSig) {
        existing.sig = objectsSig;
        existing.state.current = { objects, showLabels: objectShowLabels, showFills: objectShowFills };
        objectsTouched = true;
      }
    } catch {
      /* disposed */
    }

    // 填充/折线/对象的图元状态只改了闭包数据（无序列数据变化）时，用 attached 参数里的
    // requestUpdate 请求一次重绘，让变更立即生效（不触碰序列数据）
    if (fillsTouched || linesTouched || objectsTouched) {
      try {
        for (const [, entry] of linePrimitives.current.entries()) entry.primitive.requestRepaint();
        for (const [, entry] of fillPrimitives.current.entries()) entry.primitive.requestRepaint();
        objectPrimitive.current?.primitive.requestRepaint();
      } catch {
        /* disposed */
      }
    }
  }, [
    studies,
    marketSignals,
    policy.showLabels,
    policy.showFills,
    objectPolicy.showLabels,
    objectPolicy.showFills,
    budgetClosed,
    candleTimesVersion,
  ]);

  // ---- 策略仓位区（§15.2 P0 + P2 叠加）：活动图元可拖拽，叠加图元只读弱化 ----
  // 区域来自面板「按当前策略生成」（usePositionZone），周期/标的切换时页面清空 prop 即整体卸载。
  useEffect(() => {
    const main = mainChart.current;
    const mb = mainBundle.current;
    const host = mainRef.current;
    if (!main || !mb) return;
    if (positionZoneOwnerRef.current !== main) {
      // 图表实例已重建：旧实例上的图元随旧图销毁，只需丢弃引用
      positionZoneOwnerRef.current = main;
      positionZonePrimitive.current = null;
      for (const entry of positionZoneOverlayPrimitives.current.values()) {
        try {
          mb.candles.detachPrimitive(entry.primitive);
        } catch {
          /* disposed */
        }
      }
      positionZoneOverlayPrimitives.current.clear();
    }
    const model = positionZone?.model ?? null;
    const anchorSec = positionZone?.anchorSec ?? null;
    const colors = positionZone?.colors ?? null;
    const sig = model
      ? `${model.direction}|${model.entry}|${model.stop}|${model.target}|${model.stopLabel}|${model.targetLabel}|${model.rrLabel}|${anchorSec ?? ''}|${
          colors ? `${colors.up ?? ''}|${colors.down ?? ''}|${colors.entry ?? ''}` : ''
        }`
      : '';
    const existing = positionZonePrimitive.current;
    if (!model) {
      if (existing) {
        try {
          mb.candles.detachPrimitive(existing.primitive);
        } catch {
          /* disposed */
        }
        positionZonePrimitive.current = null;
      }
    } else if (!existing) {
      const stateBox = {
        current: {
          model,
          anchorSec,
          colors,
          onDrag: (field: 'entry' | 'stop' | 'target', price: number) => zoneDragRef.current.onDrag?.(field, price),
          onDragEnd: (field: 'entry' | 'stop' | 'target', price: number) => zoneDragRef.current.onDragEnd?.(field, price),
        },
      };
      const primitive = makePositionZonePrimitive(main, mb.candles, stateBox, host);
      try {
        mb.candles.attachPrimitive(primitive);
        positionZonePrimitive.current = { primitive, state: stateBox, sig };
      } catch {
        /* disposed */
      }
    } else if (existing.sig !== sig) {
      existing.sig = sig;
      existing.state.current = {
        model,
        anchorSec,
        colors,
        onDrag: (field: 'entry' | 'stop' | 'target', price: number) => zoneDragRef.current.onDrag?.(field, price),
        onDragEnd: (field: 'entry' | 'stop' | 'target', price: number) => zoneDragRef.current.onDragEnd?.(field, price),
      };
      try {
        existing.primitive.requestRepaint();
      } catch {
        /* disposed */
      }
    }

    // ---- P2 叠加层：每个 ghost 一个图元，sig 一致则复用 ----
    const overlays = positionZone?.overlays ?? [];
    const wanted = new Map<number, { overlay: PositionZoneOverlay; sig: string }>();
    overlays.forEach((overlay, index) => {
      wanted.set(index, {
        overlay,
        sig: `${overlay.label ?? ''}|${overlay.model.direction}|${overlay.model.entry}|${overlay.model.stop}|${overlay.model.target}|${overlay.anchorSec ?? ''}`,
      });
    });
    const store = positionZoneOverlayPrimitives.current;
    for (const [index, entry] of [...store.entries()]) {
      if (!wanted.has(index)) {
        try {
          mb.candles.detachPrimitive(entry.primitive);
        } catch {
          /* disposed */
        }
        store.delete(index);
      }
    }
    for (const [index, item] of wanted) {
      const existingOverlay = store.get(index);
      if (!existingOverlay) {
        const stateBox = { current: { model: item.overlay.model, anchorSec: item.overlay.anchorSec ?? null, colors: null, ghost: true, label: item.overlay.label } };
        const primitive = makePositionZonePrimitive(main, mb.candles, stateBox, null);
        try {
          mb.candles.attachPrimitive(primitive);
          store.set(index, { primitive, state: stateBox, sig: item.sig });
        } catch {
          /* disposed */
        }
      } else if (existingOverlay.sig !== item.sig) {
        existingOverlay.sig = item.sig;
        existingOverlay.state.current = {
          ...existingOverlay.state.current,
          model: item.overlay.model,
          anchorSec: item.overlay.anchorSec ?? null,
          label: item.overlay.label,
        };
        try {
          existingOverlay.primitive.requestRepaint();
        } catch {
          /* disposed */
        }
      }
    }

    // P2 取证钩子（仅 DEV 构建暴露）：CDP 驱动脚本用它定位入场线像素、换算价格与读取可视区
    if (import.meta.env.DEV) {
      (globalThis as unknown as { __pzDebug?: unknown }).__pzDebug = {
        hostRect: () => mainRef.current?.getBoundingClientRect() ?? null,
        paneSize: () => main.paneSize(),
        lineY: (field: 'entry' | 'stop' | 'target') => {
          const m = positionZone?.model ?? null;
          if (!m) return null;
          return mb.candles.priceToCoordinate(m[field]);
        },
        priceAt: (y: number) => mb.candles.coordinateToPrice(y),
        visibleRange: () => main.timeScale().getVisibleLogicalRange(),
      };
    }
  }, [positionZone]);

  const sorted = sortedCandles(candles);
  const shown = hover?.candle ?? sorted[sorted.length - 1] ?? null;
  const shownTs = hover?.ts ?? (sorted.length > 0 ? toTs(sorted[sorted.length - 1].openTime) : null);
  const up = shown ? Number(shown.close) >= Number(shown.open) : true;
  const toneClass = up ? 'legend-up' : 'legend-down';
  const subLabel = subIndicator.startsWith('custom:')
    ? (customSubSeries?.name ?? t('custom'))
    : subIndicator === 'off'
      ? ''
      : subIndicator === 'MACD' || subIndicator === 'KDJ' || subIndicator === 'RSI'
        ? formatBasicIndicatorTitle(subIndicator, basicIndicatorConfig?.[subIndicator])
        : subIndicator;
  const maLegendColor = resolveLegendColor(
    basicIndicatorConfig,
    'MA',
    ['ma5', 'ma10', 'ma20'],
    '#b46a46',
  );
  const emaLegendColor = resolveLegendColor(
    basicIndicatorConfig,
    'EMA',
    ['ema5', 'ema10', 'ema20'],
    '#7c5cbf',
  );
  const bollLegendColor = resolveLegendColor(
    basicIndicatorConfig,
    'BOLL',
    ['mid', 'upper', 'lower'],
    '#b46a46',
  );
  // 悬停 bar（或最后一根）上的会话事件 → 信号 legend
  const shownEvents =
    hover != null
      ? hover.events
      : shownTs != null
        ? (studies?.eventsByTime.get(shownTs) ?? [])
        : [];
  // 悬停 bar（或最后一根）上的后端信号 → thesis legend；没挂信号时两者都为空。
  const shownSignals =
    marketSignals != null && shownTs != null
      ? (marketSignals.signalsByTime.get(shownTs) ?? [])
      : [];
  /** sr-only 镜像：图上实际绘制的信号箭头（只列已加载 K 线上的）。 */
  const drawnSignalRows: { id: string; side: string; position: string; sec: number }[] = [];
  if (marketSignals) {
    for (const [sec, list] of marketSignals.signalsByTime) {
      if (!candleTimeSetRef.current.has(sec)) continue;
      for (const sig of list) {
        const buy = sig.side === 'BUY';
        drawnSignalRows.push({
          id: `ms:${sig.id}`,
          side: sig.side,
          position: buy ? 'belowBar' : 'aboveBar',
          sec,
        });
      }
    }
    drawnSignalRows.sort((a, b) => a.sec - b.sec);
  }
  /** thesis 原始值 → 展示文本：趋势/触发结构有文案就本地化，没有就原值。 */
  const thesisValue = (line: SignalThesisLine): string => {
    if (line.key === 'trend.exec' || line.key === 'trend.htf') {
      if (line.value === 'BULL') return t('market_signal_trend_bull');
      if (line.value === 'BEAR') return t('market_signal_trend_bear');
      return line.value;
    }
    if (line.key === 'trigger.type') {
      const kind = line.value.toLowerCase();
      if (kind === 'bos') return t('market_signal_trigger_bos');
      if (kind === 'choch') return t('market_signal_trigger_choch');
      return line.value;
    }
    if (line.key === 'zone.type') return enumLabel(ZONE_TYPE_LABELS, line.value, lang);
    if (line.key === 'zone.status') return enumLabel(ZONE_STATUS_LABELS, line.value, lang);
    return line.value;
  };
  const confirmTimeLabel = (ev: ChartStudyEvent): string => {
    if (!ev.confirmedAt) return t('chart_signal_unconfirmed');
    const confirmed = toTs(ev.confirmedAt);
    const anchorSec = toTs(ev.anchorTime);
    const a = shanghaiParts(anchorSec);
    const c = shanghaiParts(confirmed);
    return a.y === c.y && a.m === c.m && a.d === c.d ? `${c.hh}:${c.mm}` : `${c.m}-${c.d} ${c.hh}:${c.mm}`;
  };

  return (
    <div
      ref={stackRef}
      className={`chart-stack${isFullscreen ? ' is-fullscreen' : ''}`}
      data-testid="chart-stack"
      style={isFullscreen ? undefined : { marginTop: 12, position: 'relative' }}
    >
      {isFullscreen && fullscreenHeader ? (
        <div className="chart-fullscreen-header" data-testid="chart-fullscreen-header">
          {fullscreenHeader}
        </div>
      ) : null}
      {budgetClosed ? (
        <div
          data-testid="render-budget-closed"
          role="status"
          style={{
            marginBottom: 6,
            padding: '4px 8px',
            borderRadius: 4,
            background: 'rgba(240,185,11,0.12)',
            color: '#f0b90b',
            fontSize: 12,
          }}
        >
          {`${t('chart_budget_closed')} (${budgetCounts.total} ${t('chart_budget_objects_unit')})`}
          <button
            type="button"
            data-testid="render-budget-restore"
            onClick={() => setBudgetClosed(false)}
            style={{ marginLeft: 8, background: 'none', border: 'none', color: '#f0b90b', cursor: 'pointer', textDecoration: 'underline' }}
          >
            {t('chart_budget_restore')}
          </button>
        </div>
      ) : policy.showHint ? (
        <div
          data-testid="render-budget-hint"
          role="status"
          style={{
            marginBottom: 6,
            padding: '4px 8px',
            borderRadius: 4,
            background: 'rgba(240,185,11,0.12)',
            color: '#f0b90b',
            fontSize: 12,
          }}
        >
          {`${budgetCounts.total} ${t('chart_budget_objects_unit')} · ${t('chart_budget_hint')}`}
          <button
            type="button"
            data-testid="render-budget-hint-close"
            onClick={() => setBudgetClosed(true)}
            style={{ marginLeft: 8, background: 'none', border: 'none', color: '#f0b90b', cursor: 'pointer', textDecoration: 'underline' }}
          >
            {t('chart_budget_hide')}
          </button>
        </div>
      ) : null}
      <div ref={panesRef} className="chart-panes">
        <section className="chart-shell chart-main-shell">
          <div className="chart-ohlc" aria-live="polite">
            {shown ? (
              <>
                <span className="chart-ohlc-time">{formatCrosshairTime(shownTs as UTCTimestamp)}</span>
                <span>
                  {t('chart_open')} <strong className={toneClass}>{formatPrice(shown.open)}</strong>
                </span>
                <span>
                  {t('chart_high')} <strong className={toneClass}>{formatPrice(shown.high)}</strong>
                </span>
                <span>
                  {t('chart_low')} <strong className={toneClass}>{formatPrice(shown.low)}</strong>
                </span>
                <span>
                  {t('chart_close')} <strong className={toneClass}>{formatPrice(shown.close)}</strong>
                </span>
                <span>
                  {t('chart_volume')} <strong>{formatPrice(shown.volume)}</strong>
                </span>
              </>
            ) : (
              <span>{t('chart_no_data')}</span>
            )}
            <div className="chart-controls">
              <button
                type="button"
                className={`chart-ctrl-btn chart-free-right${freeRight ? ' is-active' : ''}`}
                data-testid="chart-free-right-toggle"
                aria-pressed={freeRight}
                title={t('chart_free_right_title')}
                onClick={() => setFreeRight((value) => !value)}
              >
                {freeRight ? t('chart_free_right_on') : t('chart_free_right_off')}
              </button>
              <button
                type="button"
                className="chart-ctrl-btn"
                data-testid="chart-reset-view"
                title={t('chart_reset_view_title')}
                onClick={resetView}
              >
                {t('chart_reset_view')}
              </button>
              {!isFullscreen ? (
                <button
                  type="button"
                  className={`chart-ctrl-btn${sizeMode === 'large' && customHeight == null ? ' is-active' : ''}`}
                  data-testid="chart-size-toggle"
                  aria-pressed={sizeMode === 'large'}
                  title={t('chart_size_toggle_title')}
                  onClick={() => {
                    setCustomHeight(null);
                    setSizeMode((prev) => (prev === 'large' ? 'standard' : 'large'));
                  }}
                >
                  {sizeMode === 'large' ? t('chart_size_standard') : t('chart_size_expand')}
                </button>
              ) : null}
              <button
                type="button"
                className={`chart-ctrl-btn${isFullscreen ? ' is-active' : ''}`}
                data-testid="chart-fullscreen-toggle"
                aria-pressed={isFullscreen}
                title={t('chart_fullscreen_title')}
                onClick={() => setIsFullscreen((prev) => !prev)}
              >
                {isFullscreen ? t('chart_exit_fullscreen') : t('chart_fullscreen')}
              </button>
            </div>
          </div>
          <div className="chart-legend chart-legend-secondary">
            {mainIndicators.includes('MA') ? (
              <span className="legend-item" style={{ color: maLegendColor }}>
                <span className="legend-line" />
                {formatBasicIndicatorTitle('MA', basicIndicatorConfig?.MA)}
              </span>
            ) : null}
            {mainIndicators.includes('EMA') ? (
              <span className="legend-item" style={{ color: emaLegendColor }}>
                <span className="legend-line" />
                {formatBasicIndicatorTitle('EMA', basicIndicatorConfig?.EMA)}
              </span>
            ) : null}
            {mainIndicators.includes('BOLL') ? (
              <span className="legend-item" style={{ color: bollLegendColor }}>
                <span className="legend-line" />
                {formatBasicIndicatorTitle('BOLL', basicIndicatorConfig?.BOLL)}
              </span>
            ) : null}
            {(customMainSeries ?? []).map((c) =>
              c.specs
                .filter((s) => s.type === 'line')
                .map((s) => (
                  <span
                    key={`${c.id}:${s.key}`}
                    className="legend-item"
                    style={{ color: s.color ?? '#7a6ff0' }}
                  >
                    <span className="legend-line" />
                    {`${c.name}:${formatStudySeriesTitle(s.key, lang)}`}
                  </span>
                )),
            )}
          </div>
          {shownEvents.length > 0 ? (
            <div
              className="chart-legend"
              style={{ top: 'calc(var(--space-3) + 44px)' }}
              data-testid="chart-signal-legend"
            >
              {shownEvents.map((ev) => (
                <span
                  key={ev.id}
                  className="legend-item"
                  style={{ color: ev.marker?.color ?? 'var(--fg-2)' }}
                >
                  <span
                    className="legend-line"
                    style={{ background: ev.marker?.color ?? 'currentColor' }}
                  />
                  {`${t('chart_signal_prefix')}：${eventKindLabel(ev, lang)} · ${t('chart_signal_trigger')} ${formatCrosshairTime(toTs(ev.anchorTime)).slice(5)} · ${t('chart_signal_confirm')} ${confirmTimeLabel(ev)}`}
                </span>
              ))}
            </div>
          ) : null}
          {shownSignals.length > 0 ? (
            // 后端信号（B37）：与本地研究层信号共用图例区域，逐条展示方向、来源与 thesis。
            <div
              className="chart-legend"
              style={{ top: shownEvents.length > 0 ? 'calc(var(--space-3) + 68px)' : 'calc(var(--space-3) + 44px)' }}
              data-testid="chart-signal-thesis"
            >
              {shownSignals.map((sig) => {
                const buy = sig.side === 'BUY';
                const thesisLines = signalThesisLines(sig);
                return (
                  <span
                    key={`ms:${sig.id}`}
                    className="legend-item"
                    data-signal-id={`ms:${sig.id}`}
                    data-side={sig.side}
                    style={{ color: buy ? P.up : P.down, display: 'block' }}
                  >
                    <span
                      className="legend-line"
                      style={{ background: buy ? P.up : P.down }}
                    />
                    {`${enumLabel(SIDE_LABELS, sig.side, lang)} · ${sig.sourceName || t('market_signal_source_unknown')}`}
                    {thesisLines.map((line) => (
                      <span
                        key={line.key}
                        data-testid="chart-signal-thesis-line"
                        data-key={line.key}
                        style={{ marginLeft: 8 }}
                      >
                        {`${t(SIGNAL_THESIS_LABEL_KEYS[line.key])} ${thesisValue(line)}`}
                      </span>
                    ))}
                  </span>
                );
              })}
            </div>
          ) : null}
          {drawnSignalRows.length > 0 ? (
            // 画布上的箭头读不到：镜像一份给 E2E / 无头验证。
            <div className="sr-only" data-testid="chart-signal-markers">
              {drawnSignalRows.map((row) => (
                <span key={row.id} data-signal-id={row.id}>
                  {`${row.id}|${row.side}|${row.position}|${row.sec}`}
                </span>
              ))}
            </div>
          ) : null}
          {positionZone?.model ? (
            // canvas 上的标签文字读不到：镜像一份给 E2E / 无头验证（文案与画布完全一致）
            <div className="sr-only" data-testid="chart-position-zone-labels">
              <span data-testid="chart-position-zone-stop">{positionZone.model.stopLabel}</span>
              <span data-testid="chart-position-zone-target">{positionZone.model.targetLabel}</span>
              <span data-testid="chart-position-zone-rr">{positionZone.model.rrLabel}</span>
              {(positionZone.overlays ?? []).map((overlay, index) => (
                <span key={`${overlay.label ?? 'ghost'}:${index}`} data-testid={`chart-position-zone-overlay-${index}`}>
                  {`${overlay.label ?? ''} · ${overlay.model.rrLabel}`}
                </span>
              ))}
              <span data-testid="chart-position-zone-overlays-count">{(positionZone.overlays ?? []).length}</span>
            </div>
          ) : null}
          <div
            ref={mainRef}
            className="chart-main-host"
            style={{ width: '100%', height: activeMainHeight }}
            data-testid="chart-main"
            onDoubleClick={resetView}
          />
          {!isFullscreen ? (
            <div
              className="chart-resize-handle"
              data-testid="chart-resize-handle"
              role="separator"
              aria-orientation="horizontal"
              aria-label={t('chart_resize_handle_title')}
              title={t('chart_resize_handle_title')}
              onMouseDown={onResizeHandleMouseDown}
            >
              <span className="chart-resize-grip" aria-hidden="true" />
            </div>
          ) : null}
        </section>
        <section
          className="chart-shell subchart"
          style={{ display: subIndicator === 'off' ? 'none' : undefined }}
        >
          <div className="chart-legend">
            <strong>{subLabel}</strong>
            <span>{t('chart_shared_axis')}</span>
          </div>
          <div ref={subRef} style={{ width: '100%', height: activeSubHeight }} />
        </section>
      </div>
      <div ref={crosshairBridgeRef} className="chart-crosshair-bridge" aria-hidden="true" />
    </div>
  );
}
