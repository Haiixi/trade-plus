import assert from 'node:assert/strict';
import { test } from 'node:test';

import { ApiError, apiErrorText } from '../src/shared/http/errors.ts';

/**
 * apiErrorText 取词契约（需求 §15.7 / 验收 E、§16.0 第 1 条）：
 * - 网络层失败（fetch 抛 TypeError）统一换成双语人话，中文界面不出现
 *   「Failed to fetch」「NetworkError …」「Load failed」这类英文技术文案；
 * - AbortError 是 DOMException（不是 TypeError），原样返回 message，调用方自行过滤取消；
 * - 其它 Error 原样返回；ApiError 中文优先 messageZh。
 */

// 浏览器实测的三种网络失败措辞：Chrome / Firefox / Safari
const NETWORK_MESSAGES = [
  'Failed to fetch',
  'NetworkError when attempting to fetch resource.',
  'Load failed',
];

const ZH_NETWORK_TEXT = '网络连接失败，请检查网络后重试';
const EN_NETWORK_TEXT = 'Network request failed — check your connection and try again';

for (const message of NETWORK_MESSAGES) {
  test(`network TypeError maps to the bilingual human message (${message})`, () => {
    assert.equal(apiErrorText(new TypeError(message), 'zh'), ZH_NETWORK_TEXT);
    assert.equal(apiErrorText(new TypeError(message), 'en'), EN_NETWORK_TEXT);
  });
}

test('plain Error and non-network TypeError keep their message (no over-matching)', () => {
  assert.equal(apiErrorText(new Error('boom'), 'zh'), 'boom');
  assert.equal(apiErrorText(new Error('boom'), 'en'), 'boom');
  // 不含 fetch / network / load failed 的 TypeError 不误伤
  assert.equal(apiErrorText(new TypeError('boom'), 'zh'), 'boom');
});

test('AbortError is returned as-is; callers filter cancellations themselves', () => {
  const abort = new DOMException('The operation was aborted.', 'AbortError');
  assert.equal(apiErrorText(abort, 'zh'), 'The operation was aborted.');
  assert.equal(apiErrorText(abort, 'en'), 'The operation was aborted.');
});

test('ApiError: zh prefers messageZh, en uses message, missing messageZh falls back', () => {
  const err = new ApiError(503, 'X', 'upstream unavailable', '服务暂不可用');
  assert.equal(apiErrorText(err, 'zh'), '服务暂不可用');
  assert.equal(apiErrorText(err, 'en'), 'upstream unavailable');
  // 走查 W7：5xx 无 messageZh 在中文模式改显示人话（见下方用例）
  assert.equal(
    apiErrorText(new ApiError(500, 'X', 'internal error'), 'zh'),
    '服务暂时不可用，请稍后重试（后端可能正在重启）',
  );
});

// 走查修复 F1：旧后端没有的接口返回 404 / 405，不再显示英文「Not Found」
test('ApiError 404/405 without messageZh maps to the bilingual upgrade hint', () => {
  const notFound = new ApiError(404, 'HTTP_ERROR', 'Not Found');
  assert.equal(apiErrorText(notFound, 'zh'), '服务端还不支持这个操作：后端需要升级到最新版本后再试');
  assert.equal(
    apiErrorText(notFound, 'en'),
    'The server does not support this action yet — the backend needs to be upgraded',
  );
  const methodNotAllowed = new ApiError(405, 'HTTP_ERROR', 'Method Not Allowed');
  assert.equal(apiErrorText(methodNotAllowed, 'zh'), '服务端还不支持这个操作：后端需要升级到最新版本后再试');
});

test('ApiError business 404 with messageZh is not misinterpreted as unsupported action', () => {
  // 新后端的业务 404 都带 messageZh：仍然显示后端中文原因
  assert.equal(apiErrorText(new ApiError(404, 'X', 'not found', '账户不存在'), 'zh'), '账户不存在');
  assert.equal(apiErrorText(new ApiError(404, 'X', 'not found', '账户不存在'), 'en'), 'not found');
});

// 走查修复 W7：后端下线时 Vite 代理回 500 纯文本，得到无 messageZh 的 ApiError(5xx)
test('ApiError 5xx without messageZh maps to the bilingual server-unavailable text in zh', () => {
  for (const status of [500, 502, 503, 504]) {
    const err = new ApiError(status, 'HTTP_ERROR', 'Internal Server Error');
    assert.equal(apiErrorText(err, 'zh'), '服务暂时不可用，请稍后重试（后端可能正在重启）');
    // 英文模式保持 message 不变
    assert.equal(apiErrorText(err, 'en'), 'Internal Server Error');
  }
});

test('ApiError 5xx with messageZh still shows the backend zh reason; 4xx keeps the raw message', () => {
  assert.equal(
    apiErrorText(new ApiError(500, 'X', 'boom', '计划执行失败'), 'zh'),
    '计划执行失败',
  );
  // 4xx 无 messageZh 不受 W7 影响
  assert.equal(apiErrorText(new ApiError(400, 'X', 'bad request'), 'zh'), 'bad request');
});

test('ApiError other statuses without messageZh keep the raw message', () => {
  assert.equal(apiErrorText(new ApiError(400, 'X', 'bad request'), 'zh'), 'bad request');
  assert.equal(apiErrorText(new ApiError(409, 'X', 'conflict'), 'zh'), 'conflict');
});
