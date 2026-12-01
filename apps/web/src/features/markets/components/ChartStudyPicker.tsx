import { useState } from 'react';
import { PickerShell } from './IndicatorPicker';
import type { ChartArtifact, ChartStudyKind } from '../chartStudiesApi';
import { formatPlatformDisplayName } from '../paramDisplay';
import { useI18n } from '../../../shared/i18n';

/**
 * 「信号策略」选择器：多选图表产物（artifact），区分
 * 「平台内置 / Platform Built-in」与「我的图表产物 / My Chart Artifacts」，
 * 并提供 Python 源码导入（编译）入口。
 */

export type ChartStudyImportResult = { ok: boolean; text: string };

export function ChartStudyPicker({
  artifacts,
  value,
  onChange,
  importOpen,
  onImportOpenChange,
  importing,
  importResult,
  onImport,
}: {
  artifacts: ChartArtifact[];
  /** 已选 artifactId（按选择顺序）。 */
  value: string[];
  onChange: (next: string[]) => void;
  importOpen: boolean;
  onImportOpenChange: (open: boolean) => void;
  importing: boolean;
  importResult: ChartStudyImportResult | null;
  /** 提交编译；结果由页面刷新产物列表并自动挂载。 */
  onImport: (kind: ChartStudyKind, sourceText: string) => void;
}) {
  const { t, lang } = useI18n();
  const [kind, setKind] = useState<ChartStudyKind>('strategy');
  const [source, setSource] = useState('');
  const platformItems = artifacts.filter((a) => a.isPlatform === true);
  const myItems = artifacts.filter((a) => a.isPlatform !== true);
  const summary =
    value.length === 0
      ? t('none')
      : value
          .map((id) => {
            const found = artifacts.find((a) => a.artifactId === id);
            return found ? formatPlatformDisplayName(found, lang) : id;
          })
          .join('+');

  const renderItem = (a: ChartArtifact) => {
    const checked = value.includes(a.artifactId);
    const displayName = formatPlatformDisplayName(a, lang);
    return (
      <label
        key={a.artifactId}
        className="picker-option"
        data-testid={`chart-study-option-${a.artifactId}`}
      >
        <input
          type="checkbox"
          checked={checked}
          onChange={() =>
            onChange(
              checked
                ? value.filter((v) => v !== a.artifactId)
                : [...value, a.artifactId],
            )
          }
        />
        <span className="picker-option-name">{displayName}</span>
        {a.isPlatform === true ? <span className="badge badge-platform">{t('platform_label')}</span> : null}
        <span className="muted small" style={{ marginLeft: 'auto' }}>
          {a.studyKind === 'strategy' ? t('kind_strategy') : t('kind_indicator')}
        </span>
      </label>
    );
  };

  return (
    <PickerShell label={t('pane_studies')} summary={summary} menuClassName="picker-menu-studies">
      {(close) => (
        <>
          {platformItems.length > 0 ? (
            <>
              <div className="picker-section">{t('platform_builtin')}</div>
              {platformItems.map(renderItem)}
            </>
          ) : null}
          <div className="picker-section">{t('my_artifacts')}</div>
          {myItems.length === 0 ? (
            <div className="muted small" style={{ padding: '2px var(--space-2)' }}>
              {t('no_artifacts_hint')}
            </div>
          ) : (
            myItems.map(renderItem)
          )}
          <div className="picker-foot">
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              data-testid="chart-study-import-open"
              onClick={() => onImportOpenChange(!importOpen)}
            >
              {t('import_to_chart')}
            </button>
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              disabled={value.length === 0}
              onClick={() => onChange([])}
            >
              {t('clear')}
            </button>
            <button type="button" className="btn btn-sm" onClick={close}>
              {t('done')}
            </button>
          </div>
          {importOpen ? (
            <div
              style={{
                borderTop: '1px solid var(--border-soft)',
                marginTop: 'var(--space-1)',
                padding: 'var(--space-2)',
                display: 'grid',
                gap: 'var(--space-2)',
                minWidth: 340,
              }}
            >
              <div className="segmented" aria-label="产物类别">
                <button
                  type="button"
                  className={kind === 'strategy' ? 'is-active' : undefined}
                  onClick={() => setKind('strategy')}
                >
                  {t('kind_strategy')}
                </button>
                <button
                  type="button"
                  className={kind === 'indicator' ? 'is-active' : undefined}
                  onClick={() => setKind('indicator')}
                >
                  {t('kind_indicator')}
                </button>
              </div>
              <textarea
                data-testid="chart-study-import-textarea"
                className="textarea mono"
                style={{ minHeight: 140, fontSize: 'var(--text-xs)' }}
                placeholder={t('import_paste_hint')}
                value={source}
                onChange={(e) => setSource(e.target.value)}
              />
              <div className="toolbar-group">
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  data-testid="chart-study-import-submit"
                  disabled={importing || source.trim() === ''}
                  onClick={() => onImport(kind, source)}
                >
                  {importing ? t('compiling') : t('compile')}
                </button>
              </div>
              <div data-testid="chart-study-import-result">
                {importResult ? (
                  <pre
                    className={importResult.ok ? 'muted small' : 'field-error small'}
                    style={{ whiteSpace: 'pre-wrap', margin: 0, fontFamily: 'var(--font-mono)' }}
                  >
                    {importResult.text}
                  </pre>
                ) : null}
              </div>
            </div>
          ) : null}
        </>
      )}
    </PickerShell>
  );
}
