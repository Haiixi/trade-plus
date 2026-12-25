import assert from 'node:assert/strict';
import { test } from 'node:test';

import type { ChartParamSpec } from '../src/features/markets/chartStudiesApi.ts';
import {
  optionDisplayName,
  paramDisplayName,
  paramValueText,
  uiLanguage,
} from '../src/features/markets/paramDisplay.ts';

const boolSpec: ChartParamSpec = {
  key: 'showLevels',
  type: 'bool',
  default: false,
  labels: { zh: '显示水平线', en: 'Show levels' },
};

const enumSpec: ChartParamSpec = {
  key: 'style',
  type: 'enum',
  default: 'Colored',
  options: ['Colored', 'Monochrome'],
  labels: { zh: '样式', en: 'Style' },
  optionLabels: {
    Colored: { zh: '彩色', en: 'Colored' },
    Monochrome: { zh: '单色', en: 'Monochrome' },
  },
};

const colorSpec: ChartParamSpec = { key: 'bullColor', type: 'color', default: '#00b883' };
const numberSpec: ChartParamSpec = { key: 'length', type: 'int', default: 50, min: 1, max: 200 };

test('paramDisplayName follows the requested language and falls back to the key', () => {
  assert.equal(paramDisplayName(boolSpec, 'zh'), '显示水平线');
  assert.equal(paramDisplayName(boolSpec, 'en'), 'Show levels');
  assert.equal(paramDisplayName(colorSpec, 'zh'), 'bullColor');
  assert.equal(paramDisplayName({ ...boolSpec, labels: undefined }, 'en'), 'showLevels');
});

test('optionDisplayName is bilingual and falls back to the raw option', () => {
  assert.equal(optionDisplayName(enumSpec, 'Monochrome', 'zh'), '单色');
  assert.equal(optionDisplayName(enumSpec, 'Monochrome', 'en'), 'Monochrome');
  assert.equal(optionDisplayName({ ...enumSpec, optionLabels: undefined }, 'Monochrome', 'zh'), 'Monochrome');
});

test('paramValueText defaults to the declared default and keeps panel edits', () => {
  assert.equal(paramValueText(boolSpec, undefined), 'false');
  assert.equal(paramValueText(boolSpec, ''), 'false');
  assert.equal(paramValueText(boolSpec, 'true'), 'true');
  assert.equal(paramValueText(enumSpec, undefined), 'Colored');
  assert.equal(paramValueText(enumSpec, 'Monochrome'), 'Monochrome');
  assert.equal(paramValueText(colorSpec, undefined), '#00b883');
  assert.equal(paramValueText(numberSpec, undefined), '50');
});

test('uiLanguage defaults to zh and honours the stored preference', () => {
  const store = new Map<string, string>();
  const fakeStorage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => store.set(key, value),
    removeItem: (key: string) => store.delete(key),
    clear: () => store.clear(),
    key: () => null,
    length: 0,
  };
  const globals = globalThis as unknown as { localStorage?: unknown };
  const original = globals.localStorage;
  globals.localStorage = fakeStorage;
  try {
    assert.equal(uiLanguage(), 'zh');
    store.set('tradepulse.lang', 'en');
    assert.equal(uiLanguage(), 'en');
    store.set('tradepulse.lang', 'de');
    assert.equal(uiLanguage(), 'zh');
  } finally {
    globals.localStorage = original;
  }
});
