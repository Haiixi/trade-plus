import { tryRefreshSession } from '../auth/api';
import { getAccessToken } from '../auth/session';
import { apiFetch } from '../../shared/http';

/**
 * 图表研究（chart studies）HTTP 契约类型与请求函数。
 * 对应 docs/superpowers/api/2026-11-27-indicator-strategy-chart-api.md
 * 的「第 1 轮实现范围（HTTP 部分）」与「（收盘增量与 WebSocket）」两节。
 */

export const RENDERER_CAPABILITIES: readonly string[] = [
  'line',
  'histogram',
  'segments',
  'fillBetween',
  'marker',
  // AC-08/AC-09：对象图层与逐 bar 着色
  'objects',
  'barColor',
];

export type ChartStudyKind = 'indicator' | 'strategy';

/** Param kinds: numeric plus switch (bool), enum and color. */
export type ChartParamType = 'int' | 'float' | 'bool' | 'enum' | 'color' | 'timeframe';

/** Bilingual label: zh / en (falls back to the key or the option value). */
export type ChartParamLabels = { zh: string; en: string };

export type ChartParamSpec = {
  key: string;
  type: ChartParamType;
  default: number | boolean | string;
  min?: number;
  max?: number;
  step?: number;
  /** enum options */
  options?: string[];
  /** bilingual parameter name */
  labels?: ChartParamLabels;
  /** bilingual enum option names */
  optionLabels?: Record<string, ChartParamLabels>;
  /** TV 分组键：相同 group 的参数在「输入」页签里按首次出现顺序分节。 */
  group?: string;
  /** 分组标题（中英）；缺省时回退 group 键大写。 */
  groupLabels?: ChartParamLabels;
  /** 行内组合键：相邻同名 inline 参数渲染在同一行（TV 风格 checkbox+数字/色板）。 */
  inline?: string;
  /** 参数说明（中英），面板/弹窗里 hover 信息图标展示。 */
  tooltip?: ChartParamLabels;
  /** 旧兼容参数：`true` 时不进 TV 输入页签（保持面板干净）。 */
  hidden?: boolean;
};

/** Parameter value sent to the session (number / switch / enum / color). */
export type ChartParamValue = number | boolean | string;


export type ChartArtifact = {
  artifactId: string;
  studyKind: ChartStudyKind;
  name: string;
  sourceDigest: string;
  requiredCapabilities: string[];
  overlay: boolean;
  warmup: number;
  params: ChartParamSpec[];
  createdAt: string;
  /** 平台内置产物（如 SMC）：选择器里标「平台内置」，详情页只读。 */
  isPlatform?: boolean;
  /** 平台内置脚本的稳定键（如 `smc_structure`）；用户自建产物为 null/缺省。 */
  builtinKey?: string | null;
};

export type ChartCompileDiagnostic = {
  code: string;
  severity: string;
  message: string;
  line: number | null;
  column: number | null;
};

export type ChartCompileSuccess = {
  schemaVersion: number;
  artifactId: string;
  studyKind: ChartStudyKind;
  language: string;
  status: string;
  name: string;
  sourceDigest: string;
  requiredCapabilities: string[];
  meta?: unknown;
  createdAt: string;
};

export type ChartCompileError = {
  code?: string;
  message?: string;
  artifactId?: string | null;
  diagnostics?: ChartCompileDiagnostic[];
  retryable?: boolean;
};

export type ChartCompileResponseBody = ChartCompileSuccess | ChartCompileError;

/** 会话 study 的来源引用；创建请求与快照回显共用该形状。 */
export type ChartStudySourceRef =
  | { kind: 'artifact'; artifactId: string }
  | { kind: 'indicator'; publicId: string }
  | { kind: 'strategy'; publicId: string; versionNo?: number };

export type ChartSessionStudyRequest = {
  instanceId: string;
  sourceRef: ChartStudySourceRef;
  params: Record<string, ChartParamValue>;
  paneId: string;
};

export type ChartSessionRequestBody = {
  schemaVersion: 2;
  instrumentId: string;
  interval: string;
  mode: 'confirmed';
  limit: number;
  /** 历史回放截止时间；设置后服务端只返回该时间前已收盘的 bar。 */
  asOf?: string | null;
  /** 历史回放起点；不传时由服务端按窗口预算取。 */
  historyStart?: string | null;
  rendererCapabilities: readonly string[];
  studies: ChartSessionStudyRequest[];
};

export type ChartCandleRow = {
  openTime: string;
  closeTime: string;
  open: string;
  high: string;
  low: string;
  close: string;
  volume: string;
  state: string;
};

export type ChartStudyPoint = {
  t: string;
  v: string | null;
  segmentId?: string;
};

export type ChartStudySeriesDecl = {
  id: string;
  kind: 'line' | 'histogram';
  title?: string;
  visible: boolean;
  gapPolicy: string;
  style?: { color: string; width: number };
};

export type ChartStudyFillDecl = {
  id?: string;
  a: string;
  b: string;
  gapPolicy: string;
  style: { color: string; opacity: number };
};

export type ChartStudyMarkerSpec = {
  position: 'aboveBar' | 'belowBar';
  shape: string;
  text?: string;
  color: string;
  textColor?: string;
  size: 'tiny' | 'small' | 'medium' | 'large';
};

export type ChartStudyEvent = {
  id: string;
  kind: string;
  order: number;
  anchorTime: string;
  observedAt: string | null;
  confirmedAt: string | null;
  state: string;
  marker: ChartStudyMarkerSpec | null;
  /**
   * 事件声明里的展示标题（META events[].title）。当前快照/patch 载荷不一定携带；
   * 提示文案优先用它，缺省时前端按 kind 回退。
   */
  title?: string | null;
};

/** SMC/分析对象（AC-08）：稳定 id、价格几何（band 或 level）与生命周期状态。 */
export type ChartStudyObject = {
  id: string;
  type: string;
  scope?: 'swing' | 'internal';
  direction?: 'bullish' | 'bearish';
  label?: string;
  status?: 'active' | 'confirmed' | 'mitigated' | 'invalidated' | 'deleted';
  price?: { top: number; bottom: number } | { value: number };
  style?: {
    color?: string;
    opacity?: number;
    lineStyle?: 'solid' | 'dashed' | 'dotted';
    labelSize?: 'tiny' | 'small' | 'normal';
  };
  anchorTime?: string;
  confirmTime?: string | null;
  invalidateTime?: string | null;
  firstVisibleTime?: string | null;
  firstSeenAt?: string;
  lastSeenAt?: string;
  meta?: Record<string, string | number | boolean>;
};

/** 历史回放的对象版本：`at` 是该版本生效 bar 的 openTime（bar 收盘后才可用）。 */
export type ChartStudyObjectVersion = ChartStudyObject & { at: string };

export type ChartStudySnapshotStudy = {
  instanceId: string;
  paneId: string;
  sourceRef: ChartStudySourceRef;
  sourceDigest?: string;
  status: 'ready' | 'warmingUp';
  params?: Record<string, ChartParamValue>;
  series: (ChartStudySeriesDecl & { points: ChartStudyPoint[] })[];
  fills: ChartStudyFillDecl[];
  objects?: ChartStudyObject[];
  /** 历史回放：对象版本历史（带 at），仅 asOf 会话返回。 */
  objectHistory?: ChartStudyObjectVersion[];
  /** 逐 bar 着色（AC-09）：openTime → #RRGGBB。 */
  candleColors?: Record<string, string>;
  events: ChartStudyEvent[];
};

export type ChartStudySnapshot = {
  schemaVersion: number;
  sessionId: string;
  epoch: string;
  revision: number;
  snapshotToken: string;
  instrumentId: string;
  interval: string;
  mode: string;
  streamable: boolean;
  historyStart?: string | null;
  asOf?: string | null;
  dataAsOf?: string | null;
  calendar?: { id: string; version: string; timeZone: string };
  page?: { beforeExclusive: string | null; hasMore: boolean };
  /** 部署能力声明（AC-10）：currentBarPreview=false 表示只提供收盘行情，不提供盘中预览。 */
  capabilities?: { currentBarPreview?: boolean };
  candles: ChartCandleRow[];
  studies: ChartStudySnapshotStudy[];
};

// ---- WS 图表帧（/ws/marketdata 上与旧行情协议共存的 type 键帧） ----

export type ChartSubscribeFrame = {
  type: 'chart.subscribe';
  sessionId: string;
  epoch: string;
  afterRevision: number;
};

export type ChartUnsubscribeFrame = {
  type: 'chart.unsubscribe';
  sessionId: string;
};

export type ChartSubscribedFrame = {
  type: 'chart.subscribed';
  sessionId: string;
  epoch: string;
  afterRevision: number;
  headRevision: number;
};

export type ChartUnsubscribedFrame = {
  type: 'chart.unsubscribed';
  sessionId: string;
};

export type ChartPatchOp =
  | { op: 'candle.upsert'; row: ChartCandleRow }
  | { op: 'candle.delete'; openTime: string }
  | { op: 'series.point.upsert'; instanceId: string; seriesId: string; row: ChartStudyPoint }
  | { op: 'series.point.delete'; instanceId: string; seriesId: string; t: string }
  | { op: 'event.upsert'; instanceId: string; row: ChartStudyEvent }
  | { op: 'event.delete'; instanceId: string; id: string }
  | { op: 'object.upsert'; instanceId: string; row: ChartStudyObject }
  | { op: 'object.delete'; instanceId: string; id: string }
  | { op: 'study.status'; instanceId: string; status: 'ready' | 'warmingUp' };

export type ChartPatchFrame = {
  type: 'chart.patch';
  schemaVersion?: number;
  sessionId: string;
  epoch: string;
  baseRevision: number;
  revision: number;
  asOf?: string | null;
  ops: ChartPatchOp[];
};

export type ChartResetReason =
  | 'REPLAY_EXPIRED'
  | 'SOURCE_REVISED'
  | 'WINDOW_EXPIRED'
  | 'SESSION_EXPIRED'
  | 'SESSION_CLOSED'
  /** 来源产物被删除/撤权：会话终止，客户端应移除该研究后重建。 */
  | 'ARTIFACT_REVOKED';

export type ChartResetFrame = {
  type: 'chart.reset';
  sessionId: string;
  epoch: string;
  reason: ChartResetReason;
  action: 'snapshot' | 'session';
};

export type ChartErrorFrame = {
  type: 'chart.error';
  sessionId?: string | null;
  code: 'NOT_FOUND' | 'SESSION_EXPIRED' | 'HISTORICAL_SESSION' | 'VALIDATION_ERROR' | 'UPSTREAM_ERROR';
  message?: string;
};

export type ChartServerFrame =
  | ChartSubscribedFrame
  | ChartUnsubscribedFrame
  | ChartPatchFrame
  | ChartResetFrame
  | ChartErrorFrame;

// ---- HTTP 请求函数 ----

/** 当前用户的图表产物列表（最新在前）。 */
export async function fetchChartArtifacts(): Promise<ChartArtifact[]> {
  const res = await apiFetch<{ items: ChartArtifact[] }>('/api/v1/chart-studies/artifacts');
  return res.items ?? [];
}

/** 删除当前用户的手动导入图表产物（平台内置不可删除）。 */
export async function deleteChartArtifact(artifactId: string): Promise<void> {
  await apiFetch<void>(`/api/v1/chart-studies/artifacts/${encodeURIComponent(artifactId)}`, {
    method: 'DELETE',
  });
}

/**
 * 编译 Python 图表产物。按任务要求：不抛异常，返回 `{status, body}`，
 * 422 的 diagnostics 必须完整透出——`apiFetch`/`apiFetchResponse` 在非 2xx 时
 * 会吞掉响应体只留下 code/message，因此这里用带 Bearer 的裸 fetch，
 * 401 时借用 auth 模块的 tryRefreshSession 重试一次（与 apiFetch 行为对齐）。
 */
export async function compileChartStudy(args: {
  studyKind: ChartStudyKind;
  sourceText: string;
}): Promise<{ status: number; body: ChartCompileResponseBody }> {
  const apiBase: string = import.meta.env.VITE_API_BASE_URL ?? '';
  const send = async (): Promise<Response> => {
    const token = getAccessToken() ?? '';
    return fetch(`${apiBase}/api/v1/chart-studies/compile`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify({
        schemaVersion: 2,
        studyKind: args.studyKind,
        language: 'python',
        sourceText: args.sourceText,
      }),
    });
  };
  let res: Response;
  try {
    res = await send();
    if (res.status === 401 && (await tryRefreshSession())) {
      res = await send();
    }
  } catch (err) {
    return {
      status: 0,
      body: {
        code: 'NETWORK_ERROR',
        message: err instanceof Error ? err.message : '编译请求发送失败',
        artifactId: null,
        retryable: true,
      },
    };
  }
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (body == null || typeof body !== 'object') {
    body = { code: 'HTTP_ERROR', message: res.statusText || `HTTP ${res.status}`, artifactId: null };
  }
  return { status: res.status, body: body as ChartCompileResponseBody };
}

/** 创建图表会话；idempotencyKey 提供时以 Idempotency-Key 头发送。 */
export async function createChartSession(
  body: ChartSessionRequestBody,
  idempotencyKey?: string,
): Promise<ChartStudySnapshot> {
  return apiFetch<ChartStudySnapshot>('/api/v1/chart-studies/sessions', {
    method: 'POST',
    headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined,
    body: JSON.stringify(body),
  });
}

/** 读取会话当前快照（404/410 时抛 ApiError，由调用方决定重建）。 */
export async function fetchChartSnapshot(sessionId: string): Promise<ChartStudySnapshot> {
  return apiFetch<ChartStudySnapshot>(
    `/api/v1/chart-studies/sessions/${encodeURIComponent(sessionId)}/snapshot`,
  );
}

/** 释放会话；DELETE 幂等（204），未知会话 404 由调用方吞掉。 */
export async function releaseChartSession(sessionId: string): Promise<void> {
  await apiFetch<void>(`/api/v1/chart-studies/sessions/${encodeURIComponent(sessionId)}`, {
    method: 'DELETE',
  });
}

/** 历史页里单个 study 的载荷（points 以 seriesId 为键）。 */
export type ChartHistoryStudy = {
  instanceId: string;
  points: Record<string, ChartStudyPoint[]>;
  objects?: ChartStudyObject[];
  /** 逐 bar 着色（AC-09）：openTime → #RRGGBB。 */
  candleColors?: Record<string, string>;
  events: ChartStudyEvent[];
};

/** 历史翻页响应（字段见 API 文档「历史翻页与释放」）。 */
export type ChartHistoryPage = {
  schemaVersion: number;
  sessionId: string;
  epoch: string;
  revision: number;
  asOf: string | null;
  snapshotToken: string;
  range: { fromInclusive: string | null; toExclusive: string };
  /** 到达历史起点时为 null。 */
  nextCursor: string | null;
  candles: ChartCandleRow[];
  studies: ChartHistoryStudy[];
};

/**
 * 取一页历史。首次传 `beforeExclusive`，后续传上一页的 `cursor`；两者互斥。
 * 410（SNAPSHOT_EXPIRED）由调用方决定是否重建会话。
 */
export async function fetchChartHistory(
  sessionId: string,
  args: { snapshotToken: string; beforeExclusive?: string; cursor?: string; limit?: number },
): Promise<ChartHistoryPage> {
  return apiFetch<ChartHistoryPage>(
    `/api/v1/chart-studies/sessions/${encodeURIComponent(sessionId)}/history`,
    {
      method: 'POST',
      body: JSON.stringify({
        schemaVersion: 2,
        snapshotToken: args.snapshotToken,
        ...(args.beforeExclusive ? { beforeExclusive: args.beforeExclusive } : {}),
        ...(args.cursor ? { cursor: args.cursor } : {}),
        ...(args.limit ? { limit: args.limit } : {}),
      }),
    },
  );
}

/** 预览层（AC-10）：未收盘 bar 的点/事件/对象，`committed=false`，不写回会话。 */
export type ChartPreviewStudy = {
  instanceId: string;
  committed: boolean;
  phase: string;
  series: Array<{ id: string; points: Array<{ t: string; v: number | null; segmentId: string | null }> }>;
  events: Array<Record<string, unknown>>;
  objects: Array<Record<string, unknown>>;
  varip: Record<string, unknown> | null;
};

export type ChartPreviewResponse = {
  schemaVersion: number;
  sessionId: string;
  epoch: string;
  revision: number;
  bar: Record<string, string>;
  committed: false;
  studies: ChartPreviewStudy[];
};

/** 请求一次未收盘 bar 预览；结果只进预览层，收盘 patch/重置后由调用方清空。 */
export async function fetchChartPreview(
  sessionId: string,
  bar: Record<string, string>,
): Promise<ChartPreviewResponse> {
  return apiFetch<ChartPreviewResponse>(
    `/api/v1/chart-studies/sessions/${encodeURIComponent(sessionId)}/preview`,
    { method: 'POST', body: JSON.stringify({ bar }) },
  );
}
/** 新建会话用的幂等键。 */
export function newIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}
