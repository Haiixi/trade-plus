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
