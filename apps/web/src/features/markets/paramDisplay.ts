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
