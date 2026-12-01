import type { ChartParamSpec } from '../markets/chartStudiesApi';

/**
 * 指标参数元数据。自定义指标只用到 int/float；平台内置指标（isPlatform，如 SMC）
 * 由后端返回与图表产物同源的完整 META 参数（含 bool/enum/color/timeframe 与
 * labels/optionLabels/group/groupLabels/inline/tooltip/hidden），形状与
 * `ChartParamSpec` 兼容，经 `toChartParamSpecs` 透传即可进统一的 TV 面板。
 */
export type CustomIndicatorParamSpec = {
  key: string;
  type: 'int' | 'float' | 'bool' | 'enum' | 'color' | 'timeframe';
  default: number | boolean | string;
  min?: number;
  max?: number;
  step?: number;
  options?: string[];
  labels?: { zh: string; en: string };
  optionLabels?: Record<string, { zh: string; en: string }>;
  group?: string;
  groupLabels?: { zh: string; en: string };
  inline?: string;
  tooltip?: { zh: string; en: string };
  hidden?: boolean;
};

/**
 * 后端参数元数据 → 统一 TV 面板的 `ChartParamSpec`。
 * 平台指标返回的 params 已含双语 labels/分组等字段，直接透传（保持单一数据源）。
 */
export function toChartParamSpecs(params: CustomIndicatorParamSpec[]): ChartParamSpec[] {
  return params.map((p) => ({
    key: p.key,
    type: p.type,
    default: p.default,
    min: p.min,
    max: p.max,
    step: p.step,
    options: p.options,
    labels: p.labels,
    optionLabels: p.optionLabels,
    group: p.group,
    groupLabels: p.groupLabels,
    inline: p.inline,
    tooltip: p.tooltip,
    hidden: p.hidden,
  }));
}

export type CustomIndicatorSeriesSpec = {
  key: string;
  type: 'line' | 'histogram';
  color?: string;
};

/** 基础指标（系统内置，只读）：type=BASIC；overlay 决定适用图表（主图/副图）。 */
export type BuiltinIndicator = {
  key: string;
  label: string;
  type: 'BASIC';
  overlay: boolean;
  params: { name: string; value: string }[];
  /** 复制表单可编辑的数值参数（与后端模板 paramDefs 一一对应）。 */
  paramSpecs: BuiltinEditableParam[];
  series: CustomIndicatorSeriesSpec[];
};

export type BuiltinEditableParam = {
  key: string;
  type: 'int' | 'float';
  def: number;
  min: number;
  max: number;
};

export type BuiltinTemplateResponse = {
  key: string;
  suggestedName: string;
  sourceText: string;
};

export type CustomIndicator = {
  publicId: string;
  name: string;
  description: string;
  overlay: boolean;
  warmup: number;
  params: CustomIndicatorParamSpec[];
  series: CustomIndicatorSeriesSpec[];
  status: 'ACTIVE' | 'ERROR';
  lastError?: string | null;
  sourceText: string;
  createdAt: string;
  updatedAt: string;
  /** 平台内置指标（如 SMC）：只读、不进「我的」，代码/配置直接读该条记录。 */
  isPlatform?: boolean;
  /** 平台内置脚本的稳定键（如 `SMC`）；用户自建为空。 */
  builtinKey?: string | null;
  /** 平台脚本的 schema 版本（后端 seed 升级时递增）。 */
  schemaVersion?: number;
};

export type CustomIndicatorValidateResult = {
  status: 'OK' | 'FAILED';
  error?: string | null;
  meta?: {
    overlay: boolean;
    warmup: number;
    params: CustomIndicatorParamSpec[];
    series: CustomIndicatorSeriesSpec[];
  } | null;
};

export type TranspileResult = {
  status: 'OK' | 'FAILED';
  error?: string | null;
  sourceText?: string;
  warnings?: string[];
};

/** 新建/编辑指标页的默认模板（META + compute 契约示例）。 */
export const INDICATOR_TEMPLATE = `META = {
    "overlay": False,          # False=副图，True=主图叠加
    "warmup": 50,              # 计算 warmup bar 数
    "params": [                # 参数面板自动生成
        {"key": "n", "type": "int", "default": 5, "min": 2, "max": 100},
    ],
    "series": [                # 输出序列（前端按此渲染）
        {"key": "avg", "type": "line", "color": "#f0b90b"},
    ],
}

def compute(ctx):
    # ctx = {"params": {...}, "bars": [{openTime, open, high, low, close, volume}, ...]}
    # bars 旧→新排序；返回 [{openTime, values}]，openTime 必须取自输入 bars
    bars = ctx["bars"]
    n = int(ctx["params"]["n"])
    out = []
    for i in range(len(bars)):
        if i + 1 < n:
            continue
        window = [float(b["close"]) for b in bars[i + 1 - n : i + 1]]
        out.append({"openTime": bars[i]["openTime"], "values": {"avg": sum(window) / n}})
    return out
`;
