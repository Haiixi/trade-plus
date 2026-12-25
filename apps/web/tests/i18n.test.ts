import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { setUiLanguage, uiLanguage } from '../src/features/markets/paramDisplay.ts';

/**
 * 全局中英切换（需求 #7）的持久化契约：
 * - 语言偏好存 `tradepulse.lang`，`paramDisplay.uiLanguage` / `setUiLanguage` 与
 *   `shared/i18n.tsx` 的 LanguageProvider 读写同一键；
 * - i18n.tsx 是 TSX（node --test 无法直接加载），这里对其源码做结构校验：
 *   DICT 每条都必须同时提供 zh / en，且导出 LanguageProvider / useI18n。
 */

const I18N_PATH = fileURLToPath(new URL('../src/shared/i18n.tsx', import.meta.url));

function withStorage(run: () => void) {
  const store = new Map<string, string>();
  const fake = {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, String(v)),
    removeItem: (k: string) => store.delete(k),
    clear: () => store.clear(),
    key: () => null,
    length: 0,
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

test('setUiLanguage persists the tradepulse.lang key honoured by uiLanguage', () => {
  withStorage(() => {
    assert.equal(uiLanguage(), 'zh');
    setUiLanguage('en');
    assert.equal(localStorage.getItem('tradepulse.lang'), 'en');
    assert.equal(uiLanguage(), 'en');
    setUiLanguage('zh');
    assert.equal(localStorage.getItem('tradepulse.lang'), 'zh');
    assert.equal(uiLanguage(), 'zh');
  });
});

test('i18n.tsx dictionary entries are all bilingual and non-empty', () => {
  const source = readFileSync(I18N_PATH, 'utf8');
  const start = source.indexOf('export const DICT = {');
  const end = source.indexOf('} as const;', start);
  assert.ok(start > 0, 'DICT block found');
  assert.ok(end > start, 'DICT block terminated');
  const block = source.slice(start, end);
  // 条目可能是多行的（长句），按「key: { zh: '…', en: '…' }」整体匹配
  const entryRe = /([A-Za-z_][A-Za-z0-9_]*):\s*\{([^{}]*?)\}/g;
  const zhRe = /zh:\s*'((?:[^'\\]|\\.)*)'/;
  const enRe = /en:\s*'((?:[^'\\]|\\.)*)'/;
  const keys = new Set<string>();
  for (const match of block.matchAll(entryRe)) {
    const key = match[1];
    const body = match[2];
    if (!body.includes('zh:')) continue; // 跳过注释等非条目片段
    const zh = body.match(zhRe);
    const en = body.match(enRe);
    assert.ok(zh, `zh text present for ${key}`);
    assert.ok(en, `en text present for ${key}`);
    assert.ok(zh[1].length > 0, `zh text non-empty for ${key}`);
    assert.ok(en[1].length > 0, `en text non-empty for ${key}`);
    keys.add(key);
  }
  assert.ok(keys.size >= 80, `dictionary size ${keys.size} >= 80`);
});

test('i18n.tsx exports LanguageProvider, useI18n and the lang storage contract', () => {
  const source = readFileSync(I18N_PATH, 'utf8');
  assert.match(source, /export function LanguageProvider/);
  assert.match(source, /export function useI18n/);
  assert.match(source, /export type UiLang = 'zh' \| 'en'/);
  assert.match(source, /'tradepulse\.lang'/);
  assert.match(source, /document\.documentElement\.lang/);
});
