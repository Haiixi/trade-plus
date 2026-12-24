import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  canGoNextAccountCreate,
  goBackAccountCreate,
  goNextAccountCreate,
  initialAccountCreateFlow,
  selectAccountCategory,
  selectAccountMode,
} from '../src/features/accounts/accountCreateFlow.ts';

/** 新建向导步骤流转契约（R35-3 / F-101）：OWN 第 2 步不再死路，第 3 步统一回第 2 步。 */

test('initial flow starts at step 1 with PAPER mode', () => {
  assert.deepEqual(initialAccountCreateFlow(), { step: 1, category: null, mode: 'PAPER' });
});

test('OWN category can advance from step 2 to step 3 with PAPER mode', () => {
  const step2 = selectAccountCategory(initialAccountCreateFlow(), 'OWN');
  assert.equal(step2.step, 2);
  assert.equal(step2.category, 'OWN');
  assert.equal(canGoNextAccountCreate(step2), true);
  const step3 = goNextAccountCreate(step2);
  assert.equal(step3.step, 3);
  assert.equal(step3.category, 'OWN');
  assert.equal(step3.mode, 'PAPER');
});

test('CRYPTO category advances to step 3 with PAPER or LIVE mode', () => {
  const step2 = selectAccountCategory(initialAccountCreateFlow(), 'CRYPTO');
  assert.equal(canGoNextAccountCreate(step2), false);
  assert.equal(goNextAccountCreate(step2).step, 2);
  const paper = selectAccountMode(step2, 'PAPER');
  assert.equal(paper.step, 3);
  assert.equal(paper.category, 'CRYPTO');
  assert.equal(paper.mode, 'PAPER');
  const live = selectAccountMode(step2, 'LIVE');
  assert.equal(live.step, 3);
  assert.equal(live.category, 'CRYPTO');
  assert.equal(live.mode, 'LIVE');
});

test('step 2 back returns to step 1 and keeps selected category', () => {
  const step2 = selectAccountCategory(initialAccountCreateFlow(), 'OWN');
  const back = goBackAccountCreate(step2);
  assert.equal(back.step, 1);
  assert.equal(back.category, 'OWN');
});

test('step 3 back returns to step 2 for both OWN and CRYPTO', () => {
  const ownStep3 = goNextAccountCreate(selectAccountCategory(initialAccountCreateFlow(), 'OWN'));
  assert.equal(goBackAccountCreate(ownStep3).step, 2);
  const cryptoStep3 = selectAccountMode(
    selectAccountCategory(initialAccountCreateFlow(), 'CRYPTO'),
    'LIVE',
  );
  const cryptoBack = goBackAccountCreate(cryptoStep3);
  assert.equal(cryptoBack.step, 2);
  assert.equal(cryptoBack.mode, 'LIVE');
  assert.equal(cryptoBack.category, 'CRYPTO');
});

test('A_SHARE selection is ignored (feature unavailable)', () => {
  const state = initialAccountCreateFlow();
  assert.deepEqual(selectAccountCategory(state, 'A_SHARE'), state);
});
