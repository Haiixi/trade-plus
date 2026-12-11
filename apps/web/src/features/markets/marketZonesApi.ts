import { apiFetch } from '../../shared/http';

/**
 * 后端区域接口客户端（B10 / B36）：`GET /api/v1/zones`。
 *
 * 后端 `ZoneViews.Zone` 的字段全部是字符串（`meta` 为对象、两个 index 为数字或 null），
 * 按确认时间倒序返回。区域只在该标的与周期存在活跃策略订阅时才会写入，
 * 因此「没有区域」是正常状态而不是错误。
 */

export type MarketZone = {
  publicId: string;
  instrumentId: string;
  interval: string;
  zoneType: 'ORDER_BLOCK' | 'FVG' | 'SWING' | 'STRUCTURE' | string;
  direction: 'BULL' | 'BEAR' | string;
  top: string;
  bottom: string;
  anchorTime: string;
  confirmedAt: string;
  status: 'PROVISIONAL' | 'ACTIVE' | 'MITIGATED' | 'INVALIDATED' | 'EXPIRED' | string;
  source: string;
  strength: string;
  meta: Record<string, unknown> | null;
  anchorIndex: number | null;
  confirmIndex: number | null;
  expiresAt: string | null;
  invalidatedAt: string | null;
  createdAt: string;
  updatedAt: string;
};

export type MarketZoneList = {
  items: MarketZone[];
  page: number;
  size: number;
  total: number;
};

/** 区域列表查询：page/size 默认 0/200（后端把 size 夹在 1 到 200）。 */
export async function fetchMarketZones(opts: {
  instrumentId: string;
  interval: string;
  page?: number;
  size?: number;
}): Promise<MarketZoneList> {
  const sp = new URLSearchParams();
  sp.set('instrumentId', opts.instrumentId);
  sp.set('interval', opts.interval);
  sp.set('page', String(opts.page ?? 0));
  sp.set('size', String(opts.size ?? 200));
  return apiFetch(`/api/v1/zones?${sp.toString()}`);
}
