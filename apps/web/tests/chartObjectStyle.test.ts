import assert from 'node:assert/strict';
import test from 'node:test';

import {
  isLayerHiddenOn,
  loadHiddenIntervals,
  loadStyleOverrides,
  resolveObjectStyle,
  saveHiddenIntervals,
  saveStyleOverrides,
} from '../src/features/markets/chartObjectStyle.ts';

/** 简易 localStorage 垫片：Node 测试里没有浏览器存储。 */
function withStorage(run: () => void) {
  const store = new Map<string, string>();
  const fake = {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, String(v)),
    removeItem: (k: string) => void store.delete(k),
    clear: () => store.clear(),
    key: (i: number) => [...store.keys()][i] ?? null,
    get length() {
      return store.size;
    },
  };
  const globals = globalThis as unknown as { localStorage?: unknown };
  const original = globals.localStorage;
  globals.localStorage = fake;
  try {
    run();
  } finally {
    globals.localStorage = original;
  }
}

test('style overrides round-trip through storage and attach to object types', () => {
  withStorage(() => {
    saveStyleOverrides({ 'a:artifact': { structure: { lineStyle: 'dotted', labelSize: 'normal', lineWidth: 3 } } });
    const loaded = loadStyleOverrides();
    assert.deepEqual(loaded, { 'a:artifact': { structure: { lineStyle: 'dotted', labelSize: 'normal', lineWidth: 3 } } });

    // bos/choch 都属于 structure 组
    const structure = resolveObjectStyle('bos', { color: '#00B883', lineStyle: 'dashed', labelSize: 'tiny' }, loaded['a:artifact']);
    assert.equal(structure.lineStyle, 'dotted');
    assert.equal(structure.labelSize, 'normal');
    assert.equal(structure.lineWidth, 3);
    assert.equal(structure.color, '#00B883');

    // 没有覆盖时回落到脚本样式
    const plain = resolveObjectStyle('fvgUp', { lineStyle: 'solid', labelSize: 'small' }, loaded['a:artifact']);
    assert.equal(plain.lineStyle, 'solid');
    assert.equal(plain.labelSize, 'small');
    assert.equal(plain.lineWidth, 1);
  });
});

test('invalid override values are dropped when loading', () => {
  withStorage(() => {
    localStorage.setItem(
      'tradepulse.chartObjectStyle',
      JSON.stringify({ 'a:x': { structure: { lineStyle: 'wavy', labelSize: 'huge', lineWidth: 9 } } }),
    );
    assert.deepEqual(loadStyleOverrides(), {});
  });
});

test('visibility hidden intervals round-trip and are filtered by known intervals', () => {
  withStorage(() => {
    saveHiddenIntervals({ 'a:x': ['5m', 'bogus', '1d'] });
    const loaded = loadHiddenIntervals();
    assert.deepEqual(loaded, { 'a:x': ['5m', '1d'] });
    assert.equal(isLayerHiddenOn('a:x', '5m', loaded), true);
    assert.equal(isLayerHiddenOn('a:x', '15m', loaded), false);
  });
});

test('color override round-trips through storage and wins over the script color', () => {
  withStorage(() => {
    // P1：颜色覆盖持久化（策略仓位区 owner 的三个分组共用这套数据）
    saveStyleOverrides({
      'position-zone': { stopZone: { color: '#7b3ff2' } },
      'a:artifact': { orderBlock: { color: '#E08A00', lineStyle: 'dotted' } },
    });
    const loaded = loadStyleOverrides();
    // 小写颜色在加载时归一为大写
    assert.equal(loaded['position-zone']?.stopZone?.color, '#7B3FF2');
    assert.equal(loaded['a:artifact']?.orderBlock?.color, '#E08A00');

    // 覆盖色优先于脚本/主题默认色；没有覆盖时回落 base.color（既有行为不变）
    const overridden = resolveObjectStyle('orderBlock', { color: '#00B883' }, loaded['a:artifact']);
    assert.equal(overridden.color, '#E08A00');
    assert.equal(overridden.lineStyle, 'dotted');
    const untouched = resolveObjectStyle('orderBlock', { color: '#00B883' }, loaded['position-zone']);
    assert.equal(untouched.color, '#00B883');
    // 清除覆盖（color: undefined）后同样回落
    const cleared = resolveObjectStyle('orderBlock', { color: '#00B883' }, { orderBlock: { color: undefined } });
    assert.equal(cleared.color, '#00B883');
  });
});

test('invalid color values are dropped when loading; legacy entries keep loading', () => {
  withStorage(() => {
    localStorage.setItem(
      'tradepulse.chartObjectStyle',
      JSON.stringify({
        'a:x': {
          structure: { color: 'red', lineStyle: 'solid' },
          orderBlock: { color: '#12345' },
          fvg: { color: '#GGHHII' },
          swing: { lineWidth: 2 },
        },
      }),
    );
    const loaded = loadStyleOverrides();
    // 非法颜色被丢弃，同组的其它合法字段与不含颜色的旧数据全部保留
    assert.deepEqual(loaded, {
      'a:x': {
        structure: { lineStyle: 'solid' },
        swing: { lineWidth: 2 },
      },
    });
  });
});
