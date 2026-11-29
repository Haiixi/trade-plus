import { useMemo, useState } from 'react';
import type { ChartParamSpec } from '../chartStudiesApi';
import { paramDisplayName } from '../paramDisplay';
import { ChartParamControl } from './ChartParamControl';

type GroupKey = 'switch' | 'mode' | 'color' | 'value';

const GROUP_ORDER: GroupKey[] = ['value', 'mode', 'color', 'switch'];

const GROUP_LABEL: Record<GroupKey, string> = {
  value: '数值参数',
  mode: '模式与周期',
  color: '配色',
  switch: '显示与开关',
};

function groupOf(spec: ChartParamSpec): GroupKey {
  if (spec.type === 'bool') return 'switch';
  if (spec.type === 'color') return 'color';
  if (spec.type === 'enum' || spec.type === 'timeframe') return 'mode';
  return 'value';
}

export type ChartParamPanelProps = {
  name: string;
  params: ChartParamSpec[];
  values: Record<string, string> | undefined;
  onChange: (key: string, next: string) => void;
  testIdPrefix: string;
  /** 默认展开；缺省时参数多于 12 个则收起。 */
  defaultOpen?: boolean;
  status?: string;
};

/**
 * 图表策略/指标的参数面板：按「数值 / 模式与周期 / 配色 / 显示开关」分组，
 * 网格对齐、可折叠，避免几十个参数平铺成一片。
 */
export function ChartParamPanel({
  name,
  params,
  values,
  onChange,
  testIdPrefix,
  defaultOpen,
  status,
}: ChartParamPanelProps) {
  const [open, setOpen] = useState(defaultOpen ?? params.length <= 12);

  const groups = useMemo(() => {
    const map = new Map<GroupKey, ChartParamSpec[]>();
    for (const spec of params) {
      const key = groupOf(spec);
      const list = map.get(key) ?? [];
      list.push(spec);
      map.set(key, list);
    }
    return GROUP_ORDER.filter((key) => (map.get(key)?.length ?? 0) > 0).map((key) => ({
      key,
      label: GROUP_LABEL[key],
      items: map.get(key) ?? [],
    }));
  }, [params]);

  if (params.length === 0) return null;

  const reset = () => {
    for (const spec of params) onChange(spec.key, '');
  };

  return (
    <section className="param-panel" data-testid={`${testIdPrefix}-panel`}>
      <header className="param-panel-head">
        <button
          type="button"
          className="param-panel-toggle"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
        >
          <span className={`param-caret${open ? ' is-open' : ''}`} aria-hidden="true">
            ▸
          </span>
          <strong>{name}</strong>
          <span className="param-count">{params.length} 项参数</span>
          {status ? <span className="param-status">{status}</span> : null}
        </button>
        <div className="param-panel-actions">
          <button type="button" className="btn btn-sm btn-ghost" onClick={reset}>
            重置默认
          </button>
        </div>
      </header>

      {open ? (
        <div className="param-body">
          {groups.map((group) => (
            <div className="param-section" key={group.key}>
              <div className="param-section-title">
                {group.label}
                <span className="param-section-count">{group.items.length}</span>
              </div>
              <div className="param-grid">
                {group.items.map((spec) => {
                  const label = paramDisplayName(spec);
                  const isSwitch = spec.type === 'bool';
                  return (
                    <label
                      key={spec.key}
                      className={isSwitch ? 'param-field is-switch' : 'param-field'}
                      title={spec.key}
                    >
                      <span className="param-label">{label}</span>
                      <ChartParamControl
                        spec={spec}
                        raw={values?.[spec.key]}
                        testId={`${testIdPrefix}-${spec.key}`}
                        width={isSwitch ? undefined : 112}
                        onChange={(next) => onChange(spec.key, next)}
                      />
                    </label>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}
