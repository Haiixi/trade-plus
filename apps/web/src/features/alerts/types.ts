export type AlertLevel = 'INFO' | 'WARN' | 'CRITICAL';
/** 可新增的渠道类型（企业微信已下线，仅剩两类飞书渠道）。 */
export type ChannelKind = 'FEISHU_WEBHOOK' | 'FEISHU_APP';
/** 存量类型：后端列表仍可能返回（WECOM_GROUP 已下线、EMAIL / SMS 暂无投递实现）。 */
export type LegacyChannelKind = 'WECOM_GROUP' | 'EMAIL' | 'SMS';

export type AlertChannel = {
  publicId: string;
  kind: ChannelKind | LegacyChannelKind;
  name: string;
  enabled: boolean;
  configMasked: string;
  /** 是否属于支持投递的类型；旧后端不返回该字段（存量 EMAIL / SMS 行为 false）。 */
  supported?: boolean;
};

export type AlertRule = {
  publicId: string;
  eventType: string;
  level: AlertLevel;
  channelPublicIds: string;
  silenceSeconds: number;
  aggregateSeconds: number;
  enabled: boolean;
};

export type AlertEvent = {
  publicId: string;
  eventType: string;
  level: AlertLevel;
  title: string;
  body: string;
  status: string;
  attempts: number;
  deliveryNote: string | null;
  aggregatedCount: number;
  readAt: string | null;
  createdAt: string;
  /** 以下为 §16.7 新增字段，旧后端 / 旧事件可能缺失，全部按可选处理。 */
  instrumentId?: string | null;
  assetClass?: string | null;
  detail?: AlertEventDetail | null;
};

/**
 * 结构化详情里的一组「关键数值」。
 * - `value`：文本类条目（旧后端只有该字段）；
 * - `time`：时间类条目的 ISO-8601 时刻（如 2026-12-06T08:30:00Z），此时 value 可能为空；
 *   前端按浏览器本地时区显示，与列表「时间」列同口径（§16.7 / §16.0）。
 */
export type AlertFact = { label: string; value?: string | null; time?: string | null };

/** 理由详情里的语义化深链；路由由前端按 kind 拼接。 */
export type AlertDetailLink = {
  kind: 'market' | 'paper' | 'position' | 'strategy' | 'trade';
  /** 后端给出的中文按钮文案。 */
  label?: string;
  /** market：标的与图表周期。 */
  instrumentId?: string;
  interval?: string;
  /** paper / position：模拟盘账户。 */
  accountPublicId?: string;
  /** strategy：策略 id。 */
  strategyPublicId?: string;
  /** trade：交易 publicId（跳交易管理并打开明细）。 */
  tradeTaskPublicId?: string;
};

/** 提醒的结构化理由（触发条件 / 关键数值 / 来源 / 建议动作 / 深链）；旧数据可能为 null。 */
export type AlertEventDetail = {
  trigger?: string;
  facts?: AlertFact[];
  source?: string;
  suggestedAction?: string;
  links?: AlertDetailLink[];
};

/** facets 分组计数项；instruments 带 label（标的名称）。 */
export type AlertFacet = { value: string; count: number; label?: string };

export type AlertFacets = {
  levels?: AlertFacet[];
  eventTypes?: AlertFacet[];
  markets?: AlertFacet[];
  instruments?: AlertFacet[];
};

/** GET /api/v1/alert-events 的查询参数（全部可选、可组合）。 */
export type AlertEventQuery = {
  unread?: boolean;
  level?: string;
  eventType?: string;
  market?: string;
  instrumentId?: string;
  /** ISO-8601 时间点，from 含、to 不含。 */
  from?: string;
  to?: string;
  /** 搜索标题与正文，不区分大小写。 */
  q?: string;
  page?: number;
  size?: number;
};

export type AlertEventList = {
  items: AlertEvent[];
  unreadCount: number;
  total: number;
  /** §16.7 新增：当前页码与 facets；旧后端不返回，按可选处理。 */
  page?: number;
  facets?: AlertFacets | null;
};
