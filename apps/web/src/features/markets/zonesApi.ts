import { apiFetch } from '../../shared/http';

/**
 * 后端区域（B36/B38）：Python 共享引擎落库后由 Java 暴露只读查询。
 * 图表与区域面板都读这一份数据，本地研究层只做预览，不再以本地计算为准。
 */
export type ZoneDirection = 'BULL' | 'BEAR';
export type ZoneStatus = 'PROVISIONAL' | 'ACTIVE' | 'MITIGATED' | 'INVALIDATED' | 'EXPIRED';
export type ZoneType = 'ORDER_BLOCK' | 'FVG' | 'SWING' | 'STRUCTURE' | string;

export type ZoneView = {
  publicId: string;
  instrumentId: string;
  interval: string;
  zoneType: ZoneType;
  direction: ZoneDirection | string;
  top: string;
  bottom: string;
  anchorTime: string;
  confirmedAt: string | null;
  status: ZoneStatus | string;
  source: string | null;
  strength: string | null;
  meta: Record<string, unknown> | null;
  anchorIndex: number | null;
  confirmIndex: number | null;
  expiresAt: string | null;
  invalidatedAt: string | null;
  createdAt: string;
  updatedAt: string;
};

export type ZoneList = { items: ZoneView[]; page: number; size: number; total: number };

export type FetchZonesArgs = {
  instrumentId: string;
  interval: string;
  limit?: number;
};

/** 拉取当前标的 + 周期的全部生命周期区域（默认最多 200 条）。 */
export async function fetchZones({ instrumentId, interval, limit = 200 }: FetchZonesArgs): Promise<ZoneView[]> {
  const query = new URLSearchParams({
    instrumentId,
    interval,
    page: '0',
    size: String(Math.max(1, Math.min(limit, 200))),
  });
  const body = await apiFetch<ZoneList>(`/api/v1/zones?${query.toString()}`);
  return body.items;
}
