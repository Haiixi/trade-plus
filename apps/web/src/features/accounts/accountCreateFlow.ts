/**
 * 新建账户向导（三步）步骤流转纯函数（R35-3 / F-101）：
 * - 第 1 步选类别（OWN / CRYPTO；A_SHARE 暂未开放，选择被忽略）；
 * - 第 2 步选模式：OWN 固定模拟且可点「下一步」进入第 3 步（此前是死路），CRYPTO 选 PAPER/LIVE 进入第 3 步；
 * - 第 2 步「上一步」回第 1 步；第 3 步「上一步」统一回第 2 步。
 *
 * 不依赖 DOM / React，可被 `node --experimental-strip-types --test` 直接加载。
 */

import type { AccountCategory, AccountMode } from './types';

export type AccountCreateStep = 1 | 2 | 3;

export type AccountCreateFlowState = {
  step: AccountCreateStep;
  category: AccountCategory | null;
  mode: AccountMode;
};

export function initialAccountCreateFlow(): AccountCreateFlowState {
  return { step: 1, category: null, mode: 'PAPER' };
}

/** 第 1 步选类别：A_SHARE 暂未开放，忽略；其余进入第 2 步。 */
export function selectAccountCategory(
  state: AccountCreateFlowState,
  category: AccountCategory,
): AccountCreateFlowState {
  if (category === 'A_SHARE') return state;
  return { ...state, category, step: 2 };
}

/** 第 2 步选模式（CRYPTO 的 PAPER/LIVE，或 OWN 固定 PAPER）：进入第 3 步。 */
export function selectAccountMode(
  state: AccountCreateFlowState,
  mode: AccountMode,
): AccountCreateFlowState {
  return { ...state, mode, step: 3 };
}

/** 第 2 步底部「下一步」仅 OWN 可用（固定模拟）；返回新状态，不变更时原样返回。 */
export function canGoNextAccountCreate(state: AccountCreateFlowState): boolean {
  return state.step === 2 && state.category === 'OWN';
}

export function goNextAccountCreate(state: AccountCreateFlowState): AccountCreateFlowState {
  if (!canGoNextAccountCreate(state)) return state;
  return { ...state, mode: 'PAPER', step: 3 };
}

/** 向导「上一步」：第 3 步统一回第 2 步；第 2 步回第 1 步；第 1 步不动。 */
export function goBackAccountCreate(state: AccountCreateFlowState): AccountCreateFlowState {
  if (state.step === 3) return { ...state, step: 2 };
  if (state.step === 2) return { ...state, step: 1 };
  return state;
}
