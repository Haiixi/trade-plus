import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

/**
 * 平台内置指标/策略数据源守卫：源码与参数 schema 必须来自后端平台库
 * （`GET /api/v1/custom-indicators` / `GET /api/v1/strategies` / `GET /api/v1/chart-studies/artifacts`
 * 返回 `isPlatform` / `builtinKey` / 完整 params / sourceText），
 * 禁止在前端 types 里回退为硬编码副本（后端脚本更新后前端会展示过期内容）。
 */

const INDICATOR_TYPES_PATH = fileURLToPath(
  new URL('../src/features/indicators/types.ts', import.meta.url),
);
const STRATEGY_TYPES_PATH = fileURLToPath(
  new URL('../src/features/strategies/types.ts', import.meta.url),
);

const FORBIDDEN = [
  'SMC_STRUCTURE_SOURCE',
  'SUPERTREND_PLATFORM_SOURCE',
  'SMC_PLATFORM_PARAMS',
  'SUPERTREND_PLATFORM_PARAMS',
  'def step(ctx, state)',
];

test('frontend types do not embed platform indicator/strategy source or params', () => {
  for (const [label, path] of [
    ['indicators/types.ts', INDICATOR_TYPES_PATH],
    ['strategies/types.ts', STRATEGY_TYPES_PATH],
  ] as const) {
    const source = readFileSync(path, 'utf8');
    for (const needle of FORBIDDEN) {
      assert.ok(
        !source.includes(needle),
        `${label} must not embed ${needle}; read platform data from the backend API instead`,
      );
    }
  }
});

test('platform fields exist on the API contract types', () => {
  const indicatorTypes = readFileSync(INDICATOR_TYPES_PATH, 'utf8');
  assert.match(indicatorTypes, /isPlatform\?: boolean/);
  assert.match(indicatorTypes, /builtinKey\?: string \| null/);
  assert.match(indicatorTypes, /export function toChartParamSpecs/);

  const strategyTypes = readFileSync(STRATEGY_TYPES_PATH, 'utf8');
  assert.match(strategyTypes, /isPlatform\?: boolean/);
  assert.match(strategyTypes, /builtinKey\?: string \| null/);
  assert.match(strategyTypes, /params\?: ChartParamSpec\[\]/);
});
