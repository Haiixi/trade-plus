import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  closePositionBodyFor,
  forceDeletePositionQuery,
  hasPositionOwnershipInfo,
  positionIdOf,
  positionOwnerLabel,
} from '../src/features/paper/positionOwnership.ts';
import { positionRowKey } from '../src/features/paper/positionMath.ts';

/**
 * 持仓交易归属（V66 D3）前端口径：
 * - positionRowKey 优先 positionId（同标的同方向同桶多交易份额可分辨），缺失回退旧键；
 * - 归属标签：交易名 > 交易 publicId > 「未归属」；旧后端字段全无返回 null；
 * - 平仓请求体 / 强删查询串在持仓带 positionId 时一并提交，旧后端保持原样。
 */

test('positionRowKey uses positionId when present and falls back to legacy key', () => {
  const id = 'BINANCE:SPOT:BTC-USDT';
  const bucket = '8f14e45f-ea5b-4c2b-9c1e-0a1b2c3d4e5f';
  // 同标的同方向同桶的两行（分属不同交易）：positionId 不同 → key 必须不同
  const rowA = { instrumentId: id, side: 'LONG' as const, allocationPublicId: bucket, positionId: 101 };
  const rowB = { instrumentId: id, side: 'LONG' as const, allocationPublicId: bucket, positionId: 102 };
  assert.equal(positionRowKey(rowA), `${id}-LONG-pos-101`);
  assert.equal(positionRowKey(rowB), `${id}-LONG-pos-102`);
  assert.notEqual(positionRowKey(rowA), positionRowKey(rowB));
  // positionId 缺失（旧后端）：回退旧键，与改动前一致
  assert.equal(positionRowKey({ instrumentId: id, side: 'LONG', allocationPublicId: bucket }), `${id}-LONG-${bucket}`);
  assert.equal(positionRowKey({ instrumentId: id, side: 'LONG', positionId: null }), `${id}-LONG`);
});

test('positionOwnerLabel resolves name > publicId > unowned; legacy backend returns null', () => {
  assert.equal(positionOwnerLabel({ positionId: 7, tradeTaskPublicId: 'task-1', tradeTaskName: '趋势交易' }, 'zh'), '趋势交易');
  assert.equal(positionOwnerLabel({ positionId: 7, tradeTaskPublicId: 'task-1', tradeTaskName: null }, 'zh'), 'task-1');
  assert.equal(positionOwnerLabel({ positionId: 7, tradeTaskPublicId: null, tradeTaskName: null }, 'zh'), '未归属');
  assert.equal(positionOwnerLabel({ positionId: 7, tradeTaskPublicId: null, tradeTaskName: null }, 'en'), 'Unowned');
  // 旧后端（没有 positionId 与归属字段）：不展示归属行
  assert.equal(positionOwnerLabel({}, 'zh'), null);
  assert.equal(hasPositionOwnershipInfo({}), false);
  assert.equal(hasPositionOwnershipInfo({ positionId: 7 }), true);
  assert.equal(hasPositionOwnershipInfo({ tradeTaskPublicId: 'task-1' }), true);
});

test('positionIdOf accepts only positive integer ids', () => {
  assert.equal(positionIdOf({ positionId: 12 }), 12);
  assert.equal(positionIdOf({ positionId: null }), null);
  assert.equal(positionIdOf({}), null);
  assert.equal(positionIdOf({ positionId: 0 }), null);
  assert.equal(positionIdOf({ positionId: 1.5 }), null);
});

test('closePositionBodyFor carries direction/allocation/positionId only when present', () => {
  assert.deepEqual(
    closePositionBodyFor(
      { positionId: 42, side: 'SHORT', allocationPublicId: 'bucket-1' },
      { quantity: '1', price: '100' },
    ),
    {
      quantity: '1',
      price: '100',
      direction: 'SHORT',
      allocationPublicId: 'bucket-1',
      positionId: 42,
    },
  );
  // 旧后端（无 side / 无 positionId）：请求体保持原样
  assert.deepEqual(closePositionBodyFor({}, { quantity: '2' }), { quantity: '2' });
  // 空字符串价格不写入
  assert.deepEqual(
    closePositionBodyFor({ positionId: 8 }, { quantity: '2', price: '  ' }),
    { quantity: '2', positionId: 8 },
  );
});

test('forceDeletePositionQuery appends positionId when present', () => {
  assert.equal(
    forceDeletePositionQuery({ direction: 'LONG', allocationPublicId: 'b1', positionId: 9 }),
    '?direction=LONG&allocationPublicId=b1&positionId=9',
  );
  assert.equal(forceDeletePositionQuery({ positionId: 9 }), '?positionId=9');
  assert.equal(forceDeletePositionQuery({}), '');
  assert.equal(forceDeletePositionQuery({ positionId: 0 }), '');
});
