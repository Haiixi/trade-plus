export type AlertLevel = 'INFO' | 'WARN' | 'CRITICAL';
export type ChannelKind = 'FEISHU_WEBHOOK' | 'FEISHU_APP' | 'WECOM_GROUP';

export type AlertChannel = {
  publicId: string;
  kind: ChannelKind;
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
