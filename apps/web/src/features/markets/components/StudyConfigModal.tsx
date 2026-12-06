import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import type { ChartParamSpec } from '../chartStudiesApi';
import {
  nameWithCode,
  paramDisplayName,
  paramGroupLabel,
  paramTooltip,
} from '../paramDisplay';
import type { BasicSeriesStyle } from '../basicIndicatorConfig';
import type { ObjectStyleOverride } from '../chartObjectStyle';
import { useI18n, type UiLang } from '../../../shared/i18n';
import { ChartParamControl } from './ChartParamControl';

/**
 * 统一整齐的 TV 风格配置弹窗/面板（对照 docs/261201-ref/ 六张 TV 截图）：
 * - 顶部三页签：输入 Inputs | 样式 Style | 可见范围 Visibility；
 * - 输入页签按 `group` + `groupLabels` 分节、`inline` 行内组合、`hidden` 旧参不展示、
 *   tooltip 信息图标 hover 提示；无 group 的旧参数归入「参数设置 / PARAMETERS」一节；
 * - 样式页签支持两类行：图表研究对象类别（线型/线宽/标签字号）与基础指标序列
 *   （显隐/颜色/线宽/线型）；
 * - 可见范围页签勾选周期（与图表周期按钮一致）。
 *
 * `ChartParamPanel`（页面内卡片）与 `StudyConfigModal`（弹窗）共用下面导出的
 * `ParamSections` / `ObjectStyleSection` / `SeriesStyleSection` / `VisibilitySection`，
 * 保证两处排版 100% 一致。
 */

// ---- 「输入」页签：分组 + 行内组合 ----

type InlineRun = { specs: ChartParamSpec[] };

type InputRow =
  | { kind: 'single'; spec: ChartParamSpec }
  | { kind: 'inline'; run: InlineRun };

export type ParamSection = { key: string; title: string; rows: InputRow[] };

/** 按首次出现顺序把参数分成 TV 分节；相同 inline 的相邻参数合成一行；hidden 参数跳过。 */
export function buildParamSections(params: ChartParamSpec[], lang: UiLang): ParamSection[] {
  const sections: ParamSection[] = [];
  const indexOf = new Map<string, number>();
  let currentInline: { group: string; key: string; run: InlineRun } | null = null;

  for (const spec of params) {
    if (spec.hidden === true) continue;
    const groupKey = spec.group ?? '';
    let sectionIdx = indexOf.get(groupKey);
    if (sectionIdx === undefined) {
      const title =
        groupKey === ''
          ? groupKey // 占位，下面替换为词典文案
          : paramGroupLabel(spec, lang) || groupKey.toUpperCase();
      sections.push({ key: groupKey, title, rows: [] });
      sectionIdx = sections.length - 1;
      indexOf.set(groupKey, sectionIdx);
    }
    const section = sections[sectionIdx];
    const inlineKey = spec.inline ?? '';
    if (
      inlineKey &&
      currentInline &&
      currentInline.group === groupKey &&
      currentInline.key === inlineKey
    ) {
      currentInline.run.specs.push(spec);
      continue;
    }
    const row: InputRow =
      inlineKey
        ? { kind: 'inline', run: { specs: [spec] } }
        : { kind: 'single', spec };
    section.rows.push(row);
    if (row.kind === 'inline') {
      currentInline = { group: groupKey, key: inlineKey, run: row.run };
    } else {
      currentInline = null;
    }
  }
  return sections;
}

function InfoIcon({ text, label }: { text: string; label: string }) {
  if (!text) return null;
  return (
    <span className="param-info" title={text} aria-label={`${label}: ${text}`} role="note">
      i
    </span>
  );
}

/** 一个参数控件（带自己的 data-testid；inline 行里隐藏自己的文字标签）。 */
function SpecControl({
  spec,
  value,
  onChange,
  testId,
  lang,
  bare,
}: {
  spec: ChartParamSpec;
  value: string | undefined;
  onChange: (key: string, next: string) => void;
  testId: string;
  lang: UiLang;
  bare?: boolean;
}) {
  const controlWidth =
    spec.type === 'color'
      ? 44
      : spec.type === 'bool' || spec.type === 'enum' || spec.type === 'timeframe'
        ? undefined
        : 96;
  return (
    <ChartParamControl
      spec={spec}
      raw={value}
      lang={lang}
      testId={testId}
      width={controlWidth}
      bare={bare}
      onChange={(next) => onChange(spec.key, next)}
    />
  );
}

/** 「输入」页签正文：分节 + 两列对齐行 + inline 行内组合。 */
export function ParamSections({
  params,
  values,
  onChange,
  testIdPrefix,
  lang,
}: {
  params: ChartParamSpec[];
  values: Record<string, string> | undefined;
  onChange: (key: string, next: string) => void;
  testIdPrefix: string;
  lang: UiLang;
}) {
  const { t } = useI18n();
  const sections = useMemo(() => buildParamSections(params, lang), [params, lang]);
  if (sections.length === 0) {
    return <div className="param-empty">{t('none')}</div>;
  }
  return (
    <>
      {sections.map((section) => (
        <div className="tv-section" key={section.key || '__params'}>
          <div className="tv-section-title">{section.title || t('group_parameters')}</div>
          <div className="tv-rows">
            {section.rows.map((row) => {
              if (row.kind === 'single') {
                const spec = row.spec;
                const label = paramDisplayName(spec, lang);
                const tip = paramTooltip(spec, lang);
                const isBool = spec.type === 'bool';
                return (
                  <div
                    className={`tv-row${isBool ? ' is-switch' : ''}`}
                    key={spec.key}
                    data-testid={`${testIdPrefix}-row-${spec.key}`}
                    title={nameWithCode(label, spec.key, lang)}
                  >
                    <label className="tv-row-label">
                      {isBool ? (
                        <SpecControl
                          spec={spec}
                          value={values?.[spec.key]}
                          onChange={onChange}
                          testId={`${testIdPrefix}-${spec.key}`}
                          lang={lang}
                        />
                      ) : null}
                      <span className="tv-row-name">{label}</span>
                      <InfoIcon text={tip} label={label} />
                    </label>
                    <div className="tv-row-control">
                      {isBool ? null : (
                        <SpecControl
                          spec={spec}
                          value={values?.[spec.key]}
                          onChange={onChange}
                          testId={`${testIdPrefix}-${spec.key}`}
                          lang={lang}
                        />
                      )}
                    </div>
                  </div>
                );
              }
              // inline 行：第一个参数决定左列（bool → 勾选框+名字；否则名字+信息图标），
              // 其余参数一律平铺在右列（TV：[✓] 日线 [线型▾] [色板]）。
              const run = row.run.specs;
              const first = run[0];
              const rest = run.slice(1);
              const label = paramDisplayName(first, lang);
              const tip = paramTooltip(first, lang);
              const firstIsBool = first.type === 'bool';
              const rowKeys = run.map((s) => s.key).join('~');
              const rowNames = run.map((s) => paramDisplayName(s, lang)).join('~');
              return (
                <div
                  className="tv-row is-inline"
                  key={rowKeys}
                  data-testid={`${testIdPrefix}-row-${rowKeys}`}
                  title={nameWithCode(rowNames, rowKeys, lang)}
                >
                  <label className="tv-row-label">
                    {firstIsBool ? (
                      <SpecControl
                        spec={first}
                        value={values?.[first.key]}
                        onChange={onChange}
                        testId={`${testIdPrefix}-${first.key}`}
                        lang={lang}
                      />
                    ) : (
                      <span className="tv-row-name">{label}</span>
                    )}
                    {firstIsBool ? <span className="tv-row-name">{label}</span> : null}
                    <InfoIcon text={tip} label={label} />
                  </label>
                  <div className="tv-row-control">
                    {!firstIsBool ? (
                      <SpecControl
                        spec={first}
                        value={values?.[first.key]}
                        onChange={onChange}
                        testId={`${testIdPrefix}-${first.key}`}
                        lang={lang}
                        bare
                      />
                    ) : null}
                    {rest.map((spec) => (
                      <SpecControl
                        key={spec.key}
                        spec={spec}
                        value={values?.[spec.key]}
                        onChange={onChange}
                        testId={`${testIdPrefix}-${spec.key}`}
                        lang={lang}
                        bare
                      />
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ))}
    </>
  );
}

// ---- 「样式」页签 ----

export type ObjectStyleRow = {
  key: string;
  label: string;
  /** 当前生效颜色（覆盖色或默认色）；仅 colorOnly 行（策略仓位区）显示颜色列。 */
  color?: string;
  /** 仅颜色行（「策略仓位」区专用：线型/线宽/字号对它无意义）。既有对象行保持原四列。 */
  colorOnly?: boolean;
  lineStyle: ObjectStyleOverride['lineStyle'];
  lineWidth: number;
  labelSize: ObjectStyleOverride['labelSize'];
};

export function ObjectStyleSection({
  rows,
  onChange,
}: {
  rows: ObjectStyleRow[];
  onChange: (key: string, patch: ObjectStyleOverride) => void;
}) {
  const { t, lang } = useI18n();
  if (rows.length === 0) return null;
  // 颜色列只出现在 colorOnly 行（策略仓位区）；既有对象样式行保持原四列布局
  const hasColorColumn = rows.some((row) => row.colorOnly);
  return (
    <div
      className={`tv-style-table${hasColorColumn ? ' is-color-only' : ''}`}
      data-testid="tv-style-objects"
    >
      <div className="tv-style-head">
        <span />
        {hasColorColumn ? (
          <span>{t('style_color')}</span>
        ) : (
          <>
            <span>{t('line_style')}</span>
            <span>{t('line_width')}</span>
            <span>{t('label_size')}</span>
          </>
        )}
      </div>
      {rows.map((row) =>
        row.colorOnly ? (
          <div className="tv-style-row" key={row.key} data-testid={`tv-style-row-${row.key}`}>
            <span className="tv-style-name" title={row.label}>
              {row.label}
            </span>
            <span className="tv-color-line">
              <span className="color-swatch">
                <input
                  type="color"
                  data-testid={`tv-style-${row.key}-color`}
                  value={row.color ?? '#7a6ff0'}
                  onChange={(e) => onChange(row.key, { color: e.target.value.toUpperCase() })}
                />
              </span>
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                data-testid={`tv-style-${row.key}-color-reset`}
                title={t('zone_style_default_color')}
                onClick={() => onChange(row.key, { color: undefined })}
              >
                {t('zone_style_default_color')}
              </button>
            </span>
          </div>
        ) : (
          <div className="tv-style-row" key={row.key} data-testid={`tv-style-row-${row.key}`}>
            <span className="tv-style-name" title={row.label}>
              {row.label}
            </span>
            <select
              className="input"
              data-testid={`tv-style-${row.key}-line`}
              value={row.lineStyle}
              onChange={(e) =>
                onChange(row.key, { lineStyle: e.target.value as ObjectStyleOverride['lineStyle'] })
              }
            >
              <option value="solid">{t('style_solid')}</option>
              <option value="dashed">{t('style_dashed')}</option>
              <option value="dotted">{t('style_dotted')}</option>
            </select>
            <select
              className="input"
              data-testid={`tv-style-${row.key}-width`}
              value={String(row.lineWidth)}
              onChange={(e) => onChange(row.key, { lineWidth: Number(e.target.value) })}
            >
              <option value="1">1px</option>
              <option value="2">2px</option>
              <option value="3">3px</option>
            </select>
            <select
              className="input"
              data-testid={`tv-style-${row.key}-size`}
              value={row.labelSize}
              onChange={(e) =>
                onChange(row.key, { labelSize: e.target.value as ObjectStyleOverride['labelSize'] })
              }
            >
              <option value="tiny">{t('size_tiny')}</option>
              <option value="small">{t('size_small')}</option>
              <option value="normal">{t('size_normal')}</option>
            </select>
          </div>
        ),
      )}
      <span className="sr-only">{lang}</span>
    </div>
  );
}

export type SeriesStyleRow = {
  key: string;
  label: string;
  style: BasicSeriesStyle;
};

export function SeriesStyleSection({
  rows,
  onChange,
  testIdPrefix,
}: {
  rows: SeriesStyleRow[];
  onChange: (key: string, patch: Partial<BasicSeriesStyle>) => void;
  testIdPrefix: string;
}) {
  const { t } = useI18n();
  if (rows.length === 0) return null;
  return (
    <div className="tv-style-table" data-testid="tv-style-series">
      <div className="tv-style-head">
        <span />
        <span>{t('series_visible')}</span>
        <span>{t('line_style')}</span>
        <span>{t('line_width')}</span>
      </div>
      {rows.map((row) => {
        const st = row.style;
        return (
          <div className="tv-style-row is-series" key={row.key} data-testid={`tv-style-row-${row.key}`}>
            <span className="tv-style-name" title={row.label}>
              <span className="legend-line" style={{ background: st.color }} />
              {row.label}
            </span>
            <label className="tv-check">
              <input
                type="checkbox"
                data-testid={`${testIdPrefix}-visible-${row.key}`}
                checked={st.visible}
                onChange={(e) => onChange(row.key, { visible: e.target.checked })}
              />
            </label>
            <span className="tv-color-line">
              <span className="color-swatch">
                <input
                  type="color"
                  data-testid={`${testIdPrefix}-color-${row.key}`}
                  value={st.color}
                  onChange={(e) => onChange(row.key, { color: e.target.value.toUpperCase() })}
                />
              </span>
              <select
                className="input"
                data-testid={`${testIdPrefix}-line-${row.key}`}
                value={st.lineStyle}
                onChange={(e) => onChange(row.key, { lineStyle: e.target.value as BasicSeriesStyle['lineStyle'] })}
              >
                <option value="solid">{t('style_solid')}</option>
                <option value="dashed">{t('style_dashed')}</option>
                <option value="dotted">{t('style_dotted')}</option>
              </select>
            </span>
            <select
              className="input"
              data-testid={`${testIdPrefix}-width-${row.key}`}
              value={String(st.lineWidth)}
              onChange={(e) => onChange(row.key, { lineWidth: Number(e.target.value) as BasicSeriesStyle['lineWidth'] })}
            >
              <option value="1">1px</option>
              <option value="2">2px</option>
              <option value="3">3px</option>
            </select>
          </div>
        );
      })}
    </div>
  );
}

// ---- 「可见范围」页签 ----

export function VisibilitySection({
  intervals,
  visible,
  onToggle,
  testIdPrefix,
}: {
  intervals: readonly string[];
  /** 当前可见的周期集合。 */
  visible: readonly string[];
  onToggle: (interval: string, next: boolean) => void;
  testIdPrefix: string;
}) {
  return (
    <div className="tv-visibility" data-testid={`${testIdPrefix}-visibility`}>
      {intervals.map((interval) => {
        const on = visible.includes(interval);
        return (
          <label className="tv-visibility-item" key={interval}>
            <input
              type="checkbox"
              data-testid={`${testIdPrefix}-visible-on-${interval}`}
              checked={on}
              onChange={(e) => onToggle(interval, e.target.checked)}
            />
            <span className="mono">{interval}</span>
          </label>
        );
      })}
    </div>
  );
}

// ---- 三页签骨架（弹窗与页面内面板共用） ----

export type StudyConfigTab = 'inputs' | 'style' | 'visibility';

export function StudyConfigTabs({
  active,
  onTabChange,
  inputs,
  style,
  visibility,
  testIdPrefix,
}: {
  active: StudyConfigTab;
  onTabChange: (tab: StudyConfigTab) => void;
  /** 三个页签的内容；为 null 的页签不显示。 */
  inputs: ReactNode;
  style: ReactNode | null;
  visibility: ReactNode | null;
  testIdPrefix: string;
}) {
  const { t } = useI18n();
  const tabs: Array<{ key: StudyConfigTab; label: string; node: ReactNode | null }> = [
    { key: 'inputs', label: t('tab_inputs'), node: inputs },
    { key: 'style', label: t('tab_style'), node: style },
    { key: 'visibility', label: t('tab_visibility'), node: visibility },
  ];
  const shown = tabs.filter((tb) => tb.node !== null);
  const activeKey = shown.some((tb) => tb.key === active) ? active : shown[0]?.key ?? 'inputs';
  return (
    <div className="study-tabs-root">
      {shown.length > 1 ? (
        <div className="study-tabs" role="tablist" data-testid={`${testIdPrefix}-tabs`}>
          {shown.map((tb) => (
            <button
              key={tb.key}
              type="button"
              role="tab"
              aria-selected={activeKey === tb.key}
              className={`study-tab${activeKey === tb.key ? ' is-active' : ''}`}
              data-testid={`${testIdPrefix}-tab-${tb.key}`}
              onClick={() => onTabChange(tb.key)}
            >
              {tb.label}
            </button>
          ))}
        </div>
      ) : null}
      <div className="study-tab-body">
        {tabs.map((tb) => (
          <div key={tb.key} hidden={activeKey !== tb.key || tb.node === null}>
            {activeKey === tb.key ? tb.node : null}
          </div>
        ))}
      </div>
    </div>
  );
}

// ---- TV 风格配置弹窗 ----

export type StudyConfigModalProps = {
  name: string;
  params: ChartParamSpec[];
  values: Record<string, string> | undefined;
  onChange: (key: string, next: string) => void;
  onReset: () => void;
  onClose: () => void;
  testIdPrefix: string;
  /** 初始页签（如「策略仓位」直接打开样式页签）；缺省 inputs。 */
  initialTab?: StudyConfigTab;
  /** 图表研究对象类别的样式行（「样式」页签）。 */
  objectStyleRows?: ObjectStyleRow[];
  onObjectStyleChange?: (key: string, patch: ObjectStyleOverride) => void;
  /** 基础指标序列样式行（「样式」页签）。 */
  seriesStyleRows?: SeriesStyleRow[];
  onSeriesStyleChange?: (key: string, patch: Partial<BasicSeriesStyle>) => void;
  /** 「可见范围」页签：全部周期与当前可见集合。 */
  visibilityIntervals?: readonly string[];
  visibleIntervals?: readonly string[];
  onVisibleIntervalToggle?: (interval: string, next: boolean) => void;
  /** 页签下方的自定义备注（如平台只读说明）。 */
  note?: string;
};

/** 弹窗壳：头部（名称 + 中英快速切换 + 关闭）/ 三页签 / 底部（重置默认 · 取消 · 确认）。 */
export function StudyConfigModal(props: StudyConfigModalProps) {
  const { t, lang, setLang } = useI18n();
  const [tab, setTab] = useState<StudyConfigTab>(props.initialTab ?? 'inputs');

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') props.onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const hasStyle = (props.objectStyleRows?.length ?? 0) > 0 || (props.seriesStyleRows?.length ?? 0) > 0;
  const hasVisibility = !!props.visibilityIntervals && !!props.onVisibleIntervalToggle;

  const modalNode = (
    <div
      className="study-modal-overlay"
      data-testid={`${props.testIdPrefix}-modal`}
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) props.onClose();
      }}
    >
      <div className="study-modal" role="dialog" aria-modal="true" aria-label={props.name}>
        <header className="study-modal-head">
          <h3 className="study-modal-title">{props.name}</h3>
          <div className="study-modal-head-actions">
            <button
              type="button"
              className="lang-switch study-modal-lang"
              data-testid={`${props.testIdPrefix}-lang`}
              onClick={() => setLang(lang === 'zh' ? 'en' : 'zh')}
              title={t('lang_switch_aria')}
            >
              {lang === 'zh' ? '中 / EN' : '中 / EN'}
            </button>
            <button
              type="button"
              className="icon-btn"
              data-testid={`${props.testIdPrefix}-close`}
              aria-label={t('close')}
              onClick={props.onClose}
            >
              ✕
            </button>
          </div>
        </header>
        <div className="study-modal-body">
          <StudyConfigTabs
            active={tab}
            onTabChange={setTab}
            testIdPrefix={props.testIdPrefix}
            inputs={
              <ParamSections
                params={props.params}
                values={props.values}
                onChange={props.onChange}
                testIdPrefix={props.testIdPrefix}
                lang={lang}
              />
            }
            style={
              !hasStyle ? null : (
                <div className="tv-style-wrap">
                  {props.seriesStyleRows && props.seriesStyleRows.length > 0 && props.onSeriesStyleChange ? (
                    <SeriesStyleSection
                      rows={props.seriesStyleRows}
                      onChange={props.onSeriesStyleChange}
                      testIdPrefix={`${props.testIdPrefix}-series`}
                    />
                  ) : null}
                  {props.objectStyleRows && props.objectStyleRows.length > 0 && props.onObjectStyleChange ? (
                    <ObjectStyleSection rows={props.objectStyleRows} onChange={props.onObjectStyleChange} />
                  ) : null}
                </div>
              )
            }
            visibility={
              !hasVisibility || !props.visibilityIntervals || !props.visibleIntervals ? null : (
                <VisibilitySection
                  intervals={props.visibilityIntervals}
                  visible={props.visibleIntervals}
                  onToggle={(interval, next) => props.onVisibleIntervalToggle?.(interval, next)}
                  testIdPrefix={props.testIdPrefix}
                />
              )
            }
          />
          {props.note ? <p className="study-modal-note">{props.note}</p> : null}
        </div>
        <footer className="study-modal-foot">
          <button type="button" className="btn btn-ghost" data-testid={`${props.testIdPrefix}-reset`} onClick={props.onReset}>
            {t('reset_default')}
          </button>
          <span className="study-modal-foot-spacer" />
          <button type="button" className="btn" data-testid={`${props.testIdPrefix}-cancel`} onClick={props.onClose}>
            {t('cancel')}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            data-testid={`${props.testIdPrefix}-confirm`}
            onClick={props.onClose}
          >
            {t('confirm')}
          </button>
        </footer>
      </div>
    </div>
  );

  if (typeof document !== 'undefined' && document.body) {
    return createPortal(modalNode, document.body);
  }
  return modalNode;
}
