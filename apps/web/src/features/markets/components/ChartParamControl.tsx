import type { ChartParamSpec } from '../chartStudiesApi';
import { optionDisplayName, paramDisplayName, paramValueText } from '../paramDisplay';

/**
 * One parameter control, rendered by kind: number / checkbox / select / colour picker.
 * `data-testid` is stable (`chart-study-param-<artifactId>-<key>`) for E2E.
 */
export function ChartParamControl({
  spec,
  raw,
  onChange,
  testId,
  width = 96,
}: {
  spec: ChartParamSpec;
  raw: string | undefined;
  onChange: (next: string) => void;
  testId?: string;
  width?: number;
}) {
  const value = paramValueText(spec, raw);
  const name = paramDisplayName(spec);

  if (spec.type === 'bool') {
    return (
      <input
        type="checkbox"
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
        className="input mono"
        data-testid={testId}
        aria-label={name}
        title={name}
        style={{ width }}
        value={options.includes(value) ? value : String(spec.default)}
        onChange={(e) => onChange(e.target.value)}
      >
        {options.map((option) => (
          <option key={option} value={option}>
            {optionDisplayName(spec, option)}
          </option>
        ))}
      </select>
    );
  }
  if (spec.type === 'timeframe') {
    return (
      <input
        className="input mono"
        data-testid={testId}
        aria-label={name}
        title={`${name} · 15m / 1h / 1D（空=跟随图表）`}
        style={{ width }}
        type="text"
        placeholder="跟随图表"
        value={value}
        onChange={(e) => onChange(e.target.value.trim())}
      />
    );
  }
  if (spec.type === 'color') {
    return (
      <input
        type="color"
        data-testid={testId}
        aria-label={name}
        title={name}
        style={{ width: 48, height: 28, padding: 0 }}
        value={/^#[0-9A-Fa-f]{6}$/.test(value) ? value : '#7a6ff0'}
        onChange={(e) => onChange(e.target.value.toUpperCase())}
      />
    );
  }
  return (
    <input
      className="input mono"
      data-testid={testId}
      aria-label={name}
      title={name}
      style={{ width: 84 }}
      type="number"
      value={value}
      min={spec.min}
      max={spec.max}
      step={spec.step ?? (spec.type === 'int' ? 1 : 'any')}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}
