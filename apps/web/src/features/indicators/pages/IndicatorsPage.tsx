import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import { StrategyEditor } from '../../strategies/components/StrategyEditor';
import {
  createCustomIndicator,
  deleteCustomIndicator,
  fetchBuiltinIndicators,
  fetchBuiltinTemplate,
  fetchCustomIndicators,
  transpileIndicator,
  updateCustomIndicator,
  validateCustomIndicator,
} from '../api';
import {
  INDICATOR_TEMPLATE,
  type BuiltinIndicator,
  type CustomIndicator,
} from '../types';

type EditorState = {
  mode: 'create' | 'edit';
  publicId?: string;
  name: string;
  description: string;
  sourceText: string;
};

type CopyPanel =
  | { kind: 'builtin'; item: BuiltinIndicator }
  | { kind: 'custom'; item: CustomIndicator };

/** 把源码 META 的 overlay 行改写为所选值（兼容单/双引号；手改源码后以 META 为准）。 */
function applyOverlayToSource(source: string, overlay: boolean): string {
  if (/['"]overlay['"]\s*:\s*(True|False)/.test(source)) {
    return source.replace(/['"]overlay['"]\s*:\s*(True|False)/, `"overlay": ${overlay}`);
  }
  return source;
}

/** 复制自定义指标时，把 META params 里的 default 改写为新值（模板形态 key→…→default；不匹配则保持原值）。 */
function rewriteParamDefaults(
  source: string,
  params: { key: string }[],
  overrides: Record<string, string>,
): string {
  let out = source;
  for (const p of params) {
    const v = overrides[p.key];
    if (v === undefined || v === '' || !Number.isFinite(Number(v))) continue;
    const re = new RegExp(
      `("key"\\s*:\\s*"${p.key}"[^}]*?"default"\\s*:\\s*)([-+0-9.eE]+)`,
    );
    if (re.test(out)) out = out.replace(re, `$1${v}`);
  }
  return out;
}

export function IndicatorsPage() {
  const [builtins, setBuiltins] = useState<BuiltinIndicator[]>([]);
  const [items, setItems] = useState<CustomIndicator[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editor, setEditor] = useState<EditorState | null>(null);
  // 新建时的适用图表选择（同步改写模板 META overlay）
  const [overlayChoice, setOverlayChoice] = useState(false);
  const [saving, setSaving] = useState(false);
  const [validating, setValidating] = useState(false);
  const [validateResult, setValidateResult] = useState<string | null>(null);
  const editorRef = useRef<HTMLElement | null>(null);
  const [copyPanel, setCopyPanel] = useState<CopyPanel | null>(null);
  const [copyName, setCopyName] = useState('');
  const [copyParams, setCopyParams] = useState<Record<string, string>>({});
  const [copying, setCopying] = useState(false);
  const copyRef = useRef<HTMLElement | null>(null);
  // 导入转译面板
  const [importOpen, setImportOpen] = useState(false);
  const [importDialect, setImportDialect] = useState<'AUTO' | 'PINE_V5'>('AUTO');
  const [importSource, setImportSource] = useState('');
  const [importName, setImportName] = useState('');
  const [importWarnings, setImportWarnings] = useState<string[]>([]);
  const [importError, setImportError] = useState<string | null>(null);
  const [transpiling, setTranspiling] = useState(false);
  const importRef = useRef<HTMLElement | null>(null);
  const transpileSeq = useRef(0);

  const reload = useCallback(async () => {
    try {
      const [builtinList, customList] = await Promise.all([
        fetchBuiltinIndicators().catch(() => [] as BuiltinIndicator[]),
        fetchCustomIndicators(),
      ]);
      setBuiltins(builtinList);
      setItems(customList);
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
    setImportOpen(false);
    setValidateResult(null);
    setOverlayChoice(false);
    setCopyPanel(null);
    setEditor({
      mode: 'create',
      name: '',
      description: '',
      sourceText: applyOverlayToSource(INDICATOR_TEMPLATE, false),
    });
  }

  function openEdit(item: CustomIndicator) {
    setValidateResult(null);
    setOverlayChoice(item.overlay);
    setCopyPanel(null);
    setEditor({
      mode: 'edit',
      publicId: item.publicId,
      name: item.name,
      description: item.description,
      sourceText: item.sourceText,
    });
  }

  function openCopyBuiltin(item: BuiltinIndicator) {
    setImportOpen(false);
    setEditor(null);
    setValidateResult(null);
    setCopyPanel({ kind: 'builtin', item });
    setCopyName(`${item.label} 副本`);
    setCopyParams(
      Object.fromEntries(item.paramSpecs.map((s) => [s.key, String(s.def)])),
    );
  }

  function openCopyCustom(item: CustomIndicator) {
    setImportOpen(false);
    setEditor(null);
    setValidateResult(null);
    setCopyPanel({ kind: 'custom', item });
    setCopyName(`${item.name} 副本`);
    setCopyParams(
      Object.fromEntries(item.params.map((p) => [p.key, String(p.default)])),
    );
  }

  const copyParamSpecs =
    copyPanel?.kind === 'builtin'
      ? copyPanel.item.paramSpecs
      : copyPanel?.kind === 'custom'
        ? copyPanel.item.params.map((p) => ({
            key: p.key,
            type: p.type,
            def: p.default,
            min: p.min ?? -1e9,
            max: p.max ?? 1e9,
          }))
        : [];

  async function onCopyConfirm() {
    if (!copyPanel) return;
    setCopying(true);
    setError(null);
    try {
      let sourceText: string;
      let fromName: string;
      if (copyPanel.kind === 'builtin') {
        const template = await fetchBuiltinTemplate(copyPanel.item.key, copyParams);
        sourceText = template.sourceText;
        fromName = copyPanel.item.label;
      } else {
        sourceText = rewriteParamDefaults(
          copyPanel.item.sourceText,
          copyPanel.item.params,
          copyParams,
        );
        fromName = copyPanel.item.name;
      }
      const created = await createCustomIndicator({
        name: copyName.trim() || `${fromName} 副本`,
        description: `复制自 ${fromName}`,
        sourceText,
      });
      setCopyPanel(null);
      await reload();
      openEdit(created);
      setValidateResult(
        created.status === 'ACTIVE'
          ? `✓ 已复制为「${created.name}」（${created.overlay ? '主图' : '副图'}），可继续编辑`
          : `已复制，但校验未通过：${created.lastError ?? ''}`,
      );
    } catch (err) {
      if (err instanceof ApiError) setError(`${err.code}: ${err.message}`);
      else setError('复制失败');
    } finally {
      setCopying(false);
    }
  }

  // 编辑器渲染在列表上方；打开时滚动定位，避免「点了没反应」的错觉
  useEffect(() => {
    if (editor && editorRef.current) {
      editorRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, [editor?.mode, editor?.publicId]);

  useEffect(() => {
    if (copyPanel && copyRef.current) {
      copyRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, [copyPanel]);

  useEffect(() => {
    if (importOpen && importRef.current) {
      importRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, [importOpen]);

  function openImport() {
    if (transpiling) return;
    setEditor(null);
    setCopyPanel(null);
    setValidateResult(null);
    setImportSource('');
    setImportName('');
    setImportWarnings([]);
    setImportError(null);
    setImportOpen(true);
  }

  async function onTranspile() {
    if (!importSource.trim() || transpiling) return;
    const seq = ++transpileSeq.current;
    setTranspiling(true);
    setImportError(null);
    setImportWarnings([]);
    try {
      const result = await transpileIndicator(importDialect, importSource);
      if (seq !== transpileSeq.current) return; // 用户已取消/重开，丢弃陈旧结果
      if (result.status === 'OK' && result.sourceText) {
        setImportWarnings(result.warnings ?? []);
        setImportOpen(false);
        setOverlayChoice(/['"]overlay['"]\s*:\s*True/.test(result.sourceText));
        setEditor({
          mode: 'create',
          name: importName.trim() || '转译指标',
          description: `由 ${importDialect === 'PINE_V5' ? 'Pine Script v5' : '外部源码'} 转译生成`,
          sourceText: result.sourceText,
        });
        setValidateResult(
          result.warnings && result.warnings.length > 0
            ? `✓ 转译完成（${result.warnings.length} 条降级提示），请检查后保存`
            : '✓ 转译完成，请检查后保存',
        );
      } else {
        setImportError(`转译失败：${result.error ?? '未知错误'}`);
      }
    } catch (err) {
      if (seq !== transpileSeq.current) return;
      if (err instanceof ApiError) setImportError(`${err.code}: ${err.message}`);
      else setImportError('转译请求失败');
    } finally {
      if (seq === transpileSeq.current) setTranspiling(false);
    }
  }

  function onOverlayChoiceChange(overlay: boolean) {
    setOverlayChoice(overlay);
    setValidateResult(null);
    if (!editor) return;
    // 同步改写源码 META（仅当模板行未被手改破坏）
    setEditor({ ...editor, sourceText: applyOverlayToSource(editor.sourceText, overlay) });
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
        setOverlayChoice(created.overlay);
        setEditor({
          mode: 'edit',
          publicId: created.publicId,
          name: created.name,
          description: created.description,
          sourceText: created.sourceText,
        });
        setValidateResult(
          created.status === 'ACTIVE'
            ? `✓ 已保存（${created.overlay ? '主图' : '副图'}），指标可用`
            : `已保存，但校验未通过：${created.lastError ?? ''}`,
        );
      } else {
        const updated = await updateCustomIndicator(editor.publicId ?? '', {
          name: editor.name,
          description: editor.description,
          sourceText: editor.sourceText,
        });
        setOverlayChoice(updated.overlay);
        setValidateResult(
          updated.status === 'ACTIVE'
            ? `✓ 已保存（${updated.overlay ? '主图' : '副图'}），指标可用`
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
              基础指标（系统内置）+ 自定义指标（Python），均按主图/副图分类；自定义指标保存后可在 K 线页使用。
            </p>
          </div>
          <div className="page-actions">
            <button className="btn" type="button" onClick={openImport}>
              导入转译
            </button>
            <button className="btn btn-primary" type="button" onClick={openCreate}>
              新建指标
            </button>
          </div>
        </header>

        {error ? <p className="field-error">{error}</p> : null}
        {loading ? <p className="muted small">加载中…</p> : null}

        {importOpen ? (
          <section className="panel panel-flat" ref={importRef} style={{ marginTop: 16, padding: 16 }}>
            <div className="toolbar">
              <div className="toolbar-group">
                <span className="muted small">方言</span>
                <div className="segmented" aria-label="方言">
                  <button
                    type="button"
                    className={importDialect === 'AUTO' ? 'is-active' : undefined}
                    onClick={() => setImportDialect('AUTO')}
                  >
                    自动识别
                  </button>
                  <button
                    type="button"
                    className={importDialect === 'PINE_V5' ? 'is-active' : undefined}
                    onClick={() => setImportDialect('PINE_V5')}
                  >
                    Pine v5
                  </button>
                </div>
                <input
                  className="input"
                  style={{ width: 200 }}
                  placeholder="指标名称（可选）"
                  value={importName}
                  onChange={(e) => setImportName(e.target.value)}
                />
              </div>
              <div className="toolbar-group">
                <button
                  className="btn btn-primary"
                  type="button"
                  disabled={transpiling || !importSource.trim()}
                  onClick={() => void onTranspile()}
                >
                  {transpiling ? '转译中…' : '转译'}
                </button>
                <button
                  className="btn btn-ghost"
                  type="button"
                  disabled={transpiling}
                  onClick={() => setImportOpen(false)}
                >
                  取消
                </button>
              </div>
            </div>
            <p className="small muted" style={{ marginTop: 6, marginBottom: 6 }}>
              粘贴 Pine Script v5 指标源码（支持 input.* 参数、ta.*/math.* 函数、plot 输出；if/for/while
              块、request.security、strategy 不支持；var 状态会降级处理并在结果中提示）。Ctrl+Enter
              触发转译；转译结果进入编辑器预览，确认后保存。
            </p>
            <textarea
              className="textarea mono"
              style={{ width: '100%', minHeight: 200 }}
              placeholder={'//@version=5\nindicator("My Indicator", overlay=false)\n...'}
              value={importSource}
              autoFocus
              onChange={(e) => setImportSource(e.target.value)}
              onKeyDown={(e) => {
                if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && !transpiling) {
                  e.preventDefault();
                  void onTranspile();
                }
              }}
            />
            {importError ? <p className="field-error" style={{ marginTop: 8 }}>{importError}</p> : null}
          </section>
        ) : null}

        {importWarnings.length > 0 ? (
          <div className="panel panel-flat" style={{ marginTop: 8, padding: 12 }}>
            <strong className="small">转译降级提示</strong>
            <button
              className="btn btn-sm btn-ghost"
              type="button"
              style={{ marginLeft: 8 }}
              onClick={() => setImportWarnings([])}
            >
              知道了
            </button>
            <ul className="small muted" style={{ margin: '6px 0 0', paddingLeft: 18 }}>
              {importWarnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          </div>
        ) : null}

        {copyPanel ? (
          <section className="panel panel-flat" ref={copyRef} style={{ marginTop: 16, padding: 16 }}>
            <div className="toolbar">
              <div className="toolbar-group">
                <span className="muted small">复制为自定义指标</span>
                <input
                  className="input"
                  style={{ width: 220 }}
                  autoFocus
                  value={copyName}
                  onChange={(e) => setCopyName(e.target.value)}
                />
                {copyParamSpecs.map((spec) => (
                  <label key={spec.key} className="picker-option" style={{ minHeight: 0 }}>
                    <span className="mono small">{spec.key}</span>
                    <input
                      className="input mono"
                      style={{ width: 84 }}
                      type="number"
                      value={copyParams[spec.key] ?? String(spec.def)}
                      min={spec.min}
                      max={spec.max}
                      step={spec.type === 'int' ? 1 : 'any'}
                      onChange={(e) =>
                        setCopyParams((prev) => ({ ...prev, [spec.key]: e.target.value }))
                      }
                    />
                  </label>
                ))}
              </div>
              <div className="toolbar-group">
                <button
                  className="btn btn-primary"
                  type="button"
                  disabled={copying || !copyName.trim()}
                  onClick={() => void onCopyConfirm()}
                >
                  {copying ? '复制中…' : '创建副本'}
                </button>
                <button
                  className="btn btn-ghost"
                  type="button"
                  onClick={() => setCopyPanel(null)}
                >
                  取消
                </button>
              </div>
            </div>
            <p className="small muted" style={{ marginTop: 6, marginBottom: 0 }}>
              {copyPanel.kind === 'builtin'
                ? '基础指标副本是参数化 Python 源码，创建后可像任何自定义指标一样修改算法与参数。'
                : '副本继承源码；上面修改的是各参数的默认值（写入源码 META）。'}
            </p>
          </section>
        ) : null}

        {editor ? (
          <section className="panel panel-flat" ref={editorRef} style={{ marginTop: 16, padding: 16 }}>
            <div className="toolbar">
              <div className="toolbar-group">
                <input
                  className="input"
                  style={{ width: 200 }}
                  placeholder="指标名称"
                  autoFocus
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
                <span className="toolbar-group">
                  <span className="muted small">适用图表</span>
                  <div className="segmented" aria-label="适用图表">
                    <button
                      type="button"
                      className={!overlayChoice ? 'is-active' : undefined}
                      onClick={() => onOverlayChoiceChange(false)}
                    >
                      副图
                    </button>
                    <button
                      type="button"
                      className={overlayChoice ? 'is-active' : undefined}
                      onClick={() => onOverlayChoiceChange(true)}
                    >
                      主图
                    </button>
                  </div>
                </span>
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
            <p className="small muted" style={{ marginTop: 6, marginBottom: 0 }}>
              切换主/副图会同步改写源码 META 的 overlay；若手动编辑过源码，以 META 为准。
            </p>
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

        <div className="panel-head" style={{ marginTop: 8 }}>
          <div className="panel-title">
            <span className="eyebrow">类型 · 基础</span>
            <h2 style={{ margin: 0, fontSize: 16 }}>基础指标（内置）</h2>
          </div>
          <span className="small muted">只读 · {builtins.length} 个</span>
        </div>
        {builtins.length > 0 ? (
          <div className="snapshot-list">
            {builtins.map((item) => (
              <div key={item.key} className="snapshot-row" style={{ alignItems: 'center' }}>
                <span>
                  <span className="toolbar-group">
                    <strong>{item.label}</strong>
                    <span className="badge">基础</span>
                    <span className="badge">{item.overlay ? '主图' : '副图'}</span>
                    {item.params.map((p) => (
                      <span key={p.name} className="badge">
                        {p.name} {p.value}
                      </span>
                    ))}
                  </span>
                  <div className="small muted mono">
                    序列 {item.series.map((s) => s.key).join(' / ')}
                  </div>
                </span>
                <span className="toolbar-group">
                  <button
                    className="btn btn-sm"
                    type="button"
                    onClick={() => openCopyBuiltin(item)}
                  >
                    复制
                  </button>
                  <span className="small muted row-note">改参数生成自定义副本</span>
                </span>
              </div>
            ))}
          </div>
        ) : !loading ? (
          <p className="muted small" style={{ marginTop: 4 }}>
            基础指标目录加载失败（不影响自定义指标）。
          </p>
        ) : null}

        <div className="panel-head" style={{ marginTop: 20 }}>
          <div className="panel-title">
            <span className="eyebrow">类型 · 自定义</span>
            <h2 style={{ margin: 0, fontSize: 16 }}>自定义指标（我的）</h2>
          </div>
          <span className="small muted">{items.length} 个</span>
        </div>
        {!loading && items.length === 0 ? (
          <p className="muted">还没有自定义指标，点右上角「新建指标」开始。</p>
        ) : null}
        {items.length > 0 ? (
          <div className="snapshot-list">
            {items.map((item) => (
              <div key={item.publicId} className="snapshot-row" style={{ alignItems: 'center' }}>
                <span>
                  <div className="toolbar-group">
                    <strong>{item.name}</strong>
                    <span className="badge">自定义</span>
                    <span className="badge">{item.overlay ? '主图' : '副图'}</span>
                    <span
                      className={`badge${item.status === 'ERROR' ? ' badge-danger' : ' badge-success'}`}
                    >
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
                  <button
                    className="btn btn-sm"
                    type="button"
                    onClick={() => openCopyCustom(item)}
                  >
                    复制
                  </button>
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
      </div>
    </AppShell>
  );
}
