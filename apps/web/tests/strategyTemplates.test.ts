import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import * as sampleSource from '../src/features/strategies/sampleSource.ts';

const I18N_PATH = fileURLToPath(new URL('../src/shared/i18n.tsx', import.meta.url));

function requireMacdTemplate(): string {
  assert.equal(
    typeof sampleSource.strategyTemplateSource,
    'function',
    'sampleSource.ts must export strategyTemplateSource',
  );
  assert.equal(
    typeof sampleSource.MACD_CROSS_TEMPLATE,
    'string',
    'sampleSource.ts must export MACD_CROSS_TEMPLATE',
  );
  return sampleSource.MACD_CROSS_TEMPLATE;
}

test('default create template stays on the existing dual MA sample', () => {
  assert.equal(
    typeof sampleSource.strategyTemplateSource,
    'function',
    'sampleSource.ts must export strategyTemplateSource',
  );
  assert.equal(sampleSource.DEFAULT_STRATEGY_TEMPLATE, 'default');
  assert.equal(
    sampleSource.strategyTemplateSource('PYTHON', sampleSource.DEFAULT_STRATEGY_TEMPLATE),
    sampleSource.SAMPLE_ON_BAR_SOURCE,
  );
  assert.equal(sampleSource.sampleSourceForDialect('PYTHON'), sampleSource.SAMPLE_ON_BAR_SOURCE);
});

test('MACD template is PYTHON on_bar source with indicator call and golden/dead logic', () => {
  const source = requireMacdTemplate();
  assert.equal(sampleSource.strategyTemplateSource('PYTHON', 'macd_cross'), source);
  assert.match(source, /def on_bar\(ctx\):/);
  // Default copies use the name 「MACD 副本」; template must not pass params.
  assert.ok(source.includes('pts = ctx["indicator"]("MACD 副本")'));
  assert.doesNotMatch(source, /ctx\["indicator"\]\s*\(\s*"MACD 副本"\s*,/);
  // Fewer than two indicator points -> FLAT (no trading signal).
  assert.match(source, /if len\(pts\) < 2:\s*\n\s*return \{"side": "FLAT"\}/);
  // Uses the last two dif/dea pairs only.
  assert.ok(source.includes('pts[-2]["values"]'));
  assert.ok(source.includes('pts[-1]["values"]'));
  assert.ok(source.includes('float(prev_values["dif"])'));
  assert.ok(source.includes('float(prev_values["dea"])'));
  assert.ok(source.includes('float(last_values["dif"])'));
  assert.ok(source.includes('float(last_values["dea"])'));
  // Golden cross BUY / dead cross SELL with stable reason codes.
  assert.match(
    source,
    /if dif_prev <= dea_prev and dif > dea:\s*\n\s*return \{"side": "BUY", "strength": "[0-9.]+", "reason": "macd_golden_cross"\}/,
  );
  assert.match(
    source,
    /if dif_prev >= dea_prev and dif < dea:\s*\n\s*return \{"side": "SELL", "strength": "[0-9.]+", "reason": "macd_dead_cross"\}/,
  );
  // Signals stay minimal: side/strength/reason only (no stop/target payload keys).
  assert.doesNotMatch(source, /["'](?:stop|target)["']\s*:/);
  // Template comments document prerequisite, F-100 caveat, freshness and daily cap.
  assert.ok(source.includes('MACD 副本'));
  assert.ok(source.includes('12/26/9'));
  assert.ok(source.includes('F-100'));
  assert.ok(source.includes('MANUAL'));
  assert.ok(source.includes('300'));
  assert.ok(source.includes('3 条'));
  assert.ok(source.includes('ATR'));
});

test('switching dialect returns the existing sample sources unchanged', () => {
  const cases: Array<[string, string, string]> = [
    ['PYTHON', sampleSource.SAMPLE_ON_BAR_SOURCE, requireMacdTemplate()],
    ['PINE_SCRIPT', sampleSource.SAMPLE_PINE_SOURCE, sampleSource.SAMPLE_PINE_SOURCE],
    ['PINE_LIKE', sampleSource.SAMPLE_PINE_SOURCE, sampleSource.SAMPLE_PINE_SOURCE],
    ['AISCRIPT', sampleSource.SAMPLE_AISCRIPT_SOURCE, sampleSource.SAMPLE_AISCRIPT_SOURCE],
  ];
  for (const [dialect, defaultSource, macdSource] of cases) {
    assert.equal(sampleSource.sampleSourceForDialect(dialect), defaultSource, `${dialect} legacy sample`);
    assert.equal(
      sampleSource.strategyTemplateSource(dialect, 'default'),
      defaultSource,
      `${dialect} default template`,
    );
    assert.equal(
      sampleSource.strategyTemplateSource(dialect, 'macd_cross'),
      macdSource,
      `${dialect} macd template`,
    );
  }
  // Switching PINE back to PYTHON with the default template restores the dual MA sample.
  assert.equal(
    sampleSource.strategyTemplateSource('PYTHON', 'default'),
    sampleSource.SAMPLE_ON_BAR_SOURCE,
  );
});

test('MACD template has no imports and passes simple static source checks', () => {
  const source = requireMacdTemplate();
  assert.doesNotMatch(source, /^\s*(?:import|from)\s+\S/m, 'no imports');
  assert.doesNotMatch(source, /\b(?:exec|eval|open)\s*\(/, 'no dynamic execution/file access');
  assert.doesNotMatch(source, /\t/, 'spaces only (no tabs)');
  assert.doesNotMatch(source, /`/, 'no backticks');
  assert.notEqual(source.trim(), '');
  assert.ok(source.endsWith('\n'), 'template ends with newline');
  assert.equal((source.match(/^def on_bar\(ctx\):/gm) ?? []).length, 1);
  for (const [open, close] of [
    ['(', ')'],
    ['[', ']'],
    ['{', '}'],
  ] as const) {
    const openCount = source.split(open).length - 1;
    const closeCount = source.split(close).length - 1;
    assert.equal(openCount, closeCount, `balanced ${open}${close}`);
  }
});

test('i18n exposes bilingual labels for the strategy template selector', () => {
  const source = readFileSync(I18N_PATH, 'utf8');
  for (const key of [
    'strategy_template_label',
    'strategy_template_default',
    'strategy_template_macd_cross',
    'strategy_template_hint',
  ]) {
    const start = source.indexOf(`  ${key}: {`);
    assert.ok(start > 0, `${key} present in DICT`);
    const end = source.indexOf('},', start);
    assert.ok(end > start, `${key} entry terminates`);
    const block = source.slice(start, end + 2);
    assert.match(block, /zh:\s*'[^']+'/, `${key} has zh text`);
    assert.match(block, /en:\s*'[^']+'/, `${key} has en text`);
  }
});
