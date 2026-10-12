import { useCallback, useEffect, useState } from 'react';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import { StrategyEditor } from '../../strategies/components/StrategyEditor';
import {
  createCustomIndicator,
  deleteCustomIndicator,
  fetchCustomIndicators,
  updateCustomIndicator,
  validateCustomIndicator,
} from '../api';
import { INDICATOR_TEMPLATE, type CustomIndicator } from '../types';

type EditorState = {
  mode: 'create' | 'edit';
  publicId?: string;
  name: string;
  description: string;
  sourceText: string;
};

export function IndicatorsPage() {
  const [items, setItems] = useState<CustomIndicator[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [saving, setSaving] = useState(false);
  const [validating, setValidating] = useState(false);
  const [validateResult, setValidateResult] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      setItems(await fetchCustomIndicators());
      setError(null);
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      else setError('加载指标失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  function openCreate() {
    setValidateResult(null);
    setEditor({
      mode: 'create',
      name: '',
      description: '',
      sourceText: INDICATOR_TEMPLATE,
    });
  }

  function openEdit(item: CustomIndicator) {
    setValidateResult(null);
    setEditor({
      mode: 'edit',
      publicId: item.publicId,
      name: item.name,
      description: item.description,
      sourceText: item.sourceText,
    });
  }

  async function onValidate() {
    if (!editor) return;
    setValidating(true);
    setValidateResult(null);
    try {
      const result = await validateCustomIndicator(editor.sourceText);
      if (result.status === 'OK') {
        const meta = result.meta;
        setValidateResult(
          `✓ 校验通过：${meta?.overlay ? '主图叠加' : '副图'} · 参数 ${meta?.params.length ?? 0} 个 · 序列 ${meta?.series.map((s) => s.key).join('/') ?? ''}`,
        );
      } else {
        setValidateResult(`✗ ${result.error ?? '校验失败'}`);
      }
    } catch (err) {
      if (err instanceof ApiError) setValidateResult(`✗ ${err.code}: ${err.message}`);
      else setValidateResult('✗ 试跑请求失败');
    } finally {
      setValidating(false);
    }
  }

  async function onSave() {
    if (!editor) return;
    setSaving(true);
    setError(null);
    try {
      if (editor.mode === 'create') {
        const created = await createCustomIndicator({
          name: editor.name,
          description: editor.description,
          sourceText: editor.sourceText,
        });
        setEditor({
          mode: 'edit',
          publicId: created.publicId,
          name: created.name,
          description: created.description,
          sourceText: created.sourceText,
        });
        setValidateResult(
          created.status === 'ACTIVE'
            ? '✓ 已保存，指标可用'
            : `已保存，但校验未通过：${created.lastError ?? ''}`,
        );
      } else {
        const updated = await updateCustomIndicator(editor.publicId ?? '', {
          name: editor.name,
          description: editor.description,
          sourceText: editor.sourceText,
        });
        setValidateResult(
          updated.status === 'ACTIVE'
            ? '✓ 已保存，指标可用'
            : `已保存，但校验未通过：${updated.lastError ?? ''}`,
        );
      }
      await reload();
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      else setError('保存失败');
    } finally {
      setSaving(false);
    }
  }

  async function onDelete(item: CustomIndicator) {
    if (!window.confirm(`删除指标「${item.name}」？该操作不可恢复。`)) return;
    try {
      await deleteCustomIndicator(item.publicId);
      if (editor?.publicId === item.publicId) setEditor(null);
      await reload();
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      else setError('删除失败');
    }
  }

  return (
    <AppShell activeNav="indicator" marketId="cn-stock">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">指标实验室</div>
            <h1 className="page-title">自定义指标</h1>
            <p className="page-subtitle">
              用 Python 编写指标（META 声明 + compute(ctx)），保存后可在 K 线页主图/副图使用。
            </p>
          </div>
          <div className="page-actions">
            <button className="btn btn-primary" type="button" onClick={openCreate}>
              新建指标
            </button>
          </div>
        </header>

        {error ? <p className="field-error">{error}</p> : null}
        {loading ? <p className="muted small">加载中…</p> : null}
        {!loading && items.length === 0 && !editor ? (
          <p className="muted">还没有自定义指标，点右上角「新建指标」开始。</p>
        ) : null}

        {items.length > 0 ? (
          <div className="snapshot-list" style={{ marginTop: 4 }}>
            {items.map((item) => (
              <div key={item.publicId} className="snapshot-row" style={{ alignItems: 'center' }}>
                <span>
                  <div className="toolbar-group">
                    <strong>{item.name}</strong>
                    <span className="badge">{item.overlay ? '主图' : '副图'}</span>
                    <span className={`badge${item.status === 'ERROR' ? ' badge-danger' : ' badge-success'}`}>
                      {item.status === 'ACTIVE' ? '可用' : '校验失败'}
                    </span>
                    {item.params.length > 0 ? (
                      <span className="badge">
                        {item.params.map((p) => `${p.key}=${p.default}`).join(' ')}
                      </span>
                    ) : null}
                  </div>
                  <div className="small muted mono">
                    序列 {item.series.map((s) => s.key).join(' / ')}
                    {item.description ? ` · ${item.description}` : ''}
                  </div>
                  {item.status === 'ERROR' && item.lastError ? (
                    <div className="field-error">{item.lastError}</div>
                  ) : null}
                </span>
                <span className="toolbar-group">
                  <button className="btn btn-sm" type="button" onClick={() => openEdit(item)}>
                    编辑
                  </button>
                  <button
                    className="btn btn-sm btn-ghost"
                    type="button"
                    onClick={() => void onDelete(item)}
                  >
                    删除
                  </button>
                </span>
              </div>
            ))}
          </div>
        ) : null}

        {editor ? (
          <section className="panel panel-flat" style={{ marginTop: 16, padding: 16 }}>
            <div className="toolbar">
              <div className="toolbar-group">
                <input
                  className="input"
                  style={{ width: 200 }}
                  placeholder="指标名称"
                  value={editor.name}
                  onChange={(e) => setEditor({ ...editor, name: e.target.value })}
                />
                <input
                  className="input"
                  style={{ width: 280 }}
                  placeholder="描述（可选）"
                  value={editor.description}
                  onChange={(e) => setEditor({ ...editor, description: e.target.value })}
                />
              </div>
              <div className="toolbar-group">
                <button
                  className="btn"
                  type="button"
                  disabled={validating}
                  onClick={() => void onValidate()}
                >
                  {validating ? '试跑中…' : '试一试'}
                </button>
                <button
                  className="btn btn-primary"
                  type="button"
                  disabled={saving || !editor.name.trim()}
                  onClick={() => void onSave()}
                >
                  {saving ? '保存中…' : '保存'}
                </button>
                <button
                  className="btn btn-ghost"
                  type="button"
                  onClick={() => {
                    setEditor(null);
                    setValidateResult(null);
                  }}
                >
                  关闭
                </button>
              </div>
            </div>
            {validateResult ? (
              <p
                className={`small${validateResult.startsWith('✓') ? '' : ' field-error'}`}
                style={{ marginTop: 8 }}
              >
                {validateResult}
              </p>
            ) : null}
            <div style={{ marginTop: 12 }}>
              <StrategyEditor
                value={editor.sourceText}
                onChange={(v) => setEditor({ ...editor, sourceText: v })}
              />
            </div>
          </section>
        ) : null}
      </div>
    </AppShell>
  );
}
