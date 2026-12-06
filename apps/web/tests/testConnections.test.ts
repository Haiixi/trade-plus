import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  isTestConnectionLabel,
  TEST_CONNECTION_PREFIXES,
} from '../src/features/exchange/testConnections.ts';

/**
 * 测试连接识别契约（需求 §15.7 R7）：
 * - 识别口径与后端清理脚本一致：默认前缀相同 + 「开头锚定 + 大小写不敏感」；
 * - 前缀不在开头（如 my-test-conn）或只是前缀子串（如 contest / latest）不算测试连接。
 */

// 与后端 cleanup_test_data.sh 的默认前缀 TEST_DATA_PREFIXES 对应
const BACKEND_SCRIPT_PATH = fileURLToPath(
  new URL('../../../tradepulse-bootstrap/scripts/cleanup_test_data.sh', import.meta.url),
);

test('each default prefix matches an anchored, case-insensitive label', () => {
  const hits: Array<[string, string]> = [
    ['e2e-', 'e2e-conn-a'],
    ['chart-ref-', 'chart-ref-okx-main'],
    ['test', 'test-okx'],
    ['smoke-', 'smoke-binance'],
    ['pytest-', 'pytest-conn-01'],
  ];
  for (const [prefix, label] of hits) {
    assert.ok(
      TEST_CONNECTION_PREFIXES.includes(prefix),
      `prefix ${prefix} should be in TEST_CONNECTION_PREFIXES`,
    );
    assert.equal(isTestConnectionLabel(label), true, `${label} should be a test connection`);
  }
  // 前缀本身即命中（与后端 ^test 行为一致）
  assert.equal(isTestConnectionLabel('test'), true);
});

test('matching is case-insensitive', () => {
  assert.equal(isTestConnectionLabel('E2E-x'), true);
  assert.equal(isTestConnectionLabel('Test-x'), true);
  assert.equal(isTestConnectionLabel('SMOKE-LiveCheck'), true);
  assert.equal(isTestConnectionLabel('PYTEST-primary'), true);
});

test('non-test labels are not matched', () => {
  const misses = [
    'my-test-conn', // test 不在开头
    'contest', // 以 cont 开头，test 只是子串
    'latest', // 以 lat 开头
    'binance-main',
  ];
  for (const label of misses) {
    assert.equal(isTestConnectionLabel(label), false, `${label} should NOT be a test connection`);
  }
});

test('empty / null / undefined labels are not test connections', () => {
  assert.equal(isTestConnectionLabel(''), false);
  assert.equal(isTestConnectionLabel(null), false);
  assert.equal(isTestConnectionLabel(undefined), false);
});

test('testnet-style naming is a real connection, stricter than the backend script', () => {
  // testnet / test-net / test_net / test net 开头是真实测试网连接的常见写法，不能误标
  const misses = ['TESTNET', 'testnet-binance', 'Test-Net OKX', 'test_net', 'test net binance'];
  for (const label of misses) {
    assert.equal(isTestConnectionLabel(label), false, `${label} should NOT be a test connection`);
  }
  // 普通 test 前缀仍照常命中
  const hits = ['test-okx', 'testing-key', 'test'];
  for (const label of hits) {
    assert.equal(isTestConnectionLabel(label), true, `${label} should be a test connection`);
  }
});

test('TEST_CONNECTION_PREFIXES matches the backend cleanup script defaults', () => {
  const source = readFileSync(BACKEND_SCRIPT_PATH, 'utf8');
  const match = source.match(/TEST_DATA_PREFIXES:-([^"}]*)/);
  assert.ok(match, 'cleanup_test_data.sh should define TEST_DATA_PREFIXES:-<default>');
  const scriptPrefixes = match[1].split(',').map((p) => p.trim());
  // 集合相等（不依赖顺序），防止前端与后端清理口径漂移
  assert.deepEqual([...TEST_CONNECTION_PREFIXES].sort(), scriptPrefixes.sort());
});
