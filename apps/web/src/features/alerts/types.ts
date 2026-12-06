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
};

export type AlertEventList = {
  items: AlertEvent[];
  unreadCount: number;
  total: number;
};
