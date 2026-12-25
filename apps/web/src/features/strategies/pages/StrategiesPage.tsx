import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import { AppShell } from '../../shell/AppShell';
import { useI18n } from '../../../shared/i18n';
import type { UiLang } from '../../../shared/i18n';
import {
  ASSET_CLASS_LABELS,
  ASSET_CLASS_OPTION_LABELS,
  DIALECT_LABELS,
  enumLabel,
  formatLocaleDateTime,
  LADDER_LEVEL_LABELS,
  SIDE_LABELS,
  STRATEGY_STATUS_LABELS,
} from '../../../shared/enumLabels';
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
import { StrategyExecutionPanel } from '../components/StrategyExecutionPanel';
import { BacktestPanel } from '../components/BacktestPanel';
import { ScreeningPanel } from '../components/ScreeningPanel';
import { PlatformStrategyDetails } from '../components/PlatformStrategyDetails';
import { StrategyEditor } from '../components/StrategyEditor';
import {
  isPrimaryPlatformStrategy,
  orderPlatformStrategies,
  pickPlatformStrategy,
} from '../platformStrategySelection';
import {
  DEFAULT_STRATEGY_TEMPLATE,
  PLATFORM_TREND_TEMPLATE,
  SAMPLE_ON_BAR_SOURCE,
  sampleSourceForDialect,
  strategyTemplateSource,
  type StrategyTemplateId,
} from '../sampleSource';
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

const WORKSPACE_TABS: readonly WorkspaceTab[] = [
  'about',
  'code',
  'signals',
  'backtest',
  'screening',
  'ladder',
];

/** URL 的 tab 参数（交易页「回测该交易」会带 tab=backtest 跳过来）；非法值回退 about。 */
function readWorkspaceTab(raw: string | null): WorkspaceTab {
  return raw !== null && (WORKSPACE_TABS as readonly string[]).includes(raw)
    ? (raw as WorkspaceTab)
    : 'about';
}

function statusBadgeClass(status: StrategyStatus): string {
  if (status === 'ACTIVE') return 'badge badge-success';
  if (status === 'PAUSED') return 'badge badge-warn';
  if (status === 'ERROR') return 'badge badge-danger';
  return 'badge';
}

/**
 * 阶梯徽标文案与配色（需求 §6.2）：L0 纸面 / L1 孵化 / L2 试运行 / L3 生产 / 已暂停。
 * 文案与后端 LadderLevel.label() 口径一致，走 shared/enumLabels 双语表。
 */
function ladderBadge(
  level: LadderLevel | string | null | undefined,
  lang: UiLang,
): { label: string; className: string } {
  const text = level ?? 'L0';
  if (text === 'L3') return { label: enumLabel(LADDER_LEVEL_LABELS, text, lang), className: 'badge badge-success' };
  if (text === 'HALTED') return { label: enumLabel(LADDER_LEVEL_LABELS, text, lang), className: 'badge badge-danger' };
  if (text === 'L1' || text === 'L2') return { label: enumLabel(LADDER_LEVEL_LABELS, text, lang), className: 'badge badge-warn' };
  return { label: enumLabel(LADDER_LEVEL_LABELS, 'L0', lang), className: 'badge' };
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
  /** 当前选中的平台策略；null 时默认选 V1（非实验）策略，V2 仅作为新增入口。 */
  const [selectedPlatformId, setSelectedPlatformId] = useState<string | null>(null);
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
      // 回退顺序（验收 D）：先按平台内置 builtinKey 精确匹配；再在平台产物里按名称匹配，
      // 且名称命中必须是唯一候选；最后才允许用户手动导入的同名副本，同样要求唯一，避免误选副本。
      const platformByName = artifacts.filter(
        (a) => a.isPlatform && a.name.includes('超级趋势'),
      );
      const anyByName = artifacts.filter((a) => a.name.includes('超级趋势'));
      const artifact =
        artifacts.find((a) => a.isPlatform && a.builtinKey === SUPERTREND_BUILTIN_KEY) ??
        (platformByName.length === 1 ? platformByName[0] : undefined) ??
        (anyByName.length === 1 ? anyByName[0] : undefined);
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
        text: err instanceof ApiError ? apiErrorText(err, lang) : t('platform_artifact_load_failed'),
      });
    } finally {
      setPlatformBusy(null);
    }
  }

  const [items, setItems] = useState<StrategySummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(queryId);
  const [detail, setDetail] = useState<StrategyDetail | null>(null);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [tab, setTab] = useState<WorkspaceTab>(() => readWorkspaceTab(searchParams.get('tab')));
  const [mode, setMode] = useState<Mode>('browse');
  const creatingRef = useRef(false);
  const [form, setForm] = useState<CreateStrategyBody>(emptyCreateForm);
  const [templateId, setTemplateId] = useState<StrategyTemplateId>(DEFAULT_STRATEGY_TEMPLATE);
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
      setListError(err instanceof ApiError ? apiErrorText(err, lang) : '加载策略列表失败');
      return [] as StrategySummary[];
    } finally {
      setLoadingList(false);
    }
  }, [lang]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const list = await loadList();
      if (cancelled || creatingRef.current) return;
      const next =
        queryId && list.some((s) => s.publicId === queryId)
          ? queryId
          : list.find((s) => !s.isPlatform)?.publicId ?? null;
      setSelectedId(next);
    })();
    return () => {
      cancelled = true;
    };
  }, [queryId, loadList]);

  /** 平台策略（后端平台库 seed）与「我的」策略分流；平台条目在平台区只读展示。
   * V1 保持原顺序在前，实验版本（V2）追加在后，避免新增实验策略顶掉 V1 默认展示。 */
  const platformItems = useMemo(
    () => orderPlatformStrategies(items.filter((s) => s.isPlatform === true)),
    [items],
  );
  const primaryPlatformItems = useMemo(
    () => platformItems.filter(isPrimaryPlatformStrategy),
    [platformItems],
  );
  const secondaryPlatformItems = useMemo(
    () => platformItems.filter((item) => !isPrimaryPlatformStrategy(item)),
    [platformItems],
  );
  const myStrategies = items.filter((s) => s.isPlatform !== true);
  const platformItem = useMemo(
    () => pickPlatformStrategy(platformItems, selectedPlatformId),
    [platformItems, selectedPlatformId],
  );
  const [platformMoreOpen, setPlatformMoreOpen] = useState(false);
  const [platformDetailsOpen, setPlatformDetailsOpen] = useState(false);

  // 平台策略详情：参数元数据（detail.params）与只读源码（latestVersion.sourceText）都来自后端
  const platformPublicId = platformItem?.publicId ?? null;
  useEffect(() => {
    let cancelled = false;
    if (!platformPublicId) {
      setPlatformDetail(null);
      return;
    }
    setPlatformDetail((prev) => (prev?.publicId === platformPublicId ? prev : null));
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
          else setDetailError(apiErrorText(err, lang));
        } else setDetailError('加载策略详情失败');
      })
      .finally(() => {
        if (!cancelled) setLoadingDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, mode, lang]);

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
        if (err instanceof ApiError) setActionError(apiErrorText(err, lang));
        else setActionError('加载信号失败');
      })
      .finally(() => {
        if (!cancelled) setLoadingSignals(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, tab, mode, lang]);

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
        if (err instanceof ApiError) setActionError(apiErrorText(err, lang));
        else setActionError('加载策略阶梯失败');
      })
      .finally(() => {
        if (!cancelled) setLoadingLadder(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, tab, mode, lang]);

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
    setTemplateId(DEFAULT_STRATEGY_TEMPLATE);
    setForm({
      ...emptyCreateForm(),
      // 复制后缀按语言：zh「xxx副本」、en「xxx-copy」
      name: from ? `${from.name}${t('name_copy_suffix')}` : '',
      assetClass: from?.assetClass ?? 'CRYPTO',
      dialect: (from?.latestVersion?.dialect as StrategyDialect) || 'PYTHON',
      sourceText: from?.isPlatform
        ? (from?.latestVersion?.sourceText && /def\s+on_bar\s*\(/.test(from.latestVersion.sourceText)
            ? from.latestVersion.sourceText
            : PLATFORM_TREND_TEMPLATE)
        : from?.latestVersion?.sourceText ?? SAMPLE_ON_BAR_SOURCE,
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
            t('create_error_fallback'),
        );
      }
    } catch (err) {
      if (err instanceof ApiError) setFormError(apiErrorText(err, lang));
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
      if (err instanceof ApiError) setActionError(apiErrorText(err, lang));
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
      if (err instanceof ApiError) setActionError(apiErrorText(err, lang));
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
      if (err instanceof ApiError) setActionError(apiErrorText(err, lang));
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
      if (err instanceof ApiError) setActionError(apiErrorText(err, lang));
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
            t('save_error_fallback'),
        );
      }
    } catch (err) {
      if (err instanceof ApiError) setSaveError(apiErrorText(err, lang));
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
                {platformDetail?.publicId === platformPublicId
                  ? formatPlatformDisplayName(platformDetail, lang)
                  : platformItem
                    ? formatPlatformDisplayName(platformItem, lang)
                    : lang === 'zh'
                      ? '超级趋势特殊形态策略'
                      : 'SuperTrend Special Patterns'}
              </h2>
            </div>
            <span className="badge badge-platform">{t('platform_label')}</span>
            {platformItem ? (
              <div className="platform-strategy-actions">
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  data-testid="platform-strategy-copy-header"
                  disabled={!platformDetail || platformDetail.publicId !== platformPublicId}
                  onClick={() => startCreate(platformDetail)}
                >
                  {t('copy_and_bind_account')}
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  aria-expanded={platformDetailsOpen}
                  data-testid="platform-details-toggle"
                  onClick={() => setPlatformDetailsOpen((open) => !open)}
                >
                  {platformDetailsOpen ? t('platform_details_hide') : t('platform_details_show')}
                </button>
              </div>
            ) : null}
          </div>
          {platformItems.length === 0 ? (
            !loadingList ? (
              <p className="muted small" style={{ margin: '0 16px 12px' }}>
                {t('platform_strategies_not_ready')}
              </p>
            ) : null
          ) : (
            <>
              <div
                role="group"
                aria-label={lang === 'zh' ? '选择平台策略' : 'Select platform strategy'}
                data-testid="platform-strategy-switcher"
                style={{ display: 'flex', flexWrap: 'wrap', gap: 6, padding: '0 16px 10px' }}
              >
                {primaryPlatformItems.map((item) => {
                  const active = item.publicId === platformPublicId;
                  const optionKey = item.builtinKey || item.publicId;
                  return (
                    <button
                      key={item.publicId}
                      type="button"
                      className={`btn btn-sm${active ? ' btn-primary' : ' btn-ghost'}`}
                      aria-pressed={active}
                      data-testid={`platform-strategy-select-${optionKey}`}
                      onClick={() => setSelectedPlatformId(item.publicId)}
                    >
                      {formatPlatformDisplayName(item, lang)}
                    </button>
                  );
                })}
              </div>
              {secondaryPlatformItems.length > 0 ? (
                <details
                  className="platform-secondary"
                  open={platformMoreOpen}
                  onToggle={(event) => setPlatformMoreOpen(event.currentTarget.open)}
                >
                  <summary>
                    {t('platform_more_title')} · {secondaryPlatformItems.length}
                  </summary>
                  <div
                    role="group"
                    aria-label={t('platform_more_title')}
                    data-testid="platform-strategy-secondary-switcher"
                    style={{ display: 'flex', flexWrap: 'wrap', gap: 6, paddingTop: 8 }}
                  >
                    {secondaryPlatformItems.map((item) => {
                      const active = item.publicId === platformPublicId;
                      const optionKey = item.builtinKey || item.publicId;
                      return (
                        <button
                          key={item.publicId}
                          type="button"
                          className={`btn btn-sm${active ? ' btn-primary' : ' btn-ghost'}`}
                          aria-pressed={active}
                          data-testid={`platform-strategy-select-${optionKey}`}
                          onClick={() => setSelectedPlatformId(item.publicId)}
                        >
                          {formatPlatformDisplayName(item, lang)}
                        </button>
                      );
                    })}
                  </div>
                </details>
              ) : null}
              {platformDetailsOpen ? (
                <>
                  {platformItem ? (
                    <PlatformStrategyDetails
                      summary={platformItem}
                      detail={platformDetail?.publicId === platformPublicId ? platformDetail : null}
                      loading={platformLoading}
                    />
                  ) : null}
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
                          name={t('strategy_params_title')}
                          params={platformDetail?.params ?? []}
                          values={platformValues}
                          onChange={() => {
                            /* 平台策略只读：概览参数仅预览，不回写 */
                          }}
                          testIdPrefix="platform-strategy-param"
                          note={t('source_readonly_hint')}
                          headerExtra={
                            <button
                              type="button"
                              className="btn btn-sm btn-ghost"
                              data-testid="platform-strategy-copy"
                              disabled={!platformDetail}
                              onClick={() => startCreate(platformDetail)}
                            >
                              {t('copy_and_bind_account')}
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
                          {t('copy_and_bind_account')}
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
              ) : (
                <p className="small muted platform-collapsed-hint">
                  {t('platform_details_collapsed_hint')}
                </p>
              )}
            </>
          )}
        </section>

        <div className={`strategy-layout ${mobilePane === 'detail' ? 'mobile-detail' : 'mobile-list'}`}>
          <aside className="panel panel-flat master-pane">
            <div className="panel-head">
              <h2 className="panel-title">{t('strategy_list')}</h2>
              <span className="badge">{loadingList ? '…' : `${myStrategies.length} ${t('count_unit')}`}</span>
            </div>
            <div className="strategy-list">
              {!loadingList && myStrategies.length === 0 && (
                <p className="small muted" style={{ padding: 12 }}>
                  {t('strategies_empty')}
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
                    {enumLabel(STRATEGY_STATUS_LABELS, s.status, lang)} ·{' '}
                    {enumLabel(ASSET_CLASS_LABELS, s.assetClass, lang)}
                  </span>{' '}
                  <span className={ladderBadge(s.ladderLevel, lang).className}>
                    {ladderBadge(s.ladderLevel, lang).label}
                  </span>{' '}
                  {s.strategyRole ? (
                    <span className="badge" title={s.strategyGroup ?? undefined}>
                      {s.strategyRole}
                    </span>
                  ) : null}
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
                    <div className="small muted">{t('strategies_create_hint')}</div>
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
                        <option value="CRYPTO">{enumLabel(ASSET_CLASS_OPTION_LABELS, 'CRYPTO', lang)}</option>
                        <option value="CN_STOCK">{enumLabel(ASSET_CLASS_OPTION_LABELS, 'CN_STOCK', lang)}</option>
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
                          setTemplateId(DEFAULT_STRATEGY_TEMPLATE);
                          setForm((f) => ({
                            ...f,
                            dialect,
                            sourceText: sampleSourceForDialect(dialect),
                          }));
                        }}
                      >
                        <option value="PYTHON">{enumLabel(DIALECT_LABELS, 'PYTHON', lang)}</option>
                        <option value="PINE_SCRIPT">{enumLabel(DIALECT_LABELS, 'PINE_SCRIPT', lang)}</option>
                        <option value="PINE_LIKE">{enumLabel(DIALECT_LABELS, 'PINE_LIKE', lang)}</option>
                        <option value="AISCRIPT">{enumLabel(DIALECT_LABELS, 'AISCRIPT', lang)}</option>
                      </select>
                    </div>
                    {form.dialect === 'PYTHON' && (
                      <div className="field">
                        <label htmlFor="st-template">{t('strategy_template_label')}</label>
                        <select
                          id="st-template"
                          className="select"
                          value={templateId}
                          onChange={(e) => {
                            const template = e.target.value as StrategyTemplateId;
                            setTemplateId(template);
                            setForm((f) => ({
                              ...f,
                              sourceText: strategyTemplateSource(f.dialect, template),
                            }));
                          }}
                        >
                          <option value="default">{t('strategy_template_default')}</option>
                          <option value="macd_cross">{t('strategy_template_macd_cross')}</option>
                        </select>
                        <div className="small muted" style={{ marginTop: 6 }}>
                          {t('strategy_template_hint')}
                        </div>
                      </div>
                    )}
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
                      {pending ? t('submitting') : t('create')}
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
                          const id = list.find((s) => !s.isPlatform)?.publicId ?? null;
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
                      {status && (
                        <span className={statusBadgeClass(status)}>
                          {enumLabel(STRATEGY_STATUS_LABELS, status, lang)}
                        </span>
                      )}{' '}
                      <span
                        className={ladderBadge(detail?.ladderLevel ?? selected?.ladderLevel, lang).className}
                      >
                        {ladderBadge(detail?.ladderLevel ?? selected?.ladderLevel, lang).label}
                      </span>{' '}
                      {(detail?.strategyRole ?? selected?.strategyRole) ? (
                        <span
                          className="badge"
                          title={(detail?.strategyGroup ?? selected?.strategyGroup) ?? undefined}
                        >
                          {detail?.strategyRole ?? selected?.strategyRole}
                          {detail?.timeframeRole ?? selected?.timeframeRole
                            ? ` · ${detail?.timeframeRole ?? selected?.timeframeRole}`
                            : ''}
                        </span>
                      ) : null}{' '}
                      {enumLabel(ASSET_CLASS_LABELS, detail?.assetClass ?? selected?.assetClass, lang)}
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
                      {t('delete')}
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
                      ['ladder', t('ladder_tab')],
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
                      <div className="strategy-about">
                        <aside className="strategy-side">
                          <section className="side-card">
                            <header className="side-card-head">
                              <span className="eyebrow">{t('strategy_metadata')}</span>
                            </header>
                            <dl className="side-meta">
                              <div>
                                <dt>{t('meta_public_id')}</dt>
                                <dd className="mono">{detail.publicId}</dd>
                              </div>
                              <div>
                                <dt>{t('asset_class')}</dt>
                                <dd>{enumLabel(ASSET_CLASS_LABELS, detail.assetClass, lang)}</dd>
                              </div>
                              <div>
                                <dt>{t('dialect')}</dt>
                                <dd>{detail.latestVersion ? enumLabel(DIALECT_LABELS, detail.latestVersion.dialect, lang) : '—'}</dd>
                              </div>
                              <div>
                                <dt>{t('ver_version_no')}</dt>
                                <dd>{detail.latestVersion?.versionNo ?? '—'}</dd>
                              </div>
                              <div>
                                <dt>{t('meta_error_count')}</dt>
                                <dd className={detail.errorCount > 0 ? 'is-down' : ''}>{detail.errorCount}</dd>
                              </div>
                              <div>
                                <dt>{t('meta_updated_at')}</dt>
                                <dd className="mono">{formatLocaleDateTime(detail.updatedAt, lang)}</dd>
                              </div>
                            </dl>
                            {detail.lastError && (
                              <div className="strategy-error" role="alert">
                                <strong>{t('meta_last_error')}</strong>
                                <span>{detail.lastError}</span>
                                <em>{detail.latestVersion && detail.latestVersion.dialect === 'PYTHON'
                                  ? '当前语言：Python。策略运行器要求脚本定义 on_bar(ctx)；图表脚本（init/step）不能直接作为策略运行。'
                                  : '检查脚本入口与语言设置。'}</em>
                              </div>
                            )}
                          </section>
                        </aside>

                        <div className="strategy-main">
                          <StrategyExecutionPanel
                            assetClass={detail.assetClass}
                            subscriptions={detail.subscriptions ?? []}
                            onSaved={() => {
                              fetchStrategy(detail.publicId)
                                .then((d) => setDetail(d))
                                .catch(() => undefined);
                            }}
                          />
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
                    {loadingSignals && <p className="muted">{t('loading_signals')}</p>}
                    {!loadingSignals && signals.length === 0 && (
                      <p className="muted">
                        {t('signals_empty_head')}{' '}
                        <code className="mono">strategy_runner</code>{' '}
                        {t('signals_empty_tail')}{' '}
                        <Link to="/paper">{t('goto_paper')}</Link>
                        {' · '}
                        <Link to="/tasks">{t('goto_tasks')}</Link>
                      </p>
                    )}
                    {signals.length > 0 && (
                      <div className="table-wrap">
                        <table className="data-table responsive-cards">
                          <thead>
                            <tr>
                              <th>{t('sig_col_time')}</th>
                              <th>{t('sig_col_side')}</th>
                              <th>{t('sig_col_strength')}</th>
                              <th>{t('sig_col_reason')}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {signals.map((sig) => (
                              <tr key={`${sig.barTime}-${sig.side}`}>
                                <td className="mono small" data-label="时间">
                                  {formatLocaleDateTime(sig.barTime, lang)}
                                </td>
                                <td data-label="方向">{enumLabel(SIDE_LABELS, sig.side, lang)}</td>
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
                        <p className="muted">{t('strategy_detail_load_failed')}</p>
                      </div>
                    )}
                  </>
                )}

                {tab === 'screening' && <ScreeningPanel onPick={onPickInstrument} />}

                {tab === 'ladder' && (
                  <div className="tab-panel is-active">
                    {loadingLadder && <p className="muted">{t('loading_general')}</p>}
                    {!loadingLadder && !ladder && (
                      <p className="muted">{t('ladder_empty')}</p>
                    )}
                    {!loadingLadder && ladder && (
                      <>
                        <div className="grid-2">
                          <div className="panel panel-flat">
                            <div className="panel-head">
                              <h3 className="panel-title">{t('ladder_level_limits')}</h3>
                            </div>
                            <div className="panel-body">
                              <div className="snapshot-list">
                                <div className="snapshot-row">
                                  <span>{t('ladder_level')}</span>
                                  <span>
                                    <span className={ladderBadge(ladder.level, lang).className}>
                                      {ladderBadge(ladder.level, lang).label}
                                    </span>
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_entered_at')}</span>
                                  <span className="mono small">{formatLocaleDateTime(ladder.enteredAt, lang)}</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_notional_cap')}</span>
                                  <span>
                                    {ladder.limits.orderNotionalPct != null
                                      ? `≤ ${ladder.limits.orderNotionalPct}% ${t('equity_unit')}`
                                      : '—'}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_orders_per_day')}</span>
                                  <span>
                                    {ladder.limits.ordersPerDay != null
                                      ? `≤ ${ladder.limits.ordersPerDay} ${t('unit_orders')}`
                                      : '—'}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_exposure')}</span>
                                  <span>
                                    {ladder.limits.exposurePct != null
                                      ? `≤ ${ladder.limits.exposurePct}% ${t('equity_unit')}`
                                      : t('ladder_by_risk_tier')}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_daily_loss_cap')}</span>
                                  <span>
                                    {ladder.limits.dailyLossPct != null
                                      ? `≤ ${ladder.limits.dailyLossPct}% ${t('equity_unit')}`
                                      : '—'}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_attempts_blocked')}</span>
                                  <span>
                                    {ladder.attempts} / {ladder.blocks}
                                  </span>
                                </div>
                                {ladder.note && (
                                  <div className="snapshot-row">
                                    <span>{t('ladder_last_transition')}</span>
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
                                    {t('ladder_confirm_enter_l1')}
                                  </button>
                                </div>
                              )}
                            </div>
                          </div>
                          <div className="panel panel-flat">
                            <div className="panel-head">
                              <h3 className="panel-title">
                                {ladder.level === 'L1' && t('ladder_towards_l2')}
                                {ladder.level === 'L2' && t('ladder_towards_l3')}
                                {ladder.level === 'L3' && t('ladder_top_level')}
                                {(ladder.level === 'L0' || ladder.level === 'HALTED')
                                  && t('ladder_promotion_targets')}
                              </h3>
                            </div>
                            <div className="panel-body">
                              <div className="snapshot-list">
                                <div className="snapshot-row">
                                  <span>{t('ladder_closed_trades')}</span>
                                  <span>
                                    {ladder.progress.closedTrades}
                                    {ladder.progress.requiredTrades != null
                                      ? ` / ${ladder.progress.requiredTrades}`
                                      : ''}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_stage_days')}</span>
                                  <span>
                                    {ladder.progress.stageDays}
                                    {ladder.progress.requiredDays != null
                                      ? ` / ${ladder.progress.requiredDays}`
                                      : ''}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_mean_return')}</span>
                                  <span>{ladder.progress.meanReturnPct}%</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_t_stat')}</span>
                                  <span>{ladder.progress.tStat}</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_sharpe')}</span>
                                  <span>{ladder.progress.sharpe}</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_max_drawdown')}</span>
                                  <span>
                                    {ladder.progress.drawdownPct != null
                                      ? `${ladder.progress.drawdownPct}%`
                                      : '—'}
                                  </span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_rejection_rate')}</span>
                                  <span>{ladder.progress.rejectionRate}%</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_consecutive_losses')}</span>
                                  <span>{ladder.progress.consecutiveLosses}</span>
                                </div>
                                <div className="snapshot-row">
                                  <span>{t('ladder_today_pnl')}</span>
                                  <span>{ladder.progress.todayRealizedPnl}</span>
                                </div>
                              </div>
                              {ladder.progress.unmet.length > 0 && (
                                <div style={{ marginTop: 12 }}>
                                  <div className="eyebrow">{t('ladder_unmet')}</div>
                                  <ul className="small muted" style={{ marginTop: 8, paddingLeft: 20 }}>
                                    {ladder.progress.unmet.map((u) => (
                                      <li key={u}>{u}</li>
                                    ))}
                                  </ul>
                                </div>
                              )}
                              {ladder.progress.promotable && (
                                <p className="small" style={{ marginTop: 12 }}>
                                  {t('ladder_promotable_hint')}
                                </p>
                              )}
                            </div>
                          </div>
                        </div>
                        <div className="eyebrow" style={{ marginTop: 24 }}>
                          {t('ladder_events')}
                        </div>
                        {ladder.events.length === 0 ? (
                          <p className="small muted" style={{ marginTop: 8 }}>
                            {t('ladder_no_events')}
                          </p>
                        ) : (
                          <div className="table-wrap" style={{ marginTop: 8 }}>
                            <table className="data-table responsive-cards">
                              <thead>
                                <tr>
                                  <th>{t('col_time')}</th>
                                  <th>{t('col_transition')}</th>
                                  <th>{t('col_reason')}</th>
                                </tr>
                              </thead>
                              <tbody>
                                {ladder.events.map((ev, idx) => (
                                  <tr key={`${ev.createdAt}-${idx}`}>
                                    <td className="mono small" data-label="时间">
                                      {formatLocaleDateTime(ev.createdAt, lang)}
                                    </td>
                                    <td data-label="迁移">
                                      {enumLabel(LADDER_LEVEL_LABELS, ev.fromLevel, lang)} →{' '}
                                      {enumLabel(LADDER_LEVEL_LABELS, ev.toLevel, lang)}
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
            <div className="eyebrow">{t('ladder_title')}</div>
            <h2>{t('ladder_confirm_enter_l1')}</h2>
            <p className="muted small">{t('ladder_modal_body')}</p>
            <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', marginTop: 12 }}>
              <input
                type="checkbox"
                checked={ladderAck}
                onChange={(e) => setLadderAck(e.target.checked)}
              />
              <span className="small">{t('ladder_ack_label')}</span>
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
                {ladderConfirming ? t('confirming') : t('confirm')}
              </button>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
