import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { AppShell } from '../../shell/AppShell';
import { useI18n } from '../../../shared/i18n';
import { lastMarket, listRecent } from '../../markets/recentInstruments';
import { ChartParamPanel } from '../../markets/components/ChartParamPanel';
import { fetchChartArtifacts } from '../../markets/chartStudiesApi';
import { formatPlatformDisplayName } from '../../markets/paramDisplay';
import {
  confirmStrategyLadder,
  createStrategy,
  createStrategyVersion,
  fetchSignals,
  fetchStrategies,
  fetchStrategy,
  fetchStrategyLadder,
  deleteStrategy,
  pauseStrategy,
  resumeStrategy,
} from '../api';
import type { Instrument } from '../../markets/types';
import { BacktestPanel } from '../components/BacktestPanel';
import { ScreeningPanel } from '../components/ScreeningPanel';
import { StrategyEditor } from '../components/StrategyEditor';
import { SAMPLE_ON_BAR_SOURCE, sampleSourceForDialect } from '../sampleSource';
import type {
  AssetClass,
  CreateStrategyBody,
  LadderLevel,
  LadderState,
  Signal,
  StrategyDetail,
  StrategyDialect,
  StrategyStatus,
  StrategySummary,
} from '../types';

/**
 * 平台策略「在行情图查看」写入的自动挂载键（MarketAnalysisPage 消费；
 * 存的是平台图表产物的 artifactId，平台产物同样走 sourceRef.kind='artifact'）。
 */
export const CHART_STUDY_AUTOLOAD_KEY = 'tradepulse.chartStudyAutoload';
/** 平台超级趋势策略的稳定键（后端平台库 seed）。 */
const SUPERTREND_BUILTIN_KEY = 'SUPERTREND_SPECIAL_PATTERNS';

type PlatformTab = 'about' | 'code';

type WorkspaceTab = 'about' | 'code' | 'signals' | 'backtest' | 'screening' | 'ladder';
type Mode = 'browse' | 'create';

function statusBadgeClass(status: StrategyStatus): string {
  if (status === 'ACTIVE') return 'badge badge-success';
  if (status === 'PAUSED') return 'badge badge-warn';
  if (status === 'ERROR') return 'badge badge-danger';
  return 'badge';
}

/** 阶梯徽标文案与配色（需求 §6.2）：L0 纸面 / L1 孵化 / L2 试运行 / L3 生产 / 已暂停。 */
function ladderBadge(level: LadderLevel | string | null | undefined): { label: string; className: string } {
  const text = level ?? 'L0';
  if (text === 'L1') return { label: 'L1 孵化', className: 'badge badge-warn' };
  if (text === 'L2') return { label: 'L2 试运行', className: 'badge badge-warn' };
  if (text === 'L3') return { label: 'L3 生产', className: 'badge badge-success' };
  if (text === 'HALTED') return { label: '已暂停', className: 'badge badge-danger' };
  return { label: 'L0 纸面', className: 'badge' };
}

function payloadReason(payload: Record<string, unknown> | null): string {
  if (!payload) return '—';
  const reason = payload.reason;
  return typeof reason === 'string' ? reason : JSON.stringify(payload);
}

function emptyCreateForm(): CreateStrategyBody {
  return {
    name: '',
    assetClass: 'CRYPTO',
    dialect: 'PYTHON',
    sourceText: SAMPLE_ON_BAR_SOURCE,
  };
}

export function StrategiesPage() {
  const { t, lang } = useI18n();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const queryId = searchParams.get('id');

  // ---- 平台策略（需求 #4）：来自后端平台库（GET /api/v1/strategies 过滤 isPlatform） ----
  const [platformTab, setPlatformTab] = useState<PlatformTab>('about');
  /** 平台策略详情（参数元数据 detail.params + 只读源码 detail.latestVersion.sourceText）。 */
  const [platformDetail, setPlatformDetail] = useState<StrategyDetail | null>(null);
  const [platformLoading, setPlatformLoading] = useState(false);
  const [platformCopied, setPlatformCopied] = useState(false);
  const [platformBusy, setPlatformBusy] = useState<'chart' | null>(null);
  const [platformMessage, setPlatformMessage] = useState<{ ok: boolean; text: string } | null>(null);

  /** 平台策略预览值（概览页签；默认值来自 detail.params，演示用不落库）。 */
  const platformValues = useMemo(() => {
    const values: Record<string, string> = {};
    for (const p of platformDetail?.params ?? []) {
      values[p.key] = p.type === 'bool' ? String(p.default === true) : String(p.default);
    }
    return values;
  }, [platformDetail?.params]);

  useEffect(() => {
    if (!platformMessage) return;
    const timer = window.setTimeout(() => setPlatformMessage(null), 6000);
    return () => window.clearTimeout(timer);
  }, [platformMessage]);

  /** 「在行情图查看」：查平台图表产物（按 builtinKey），写自动挂载键后跳行情分析页。 */
  async function onViewPlatformOnChart() {
    setPlatformBusy('chart');
    setPlatformMessage(null);
    try {
      const artifacts = await fetchChartArtifacts();
      const artifact =
        artifacts.find((a) => a.isPlatform && a.builtinKey === SUPERTREND_BUILTIN_KEY) ??
        artifacts.find((a) => a.isPlatform && a.name.includes('超级趋势')) ??
        artifacts.find((a) => a.name.includes('超级趋势'));
      if (!artifact) {
        setPlatformMessage({ ok: false, text: t('platform_artifact_not_ready') });
        return;
      }
      try {
        localStorage.setItem(CHART_STUDY_AUTOLOAD_KEY, artifact.artifactId);
      } catch {
        /* 忽略写入失败 */
      }
      // 优先跳最近浏览标的的详情页（平台产物挂载后立即可见），否则退回市场列表
      const recent = listRecent()[0];
      if (recent) {
        navigate(`/markets/${recent.marketId}/${encodeURIComponent(recent.instrumentId)}`);
      } else {
        navigate(`/markets/${lastMarket()}`);
      }
    } catch (err) {
      setPlatformMessage({
        ok: false,
        text: err instanceof ApiError ? `${err.code}: ${err.message}` : lang === 'zh' ? '读取平台产物失败' : 'Failed to load platform artifacts',
      });
    } finally {
      setPlatformBusy(null);
    }
  }

  const [items, setItems] = useState<StrategySummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<StrategyDetail | null>(null);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [tab, setTab] = useState<WorkspaceTab>('about');
  const [mode, setMode] = useState<Mode>('browse');
  const creatingRef = useRef(false);
  const [form, setForm] = useState<CreateStrategyBody>(emptyCreateForm);
  const [listError, setListError] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [loadingSignals, setLoadingSignals] = useState(false);
  const [pending, setPending] = useState(false);
  const [draftSource, setDraftSource] = useState('');
  const [saveError, setSaveError] = useState<string | null>(null);
  const [mobilePane, setMobilePane] = useState<'list' | 'detail'>(queryId ? 'detail' : 'list');
  // ---- 策略阶梯（需求 §6.2）----
  const [ladder, setLadder] = useState<LadderState | null>(null);
  const [loadingLadder, setLoadingLadder] = useState(false);
  const [ladderConfirmOpen, setLadderConfirmOpen] = useState(false);
  const [ladderAck, setLadderAck] = useState(false);
  const [ladderConfirming, setLadderConfirming] = useState(false);

  const selected = useMemo(
    () => items.find((s) => s.publicId === selectedId) ?? null,
    [items, selectedId],
  );

  const loadList = useCallback(async () => {
    setListError(null);
    setLoadingList(true);
    try {
      const list = await fetchStrategies();
      setItems(list);
      return list;
    } catch (err) {
      if (err instanceof ApiError) setListError(`${err.code}: ${err.message}`);
      else setListError('加载策略列表失败');
      return [] as StrategySummary[];
    } finally {
      setLoadingList(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const list = await loadList();
      if (cancelled || creatingRef.current) return;
      const next =
        queryId && list.some((s) => s.publicId === queryId)
          ? queryId
          : (list.find((s) => !s.isPlatform)?.publicId ?? list[0]?.publicId ?? null);
      setSelectedId(next);
    })();
    return () => {
      cancelled = true;
    };
  }, [queryId, loadList]);

  /** 平台策略（后端平台库 seed）与「我的」策略分流；平台条目在平台区只读展示。 */
  const platformItems = items.filter((s) => s.isPlatform === true);
  const myStrategies = items.filter((s) => s.isPlatform !== true);
  const platformItem = platformItems[0] ?? null;

  // 平台策略详情：参数元数据（detail.params）与只读源码（latestVersion.sourceText）都来自后端
  const platformPublicId = platformItem?.publicId ?? null;
  useEffect(() => {
    let cancelled = false;
    if (!platformPublicId) {
      setPlatformDetail(null);
      return;
    }
    setPlatformLoading(true);
    fetchStrategy(platformPublicId)
      .then((d) => {
        if (!cancelled) setPlatformDetail(d);
      })
      .catch(() => {
        if (!cancelled) setPlatformDetail(null);
      })
      .finally(() => {
        if (!cancelled) setPlatformLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [platformPublicId]);

  useEffect(() => {
    if (mode === 'create' || !selectedId) {
      setDetail(null);
      setDetailError(null);
      if (mode !== 'create') setMobilePane('list');
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    setDetailError(null);
    fetchStrategy(selectedId)
      .then((d) => {
        if (!cancelled) setDetail(d);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError) {
          if (err.status === 404) setDetailError('策略不存在或无权访问');
          else setDetailError(`${err.code}: ${err.message}`);
        } else setDetailError('加载策略详情失败');
      })
      .finally(() => {
        if (!cancelled) setLoadingDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, mode]);

  useEffect(() => {
    if (mode === 'create' || !selectedId || tab !== 'signals') {
      return;
    }
    let cancelled = false;
    setLoadingSignals(true);
    fetchSignals(selectedId)
      .then((rows) => {
        if (!cancelled) setSignals(rows);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError) setActionError(`${err.code}: ${err.message}`);
        else setActionError('加载信号失败');
      })
      .finally(() => {
        if (!cancelled) setLoadingSignals(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, tab, mode]);

  useEffect(() => {
    if (mode !== 'browse' || !selectedId || tab !== 'ladder') {
      return;
    }
    let cancelled = false;
    // 先清掉上一个策略的阶梯数据：失败或切换策略时不能残留旧等级与「进入 L1」按钮
    setLadder(null);
    setLoadingLadder(true);
    setActionError(null);
    fetchStrategyLadder(selectedId)
      .then((state) => {
        if (!cancelled) setLadder(state);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError) setActionError(`${err.code}: ${err.message}`);
        else setActionError('加载策略阶梯失败');
      })
      .finally(() => {
        if (!cancelled) setLoadingLadder(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, tab, mode]);

  useEffect(() => {
    if (mode !== 'browse' || !selectedId || tab !== 'code') return;
    setSaveError(null);
  }, [selectedId, tab, mode]);

  useEffect(() => {
    if (mode !== 'browse' || !selectedId || tab !== 'code' || !detail) return;
    setDraftSource(detail.latestVersion?.sourceText ?? '');
  }, [selectedId, tab, detail?.latestVersion?.sourceText, mode]);

  function selectStrategy(id: string) {
    creatingRef.current = false;
    setMode('browse');
    setSelectedId(id);
    setMobilePane('detail');
    setTab('about');
    setActionError(null);
    setFormError(null);
    navigate(`/strategies?id=${encodeURIComponent(id)}`, { replace: true });
  }

  function startCreate(from?: StrategyDetail | null) {
    creatingRef.current = true;
    setMode('create');
    setSelectedId(null);
    setMobilePane('detail');
    setDetail(null);
    setTab('code');
    setActionError(null);
    setFormError(null);
    setForm({
      ...emptyCreateForm(),
      name: from ? `${from.name}-copy` : '',
      assetClass: from?.assetClass ?? 'CRYPTO',
      dialect: (from?.latestVersion?.dialect as StrategyDialect) || 'PYTHON',
      sourceText: from?.latestVersion?.sourceText ?? SAMPLE_ON_BAR_SOURCE,
    });
    navigate('/strategies', { replace: true });
  }

  function onPickInstrument(inst: Instrument) {
    const ac = inst.assetClass === 'CN_STOCK' ? 'CN_STOCK' : 'CRYPTO';
    const q = new URLSearchParams({
      ac,
      tab: 'subscriptions',
      instrumentId: inst.instrumentId,
    });
    navigate(`/paper?${q}`);
  }

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    if (!form.name.trim()) {
      setFormError('请输入策略名称');
      return;
    }
    if (!form.sourceText.trim()) {
      setFormError('请输入策略源码');
      return;
    }
    setPending(true);
    try {
      const created = await createStrategy({
        ...form,
        name: form.name.trim(),
      });
      creatingRef.current = false;
      await loadList();
      setMode('browse');
      setSelectedId(created.publicId);
      setMobilePane('detail');
      setDetail(created);
      setTab('about');
      navigate(`/strategies?id=${encodeURIComponent(created.publicId)}`, { replace: true });
      if (created.status === 'ERROR') {
        setActionError(
          created.lastError ||
            created.latestVersion?.transpileError ||
            '策略已创建但处于 ERROR',
        );
      }
    } catch (err) {
      if (err instanceof ApiError) setFormError(`${err.code}: ${err.message}`);
      else setFormError('创建失败');
    } finally {
      setPending(false);
    }
  }

  async function onPause() {
    if (!selectedId) return;
    setPending(true);
    setActionError(null);
    try {
      const updated = await pauseStrategy(selectedId);
      setDetail(updated);
      await loadList();
    } catch (err) {
      if (err instanceof ApiError) setActionError(err.message);
      else setActionError('暂停失败');
    } finally {
      setPending(false);
    }
  }

  async function onResume() {
    if (!selectedId) return;
    setPending(true);
    setActionError(null);
    try {
      const updated = await resumeStrategy(selectedId);
      setDetail(updated);
      await loadList();
    } catch (err) {
      if (err instanceof ApiError) setActionError(err.message);
      else setActionError('恢复失败');
    } finally {
      setPending(false);
    }
  }

  /** 删除策略：级联清理版本/订阅/回测/组合成员/阶梯/信号，不可恢复。 */
  async function onDelete() {
    if (!selectedId) return;
    if (
      !window.confirm(
        '确定删除该策略？版本、订阅、回测、组合成员与信号记录都会一并清除，且不可恢复。',
      )
    ) {
      return;
    }
    setPending(true);
    setActionError(null);
    try {
      await deleteStrategy(selectedId);
      setSelectedId(null);
      setDetail(null);
      await loadList();
    } catch (err) {
      if (err instanceof ApiError) setActionError(err.message);
      else setActionError('删除失败');
    } finally {
      setPending(false);
    }
  }

  /** 人工确认风险进入 L1：成功后刷新阶梯、详情（头部徽标）与列表。 */
  async function onConfirmLadder() {
    if (!selectedId) return;
    setLadderConfirming(true);
    setActionError(null);
    try {
      const state = await confirmStrategyLadder(selectedId);
      setLadder(state);
      setLadderConfirmOpen(false);
      setLadderAck(false);
      fetchStrategy(selectedId)
        .then((d) => setDetail(d))
        .catch(() => undefined);
      await loadList();
    } catch (err) {
      if (err instanceof ApiError) setActionError(err.message);
      else setActionError('确认失败');
    } finally {
      setLadderConfirming(false);
    }
  }

  async function onSaveSource() {
    if (!selectedId) return;
    setSaveError(null);
    if (!draftSource.trim()) {
      setSaveError('请输入策略源码');
      return;
    }
    setPending(true);
    try {
      const updated = await createStrategyVersion(selectedId, draftSource);
      setDetail(updated);
      setDraftSource(updated.latestVersion?.sourceText ?? draftSource);
      await loadList();
      if (updated.status === 'ERROR') {
        setSaveError(
          updated.lastError ||
            updated.latestVersion?.transpileError ||
            '保存后策略处于 ERROR',
        );
      }
    } catch (err) {
      if (err instanceof ApiError) setSaveError(`${err.code}: ${err.message}`);
      else setSaveError('保存失败');
    } finally {
      setPending(false);
    }
  }

  const status = detail?.status ?? selected?.status;

  return (
    <AppShell activeNav="strategy">
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">{t('strategies_eyebrow')}</div>
            <h1 className="page-title">{t('strategies_title')}</h1>
            <p className="page-subtitle">{t('strategies_subtitle')}</p>
          </div>
          <div className="page-actions">
            <button type="button" className="btn btn-primary" onClick={() => startCreate()}>
              {t('new_strategy')}
            </button>
          </div>
        </header>

        {listError && (
          <p className="muted" role="alert" style={{ marginBottom: 12 }}>
            {listError}
          </p>
        )}

        {platformMessage ? (
          <p className={platformMessage.ok ? 'muted' : 'field-error'} role="alert" style={{ marginBottom: 12 }}>
            {platformMessage.text}
          </p>
        ) : null}

        {/** 平台策略：概览（TV 风格分组参数）/ 代码（只读源码 + 快捷操作）；数据来自后端平台库。 */}
        <section className="panel panel-flat platform-strategy" data-testid="platform-strategy-card">
          <div className="panel-head">
            <div className="panel-title">
              <span className="eyebrow">{t('platform_strategies')}</span>
              <h2 className="panel-title" style={{ margin: 0 }}>
                {platformDetail
                  ? formatPlatformDisplayName(platformDetail, lang)
                  : platformItem
                    ? formatPlatformDisplayName(platformItem, lang)
                    : lang === 'zh'
                      ? '超级趋势特殊形态策略'
                      : 'SuperTrend Special Patterns'}
              </h2>
            </div>
            <span className="badge badge-platform">{t('platform_label')}</span>
          </div>
          <p className="small muted" style={{ margin: '0 16px 8px' }}>
            {t('supertrend_desc')}
          </p>
          {platformItems.length === 0 ? (
            !loadingList ? (
              <p className="muted small" style={{ margin: '0 16px 12px' }}>
                {t('platform_strategies_not_ready')}
              </p>
            ) : null
          ) : (
            <>
              <div className="workspace-tabs" role="tablist">
                <button
                  type="button"
                  role="tab"
                  className={`workspace-tab${platformTab === 'about' ? ' is-active' : ''}`}
                  aria-selected={platformTab === 'about'}
                  data-testid="platform-tab-about"
                  onClick={() => setPlatformTab('about')}
                >
                  {t('tab_about')}
                </button>
                <button
                  type="button"
                  role="tab"
                  className={`workspace-tab${platformTab === 'code' ? ' is-active' : ''}`}
                  aria-selected={platformTab === 'code'}
                  data-testid="platform-tab-code"
                  onClick={() => setPlatformTab('code')}
                >
                  {t('tab_code')}
                </button>
              </div>
              {platformTab === 'about' ? (
                <div className="tab-panel is-active">
                  {platformLoading && platformDetail == null ? (
                    <p className="muted" style={{ padding: 12 }}>
                      {t('loading_general')}
                    </p>
                  ) : (
                    <ChartParamPanel
                      name={lang === 'zh' ? '策略参数' : 'Strategy params'}
                      params={platformDetail?.params ?? []}
                      values={platformValues}
                      onChange={() => {
                        /* 平台策略只读：概览参数仅预览，不回写 */
                      }}
                      testIdPrefix="platform-strategy-param"
                      defaultOpen
                      note={t('source_readonly_hint')}
                      headerExtra={
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          data-testid="platform-strategy-copy"
                          disabled={!platformDetail}
                          onClick={() => startCreate(platformDetail)}
                        >
                          {t('copy_as_my_strategy')}
                        </button>
                      }
                    />
                  )}
                </div>
              ) : (
                <div className="tab-panel is-active">
                  <div className="toolbar" style={{ marginBottom: 12 }}>
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      data-testid="platform-strategy-copy-code"
                      disabled={!platformDetail}
                      onClick={() => startCreate(platformDetail)}
                    >
                      {t('copy_as_my_strategy')}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      data-testid="platform-strategy-view-chart"
                      disabled={platformBusy !== null}
                      onClick={() => void onViewPlatformOnChart()}
                    >
                      {platformBusy === 'chart' ? t('loading_ellipsis') : t('view_on_chart')}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      disabled={!platformDetail?.latestVersion?.sourceText}
                      onClick={() => {
                        const source = platformDetail?.latestVersion?.sourceText ?? '';
                        void navigator.clipboard?.writeText(source).then(() => setPlatformCopied(true));
                      }}
                    >
                      {platformCopied ? t('copied') : t('copy_to_clipboard')}
                    </button>
                    <span className="badge">{t('readonly')}</span>
                  </div>
                  {platformLoading && platformDetail == null ? (
                    <p className="muted">{t('loading_general')}</p>
                  ) : (
                    <pre className="code-view" data-testid="platform-strategy-source">
                      {platformDetail?.latestVersion?.sourceText ?? ''}
                    </pre>
                  )}
                </div>
              )}
            </>
          )}
        </section>

        <div className={`strategy-layout ${mobilePane === 'detail' ? 'mobile-detail' : 'mobile-list'}`}>
          <aside className="panel panel-flat master-pane">
            <div className="panel-head">
              <h2 className="panel-title">{t('strategy_list')}</h2>
              <span className="badge">{loadingList ? '…' : `${myStrategies.length} ${lang === 'zh' ? '个' : ''}`}</span>
            </div>
            <div className="strategy-list">
              {!loadingList && myStrategies.length === 0 && (
                <p className="small muted" style={{ padding: 12 }}>
                  {lang === 'zh'
                    ? '暂无策略。点击「新建策略」，或检查后端与登录态。'
                    : 'No strategies yet. Click "New strategy", or check the backend and login state.'}
                </p>
              )}
              {myStrategies.map((s) => (
                <button
                  key={s.publicId}
                  type="button"
                  className={`strategy-item${
                    mode === 'browse' && selectedId === s.publicId ? ' is-active' : ''
                  }`}
                  onClick={() => selectStrategy(s.publicId)}
                >
                  <strong>{s.name}</strong>
                  <span className="small muted">
                    {s.status} · {s.assetClass}
                  </span>{' '}
                  <span className={ladderBadge(s.ladderLevel).className}>
                    {ladderBadge(s.ladderLevel).label}
                  </span>
                </button>
              ))}
            </div>
          </aside>

          <section className="panel detail-pane">
            <button
              type="button"
              className="mobile-back"
              onClick={() => {
                if (mode === 'create') {
                  creatingRef.current = false;
                  setMode('browse');
                  setFormError(null);
                  setActionError(null);
                }
                setMobilePane('list');
              }}
            >
              {t('back_to_list')}
            </button>
            {mode === 'create' ? (
              <>
                <div className="panel-head">
                  <div>
                    <h2 className="panel-title">{t('new_strategy')}</h2>
                    <div className="small muted">
                      {lang === 'zh'
                        ? '提交后语法校验 / 方言转译；失败仍会落库为 ERROR。'
                        : 'Syntax check / dialect transpile on submit; failures still persist as ERROR.'}
                    </div>
                  </div>
                </div>
                <form className="tab-panel is-active" onSubmit={(e) => void onCreate(e)}>
                  <div className="form-grid">
                    <div className="field">
                      <label htmlFor="st-name">{t('name_label')}</label>
                      <input
                        id="st-name"
                        className="input"
                        value={form.name}
                        onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                        maxLength={128}
                        required
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="st-asset">{t('asset_class')}</label>
                      <select
                        id="st-asset"
                        className="select"
                        value={form.assetClass}
                        onChange={(e) =>
                          setForm((f) => ({ ...f, assetClass: e.target.value as AssetClass }))
                        }
                      >
                        <option value="CRYPTO">CRYPTO</option>
                        <option value="CN_STOCK">CN_STOCK</option>
                      </select>
                    </div>
                    <div className="field">
                      <label htmlFor="st-dialect">{t('dialect')}</label>
                      <select
                        id="st-dialect"
                        className="select"
                        value={form.dialect}
                        onChange={(e) => {
                          const dialect = e.target.value as StrategyDialect;
                          setForm((f) => ({
                            ...f,
                            dialect,
                            sourceText: sampleSourceForDialect(dialect),
                          }));
                        }}
                      >
                        <option value="PYTHON">PYTHON</option>
                        <option value="PINE_SCRIPT">PINE_SCRIPT（{lang === 'zh' ? '子集转译' : 'subset transpile'}）</option>
                        <option value="PINE_LIKE">PINE_LIKE（{lang === 'zh' ? '同 Pine 子集' : 'Pine subset'}）</option>
                        <option value="AISCRIPT">AISCRIPT（JSON IR）</option>
                      </select>
                    </div>
                  </div>
                  <div style={{ marginTop: 16 }}>
                    <div className="eyebrow">{t('source_code')}</div>
                    <StrategyEditor
                      value={form.sourceText}
                      onChange={(v) => setForm((f) => ({ ...f, sourceText: v }))}
                    />
                  </div>
                  {formError && (
                    <p className="muted" role="alert" style={{ marginTop: 12 }}>
                      {formError}
                    </p>
                  )}
                  <div className="toolbar" style={{ marginTop: 16 }}>
                    <button type="submit" className="btn btn-primary" disabled={pending}>
                      {pending ? (lang === 'zh' ? '提交中…' : 'Submitting…') : t('create')}
                    </button>
                    <button
                      type="button"
                      className="btn"
                      disabled={pending}
                      onClick={() => {
                        creatingRef.current = false;
                        setMode('browse');
                        setFormError(null);
                        void loadList().then((list) => {
                          const id = list[0]?.publicId ?? null;
                          setSelectedId(id);
                          if (id) {
                            navigate(`/strategies?id=${encodeURIComponent(id)}`, {
                              replace: true,
                            });
                          }
                        });
                      }}
                    >
                      {t('cancel')}
                    </button>
                  </div>
                </form>
              </>
            ) : !selectedId ? (
              <div className="tab-panel is-active">
                <p className="muted">{t('pick_strategy_hint')}</p>
              </div>
            ) : (
              <>
                <div className="panel-head">
                  <div>
                    <h2 className="panel-title">{detail?.name ?? selected?.name ?? '…'}</h2>
                    <div className="small muted">
                      {status && <span className={statusBadgeClass(status)}>{status}</span>}{' '}
                      <span
                        className={ladderBadge(detail?.ladderLevel ?? selected?.ladderLevel).className}
                      >
                        {ladderBadge(detail?.ladderLevel ?? selected?.ladderLevel).label}
                      </span>{' '}
                      {detail?.assetClass ?? selected?.assetClass}
                      {detail?.subscriptions && detail.subscriptions.length > 0
                        ? ` · ${detail.subscriptions.length} ${t('subscriptions_count')}`
                        : ''}
                    </div>
                  </div>
                  <div className="toolbar-group">
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={pending || status !== 'ACTIVE'}
                      onClick={() => void onPause()}
                    >
                      {t('pause')}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={pending || (status !== 'PAUSED' && status !== 'ERROR')}
                      onClick={() => void onResume()}
                    >
                      {t('resume')}
                    </button>
      <button
        type="button"
        className="btn btn-sm btn-danger"
        disabled={pending}
        onClick={() => void onDelete()}
      >
        删除
      </button>
                  </div>
                </div>

                <div className="workspace-tabs" role="tablist">
                  {(
                    [
                      ['about', t('tab_about')],
                      ['code', t('tab_code')],
                      ['signals', t('tab_signals')],
                      ['backtest', t('tab_backtest')],
                      ['screening', t('tab_screening')],
                      ['ladder', lang === 'zh' ? '策略阶梯' : 'Ladder'],
                    ] as const
                  ).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      role="tab"
                      className={`workspace-tab${tab === key ? ' is-active' : ''}`}
                      aria-selected={tab === key}
                      onClick={() => {
                        setTab(key);
                        setActionError(null);
                      }}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                {actionError && (
                  <p className="muted" role="alert" style={{ padding: '8px 16px 0' }}>
                    {actionError}
                  </p>
                )}
                {detailError && (
                  <p className="muted" role="alert" style={{ padding: '8px 16px 0' }}>
                    {detailError}
                  </p>
                )}

                {tab === 'about' && (
                  <div className="tab-panel is-active">
                    {loadingDetail && <p className="muted">{t('loading_general')}</p>}
                    {detail && (
                      <div className="grid-2">
                        <div>
                          <div className="eyebrow">{t('strategy_metadata')}</div>
                          <div className="snapshot-list" style={{ marginTop: 12 }}>
                            <div className="snapshot-row">
                              <span>publicId</span>
                              <span className="mono small">{detail.publicId}</span>
                            </div>
                            <div className="snapshot-row">
                              <span>assetClass</span>
                              <span>{detail.assetClass}</span>
                            </div>
                            <div className="snapshot-row">
                              <span>errorCount</span>
                              <span>{detail.errorCount}</span>
                            </div>
                            <div className="snapshot-row">
                              <span>updatedAt</span>
                              <span className="mono small">{detail.updatedAt}</span>
                            </div>
                          </div>
                          {detail.lastError && (
                            <p className="muted" style={{ marginTop: 12 }}>
                              lastError: {detail.lastError}
                            </p>
                          )}

                          <div className="eyebrow" style={{ marginTop: 28 }}>
                            {t('strategy_runtime_mount')}
                          </div>
                          <p className="small muted" style={{ marginTop: 12 }}>
                            {t('strategy_mount_hint')}
                          </p>
                          <p style={{ marginTop: 8 }}>
                            <Link
                              className="btn btn-sm btn-primary"
                              to={`/paper?ac=${encodeURIComponent(detail.assetClass)}&tab=subscriptions`}
                            >
                              {t('mount_in_paper')}
                            </Link>
                          </p>
                          {detail.subscriptions && detail.subscriptions.length > 0 ? (
                            <div className="snapshot-list" style={{ marginTop: 12 }}>
                              {detail.subscriptions.map((sub) => (
                                <div className="snapshot-row" key={sub.publicId}>
                                  <span className="mono small">
                                    {sub.instrumentId} · {sub.interval}
                                  </span>
                                  <span>
                                    {sub.status} · {sub.execution.mode}
                                  </span>
                                </div>
                              ))}
                            </div>
                          ) : null}
                        </div>
                        <div className="panel panel-flat">
                          <div className="panel-head">
                            <h3 className="panel-title">{t('latest_version')}</h3>
                          </div>
                          <div className="panel-body">
                            {detail.latestVersion ? (
                              <div className="snapshot-list">
                                <div className="snapshot-row">
                                  <span>versionNo</span>
                                  <span>{detail.latestVersion.versionNo}</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>dialect</span>
                                  <span>{detail.latestVersion.dialect}</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>transpile</span>
                                  <span>{detail.latestVersion.transpileStatus}</span>
                                </div>
                                {detail.latestVersion.transpileError && (
                                  <div className="snapshot-row">
                                    <span>transpileError</span>
                                    <span className="small">{detail.latestVersion.transpileError}</span>
                                  </div>
                                )}
                              </div>
                            ) : (
                              <p className="muted">{t('no_version_info')}</p>
                            )}
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {tab === 'code' && (
                  <div className="tab-panel is-active">
                    <div className="toolbar" style={{ marginBottom: 12 }}>
                      <button
                        type="button"
                        className="btn btn-sm btn-primary"
                        disabled={pending || !detail}
                        onClick={() => void onSaveSource()}
                      >
                        {pending ? t('saving') : t('save')}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={pending || !detail}
                        onClick={() => startCreate(detail)}
                      >
                        {t('save_as_new')}
                      </button>
                    </div>
                    {saveError && (
                      <p className="muted" role="alert" style={{ marginBottom: 12 }}>
                        {saveError}
                      </p>
                    )}
                    {loadingDetail ? (
                      <p className="muted">{t('loading_general')}</p>
                    ) : (
                      <StrategyEditor
                        value={draftSource || '# 无源码'}
                        onChange={setDraftSource}
                      />
                    )}
                  </div>
                )}

                {tab === 'signals' && (
                  <div className="tab-panel is-active">
                    {loadingSignals && <p className="muted">{lang === 'zh' ? '加载信号…' : 'Loading signals…'}</p>}
                    {!loadingSignals && signals.length === 0 && (
                      <p className="muted">
                        {lang === 'zh' ? (
                          <>
                            暂无信号。请确认策略 ACTIVE、已挂模拟盘订阅，且{' '}
                            <code className="mono">strategy_runner</code> 在跑。{' '}
                            <Link to="/paper">去模拟盘订阅</Link>
                            {' · '}
                            <Link to="/tasks">看任务中心</Link>
                          </>
                        ) : (
                          <>
                            No signals yet. Confirm the strategy is ACTIVE with a paper subscription and{' '}
                            <code className="mono">strategy_runner</code> running.{' '}
                            <Link to="/paper">Go to Paper</Link>
                            {' · '}
                            <Link to="/tasks">Task center</Link>
                          </>
                        )}
                      </p>
                    )}
                    {signals.length > 0 && (
                      <div className="table-wrap">
                        <table className="data-table responsive-cards">
                          <thead>
                            <tr>
                              <th>barTime</th>
                              <th>side</th>
                              <th>strength</th>
                              <th>reason</th>
                            </tr>
                          </thead>
                          <tbody>
                            {signals.map((sig) => (
                              <tr key={`${sig.barTime}-${sig.side}`}>
                                <td className="mono small" data-label="时间">
                                  {sig.barTime}
                                </td>
                                <td data-label="方向">{sig.side}</td>
                                <td className="mono" data-label="强度">
                                  {sig.strength}
                                </td>
                                <td className="small" data-label="原因">
                                  {payloadReason(sig.payload)}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}

                {tab === 'backtest' && (
                  <>
                    {loadingDetail && (
                      <div className="tab-panel is-active">
                        <p className="muted">{t('loading_general')}</p>
                      </div>
                    )}
                    {!loadingDetail && detail && <BacktestPanel strategy={detail} />}
                    {!loadingDetail && !detail && (
                      <div className="tab-panel is-active">
                        <p className="muted">{lang === 'zh' ? '无法加载策略详情' : 'Failed to load strategy detail'}</p>
                      </div>
                    )}
                  </>
                )}

                {tab === 'screening' && <ScreeningPanel onPick={onPickInstrument} />}

                {tab === 'ladder' && (
                  <div className="tab-panel is-active">
                    {loadingLadder && <p className="muted">{t('loading_general')}</p>}
                    {!loadingLadder && !ladder && (
                      <p className="muted">{lang === 'zh' ? '暂无阶梯数据' : 'No ladder data'}</p>
                    )}
                    {!loadingLadder && ladder && (
                      <>
                        <div className="grid-2">
                          <div className="panel panel-flat">
                            <div className="panel-head">
                              <h3 className="panel-title">{lang === 'zh' ? '当前等级与限额' : 'Level and limits'}</h3>
                            </div>
                            <div className="panel-body">
                              <div className="snapshot-list">
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '等级' : 'Level'}</span>
                                  <span>
                                    <span className={ladderBadge(ladder.level).className}>
                                      {ladderBadge(ladder.level).label}
                                    </span>
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '进入时间' : 'Entered at'}</span>
                                  <span className="mono small">{ladder.enteredAt}</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '单笔名义上限' : 'Notional per order'}</span>
                                  <span>
                                    {ladder.limits.orderNotionalPct != null
                                      ? `≤ ${ladder.limits.orderNotionalPct}% ${lang === 'zh' ? '权益' : 'equity'}`
                                      : '—'}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '每日笔数' : 'Orders per day'}</span>
                                  <span>
                                    {ladder.limits.ordersPerDay != null
                                      ? `≤ ${ladder.limits.ordersPerDay} ${lang === 'zh' ? '笔' : ''}`
                                      : '—'}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '单策略敞口' : 'Strategy exposure'}</span>
                                  <span>
                                    {ladder.limits.exposurePct != null
                                      ? `≤ ${ladder.limits.exposurePct}% ${lang === 'zh' ? '权益' : 'equity'}`
                                      : lang === 'zh' ? '按账户风险等级' : 'By account risk tier'}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '日亏损上限' : 'Daily loss cap'}</span>
                                  <span>
                                    {ladder.limits.dailyLossPct != null
                                      ? `≤ ${ladder.limits.dailyLossPct}% ${lang === 'zh' ? '权益' : 'equity'}`
                                      : '—'}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '实盘评估 / 被拦' : 'Attempts / blocked'}</span>
                                  <span>
                                    {ladder.attempts} / {ladder.blocks}
                                  </span>
                                </div>
                                {ladder.note && (
                                  <div className="snapshot-row">
                                    <span>{lang === 'zh' ? '最近迁移原因' : 'Last transition'}</span>
                                    <span className="small">{ladder.note}</span>
                                  </div>
                                )}
                              </div>
                              {(ladder.level === 'L0' || ladder.level === 'HALTED') && (
                                <div style={{ marginTop: 12 }}>
                                  <button
                                    type="button"
                                    className="btn btn-primary"
                                    onClick={() => {
                                      setLadderAck(false);
                                      setLadderConfirmOpen(true);
                                    }}
                                  >
                                    {lang === 'zh' ? '确认风险，进入 L1' : 'Acknowledge risk and enter L1'}
                                  </button>
                                </div>
                              )}
                            </div>
                          </div>
                          <div className="panel panel-flat">
                            <div className="panel-head">
                              <h3 className="panel-title">
                                {ladder.level === 'L1' && (lang === 'zh' ? '距 L2 试运行' : 'Towards L2')}
                                {ladder.level === 'L2' && (lang === 'zh' ? '距 L3 生产' : 'Towards L3')}
                                {ladder.level === 'L3' && (lang === 'zh' ? '已是最高等级' : 'Top level reached')}
                                {(ladder.level === 'L0' || ladder.level === 'HALTED')
                                  && (lang === 'zh' ? '进入 L1 后的晋级目标' : 'Promotion targets after entering L1')}
                              </h3>
                            </div>
                            <div className="panel-body">
                              <div className="snapshot-list">
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '实盘平仓笔数' : 'Closed trades'}</span>
                                  <span>
                                    {ladder.progress.closedTrades}
                                    {ladder.progress.requiredTrades != null
                                      ? ` / ${ladder.progress.requiredTrades}`
                                      : ''}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '阶段天数' : 'Stage days'}</span>
                                  <span>
                                    {ladder.progress.stageDays}
                                    {ladder.progress.requiredDays != null
                                      ? ` / ${ladder.progress.requiredDays}`
                                      : ''}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '平均收益' : 'Mean return'}</span>
                                  <span>{ladder.progress.meanReturnPct}%</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>t {lang === 'zh' ? '值' : 'stat'}</span>
                                  <span>{ladder.progress.tStat}</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '年化夏普' : 'Annualized Sharpe'}</span>
                                  <span>{ladder.progress.sharpe}</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '最大回撤' : 'Max drawdown'}</span>
                                  <span>
                                    {ladder.progress.drawdownPct != null
                                      ? `${ladder.progress.drawdownPct}%`
                                      : '—'}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '风控拒绝率' : 'Rejection rate'}</span>
                                  <span>{ladder.progress.rejectionRate}%</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '当前连亏' : 'Consecutive losses'}</span>
                                  <span>{ladder.progress.consecutiveLosses}</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{lang === 'zh' ? '今日已实现盈亏' : 'Today realized PnL'}</span>
                                  <span>{ladder.progress.todayRealizedPnl}</span>
                                </div>
                              </div>
                              {ladder.progress.unmet.length > 0 && (
                                <div style={{ marginTop: 12 }}>
                                  <div className="eyebrow">{lang === 'zh' ? '未满足项' : 'Unmet conditions'}</div>
                                  <ul className="small muted" style={{ marginTop: 8, paddingLeft: 20 }}>
                                    {ladder.progress.unmet.map((u) => (
                                      <li key={u}>{u}</li>
                                    ))}
                                  </ul>
                                </div>
                              )}
                              {ladder.progress.promotable && (
                                <p className="small" style={{ marginTop: 12 }}>
                                  {lang === 'zh'
                                    ? '已满足全部自动晋级条件，等待定时评估晋升。'
                                    : 'All promotion conditions met; awaiting scheduled evaluation.'}
                                </p>
                              )}
                            </div>
                          </div>
                        </div>
                        <div className="eyebrow" style={{ marginTop: 24 }}>
                          {lang === 'zh' ? '最近迁移事件' : 'Recent ladder events'}
                        </div>
                        {ladder.events.length === 0 ? (
                          <p className="small muted" style={{ marginTop: 8 }}>
                            {lang === 'zh' ? '暂无迁移记录' : 'No transitions yet'}
                          </p>
                        ) : (
                          <div className="table-wrap" style={{ marginTop: 8 }}>
                            <table className="data-table responsive-cards">
                              <thead>
                                <tr>
                                  <th>{lang === 'zh' ? '时间' : 'Time'}</th>
                                  <th>{lang === 'zh' ? '迁移' : 'Transition'}</th>
                                  <th>{lang === 'zh' ? '原因' : 'Reason'}</th>
                                </tr>
                              </thead>
                              <tbody>
                                {ladder.events.map((ev, idx) => (
                                  <tr key={`${ev.createdAt}-${idx}`}>
                                    <td className="mono small" data-label="时间">{ev.createdAt}</td>
                                    <td data-label="迁移">
                                      {ev.fromLevel} → {ev.toLevel}
                                    </td>
                                    <td className="small" data-label="原因">{ev.reason}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}
                      </>
                    )}
                  </div>
                )}
              </>
            )}
          </section>
        </div>
      </div>

      {ladderConfirmOpen && (
        <div className="modal-backdrop is-open" role="presentation">
          <div className="modal" role="dialog" aria-modal="true">
            <div className="eyebrow">{lang === 'zh' ? '策略阶梯' : 'Strategy ladder'}</div>
            <h2>{lang === 'zh' ? '确认风险，进入 L1' : 'Acknowledge risk and enter L1'}</h2>
            <p className="muted small">
              {lang === 'zh'
                ? '进入 L1 后实盘下单将受限额约束——单笔名义 ≤ 1% 权益、每日 ≤ 3 笔、单策略敞口 ≤ 1% 权益、日亏损 ≤ 1%；连亏 3 笔或日亏超限会自动降级；连续两次降级将暂停实盘。'
                : 'In L1, live orders are limited to notional ≤ 1% equity, ≤ 3 orders/day, strategy exposure ≤ 1% equity and daily loss ≤ 1%. Three consecutive losses or a daily-loss breach triggers automatic demotion; two demotions in a row suspend live trading.'}
            </p>
            <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', marginTop: 12 }}>
              <input
                type="checkbox"
                checked={ladderAck}
                onChange={(e) => setLadderAck(e.target.checked)}
              />
              <span className="small">
                {lang === 'zh' ? '我已了解上述限额与自动降级规则' : 'I understand the limits and demotion rules'}
              </span>
            </label>
            <div className="modal-actions">
              <button
                className="btn"
                type="button"
                onClick={() => {
                  setLadderConfirmOpen(false);
                  setLadderAck(false);
                }}
              >
                {t('cancel')}
              </button>
              <button
                className="btn btn-primary"
                type="button"
                disabled={!ladderAck || ladderConfirming}
                onClick={() => void onConfirmLadder()}
              >
                {ladderConfirming ? (lang === 'zh' ? '提交中…' : 'Confirming…') : t('confirm')}
              </button>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
