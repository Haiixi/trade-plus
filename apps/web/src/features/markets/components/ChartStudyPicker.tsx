import { useState } from 'react';
import { PickerShell } from './IndicatorPicker';
import type { ChartArtifact, ChartStudyKind } from '../chartStudiesApi';

/**
 * 「信号策略」选择器：多选用户的图表产物（artifact），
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
  const [kind, setKind] = useState<ChartStudyKind>('strategy');
  const [source, setSource] = useState('');
  const summary =
    value.length === 0
      ? '无'
      : value
          .map((id) => artifacts.find((a) => a.artifactId === id)?.name ?? id)
          .join('+');
  return (
    <PickerShell label="信号策略" summary={summary}>
      {(close) => (
        <>
          <div className="picker-section">我的图表产物</div>
          {artifacts.length === 0 ? (
            <div className="muted small" style={{ padding: '2px var(--space-2)' }}>
              暂无产物，先导入一份 Python 图表源码
            </div>
          ) : null}
          {artifacts.map((a) => {
            const checked = value.includes(a.artifactId);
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
                <span>{a.name}</span>
                <span className="muted small" style={{ marginLeft: 'auto' }}>
                  {a.studyKind === 'strategy' ? '策略' : '指标'}
                </span>
              </label>
            );
          })}
          <div className="picker-foot">
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              data-testid="chart-study-import-open"
              onClick={() => onImportOpenChange(!importOpen)}
            >
              导入到图表…
            </button>
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              disabled={value.length === 0}
              onClick={() => onChange([])}
            >
              清空
            </button>
            <button type="button" className="btn btn-sm" onClick={close}>
              完成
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
                  策略
                </button>
                <button
                  type="button"
                  className={kind === 'indicator' ? 'is-active' : undefined}
                  onClick={() => setKind('indicator')}
                >
                  指标
                </button>
              </div>
              <textarea
                data-testid="chart-study-import-textarea"
                className="textarea mono"
                style={{ minHeight: 140, fontSize: 'var(--text-xs)' }}
                placeholder="粘贴 Python 图表脚本（META / init / step 入口）…"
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
                  {importing ? '编译中…' : '编译'}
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
