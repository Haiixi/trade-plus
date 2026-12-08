import { enumLabel, TASK_STATUS_LABELS } from '../../shared/enumLabels';
import type { UiLang } from '../../shared/i18n';

/** 任务状态双语标签；RUNNING 且跟随新 bar 时显示「增量跟踪中 / Following live」。 */
export function formatJobStatus(status: string, followLive: boolean, lang: UiLang): string {
  if (status === 'RUNNING' && followLive) {
    return lang === 'zh' ? '增量跟踪中' : 'Following live';
  }
  return enumLabel(TASK_STATUS_LABELS, status, lang);
}

/** API maxDrawdown 为比例小数，如 "0.12" → "12.0%" */
export function formatMaxDrawdown(raw: string): string {
  const n = Number(raw);
  if (!Number.isFinite(n)) return raw;
  return `${(n * 100).toFixed(1)}%`;
}

export function shortPublicId(id: string): string {
  return id.slice(0, 8);
}
