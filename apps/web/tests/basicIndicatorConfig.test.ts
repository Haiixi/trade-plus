import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  BASIC_INDICATOR_DEFS,
  BASIC_INDICATOR_INTERVALS,
  BASIC_INDICATOR_KEYS,
  BASIC_INDICATOR_STORAGE_KEY,
  activeBasicIndicatorKeys,
  basicIndicatorParamSpecs,
  basicIndicatorParamsPayload,
  defaultBasicIndicatorConfig,
  defaultBasicIndicatorConfigs,
  isBasicIndicatorVisibleOn,
  loadBasicIndicatorConfigs,
  resetBasicIndicatorConfig,
  sanitizeBasicIndicatorConfigs,
  saveBasicIndicatorConfigs,
} from '../src/features/markets/basicIndicatorConfig.ts';
import { VISIBILITY_INTERVALS } from '../src/features/markets/chartObjectStyle.ts';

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

test('six basic indicators with TV defaults, series styles and visibility schema', () => {
  assert.deepEqual([...BASIC_INDICATOR_KEYS], ['MA', 'EMA', 'BOLL', 'MACD', 'KDJ', 'RSI']);
  assert.equal(BASIC_INDICATOR_DEFS.length, 6);

  const ma = BASIC_INDICATOR_DEFS.find((d) => d.key === 'MA');
  assert.ok(ma);
  assert.deepEqual(
    ma.params.map((p) => [p.key, p.default, p.min, p.max]),
    [
      ['fast', 5, 1, 500],
      ['mid', 10, 1, 500],
      ['slow', 20, 1, 500],
    ],
  );
  assert.deepEqual(
    ma.series.map((s) => [s.key, s.color]),
    [
      ['ma5', '#b46a46'],
      ['ma10', '#c88735'],
      ['ma20', '#5a4b43'],
    ],
  );

  const boll = BASIC_INDICATOR_DEFS.find((d) => d.key === 'BOLL');
  assert.ok(boll);
  assert.equal(boll.params[1].key, 'mult');
  assert.equal(boll.params[1].step, 0.1);

  const macd = BASIC_INDICATOR_DEFS.find((d) => d.key === 'MACD');
  assert.ok(macd);
  assert.deepEqual(macd.params.map((p) => p.default), [12, 26, 9]);
  const rsi = BASIC_INDICATOR_DEFS.find((d) => d.key === 'RSI');
  assert.ok(rsi);
  assert.deepEqual(rsi.series.map((s) => s.color), ['#7c5cbf']);

  // 每个指标的默认配置：全部序列可见、周期与 BASIC_INDICATOR_INTERVALS 一致
  for (const key of BASIC_INDICATOR_KEYS) {
    const cfg = defaultBasicIndicatorConfig(key);
    assert.deepEqual(cfg.intervals, [...BASIC_INDICATOR_INTERVALS]);
    for (const s of BASIC_INDICATOR_DEFS.find((d) => d.key === key)!.series) {
      const st = cfg.style[s.key];
      assert.equal(st.visible, true);
      assert.equal(st.color, s.color);
      assert.ok([1, 2, 3].includes(st.lineWidth));
      assert.ok(['solid', 'dashed', 'dotted'].includes(st.lineStyle));
    }
  }

  // 可见范围与行情页周期按钮完全一致（5m..1y，无 1m）
  assert.deepEqual(
    [...VISIBILITY_INTERVALS],
    ['5m', '15m', '1h', '4h', '1d', '1w', '1M', '1y'],
  );
  assert.ok([...BASIC_INDICATOR_INTERVALS].includes('1y'));
});

test('param specs are bilingual, grouped and serialisable to query params', () => {
  const specs = basicIndicatorParamSpecs('EMA');
  assert.equal(specs.length, 3);
  for (const spec of specs) {
    assert.equal(spec.group, 'inputs');
    assert.deepEqual(spec.groupLabels, { zh: '参数输入', en: 'INPUTS' });
    assert.ok(spec.labels && spec.labels.zh && spec.labels.en);
  }
  const payload = basicIndicatorParamsPayload(defaultBasicIndicatorConfigs(), ['MA', 'RSI']);
  assert.deepEqual(payload, {
    MA: { fast: 5, mid: 10, slow: 20 },
    RSI: { period: 14 },
  });
});

test('sanitize drops invalid styles, clamps params and filters unknown intervals', () => {
  const sanitized = sanitizeBasicIndicatorConfigs({
    MA: {
      params: { fast: 0, mid: 10, slow: 9999, bogus: 7 },
      style: {
        ma5: { color: 'nothex', lineWidth: 9, lineStyle: 'wavy' },
        ma10: { visible: true, color: '#ABCDEF', lineWidth: 3, lineStyle: 'dotted' },
      },
      intervals: ['5m', 'bogus', '1y', '5m'],
    },
  });
  assert.equal(sanitized.MA.params.fast, 1); // clamp to min
  assert.equal(sanitized.MA.params.mid, 10);
  assert.equal(sanitized.MA.params.slow, 500); // clamp to max
  assert.equal(sanitized.MA.style.ma5.color, '#b46a46'); // 回落默认色（保持 schema 原样）
  assert.equal(sanitized.MA.style.ma5.visible, true); // 缺失 visible 回落默认
  assert.equal(sanitized.MA.style.ma5.lineWidth, 1); // 9 → 回落默认线宽
  assert.deepEqual(sanitized.MA.style.ma10, { visible: true, color: '#ABCDEF', lineWidth: 3, lineStyle: 'dotted' });
  assert.deepEqual(sanitized.MA.intervals, ['5m', '1y']); // 保序、去未知周期
  // 其它指标保持默认
  assert.deepEqual(sanitized.RSI, defaultBasicIndicatorConfig('RSI'));
});

test('configs round-trip through localStorage and reset per indicator', () => {
  withStorage(() => {
    const configs = defaultBasicIndicatorConfigs();
    configs.KDJ.style.k.visible = false;
    configs.KDJ.params.period = 21;
    saveBasicIndicatorConfigs(configs);
    assert.ok(localStorage.getItem(BASIC_INDICATOR_STORAGE_KEY)?.includes('"KDJ"'));

    const loaded = loadBasicIndicatorConfigs();
    assert.equal(loaded.KDJ.params.period, 21);
    assert.equal(loaded.KDJ.style.k.visible, false);
    assert.equal(loaded.MA.params.fast, 5);

    const reset = resetBasicIndicatorConfig(loaded, 'KDJ');
    assert.equal(reset.KDJ.params.period, 9);
    assert.equal(reset.KDJ.style.k.visible, true);
    assert.equal(reset.MA.params.fast, 5); // 单项重置不影响他人
  });
});

test('load falls back to defaults without storage or with garbage payloads', () => {
  withStorage(() => {
    assert.deepEqual(loadBasicIndicatorConfigs(), defaultBasicIndicatorConfigs());
    localStorage.setItem(BASIC_INDICATOR_STORAGE_KEY, 'not-json');
    assert.deepEqual(loadBasicIndicatorConfigs(), defaultBasicIndicatorConfigs());
    localStorage.setItem(BASIC_INDICATOR_STORAGE_KEY, JSON.stringify({ MA: 'garbage' }));
    const loaded = loadBasicIndicatorConfigs();
    assert.deepEqual(loaded.MA, defaultBasicIndicatorConfig('MA'));
  });
});

test('visibility filter drives which basic indicators stay active on an interval', () => {
  const configs = defaultBasicIndicatorConfigs();
  configs.MA.intervals = ['5m', '15m'];
  configs.RSI.intervals = [];
  assert.equal(isBasicIndicatorVisibleOn(configs.MA, '5m'), true);
  assert.equal(isBasicIndicatorVisibleOn(configs.MA, '1d'), false);
  // RSI 全周期隐藏 → 5m 上只剩 MA/EMA
  assert.deepEqual(
    activeBasicIndicatorKeys(configs, { main: ['MA', 'EMA'], sub: 'RSI', interval: '5m' }),
    ['MA', 'EMA'],
  );
  // 副图切到 MACD（全周期可见）→ 进入活跃列表
  assert.deepEqual(
    activeBasicIndicatorKeys(configs, { main: ['MA'], sub: 'MACD', interval: '15m' }),
    ['MA', 'MACD'],
  );
});
