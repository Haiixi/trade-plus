import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

export type DictEntry = { zh: string; en: string };
export type ZoneDict = Record<string, DictEntry>;

let cached: ZoneDict | null = null;

/**
 * 从 i18n.tsx 源码截取 `const DICT = {…} as const;` 的对象字面量（i18n.tsx 是 TSX，
 * node --test 无法直接加载），去掉 `as const` 后用 node:vm 求值得到真实词典——
 * 与 tests/i18n.test.ts 的读源码做法一致，供解释模块的渲染断言使用。
 */
export function loadDict(): ZoneDict {
  if (cached) return cached;
  const path = fileURLToPath(new URL('../../src/shared/i18n.tsx', import.meta.url));
  const source = readFileSync(path, 'utf8');
  const start = source.indexOf('export const DICT = {');
  const end = source.indexOf('} as const;', start);
  if (start < 0 || end < 0) throw new Error('DICT block not found in i18n.tsx');
  const open = source.indexOf('{', start);
  const literal = source.slice(open, end + 1);
  cached = vm.runInNewContext(`(${literal})`) as ZoneDict;
  return cached;
}

/**
 * 结构化条目 → 渲染文本：DICT 模板 + {name} 占位符全量替换（与组件端 renderTemplate
 * / MarketAnalysisPage 的 tf 同一约定）；`text` 条目（人话化后的后端句子）原样返回。
 */
export function renderItem(
  dict: ZoneDict,
  item: { key?: string; params?: Record<string, string | number>; text?: string },
  lang: 'zh' | 'en' = 'zh',
): string {
  if (item.text != null) return item.text;
  const template = item.key ? dict[item.key]?.[lang] ?? '' : '';
  if (!item.params) return template;
  return Object.entries(item.params).reduce(
    (acc, [name, value]) => acc.split(`{${name}}`).join(String(value)),
    template,
  );
}
