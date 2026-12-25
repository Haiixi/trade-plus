import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import { useI18n } from '../../../shared/i18n';
import { StrategyEditor } from '../../strategies/components/StrategyEditor';
import { ChartParamControl } from '../../markets/components/ChartParamControl';
import { StudyConfigModal } from '../../markets/components/StudyConfigModal';
import {
  BASIC_INDICATOR_KEYS,
  basicIndicatorParamSpecs,
  basicIndicatorDef,
  loadBasicIndicatorConfigs,
  resetBasicIndicatorConfig,
  saveBasicIndicatorConfigs,
  type BasicIndicatorConfigs,
  type BasicIndicatorKey,
} from '../../markets/basicIndicatorConfig';
import type { ChartParamSpec } from '../../markets/chartStudiesApi';
import { formatPlatformDisplayName, paramDisplayName } from '../../markets/paramDisplay';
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
  toChartParamSpecs,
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
  const { t, lang } = useI18n();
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
  // ---- 基础指标可配置（需求 #8）：与行情图共享同一份持久化配置 ----
  const [basicConfigs, setBasicConfigs] = useState<BasicIndicatorConfigs>(loadBasicIndicatorConfigs);
  useEffect(() => {
    saveBasicIndicatorConfigs(basicConfigs);
  }, [basicConfigs]);
  /** TV 配置弹窗目标：基础指标 / 平台内置指标（配置预览）。 */
  const [configTarget, setConfigTarget] = useState<
    { kind: 'basic'; id: BasicIndicatorKey } | { kind: 'platform'; id: string } | null
  >(null);
  /** 平台指标配置预览值（只读演示，不落库；默认值从该平台条目的 params 读取）。 */
  const [platformIndicator, setPlatformIndicator] = useState<{
    item: CustomIndicator;
    values: Record<string, string>;
  } | null>(null);
  /** 「查看代码」弹窗（平台内置源码只读，源码来自后端返回的 sourceText）。 */
  const [codeView, setCodeView] = useState<{ title: string; source: string } | null>(null);
  const [copiedCode, setCopiedCode] = useState(false);

  useEffect(() => {
    if (!codeView) setCopiedCode(false);
  }, [codeView]);

  /** 平台指标设置弹窗的默认值（从该条目的 params 元数据读取）。 */
  function platformDefaultsOf(item: CustomIndicator): Record<string, string> {
    return Object.fromEntries(
      item.params.map((p) => [p.key, p.type === 'bool' ? String(p.default === true) : String(p.default)]),
    );
  }

  function openPlatformSettings(item: CustomIndicator) {
    setPlatformIndicator({ item, values: platformDefaultsOf(item) });
    setConfigTarget({ kind: 'platform', id: item.publicId });
  }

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

  /** 平台内置指标（后端平台库 seed，如 SMC）与「我的」自定义指标分流。 */
  const platformIndicators = items.filter((i) => i.isPlatform === true);
  const myIndicators = items.filter((i) => i.isPlatform !== true);

  const copyParamSpecs: ChartParamSpec[] = useMemo(() => {
    if (!copyPanel) return [];
    if (copyPanel.kind === 'builtin') {
      const item = copyPanel.item;
      // 基础指标有现成的双语 schema（需求 #8），直接复用做复制表单
      if ((BASIC_INDICATOR_KEYS as readonly string[]).includes(item.key)) {
        return basicIndicatorParamSpecs(item.key as BasicIndicatorKey);
      }
      return item.paramSpecs.map((s) => ({
        key: s.key,
        type: s.type,
        default: s.def,
        min: s.min,
        max: s.max,
      }));
    }
    return copyPanel.item.params.map((p) => ({
      key: p.key,
      type: p.type,
      default: p.default,
      min: p.min ?? -1e9,
      max: p.max ?? 1e9,
      step: p.step,
    }));
  }, [copyPanel]);

  /** 基础指标 TV 弹窗的当前配置（弹窗内即时生效并持久化）。 */
  const basicModal = (() => {
    if (!configTarget || configTarget.kind !== 'basic') return null;
    const key = configTarget.id;
    const cfg = basicConfigs[key];
    const params = basicIndicatorParamSpecs(key);
    const def = basicIndicatorDef(key);
    const values: Record<string, string> = {};
    for (const p of params) {
      const v = cfg.params[p.key];
      values[p.key] = v === undefined ? String(p.default) : String(v);
    }
    const seriesRows = def.series.map((s) => ({
      key: s.key,
      label: s.labels[lang] || s.labels.zh,
      style: cfg.style[s.key] ?? { visible: true, color: s.color, lineWidth: s.lineWidth, lineStyle: s.lineStyle },
    }));
    return {
      key,
      name: def.key,
      params,
      values,
      seriesRows,
      intervals: cfg.intervals,
    };
  })();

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
    <AppShell activeNav="indicator">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">{t('indicators_eyebrow')}</div>
            <h1 className="page-title">{t('indicators_title')}</h1>
            <p className="page-subtitle">{t('indicators_subtitle')}</p>
          </div>
          <div className="page-actions">
            <button className="btn" type="button" onClick={openImport}>
              {t('import_transpile')}
            </button>
            <button className="btn btn-primary" type="button" onClick={openCreate}>
              {t('new_indicator')}
            </button>
          </div>
        </header>

        {error ? <p className="field-error">{error}</p> : null}
        {loading ? <p className="muted small">{t('loading_general')}</p> : null}

        {importOpen ? (
          <section className="panel panel-flat" ref={importRef} style={{ marginTop: 16, padding: 16 }}>
            <div className="toolbar">
              <div className="toolbar-group">
                <span className="muted small">{t('dialect')}</span>
                <div className="segmented" aria-label={t('dialect')}>
                  <button
                    type="button"
                    className={importDialect === 'AUTO' ? 'is-active' : undefined}
                    onClick={() => setImportDialect('AUTO')}
                  >
                    {t('auto_detect')}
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
                  placeholder={t('name_optional')}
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
                  {transpiling ? t('transpiling') : t('transpile')}
                </button>
                <button
                  className="btn btn-ghost"
                  type="button"
                  disabled={transpiling}
                  onClick={() => setImportOpen(false)}
                >
                  {t('cancel')}
                </button>
              </div>
            </div>
            <p className="small muted" style={{ marginTop: 6, marginBottom: 6 }}>
              {lang === 'zh'
                ? '粘贴 Pine Script v5 指标源码（支持 input.* 参数、ta.*/math.* 函数、plot 输出；if/for/while 块、request.security、strategy 不支持；var 状态会降级处理并在结果中提示）。Ctrl+Enter 触发转译；转译结果进入编辑器预览，确认后保存。'
                : 'Paste Pine Script v5 source (input.* params, ta.*/math.* functions and plot are supported; if/for/while blocks, request.security and strategy are not; var state is degraded with a warning). Ctrl+Enter transpiles; review the result in the editor, then save.'}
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
                <span className="muted small">{t('copy_as_custom')}</span>
                <input
                  className="input"
                  style={{ width: 220 }}
                  autoFocus
                  placeholder={t('copy_name_placeholder')}
                  value={copyName}
                  onChange={(e) => setCopyName(e.target.value)}
                />
                {copyParamSpecs.map((spec) => (
                  <label key={spec.key} className="picker-option" style={{ minHeight: 0 }}>
                    <span className="small">{paramDisplayName(spec, lang)}</span>
                    <ChartParamControl
                      spec={spec}
                      raw={copyParams[spec.key]}
                      testId={`copy-param-${copyPanel.kind}-${copyPanel.kind === 'builtin' ? copyPanel.item.key : copyPanel.item.publicId}-${spec.key}`}
                      width={84}
                      onChange={(next) =>
                        setCopyParams((prev) => ({ ...prev, [spec.key]: next }))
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
                  {copying ? t('copying') : t('create_copy')}
                </button>
                <button
                  className="btn btn-ghost"
                  type="button"
                  onClick={() => setCopyPanel(null)}
                >
                  {t('cancel')}
                </button>
              </div>
            </div>
            <p className="small muted" style={{ marginTop: 6, marginBottom: 0 }}>
              {copyPanel.kind === 'builtin'
                ? lang === 'zh'
                  ? '基础指标副本是参数化 Python 源码，创建后可像任何自定义指标一样修改算法与参数。'
                  : 'A basic-indicator copy is parameterised Python source; once created it can be edited like any custom indicator.'
                : lang === 'zh'
                  ? '副本继承源码；上面修改的是各参数的默认值（写入源码 META）。'
                  : 'The copy inherits the source; the fields above edit each parameter default (written into the source META).'}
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
                  placeholder={lang === 'zh' ? '指标名称' : 'Indicator name'}
                  autoFocus
                  value={editor.name}
                  onChange={(e) => setEditor({ ...editor, name: e.target.value })}
                />
                <input
                  className="input"
                  style={{ width: 280 }}
                  placeholder={lang === 'zh' ? '描述（可选）' : 'Description (optional)'}
                  value={editor.description}
                  onChange={(e) => setEditor({ ...editor, description: e.target.value })}
                />
                <span className="toolbar-group">
                  <span className="muted small">{t('apply_chart_label')}</span>
                  <div className="segmented" aria-label={t('apply_chart_label')}>
                    <button
                      type="button"
                      className={!overlayChoice ? 'is-active' : undefined}
                      onClick={() => onOverlayChoiceChange(false)}
                    >
                      {t('sub_overlay')}
                    </button>
                    <button
                      type="button"
                      className={overlayChoice ? 'is-active' : undefined}
                      onClick={() => onOverlayChoiceChange(true)}
                    >
                      {t('main_overlay')}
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
                  {validating ? (lang === 'zh' ? '试跑中…' : 'Testing…') : t('try_run')}
                </button>
                <button
                  className="btn btn-primary"
                  type="button"
                  disabled={saving || !editor.name.trim()}
                  onClick={() => void onSave()}
                >
                  {saving ? t('saving') : t('save')}
                </button>
                <button
                  className="btn btn-ghost"
                  type="button"
                  onClick={() => {
                    setEditor(null);
                    setValidateResult(null);
                  }}
                >
                  {t('close')}
                </button>
              </div>
            </div>
            <p className="small muted" style={{ marginTop: 6, marginBottom: 0 }}>
              {lang === 'zh'
                ? '切换主/副图会同步改写源码 META 的 overlay；若手动编辑过源码，以 META 为准。'
                : 'Switching main/sub rewrites the META overlay; if you edited the source by hand, META wins.'}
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
            <span className="eyebrow">{t('eyebrow_basic')}</span>
            <h2 style={{ margin: 0, fontSize: 16 }}>{t('section_basic_indicators')}</h2>
          </div>
          <span className="small muted">
            {t('readonly')} · {builtins.length} {lang === 'zh' ? '个' : ''}
          </span>
        </div>
        {builtins.length > 0 ? (
          <div className="snapshot-list">
            {builtins.map((item) => (
              <div key={item.key} className="snapshot-row" style={{ alignItems: 'center' }}>
                <span>
                  <span className="toolbar-group">
                    <strong>
                      {lang === 'en' && (BASIC_INDICATOR_KEYS as readonly string[]).includes(item.key)
                        ? item.key
                        : item.label}
                    </strong>
                    <span className="badge">{t('builtin_label')}</span>
                    <span className="badge">{item.overlay ? t('main_overlay') : t('sub_overlay')}</span>
                    {item.params.map((p) => (
                      <span key={p.name} className="badge">
                        {p.name} {p.value}
                      </span>
                    ))}
                  </span>
                  <div className="small muted mono">
                    {t('series_label')} {item.series.map((s) => s.key).join(' / ')}
                  </div>
                </span>
                <span className="toolbar-group">
                  {(BASIC_INDICATOR_KEYS as readonly string[]).includes(item.key) ? (
                    <button
                      className="btn btn-sm"
                      type="button"
                      data-testid={`basic-indicator-config-${item.key}`}
                      onClick={() => setConfigTarget({ kind: 'basic', id: item.key as BasicIndicatorKey })}
                    >
                      ⚙ {t('view_settings')}
                    </button>
                  ) : null}
                  <button
                    className="btn btn-sm"
                    type="button"
                    onClick={() => openCopyBuiltin(item)}
                  >
                    {t('copy')}
                  </button>
                  <span className="small muted row-note">{t('copy_note_builtin')}</span>
                </span>
              </div>
            ))}
          </div>
        ) : !loading ? (
          <p className="muted small" style={{ marginTop: 4 }}>
            {t('basic_catalog_failed')}
          </p>
        ) : null}

        <div className="panel-head" style={{ marginTop: 20 }}>
          <div className="panel-title">
            <span className="eyebrow">{t('eyebrow_platform')}</span>
            <h2 style={{ margin: 0, fontSize: 16 }}>{t('section_platform_indicators')}</h2>
          </div>
          <span className="badge badge-platform">{t('platform_label')}</span>
        </div>
        {platformIndicators.length === 0 ? (
          !loading ? (
            <p className="muted small" style={{ marginTop: 4 }}>
              {t('platform_not_ready')}
            </p>
          ) : null
        ) : (
          <div className="snapshot-list">
            {platformIndicators.map((item) => {
              const testKey = item.builtinKey || item.publicId;
              const isSmc = item.builtinKey === 'SMC';
              const displayName = formatPlatformDisplayName(item, lang);
              return (
                <div
                  key={item.publicId}
                  className="snapshot-row"
                  style={{ alignItems: 'center' }}
                  data-testid={isSmc ? 'platform-indicator-smc' : `platform-indicator-${testKey}`}
                >
                  <span>
                    <span className="toolbar-group">
                      <strong>{displayName}</strong>
                      <span className="badge badge-platform">{t('platform_label')}</span>
                      <span className="badge">{item.overlay ? t('main_overlay') : t('sub_overlay')}</span>
                      <span className="badge">
                        {lang === 'zh' ? `${item.params.length} 个参数` : `${item.params.length} params`}
                      </span>
                    </span>
                    <div className="small muted">
                      {lang === 'en' && isSmc ? t('smc_desc') : item.description || (isSmc ? t('smc_desc') : '')}
                    </div>
                  </span>
                  <span className="toolbar-group">
                    <button
                      className="btn btn-sm"
                      type="button"
                      data-testid={isSmc ? 'smc-view-code' : `platform-view-code-${testKey}`}
                      onClick={() => setCodeView({ title: displayName, source: item.sourceText })}
                    >
                      {t('view_code')}
                    </button>
                    <button
                      className="btn btn-sm"
                      type="button"
                      data-testid={isSmc ? 'smc-view-settings' : `platform-view-settings-${testKey}`}
                      onClick={() => openPlatformSettings(item)}
                    >
                      {t('view_settings')}
                    </button>
                  </span>
                </div>
              );
            })}
          </div>
        )}

        <div className="panel-head" style={{ marginTop: 20 }}>
          <div className="panel-title">
            <span className="eyebrow">{t('eyebrow_custom')}</span>
            <h2 style={{ margin: 0, fontSize: 16 }}>{t('section_custom_indicators')}</h2>
          </div>
          <span className="small muted">
            {myIndicators.length} {lang === 'zh' ? '个' : ''}
          </span>
        </div>
        {!loading && myIndicators.length === 0 ? (
          <p className="muted">{t('no_custom_hint')}</p>
        ) : null}
        {myIndicators.length > 0 ? (
          <div className="snapshot-list">
            {myIndicators.map((item) => (
              <div key={item.publicId} className="snapshot-row" style={{ alignItems: 'center' }}>
                <span>
                  <div className="toolbar-group">
                    <strong>{item.name}</strong>
                    <span className="badge">{t('mine_label')}</span>
                    <span className="badge">{item.overlay ? t('main_overlay') : t('sub_overlay')}</span>
                    <span
                      className={`badge${item.status === 'ERROR' ? ' badge-danger' : ' badge-success'}`}
                    >
                      {item.status === 'ACTIVE' ? t('status_active_label') : t('status_invalid')}
                    </span>
                    {item.params.length > 0 ? (
                      <span className="badge">
                        {item.params.map((p) => `${p.key}=${p.default}`).join(' ')}
                      </span>
                    ) : null}
                  </div>
                  <div className="small muted mono">
                    {t('series_label')} {item.series.map((s) => s.key).join(' / ')}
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
                    {t('copy')}
                  </button>
                  <button className="btn btn-sm" type="button" onClick={() => openEdit(item)}>
                    {t('edit')}
                  </button>
                  <button
                    className="btn btn-sm btn-ghost"
                    type="button"
                    onClick={() => void onDelete(item)}
                  >
                    {t('delete')}
                  </button>
                </span>
              </div>
            ))}
          </div>
        ) : null}
        {basicModal ? (
          <StudyConfigModal
            name={basicModal.name}
            params={basicModal.params}
            values={basicModal.values}
            testIdPrefix={`basic-indicator-${basicModal.key}`}
            onClose={() => setConfigTarget(null)}
            onReset={() => setBasicConfigs((prev) => resetBasicIndicatorConfig(prev, basicModal.key))}
            onChange={(key, next) =>
              setBasicConfigs((prev) => ({
                ...prev,
                [basicModal.key]: {
                  ...prev[basicModal.key],
                  params: {
                    ...prev[basicModal.key].params,
                    [key]: next === '' ? prev[basicModal.key].params[key] : Number(next),
                  },
                },
              }))
            }
            seriesStyleRows={basicModal.seriesRows}
            onSeriesStyleChange={(seriesKey, patch) =>
              setBasicConfigs((prev) => ({
                ...prev,
                [basicModal.key]: {
                  ...prev[basicModal.key],
                  style: {
                    ...prev[basicModal.key].style,
                    [seriesKey]: { ...prev[basicModal.key].style[seriesKey], ...patch },
                  },
                },
              }))
            }
            visibilityIntervals={BASIC_VISIBLE_INTERVALS}
            visibleIntervals={basicModal.intervals}
            onVisibleIntervalToggle={(interval, next) =>
              setBasicConfigs((prev) => {
                const cur = prev[basicModal.key].intervals;
                const set = new Set(cur);
                if (next) set.add(interval);
                else set.delete(interval);
                return {
                  ...prev,
                  [basicModal.key]: {
                    ...prev[basicModal.key],
                    intervals: BASIC_VISIBLE_INTERVALS.filter((iv) => set.has(iv)),
                  },
                };
              })
            }
          />
        ) : null}

        {configTarget?.kind === 'platform' && platformIndicator ? (
          <StudyConfigModal
            name={formatPlatformDisplayName(platformIndicator.item, lang)}
            params={toChartParamSpecs(platformIndicator.item.params)}
            values={platformIndicator.values}
            testIdPrefix={`platform-indicator-${platformIndicator.item.builtinKey || platformIndicator.item.publicId}`}
            note={lang === 'zh' ? '平台内置配置预览（只读演示，改动不落库）。' : 'Platform config preview (demo only, changes are not persisted).'}
            onClose={() => {
              setConfigTarget(null);
              setPlatformIndicator(null);
            }}
            onReset={() =>
              setPlatformIndicator((prev) =>
                prev ? { ...prev, values: platformDefaultsOf(prev.item) } : prev,
              )
            }
            onChange={(key, next) =>
              setPlatformIndicator((prev) =>
                prev ? { ...prev, values: { ...prev.values, [key]: next } } : prev,
              )
            }
          />
        ) : null}

        {codeView ? (
          <div
            className="study-modal-overlay"
            data-testid="code-view-modal"
            role="presentation"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) setCodeView(null);
            }}
          >
            <div className="study-modal is-wide" role="dialog" aria-modal="true" aria-label={codeView.title}>
              <header className="study-modal-head">
                <h3 className="study-modal-title">{codeView.title}</h3>
                <div className="study-modal-head-actions">
                  <button
                    type="button"
                    className="btn btn-sm"
                    data-testid="code-view-copy"
                    onClick={() => {
                      void navigator.clipboard?.writeText(codeView.source).then(() => setCopiedCode(true));
                    }}
                  >
                    {copiedCode ? t('copied') : t('copy_to_clipboard')}
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    data-testid="code-view-close"
                    aria-label={t('close')}
                    onClick={() => setCodeView(null)}
                  >
                    ✕
                  </button>
                </div>
              </header>
              <div className="study-modal-body">
                <p className="small muted" style={{ marginTop: 0 }}>
                  {t('source_readonly_hint')}
                </p>
                <pre className="code-view" data-testid="code-view-source">
                  {codeView.source}
                </pre>
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </AppShell>
  );
}

/** 基础指标可见范围页签的固定周期集合（与图表周期按钮一致）。 */
const BASIC_VISIBLE_INTERVALS = ['1m', '5m', '15m', '1h', '4h', '1d', '1w', '1M', '1y'] as const;
