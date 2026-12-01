import type { ChartParamSpec } from './chartStudiesApi';

/** Active UI language: `zh` (default) or `en`. Kept in one place so the settings panel can follow it. */
export function uiLanguage(): 'zh' | 'en' {
  if (typeof localStorage === 'undefined') return 'zh';
  const stored = localStorage.getItem('tradepulse.lang');
  return stored === 'en' ? 'en' : 'zh';
}

/** Bilingual parameter name (falls back to the key). */
export function paramDisplayName(spec: ChartParamSpec, lang: 'zh' | 'en' = uiLanguage()): string {
  return spec.labels?.[lang] ?? spec.labels?.zh ?? spec.key;
}

/** Bilingual enum option name (falls back to the raw option). */
export function optionDisplayName(
  spec: ChartParamSpec,
  option: string,
  lang: 'zh' | 'en' = uiLanguage(),
): string {
  return spec.optionLabels?.[option]?.[lang] ?? spec.optionLabels?.[option]?.zh ?? option;
}

/** Normalised string form of a param value coming from the panel store. */
export function paramValueText(spec: ChartParamSpec, raw: string | undefined): string {
  if (raw !== undefined && raw !== '') return raw;
  return String(spec.default);
}

/** 写入语言偏好（与 `uiLanguage` 同键 `tradepulse.lang`；i18n Provider 也读写它）。 */
export function setUiLanguage(lang: 'zh' | 'en'): void {
  if (typeof localStorage === 'undefined') return;
  try {
    localStorage.setItem('tradepulse.lang', lang);
  } catch {
    /* 隐私模式等写入失败：忽略 */
  }
}

/** Bilingual tooltip text (empty string when the spec has no tooltip). */
export function paramTooltip(spec: ChartParamSpec, lang: 'zh' | 'en' = uiLanguage()): string {
  return spec.tooltip?.[lang] ?? spec.tooltip?.zh ?? '';
}

/** Bilingual TV group title (falls back to the raw group key uppercased, or ''). */
export function paramGroupLabel(spec: ChartParamSpec, lang: 'zh' | 'en' = uiLanguage()): string {
  const labels = spec.groupLabels;
  if (labels) return labels[lang] || labels.zh || spec.group || '';
  if (spec.group) return spec.group.toUpperCase();
  return '';
}
