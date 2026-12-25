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

/** 「显示名 + 代码」拼接：中文用全角括号、英文用半角括号（参数行 title 等处共用）。 */
export function nameWithCode(name: string, code: string, lang: 'zh' | 'en' = uiLanguage()): string {
  return lang === 'en' ? `${name} (${code})` : `${name}（${code}）`;
}

/** Bilingual TV group title (falls back to the raw group key uppercased, or ''). */
export function paramGroupLabel(spec: ChartParamSpec, lang: 'zh' | 'en' = uiLanguage()): string {
  const labels = spec.groupLabels;
  if (labels) return labels[lang] || labels.zh || spec.group || '';
  if (spec.group) return spec.group.toUpperCase();
  return '';
}

/**
 * 平台内置指标/策略展示名双语格式化：
 * - META 双语名（「中文 · English」）：中文模式只显示中文段（如 `SMC 结构`），
 *   消除中英混排；无该分隔符的名称原样返回；
 * - 英文模式下对已知平台内置键（SMC / SUPERTREND_SPECIAL_PATTERNS）输出规范英文名
 *   （SMC 是技术缩写，保留缩写）；其它平台产物名称不变。
 */
export function formatPlatformDisplayName(
  item: { name: string; builtinKey?: string | null; isPlatform?: boolean },
  lang: 'zh' | 'en' = uiLanguage(),
): string {
  const segments = item.name.split(' · ');
  const isBilingual = item.isPlatform === true && segments.length > 1;
  if (lang !== 'en') {
    return isBilingual ? segments[0] : item.name;
  }
  const key = (item.builtinKey ?? '').trim().toUpperCase();
  if (key === 'SMC' || (!key && item.isPlatform && /SMC|聪明钱/i.test(item.name))) {
    return 'SMC Structure';
  }
  if (
    key === 'SUPERTREND_SPECIAL_PATTERNS' ||
    (!key && item.isPlatform && /超级趋势|SUPERTREND/i.test(item.name))
  ) {
    return 'SuperTrend Special Patterns';
  }
  return isBilingual ? segments.slice(1).join(' · ') : item.name;
}

const KNOWN_SERIES_EN: Record<string, string> = {
  摆动高点: 'Swing High',
  摆动低点: 'Swing Low',
  上轨: 'Upper Band',
  中轨: 'Mid Band',
  下轨: 'Lower Band',
  趋势线: 'Trend',
  多头趋势: 'Bull Trend',
  空头趋势: 'Bear Trend',
  快线: 'Fast',
  慢线: 'Slow',
};

/**
 * 研究序列标题按当前语言友好显示：
 * - 例如「摆动高点 Swing High」：英文下显示「Swing High」，中文下显示「摆动高点」；
 * - 纯中文内置标题在英文下查表回退，其他标题原样返回。
 */
export function formatStudySeriesTitle(title: string, lang: 'zh' | 'en' = uiLanguage()): string {
  const trimmed = title.trim();
  if (!trimmed) return title;
  // 模式 1：「中文名 English Name」
  const zhEn = /^([\u4e00-\u9fff][\u4e00-\u9fff\s·、（）()0-9-]*?)\s+([A-Za-z][A-Za-z0-9\s/().+-]*)$/.exec(
    trimmed,
  );
  if (zhEn) {
    return lang === 'en' ? zhEn[2].trim() : zhEn[1].trim();
  }
  // 模式 2：「English Name 中文名」
  const enZh = /^([A-Za-z][A-Za-z0-9\s/().+-]*?)\s+([\u4e00-\u9fff][\u4e00-\u9fff\s·、（）()0-9-]*)$/.exec(
    trimmed,
  );
  if (enZh) {
    return lang === 'en' ? enZh[1].trim() : enZh[2].trim();
  }
  if (lang === 'en' && KNOWN_SERIES_EN[trimmed]) {
    return KNOWN_SERIES_EN[trimmed];
  }
  return trimmed;
}

