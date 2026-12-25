import { useState } from 'react';
import type { ChartParamSpec } from '../chartStudiesApi';
import type { BasicSeriesStyle } from '../basicIndicatorConfig';
import type { ObjectStyleOverride } from '../chartObjectStyle';
import { useI18n } from '../../../shared/i18n';
import {
  ObjectStyleSection,
  ParamSections,
  SeriesStyleSection,
  StudyConfigTabs,
  VisibilitySection,
  type ObjectStyleRow,
  type SeriesStyleRow,
  type StudyConfigTab,
} from './StudyConfigModal';

export type ChartParamPanelProps = {
  name: string;
  params: ChartParamSpec[];
  values: Record<string, string> | undefined;
  onChange: (key: string, next: string) => void;
  testIdPrefix: string;
  /** 默认收起（只留标题行）；传 true 可默认展开。 */
  defaultOpen?: boolean;
  status?: string;
  /** 图表研究对象类别的「样式」页签行（线型/线宽/标签字号）。 */
  objectStyleRows?: ObjectStyleRow[];
  onObjectStyleChange?: (key: string, patch: ObjectStyleOverride) => void;
  /** 基础指标序列的「样式」页签行（显隐/颜色/线宽/线型）。 */
  seriesStyleRows?: SeriesStyleRow[];
  onSeriesStyleChange?: (key: string, patch: Partial<BasicSeriesStyle>) => void;
  /** 「可见范围」页签：全部周期 + 当前可见集合 + 切换回调。 */
  visibilityIntervals?: readonly string[];
  visibleIntervals?: readonly string[];
  onVisibleIntervalToggle?: (interval: string, next: boolean) => void;
  /** 页签下方的备注（如平台只读说明）。 */
  note?: string;
  /** 头部右侧的附加操作（如「⚙ 打开弹窗」）。 */
  headerExtra?: React.ReactNode;
  /** true 时只渲染三页签正文（弹窗内部复用），不渲染卡片壳。 */
  embedded?: boolean;
};

/**
 * 统一整齐的 TV 风格配置卡片：三页签（输入 / 样式 / 可见范围），
 * 与 `StudyConfigModal` 共用同一套排版组件。旧的「数值/模式/配色/开关」
 * 简单分组被 TV 分组（`group`/`groupLabels`）取代；旧兼容参数
 * （`hidden === true`）不再平铺。全部 `data-testid`（`${testIdPrefix}-panel`、
 * `${testIdPrefix}-${spec.key}`）保持不变。
 */
export function ChartParamPanel({
  name,
  params,
  values,
  onChange,
  testIdPrefix,
  defaultOpen,
  status,
  objectStyleRows,
  onObjectStyleChange,
  seriesStyleRows,
  onSeriesStyleChange,
  visibilityIntervals,
  visibleIntervals,
  onVisibleIntervalToggle,
  note,
  headerExtra,
  embedded = false,
}: ChartParamPanelProps) {
  const { t, lang } = useI18n();
  const [open, setOpen] = useState(defaultOpen ?? false);
  const [tab, setTab] = useState<StudyConfigTab>('inputs');

  const hasStyle =
    ((objectStyleRows?.length ?? 0) > 0 && !!onObjectStyleChange) ||
    ((seriesStyleRows?.length ?? 0) > 0 && !!onSeriesStyleChange);
  const hasVisibility = !!visibilityIntervals && !!visibleIntervals && !!onVisibleIntervalToggle;

  const body = (
    <StudyConfigTabs
      active={tab}
      onTabChange={setTab}
      testIdPrefix={testIdPrefix}
      inputs={
        <ParamSections
          params={params}
          values={values}
          onChange={onChange}
          testIdPrefix={testIdPrefix}
          lang={lang}
        />
      }
      style={
        !hasStyle ? null : (
          <div className="tv-style-wrap">
            {seriesStyleRows && seriesStyleRows.length > 0 && onSeriesStyleChange ? (
              <SeriesStyleSection
                rows={seriesStyleRows}
                onChange={onSeriesStyleChange}
                testIdPrefix={`${testIdPrefix}-series`}
              />
            ) : null}
            {objectStyleRows && objectStyleRows.length > 0 && onObjectStyleChange ? (
              <ObjectStyleSection rows={objectStyleRows} onChange={onObjectStyleChange} />
            ) : null}
          </div>
        )
      }
      visibility={
        !hasVisibility || !visibleIntervals || !visibilityIntervals ? null : (
          <VisibilitySection
            intervals={visibilityIntervals}
            visible={visibleIntervals}
            onToggle={onVisibleIntervalToggle}
            testIdPrefix={testIdPrefix}
          />
        )
      }
    />
  );

  if (embedded) {
    return (
      <>
        {body}
        {note ? <p className="study-modal-note">{note}</p> : null}
      </>
    );
  }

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
          <span className="param-count">
            {params.length} {t('param_count')}
          </span>
          {status ? <span className="param-status">{status}</span> : null}
        </button>
        <div className="param-panel-actions">
          {headerExtra}
          <button type="button" className="btn btn-sm btn-ghost" onClick={reset}>
            {t('reset_default')}
          </button>
        </div>
      </header>
      {open ? <div className="param-body">{body}</div> : null}
    </section>
  );
}
