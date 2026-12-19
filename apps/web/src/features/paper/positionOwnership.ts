import type { UiLang } from '../../shared/i18n';
import type { ClosePositionBody, Position, TradeDirection } from './types';
import { positionDirection } from './positionMath.ts';

/**
 * 持仓交易归属（V66 D3）的纯展示与前端口径：
 * - 归属标签：归属交易名 > 交易 publicId > 「未归属」；旧后端三个字段都没有时返回 null（不显示）；
 * - 平仓请求体 / 强制删除查询参数：持仓带 positionId 时一并提交，用于同标的同方向多候选消歧；
 *   旧后端没有 positionId 时请求体保持原样。
 */

export type PositionOwnerInfo = Pick<
  Position,
  'positionId' | 'tradeTaskPublicId' | 'tradeTaskName'
>;

/** 持仓归属标签：新后端（带 positionId / tradeTaskPublicId）总能展示；旧后端返回 null。 */
export function positionOwnerLabel(
  p: PositionOwnerInfo,
  lang: UiLang,
): string | null {
  const name = p.tradeTaskName?.trim() ?? '';
  if (name) return name;
  const publicId = p.tradeTaskPublicId?.trim() ?? '';
  if (publicId) return publicId;
  if (p.positionId != null) {
    return lang === 'zh' ? '未归属' : 'Unowned';
  }
  return null;
}

/** 数字型 positionId 规整：仅接受有限正整数，否则 null。 */
export function positionIdOf(p: PositionOwnerInfo): number | null {
  const id = p.positionId;
  return typeof id === 'number' && Number.isInteger(id) && id > 0 ? id : null;
}

/** 平仓请求体：方向 / 资金桶按旧口径条件携带，positionId 存在时一并携带。 */
export function closePositionBodyFor(
  p: Pick<Position, 'positionId' | 'side' | 'allocationPublicId'>,
  fields: { quantity?: string; price?: string } = {},
): ClosePositionBody {
  const body: ClosePositionBody = {};
  const quantity = fields.quantity?.trim();
  const price = fields.price?.trim();
  if (quantity) body.quantity = quantity;
  if (price) body.price = price;
  if (p.side) body.direction = positionDirection(p.side) as TradeDirection;
  if (p.allocationPublicId) body.allocationPublicId = p.allocationPublicId;
  const positionId = positionIdOf(p);
  if (positionId != null) body.positionId = positionId;
  return body;
}

export type ForceDeleteQueryOptions = {
  direction?: string;
  allocationPublicId?: string | null;
  positionId?: number | null;
};

/** 强制删除查询串（含前导 ?；空则空串）：positionId 存在时一并提交给后端消歧。 */
export function forceDeletePositionQuery(opts: ForceDeleteQueryOptions = {}): string {
  const q = new URLSearchParams();
  if (opts.direction) q.set('direction', opts.direction);
  if (opts.allocationPublicId) q.set('allocationPublicId', opts.allocationPublicId);
  if (opts.positionId != null && Number.isInteger(opts.positionId) && opts.positionId > 0) {
    q.set('positionId', String(opts.positionId));
  }
  return q.size > 0 ? `?${q.toString()}` : '';
}

/** 持仓面板行是否展示归属副标题（新后端带任一归属字段或 positionId 时显示）。 */
export function hasPositionOwnershipInfo(p: PositionOwnerInfo): boolean {
  return (
    p.positionId != null ||
    (p.tradeTaskPublicId != null && p.tradeTaskPublicId !== '') ||
    (p.tradeTaskName != null && p.tradeTaskName.trim() !== '')
  );
}
