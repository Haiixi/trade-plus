export type CustomIndicatorParamSpec = {
  key: string;
  type: 'int' | 'float';
  default: number;
  min?: number;
  max?: number;
  step?: number;
};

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
