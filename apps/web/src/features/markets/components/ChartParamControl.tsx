import type { ChartParamSpec } from '../chartStudiesApi';
import { optionDisplayName, paramDisplayName, paramValueText } from '../paramDisplay';
import type { UiLang } from '../../../shared/i18n';
import { readStoredLang } from '../../../shared/i18n';

/**
 * One parameter control, rendered by kind: number / checkbox / select / colour picker.
 * `data-testid` is stable (`chart-study-param-<artifactId>-<key>`) for E2E.
 * TV 增强：`timeframe` 是下拉选择（空值显示「图表 / Chart」），color 是方块色板，
 * `lang` 响应全局中英切换；`bare` 用于 inline 行内组合（隐藏自身的文字标签/外框）。
 */

const TIMEFRAME_OPTIONS = ['', '5m', '15m', '1h', '4h', '1D', '1W', '1M'] as const;

export function ChartParamControl({
  spec,
  raw,
  onChange,
  testId,
  width = 96,
  lang,
  bare = false,
}: {
  spec: ChartParamSpec;
  raw: string | undefined;
  onChange: (next: string) => void;
  testId?: string;
  width?: number;
  /** 面板/弹窗向下传语言；缺省时读存储偏好。 */
  lang?: UiLang;
  /** inline 行内组合模式：控件不带自身标签说明（左列已有统一名字）。 */
  bare?: boolean;
}) {
  const value = paramValueText(spec, raw);
  const name = paramDisplayName(spec, lang ?? readStoredLang());
  const cls = bare ? 'input mono param-control bare' : 'input mono param-control';

  if (spec.type === 'bool') {
    return (
      <input
        type="checkbox"
        className="tv-checkbox"
        data-testid={testId}
        aria-label={name}
        title={name}
        checked={value === 'true' || value === '1'}
        onChange={(e) => onChange(e.target.checked ? 'true' : 'false')}
      />
    );
  }
  if (spec.type === 'enum') {
    const options = spec.options ?? [];
    return (
      <select
        className={cls}
        data-testid={testId}
        aria-label={name}
        title={name}
        style={{ width }}
        value={options.includes(value) ? value : String(spec.default)}
        onChange={(e) => onChange(e.target.value)}
      >
        {options.map((option) => (
          <option key={option} value={option}>
            {optionDisplayName(spec, option, lang ?? readStoredLang())}
          </option>
        ))}
      </select>
    );
  }
  if (spec.type === 'timeframe') {
    // TV：timeframe 是下拉框；空值显示「图表 / Chart」（跟随当前图表周期）。
    const options = (spec.options as readonly string[] | undefined) ?? TIMEFRAME_OPTIONS;
    const list = options.length > 0 ? options : TIMEFRAME_OPTIONS;
    const tfValue = list.includes(value) ? value : list.includes('') ? '' : String(spec.default);
    return (
      <select
        className={cls}
        data-testid={testId}
        aria-label={name}
        title={name}
        style={{ width }}
        value={tfValue}
        onChange={(e) => onChange(e.target.value)}
      >
        {list.map((option) => (
          <option key={option || '__chart'} value={option}>
            {option === '' ? (lang === 'en' ? 'Chart' : '图表') : option}
          </option>
        ))}
      </select>
    );
  }
  if (spec.type === 'color') {
    return (
      <span className={`color-swatch${bare ? ' bare' : ''}`} title={name}>
        <input
          type="color"
          data-testid={testId}
          aria-label={name}
          value={/^#[0-9A-Fa-f]{6}$/.test(value) ? value : '#7a6ff0'}
          onChange={(e) => onChange(e.target.value.toUpperCase())}
        />
      </span>
    );
  }
  return (
    <input
      className={cls}
      data-testid={testId}
      aria-label={name}
      title={name}
      style={{ width: Math.min(width, 96) }}
      type="number"
      value={value}
      min={spec.min}
      max={spec.max}
      step={spec.step ?? (spec.type === 'int' ? 1 : 'any')}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}
