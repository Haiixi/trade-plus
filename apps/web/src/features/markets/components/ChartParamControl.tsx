import { useEffect, useState } from 'react';
import type { ChartParamSpec } from '../chartStudiesApi';
import { optionDisplayName, paramDisplayName, paramValueText } from '../paramDisplay';
import { useI18n, type UiLang } from '../../../shared/i18n';
import { readStoredLang } from '../../../shared/i18n';

/**
 * One parameter control, rendered by kind: number / checkbox / select / colour picker.
 * `data-testid` is stable (`chart-study-param-<artifactId>-<key>`) for E2E.
 * TV 增强：`timeframe` 是下拉选择（空值显示「图表 / Chart」），color 是方块色板，
 * `lang` 响应全局中英切换；`bare` 用于 inline 行内组合（隐藏自身的文字标签/外框）。
 */

const TIMEFRAME_OPTIONS = ['', '1m', '5m', '15m', '1h', '4h', '1D', '1W', '1M'] as const;

function NumberParamInput({
  spec,
  value,
  name,
  cls,
  testId,
  width,
  onChange,
}: {
  spec: ChartParamSpec;
  value: string;
  name: string;
  cls: string;
  testId?: string;
  width?: number;
  onChange: (next: string) => void;
}) {
  const [draft, setDraft] = useState(value);
  const [focused, setFocused] = useState(false);

  // 非编辑态同步外部变更（例如点击「重置默认」或切换指标）
  useEffect(() => {
    if (!focused) setDraft(value);
  }, [value, focused]);

  return (
    <input
      className={cls}
      data-testid={testId}
      aria-label={name}
      title={name}
      style={{ width: Math.min(width ?? 96, 96) }}
      type="number"
      value={draft}
      min={spec.min}
      max={spec.max}
      step={spec.step ?? (spec.type === 'int' ? 1 : 'any')}
      onFocus={() => setFocused(true)}
      onChange={(e) => {
        const next = e.target.value;
        setDraft(next);
        const trimmed = next.trim();
        if (trimmed === '' || trimmed === '-' || trimmed.endsWith('.')) {
          // 允许退格清空与中间态输入，不立即回弹默认值
          return;
        }
        const parsed = Number(trimmed);
        if (Number.isFinite(parsed) && (spec.type !== 'int' || Number.isInteger(parsed))) {
          onChange(trimmed);
        }
      }}
      onBlur={() => {
        setFocused(false);
        const trimmed = draft.trim();
        const parsed = trimmed === '' ? Number.NaN : Number(trimmed);
        if (!Number.isFinite(parsed) || (spec.type === 'int' && !Number.isInteger(parsed))) {
          setDraft(value);
          return;
        }
        const normalized = String(parsed);
        setDraft(normalized);
        if (normalized !== value) {
          onChange(normalized);
        }
      }}
    />
  );
}

export function ChartParamControl({
  spec,
  raw,
  onChange,
  testId,
  width,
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
  const activeLang = lang ?? readStoredLang();
  const { t } = useI18n();
  const name = paramDisplayName(spec, activeLang);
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
        className={`${cls} param-select`}
        data-testid={testId}
        aria-label={name}
        title={name}
        style={width != null ? { width } : undefined}
        value={options.includes(value) ? value : String(spec.default)}
        onChange={(e) => onChange(e.target.value)}
      >
        {options.map((option) => (
          <option key={option} value={option}>
            {optionDisplayName(spec, option, activeLang)}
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
        className={`${cls} param-select`}
        data-testid={testId}
        aria-label={name}
        title={name}
        style={width != null ? { width } : undefined}
        value={tfValue}
        onChange={(e) => onChange(e.target.value)}
      >
        {list.map((option) => (
          <option key={option || '__chart'} value={option}>
            {option === '' ? t('chart_timeframe') : option}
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
    <NumberParamInput
      spec={spec}
      value={value}
      name={name}
      cls={cls}
      testId={testId}
      width={width}
      onChange={onChange}
    />
  );
}
