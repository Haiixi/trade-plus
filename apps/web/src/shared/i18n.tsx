import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';

/**
 * 全局中英切换（需求 #7）：
 * - `LanguageProvider` 持有 `lang: 'zh' | 'en'`，读写 `localStorage('tradepulse.lang')`
 *   （与 `paramDisplay.uiLanguage` 同键，双方互认）；
 * - 切换时更新 `document.documentElement.lang` 并触发全局重渲染；
 * - `useI18n()` 返回 `{ lang, setLang, toggleLang, t, tr }`，`t` 查双语词典，`tr` 直接取双语对。
 */

export type UiLang = 'zh' | 'en';

export type Bilingual = { zh: string; en: string };

export const LANG_STORAGE_KEY = 'tradepulse.lang';

export function readStoredLang(): UiLang {
  if (typeof localStorage === 'undefined') return 'zh';
  return localStorage.getItem(LANG_STORAGE_KEY) === 'en' ? 'en' : 'zh';
}

export function writeStoredLang(lang: UiLang): void {
  if (typeof localStorage === 'undefined') return;
  try {
    localStorage.setItem(LANG_STORAGE_KEY, lang);
  } catch {
    /* 隐私模式等写入失败：忽略，内存态仍然生效 */
  }
}

/** 双语词典：key 稳定，值必须同时提供 zh / en（tests/i18n.test.ts 校验）。 */
export const DICT = {
  // ---- 顶栏 / 导航 ----
  nav_market: { zh: '行情', en: 'Markets' },
  nav_watchlists: { zh: '自选', en: 'Watchlists' },
  nav_indicators: { zh: '指标', en: 'Indicators' },
  nav_strategies: { zh: '策略', en: 'Strategies' },
  nav_books: { zh: '策略组合', en: 'Portfolios' },
  nav_paper: { zh: '模拟盘', en: 'Paper' },
  nav_position: { zh: '仓位风控', en: 'Risk' },
  nav_alerts: { zh: '提醒', en: 'Alerts' },
  nav_account: { zh: '账户', en: 'Account' },
  nav_research: { zh: '研究', en: 'Research' },
  nav_run: { zh: '运行', en: 'Execution' },
  tab_paper: { zh: '模拟', en: 'Paper' },
  market_cn: { zh: 'A 股', en: 'A-Share' },
  market_crypto: { zh: '加密货币', en: 'Crypto' },
  lang_switch_aria: { zh: '切换到英文', en: 'Switch to Chinese' },
  sidebar_foot_title: { zh: 'P1–P4 · 交易与 Agent', en: 'P1–P4 · Trading & Agent' },
  sidebar_foot_note: {
    zh: '策略组合、LIVE 与 AI 助手已接入。',
    en: 'Portfolios, LIVE and the AI assistant are connected.',
  },
  open_menu: { zh: '打开菜单', en: 'Open menu' },
  close_menu: { zh: '关闭菜单', en: 'Close menu' },

  // ---- TV 配置弹窗 / 面板 ----
  tab_inputs: { zh: '输入', en: 'Inputs' },
  tab_style: { zh: '样式', en: 'Style' },
  tab_visibility: { zh: '可见范围', en: 'Visibility' },
  group_parameters: { zh: '参数设置', en: 'PARAMETERS' },
  group_inputs: { zh: '参数输入', en: 'INPUTS' },
  reset_default: { zh: '重置默认', en: 'Reset defaults' },
  cancel: { zh: '取消', en: 'Cancel' },
  confirm: { zh: '确认', en: 'Apply' },
  settings: { zh: '设置', en: 'Settings' },
  param_count: { zh: '项参数', en: 'params' },
  chart_timeframe: { zh: '图表', en: 'Chart' },
  line_style: { zh: '线型', en: 'Line' },
  line_width: { zh: '线宽', en: 'Width' },
  label_size: { zh: '标签字号', en: 'Labels' },
  series_visible: { zh: '显示', en: 'Show' },
  style_solid: { zh: '实线', en: 'Solid' },
  style_dashed: { zh: '虚线', en: 'Dashed' },
  style_dotted: { zh: '点线', en: 'Dotted' },
  size_tiny: { zh: '极小', en: 'Tiny' },
  size_small: { zh: '小', en: 'Small' },
  size_normal: { zh: '正常', en: 'Normal' },
  width_px: { zh: '线宽', en: 'Width' },

  // ---- 行情分析页 ----
  period_trend: { zh: '分时', en: 'Trend' },
  period_5m: { zh: '5 分', en: '5m' },
  period_15m: { zh: '15 分', en: '15m' },
  period_1h: { zh: '1 小时', en: '1H' },
  period_4h: { zh: '4 小时', en: '4H' },
  period_1d: { zh: '日 K', en: '1D' },
  period_1w: { zh: '周 K', en: '1W' },
  period_1M: { zh: '月 K', en: '1M' },
  period_1y: { zh: '年 K', en: '1Y' },
  badge_crypto: { zh: '加密', en: 'Crypto' },
  badge_cn: { zh: 'A 股', en: 'A-Share' },
  updated_at: { zh: '更新于', en: 'Updated' },
  add_star: { zh: '加自选', en: 'Watch' },
  remove_star: { zh: '已自选 · 点按取消', en: 'Starred · tap to remove' },
  fetching: { zh: '拉取中…', en: 'Fetching…' },
  fetch_data: { zh: '拉取行情', en: 'Fetch data' },
  refresh_trend: { zh: '刷新分时', en: 'Refresh trend' },
  back_to_list: { zh: '返回列表', en: 'Back' },
  pane_main: { zh: '主图', en: 'Main' },
  pane_sub: { zh: '副图', en: 'Sub' },
  pane_studies: { zh: '信号策略', en: 'Strategies' },
  none: { zh: '无', en: 'None' },
  off: { zh: '关闭', en: 'Off' },
  custom: { zh: '自定义', en: 'Custom' },
  basic: { zh: '基础', en: 'Basic' },
  select_all_builtin: { zh: '全选内置', en: 'Select all' },
  clear: { zh: '清空', en: 'Clear' },
  done: { zh: '完成', en: 'Done' },
  import_to_chart: { zh: '导入到图表…', en: 'Import to chart…' },
  compiling: { zh: '编译中…', en: 'Compiling…' },
  compile: { zh: '编译', en: 'Compile' },
  kind_strategy: { zh: '策略', en: 'Strategy' },
  kind_indicator: { zh: '指标', en: 'Indicator' },
  platform_builtin: { zh: '平台内置', en: 'Platform Built-in' },
  my_artifacts: { zh: '我的图表产物', en: 'My Chart Artifacts' },
  imported_label: { zh: '手动导入', en: 'Imported' },
  imported_snapshot_title: { zh: '手动导入快照', en: 'Imported snapshot' },
  imported_at_prefix: { zh: '导入于', en: 'Imported at' },
  delete_artifact_aria: { zh: '删除图表产物', en: 'Delete chart artifact' },
  delete_artifact_failed: { zh: '删除图表产物失败', en: 'Failed to delete chart artifact' },
  status_idle: { zh: '未挂载', en: 'Idle' },
  status_loading: { zh: '加载中', en: 'Loading' },
  status_live: { zh: '实时', en: 'Live' },
  status_error: { zh: '错误', en: 'Error' },
  ready: { zh: '就绪', en: 'Ready' },
  warming_up: { zh: '预热中', en: 'Warming up' },
  load_older: { zh: '加载更早', en: 'Load older' },
  loading_ellipsis: { zh: '加载中…', en: 'Loading…' },
  recent_bar_label: { zh: '最近浏览', en: 'Recently viewed' },
  recent_label: { zh: '最近', en: 'Recent' },
  style_and_visibility: { zh: '样式 / 可见范围', en: 'Style / Visibility' },
  style_visible_block: { zh: '可见范围', en: 'Visibility' },
  layer_fill: { zh: '填充', en: 'Fill' },
  active_studies_bar: { zh: '图表研究', en: 'Active studies' },
  loading_chart: { zh: '加载图表…', en: 'Loading chart…' },

  // ---- K 线图控制与状态 ----
  chart_open: { zh: '开', en: 'O' },
  chart_high: { zh: '高', en: 'H' },
  chart_low: { zh: '低', en: 'L' },
  chart_close: { zh: '收', en: 'C' },
  chart_volume: { zh: '量', en: 'V' },
  chart_no_data: { zh: '暂无数据', en: 'No data' },
  chart_free_right_on: { zh: '右侧留白：开', en: 'Right pad: On' },
  chart_free_right_off: { zh: '右侧留白：关', en: 'Right pad: Off' },
  chart_free_right_title: {
    zh: '右侧留白：打开后可向右自由拖出空白区；关闭时贴住最新一根 K 线',
    en: 'Right pad: drag freely past the latest bar when on; lock to right edge when off',
  },
  chart_reset_view: { zh: '复位', en: 'Reset' },
  chart_reset_view_title: {
    zh: '复位视图与自动缩放（也可双击主图）',
    en: 'Reset view and auto-scale (or double-click chart)',
  },
  chart_size_expand: { zh: '放大', en: 'Expand' },
  chart_size_standard: { zh: '标准', en: 'Standard' },
  chart_size_toggle_title: {
    zh: '切换主图标准 / 放大高度',
    en: 'Toggle standard / expanded chart height',
  },
  chart_fullscreen: { zh: '全屏', en: 'Fullscreen' },
  chart_exit_fullscreen: { zh: '退出全屏', en: 'Exit fullscreen' },
  chart_fullscreen_title: {
    zh: '全屏查看图表（Esc 退出）',
    en: 'Fullscreen chart (Esc to exit)',
  },
  chart_resize_handle_title: {
    zh: '上下拖拽调整主图高度',
    en: 'Drag vertically to resize chart height',
  },
  chart_shared_axis: { zh: '共享时间轴', en: 'Shared axis' },
  chart_signal_prefix: { zh: '信号', en: 'Signal' },
  chart_signal_trigger: { zh: '触发', en: 'Trigger' },
  chart_signal_confirm: { zh: '收盘确认', en: 'Confirmed' },
  chart_signal_unconfirmed: { zh: '未确认', en: 'Unconfirmed' },
  chart_budget_closed: {
    zh: '研究图层已因同屏对象过多关闭',
    en: 'Study layer hidden due to too many on-screen objects',
  },
  chart_budget_restore: { zh: '恢复图层', en: 'Restore layer' },
  chart_budget_hint: {
    zh: '已进入精简绘制：隐藏事件标记与填充，只保留线条与对象边框',
    en: 'Compact mode: markers and fills hidden, keeping lines and outlines',
  },
  chart_budget_hide: { zh: '关闭图层', en: 'Hide layer' },
  chart_budget_objects_unit: { zh: '个对象', en: 'objects' },
  chart_error_title: { zh: '图表渲染出现异常', en: 'Chart rendering error' },
  chart_error_desc: {
    zh: '图表组件遇到了意外错误，已自动隔离，不会影响页面其余功能。',
    en: 'The chart component encountered an unexpected error and was isolated safely.',
  },
  chart_error_retry: { zh: '重试', en: 'Retry' },
  no_artifacts_hint: {
    zh: '暂无产物，先导入一份 Python 图表源码',
    en: 'No artifacts yet — import some Python chart source first',
  },
  import_paste_hint: {
    zh: '粘贴 Python 图表脚本（META / init / step 入口）…',
    en: 'Paste a Python chart script (META / init / step entry)…',
  },

  // ---- 基础指标名称 ----
  ind_MA: { zh: 'MA 均线', en: 'MA' },
  ind_EMA: { zh: 'EMA 指数均线', en: 'EMA' },
  ind_BOLL: { zh: 'BOLL 布林带', en: 'BOLL' },
  ind_MACD: { zh: 'MACD 平滑异同', en: 'MACD' },
  ind_KDJ: { zh: 'KDJ 随机指标', en: 'KDJ' },
  ind_RSI: { zh: 'RSI 相对强弱', en: 'RSI' },

  // ---- 指标页 ----
  indicators_eyebrow: { zh: '指标实验室', en: 'Indicator Lab' },
  indicators_title: { zh: '自定义指标', en: 'Indicators' },
  indicators_subtitle: {
    zh: '基础指标（系统内置）+ 平台指标（内置 SMC）+ 自定义指标（Python），均可在 K 线页使用。',
    en: 'Basic indicators (built-in) + platform indicators (built-in SMC) + custom indicators (Python), all usable on the chart page.',
  },
  new_indicator: { zh: '新建指标', en: 'New indicator' },
  import_transpile: { zh: '导入转译', en: 'Import & transpile' },
  section_basic_indicators: { zh: '基础指标（内置）', en: 'Basic Indicators (built-in)' },
  section_platform_indicators: { zh: '平台指标（内置）— 含 SMC', en: 'Platform Indicators (built-in) — SMC' },
  section_custom_indicators: { zh: '自定义指标（我的）', en: 'My Custom Indicators' },
  view_code: { zh: '查看代码', en: 'View Code' },
  view_settings: { zh: '查看配置', en: 'Settings' },
  eyebrow_basic: { zh: '类型 · 基础', en: 'Type · Basic' },
  eyebrow_platform: { zh: '类型 · 平台', en: 'Type · Platform' },
  eyebrow_custom: { zh: '类型 · 自定义', en: 'Type · Custom' },
  basic_catalog_failed: {
    zh: '基础指标目录加载失败（不影响自定义指标）。',
    en: 'Failed to load the basic catalog (custom indicators unaffected).',
  },
  no_custom_hint: {
    zh: '还没有自定义指标，点右上角「新建指标」开始。',
    en: 'No custom indicators yet — click "New indicator" to start.',
  },
  status_active_label: { zh: '可用', en: 'Active' },
  status_invalid: { zh: '校验失败', en: 'Invalid' },
  copy_suffix: { zh: '副本', en: 'Copy' },
  try_run: { zh: '试一试', en: 'Try' },
  auto_detect: { zh: '自动识别', en: 'Auto' },
  name_optional: { zh: '指标名称（可选）', en: 'Indicator name (optional)' },
  transpile: { zh: '转译', en: 'Transpile' },
  transpiling: { zh: '转译中…', en: 'Transpiling…' },
  apply_chart_label: { zh: '适用图表', en: 'Chart' },
  platform_not_ready: {
    zh: '平台指标尚未就绪（等待后端平台库完成 seed）。',
    en: 'Platform indicators not ready (waiting for the backend platform library seed).',
  },
  platform_strategies_not_ready: {
    zh: '平台策略尚未就绪（等待后端平台库完成 seed）。',
    en: 'Platform strategies not ready (waiting for the backend platform library seed).',
  },
  platform_artifact_not_ready: {
    zh: '平台图表产物尚未就绪，请稍后再试。',
    en: 'Platform chart artifact not ready yet — try again later.',
  },
  copy: { zh: '复制', en: 'Copy' },
  edit: { zh: '编辑', en: 'Edit' },
  delete: { zh: '删除', en: 'Delete' },
  copy_note_builtin: {
    zh: '改参数生成自定义副本',
    en: 'Copy with new params as a custom indicator',
  },
  copy_as_custom: { zh: '复制为自定义指标', en: 'Copy as custom indicator' },
  create_copy: { zh: '创建副本', en: 'Create copy' },
  copying: { zh: '复制中…', en: 'Copying…' },
  copy_name_placeholder: { zh: '副本名称', en: 'Copy name' },
  readonly: { zh: '只读', en: 'Read-only' },
  series_label: { zh: '序列', en: 'Series' },
  save: { zh: '保存', en: 'Save' },
  saving: { zh: '保存中…', en: 'Saving…' },
  close: { zh: '关闭', en: 'Close' },
  main_overlay: { zh: '主图', en: 'Main' },
  sub_overlay: { zh: '副图', en: 'Sub' },
  platform_label: { zh: '平台', en: 'Platform' },
  builtin_label: { zh: '内置', en: 'Built-in' },
  mine_label: { zh: '我的', en: 'Mine' },
  smc_desc: {
    zh: 'LuxAlgo 风格的聪明钱概念：结构 / 订单块 / 缺口 / 等高等等低 / 溢价折价 / 前高前低，全部对象可配置样式与可见范围。',
    en: 'LuxAlgo-style Smart Money Concepts: structure / order blocks / FVG / equal highs-lows / premium-discount / prior highs-lows, all configurable.',
  },
  smc_source_title: { zh: 'SMC 结构 · Smart Money Concepts', en: 'SMC Structure · Smart Money Concepts' },
  source_readonly_hint: {
    zh: '平台内置源码只读；点「复制为我的」创建可编辑副本。',
    en: 'Platform source is read-only; copy it as yours to edit.',
  },
  loading_failed: { zh: '加载失败', en: 'Load failed' },
  loading_general: { zh: '加载中…', en: 'Loading…' },

  // ---- 策略页 ----
  strategies_eyebrow: { zh: '策略实验室', en: 'Strategy Lab' },
  strategies_title: { zh: '策略工作区', en: 'Strategy Workspace' },
  strategies_subtitle: {
    zh: '策略是可版本化的 on_bar 基建库。挂载标的与执行配置在模拟盘的「策略订阅」。',
    en: 'Strategies are versioned on_bar building blocks. Instruments and execution live in Paper → strategy subscriptions.',
  },
  new_strategy: { zh: '新建策略', en: 'New strategy' },
  strategy_list: { zh: '策略列表', en: 'Strategies' },
  platform_strategies: { zh: '平台策略', en: 'Platform Strategies' },
  tab_about: { zh: '概览', en: 'Overview' },
  tab_code: { zh: '代码', en: 'Code' },
  tab_signals: { zh: '信号', en: 'Signals' },
  tab_backtest: { zh: '回测', en: 'Backtest' },
  tab_screening: { zh: '选标的', en: 'Screener' },
  copy_as_my_strategy: { zh: '复制为我的策略', en: 'Copy as my strategy' },
  view_on_chart: { zh: '在行情图查看', en: 'View on Chart' },
  copy_to_clipboard: { zh: '复制源码', en: 'Copy source' },
  copied: { zh: '已复制', en: 'Copied' },
  supertrend_desc: {
    zh: '超级趋势特殊形态策略：ATR 通道 + 特殊形态确认 + 分层止盈止损，平台内置只读。',
    en: 'SuperTrend special-pattern strategy: ATR bands + pattern confirmation + layered exits. Platform built-in, read-only.',
  },
  name_label: { zh: '名称', en: 'Name' },
  asset_class: { zh: '资产类别', en: 'Asset class' },
  dialect: { zh: '方言', en: 'Dialect' },
  source_code: { zh: '源码', en: 'Source' },
  create: { zh: '创建', en: 'Create' },
  pause: { zh: '暂停', en: 'Pause' },
  resume: { zh: '恢复', en: 'Resume' },
  save_as_new: { zh: '以此新建', en: 'New from this' },
  subscriptions_count: { zh: '个订阅', en: ' subscriptions' },
  latest_version: { zh: '最新版本', en: 'Latest version' },
  no_version_info: { zh: '无版本信息', en: 'No version info' },
  strategy_metadata: { zh: '元数据', en: 'Metadata' },
  strategy_runtime_mount: { zh: '运行挂载', en: 'Runtime Subscriptions' },
  strategy_mount_hint: {
    zh: '标的、周期与 PAPER/LIVE 执行已迁到模拟盘订阅。',
    en: 'Instruments, intervals, and PAPER/LIVE execution live under Paper subscriptions.',
  },
  mount_in_paper: { zh: '在模拟盘挂载', en: 'Attach in Paper' },
  pick_strategy_hint: {
    zh: '从左侧选择策略，或新建一条 PYTHON 策略。',
    en: 'Pick a strategy on the left, or create a PYTHON strategy.',
  },
} as const;

export type DictKey = keyof typeof DICT;

const LANG_ATTR: Record<UiLang, string> = { zh: 'zh-CN', en: 'en' };

type I18nContextValue = {
  lang: UiLang;
  setLang: (lang: UiLang) => void;
  toggleLang: () => void;
  /** 词典取值；key 一定是 DICT 的键。 */
  t: (key: DictKey) => string;
  /** 双语对取值（后端 groupLabels / labels 等运行时数据用）。 */
  tr: (pair: Bilingual | undefined, fallback?: string) => string;
};

const I18nContext = createContext<I18nContextValue | null>(null);

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<UiLang>(readStoredLang);

  useEffect(() => {
    document.documentElement.lang = LANG_ATTR[lang];
  }, [lang]);

  const setLang = useCallback((next: UiLang) => {
    setLangState((prev) => {
      if (prev === next) return prev;
      writeStoredLang(next);
      return next;
    });
  }, []);

  const toggleLang = useCallback(() => {
    setLangState((prev) => {
      const next: UiLang = prev === 'zh' ? 'en' : 'zh';
      writeStoredLang(next);
      return next;
    });
  }, []);

  const value = useMemo<I18nContextValue>(
    () => ({
      lang,
      setLang,
      toggleLang,
      t: (key) => {
        const entry = DICT[key] as Bilingual;
        return entry[lang];
      },
      tr: (pair, fallback) => {
        if (!pair) return fallback ?? '';
        return pair[lang] || pair.zh || fallback || '';
      },
    }),
    [lang, setLang, toggleLang],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

/** 未包裹 Provider 时回退到存储偏好（ SSR / 单测安全）。 */
export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (ctx) return ctx;
  const lang = readStoredLang();
  return {
    lang,
    setLang: (next) => writeStoredLang(next),
    toggleLang: () => writeStoredLang(lang === 'zh' ? 'en' : 'zh'),
    t: (key) => (DICT[key] as Bilingual)[lang],
    tr: (pair, fallback) => (pair ? pair[lang] || pair.zh || fallback || '' : fallback ?? ''),
  };
}
