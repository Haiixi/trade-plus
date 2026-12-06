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
  nav_tasks: { zh: '任务', en: 'Tasks' },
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
  // ---- 策略仓位区（需求 §15.2 P0） ----
  pane_position: { zh: '策略仓位', en: 'Position' },
  zone_direction: { zh: '方向', en: 'Side' },
  zone_entry: { zh: '入场价', en: 'Entry' },
  zone_stop: { zh: '止损价', en: 'Stop' },
  zone_target: { zh: '止盈价', en: 'Target' },
  zone_account: { zh: '账户', en: 'Account' },
  zone_equity: { zh: '权益', en: 'Equity' },
  zone_leverage: { zh: '杠杆', en: 'Leverage' },
  zone_period_tier: { zh: '周期档', en: 'Period' },
  zone_tier_scalp: { zh: '剥头皮', en: 'Scalp' },
  zone_tier_intraday: { zh: '短线', en: 'Intraday' },
  zone_tier_swing: { zh: '波段', en: 'Swing' },
  zone_tier_position: { zh: '长线', en: 'Position' },
  zone_generate: { zh: '按当前策略生成', en: 'Generate from strategy' },
  zone_generating: { zh: '计算中…', en: 'Calculating…' },
  zone_no_account: {
    zh: '没有可用账户，请先在模拟盘创建账户；仍可手填价格画区域（手数与占用为空）。',
    en: 'No account yet — create one in Paper. You can still draw the zone from manual prices (qty and margin stay empty).',
  },
  zone_qty: { zh: '手数', en: 'Qty' },
  zone_notional: { zh: '名义', en: 'Notional' },
  zone_margin: { zh: '保证金占用', en: 'Margin' },
  zone_rr: { zh: '盈亏比', en: 'R:R' },
  zone_allowed: { zh: '允许执行', en: 'Allowed' },
  zone_blocked: { zh: '不允许执行', en: 'Blocked' },
  zone_risk_hint: { zh: '风险提示', en: 'Risk checks' },
  zone_invalid_prices: {
    zh: '价格顺序无效：LONG 需 止损 < 入场 < 止盈，SHORT 相反',
    en: 'Invalid prices: LONG needs stop < entry < target, SHORT the reverse',
  },
  zone_calc_failed: { zh: '仓位计算失败', en: 'Position calculation failed' },
  zone_clear: { zh: '清除区域', en: 'Clear zone' },
  zone_stop_prefix: { zh: '止损', en: 'Stop' },
  zone_target_prefix: { zh: '止盈', en: 'Target' },
  zone_autofollow: { zh: '随新信号自动刷新', en: 'Auto-refresh on new signals' },
  zone_stale_notice: { zh: '有新信号', en: 'New signal' },
  zone_update_now: { zh: '更新', en: 'Update' },
  zone_save_plan: { zh: '保存为计划', en: 'Save as plan' },
  zone_save_ok: { zh: '已创建草稿计划', en: 'Draft plan created' },
  zone_save_auto_hint: {
    zh: '若该账户的自动执行方式为「限额自动 / 全自动」，计划会在数秒内自动执行。',
    en: 'If the account’s auto-execution mode is Auto (capped) or Fully auto, the plan will be executed automatically within seconds.',
  },
  zone_goto_position: { zh: '前往仓位风控', en: 'Open Risk' },
  zone_save_need_account: { zh: '保存需要先选择账户', en: 'Pick an account to save' },
  zone_save_need_generate: { zh: '请先「按当前策略生成」', en: 'Generate the zone first' },
  zone_not_allowed_hint: {
    zh: '当前结论不允许执行，保存后仅作记录',
    en: 'Checks disallow execution — saved for record only',
  },
  zone_save_failed: { zh: '保存计划失败', en: 'Failed to save plan' },
  zone_note_manual: { zh: '手动', en: 'Manual' },
  zone_style_stop: { zh: '止损区', en: 'Stop zone' },
  zone_style_target: { zh: '止盈区', en: 'Target zone' },
  zone_style_entry: { zh: '入场线', en: 'Entry line' },
  zone_style_default_color: { zh: '默认色', en: 'Default' },
  style_color: { zh: '颜色', en: 'Color' },
  chart_artifact_delete_confirm: {
    zh: '确定删除该图表产物？删除后行情图将不再显示它。',
    en: 'Delete this chart artifact? The chart will no longer show it.',
  },
  zone_save_need_regen: { zh: '参数已修改，请先重新生成', en: 'Parameters changed — regenerate first' },
  param_err_enum: {
    zh: '{name}：{key}={value} 不是可选项之一（{options}）',
    en: '{name}: {key}={value} is not one of {options}',
  },
  param_err_timeframe: {
    zh: '{name}：{key}={value} 必须是周期格式（如 15m 或 1D）',
    en: '{name}: {key}={value} must be a timeframe like 15m or 1D',
  },
  param_err_color: {
    zh: '{name}：{key}={value} 必须是 #RRGGBB 颜色',
    en: '{name}: {key}={value} must be #RRGGBB',
  },
  param_err_number: {
    zh: '{name}：{key}={value} 不是合法数字',
    en: '{name}: {key}={value} is not a number',
  },
  param_err_int: {
    zh: '{name}：{key} 必须是整数',
    en: '{name}: {key} must be an integer',
  },
  param_err_min: {
    zh: '{name}：{key}={value} 低于下限 {min}',
    en: '{name}: {key}={value} below min {min}',
  },
  param_err_max: {
    zh: '{name}：{key}={value} 高于上限 {max}',
    en: '{name}: {key}={value} above max {max}',
  },
  zone_drag_hint: {
    zh: '可直接在图上上下拖动入场 / 止损 / 止盈线调整',
    en: 'Drag the entry / stop / target lines on the chart to adjust',
  },
  zone_signal_sources: { zh: '信号来源', en: 'Signal sources' },
  zone_show_overlays: {
    zh: '叠加显示其它策略仓位区',
    en: 'Overlay other strategies\u2019 zones',
  },
  zone_side_long: { zh: '做多', en: 'Long' },
  zone_side_short: { zh: '做空', en: 'Short' },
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

  // ---- 影子订单（需求 §15.3 Q7 / D6 / D7） ----
  shadow_title: { zh: '影子订单', en: 'Shadow orders' },
  shadow_subtitle: {
    zh: '未自动执行的信号按假设成交记录的模拟仓位，只用于对比，不影响账户与持仓。',
    en: 'Simulated positions recorded as-if-filled for signals that were not auto-executed. For comparison only — never affects your account or holdings.',
  },
  shadow_summary_open: { zh: '持有中', en: 'Open' },
  shadow_summary_closed: { zh: '已结算', en: 'Closed' },
  shadow_summary_wins: { zh: '胜', en: 'Wins' },
  shadow_summary_losses: { zh: '负', en: 'Losses' },
  shadow_summary_win_rate: { zh: '胜率', en: 'Win rate' },
  shadow_summary_total_pnl: { zh: '假设盈亏合计', en: 'Total hypothetical PnL' },
  shadow_summary_avg_return: { zh: '平均收益率', en: 'Avg return' },
  shadow_filter_all: { zh: '全部', en: 'All' },
  shadow_filter_open: { zh: '持有中', en: 'Open' },
  shadow_filter_closed: { zh: '已结算', en: 'Closed' },
  shadow_filter_replaced: { zh: '已替换', en: 'Replaced' },
  shadow_col_time: { zh: '时间', en: 'Time' },
  shadow_col_instrument: { zh: '标的', en: 'Instrument' },
  shadow_col_period: { zh: '周期', en: 'Period' },
  shadow_col_side: { zh: '方向', en: 'Side' },
  shadow_col_entry: { zh: '入场', en: 'Entry' },
  shadow_col_stop: { zh: '止损', en: 'Stop' },
  shadow_col_target: { zh: '止盈', en: 'Target' },
  shadow_col_qty: { zh: '数量', en: 'Qty' },
  shadow_col_reason: { zh: '原因', en: 'Reason' },
  shadow_col_status: { zh: '状态', en: 'Status' },
  shadow_col_close_reason: { zh: '平仓原因', en: 'Close reason' },
  shadow_col_pnl: { zh: '盈亏', en: 'PnL' },
  shadow_col_return: { zh: '收益率', en: 'Return' },
  shadow_empty: {
    zh: '暂无影子订单。开启自动执行后，被拒或等待人工确认的信号会记录在这里。',
    en: 'No shadow orders yet. Once auto-execution is on, rejected or confirmation-pending signals are recorded here.',
  },
  shadow_refresh: { zh: '刷新', en: 'Refresh' },
  shadow_prev_page: { zh: '上一页', en: 'Previous' },
  shadow_next_page: { zh: '下一页', en: 'Next' },
  shadow_loading: { zh: '加载中…', en: 'Loading…' },
  shadow_page_info: {
    zh: '第 {page} / {totalPages} 页 · 共 {total} 条',
    en: 'Page {page} / {totalPages} · {total} items',
  },

  // ---- 仓位计划来源徽标（V43：计划 origin = SIGNAL） ----
  plan_origin_signal: { zh: '信号', en: 'Signal' },
  plan_origin_signal_title: {
    zh: '由信号自动生成；下单环境：模拟盘。草稿状态表示等待人工确认（24 小时未确认自动过期）。',
    en: 'Auto-generated from a signal; order environment: paper. DRAFT means waiting for manual confirmation (auto-expires after 24 hours unconfirmed).',
  },
  // ---- 自动执行扫单提示（限额自动 / 全自动会自动执行最近 5 分钟内保存的草稿计划） ----
  mode_auto_sweep_hint: {
    zh: '设为「限额自动 / 全自动」后：新信号会自动生成计划并在数秒内尝试执行一次；最近 5 分钟内手动保存的草稿计划也会被自动执行。被拒原因会写在计划的执行备注里。',
    en: 'With Auto (capped) or Fully auto: new signals create plans and get one automatic execution attempt within seconds; manually saved draft plans from the last 5 minutes are executed too. Rejection reasons are written to the plan’s execution note.',
  },

  // ---- 模拟盘订阅执行分工说明（需求 R2） ----
  subs_r2_title: {
    zh: '订阅执行与组合执行的分工（点开看说明）',
    en: 'How subscription execution differs from portfolio execution (click to expand)',
  },
  subs_r2_body: {
    zh: '策略订阅 = 单策略执行，每个订阅各自设置下单环境；策略组合 = 多策略融合后统一执行，在「策略组合」页设置。同一策略如果既挂在已启用执行的订阅上、又是已启用执行组合的成员，会重复下单。',
    en: 'Strategy subscription = single-strategy execution, each subscription sets its own order environment. Portfolio = fused multi-strategy signals executed as one, configured on the Portfolios page. If a strategy is both on an execution-enabled subscription and a member of an execution-enabled portfolio, orders will be duplicated.',
  },
  subs_conflict_title: {
    zh: '该策略同时是已启用执行的策略组合成员，可能重复下单。',
    en: 'This strategy is also a member of an execution-enabled portfolio; orders may be duplicated.',
  },
  subs_qty_label: { zh: '固定数量（可选）', en: 'Fixed qty (optional)' },
  subs_qty_hint: {
    zh: '默认按风险预算自动计算手数，无需填写；仅旧版固定数量路由使用。',
    en: 'Qty is auto-calculated from the risk budget by default — leave it empty unless you use the legacy fixed-qty route.',
  },

  // ---- 页面通用文案（自 enumLabels 的界面补充文案表并入：键名与 zh / en 文本原样搬迁，不改字） ----
  // 通用
  submitting: { zh: '提交中…', en: 'Submitting…' },
  confirming: { zh: '提交中…', en: 'Confirming…' },
  count_unit: { zh: '个', en: 'items' },
  unit_orders: { zh: '笔', en: 'orders' },
  unit_bars: { zh: '根', en: 'bars' },
  order_env: { zh: '下单环境', en: 'Order environment' },
  save_order_env: { zh: '保存下单环境', en: 'Save order environment' },
  // 策略页
  name_copy_suffix: { zh: '副本', en: '-copy' },
  strategy_params_title: { zh: '策略参数', en: 'Strategy params' },
  platform_artifact_load_failed: { zh: '读取平台产物失败', en: 'Failed to load platform artifacts' },
  strategies_empty: {
    zh: '暂无策略。点击「新建策略」，或检查后端与登录态。',
    en: 'No strategies yet. Click "New strategy", or check the backend and login state.',
  },
  strategies_create_hint: {
    zh: '提交后语法校验 / 方言转译；失败仍会落库为 ERROR。',
    en: 'Syntax check / dialect transpile on submit; failures still persist as ERROR.',
  },
  create_error_fallback: { zh: '策略已创建，但状态为「错误」', en: 'Strategy created but in ERROR state' },
  save_error_fallback: { zh: '保存后策略处于「错误」状态', en: 'Strategy is in ERROR state after save' },
  loading_signals: { zh: '加载信号…', en: 'Loading signals…' },
  signals_empty_head: {
    zh: '暂无信号。请确认策略状态为「运行中」、已挂模拟盘订阅，且',
    en: 'No signals yet. Confirm the strategy is ACTIVE with a paper subscription and',
  },
  signals_empty_tail: { zh: '在跑。', en: 'running.' },
  goto_paper: { zh: '去模拟盘订阅', en: 'Go to Paper' },
  goto_tasks: { zh: '看任务中心', en: 'Task center' },
  sig_col_time: { zh: '时间', en: 'Bar time' },
  sig_col_side: { zh: '方向', en: 'Side' },
  sig_col_strength: { zh: '强度', en: 'Strength' },
  sig_col_reason: { zh: '原因', en: 'Reason' },
  meta_public_id: { zh: '策略 ID', en: 'Public ID' },
  meta_error_count: { zh: '错误次数', en: 'Errors' },
  meta_updated_at: { zh: '更新时间', en: 'Updated at' },
  meta_last_error: { zh: '最近错误', en: 'Last error' },
  ver_version_no: { zh: '版本', en: 'Version' },
  ver_transpile_error: { zh: '转译错误', en: 'Transpile error' },
  transpile_error_prefix: { zh: '转译错误：', en: 'Transpile error: ' },
  strategy_detail_load_failed: { zh: '无法加载策略详情', en: 'Failed to load strategy detail' },
  // 策略阶梯
  ladder_tab: { zh: '策略阶梯', en: 'Ladder' },
  ladder_title: { zh: '策略阶梯', en: 'Strategy ladder' },
  ladder_empty: { zh: '暂无阶梯数据', en: 'No ladder data' },
  ladder_level_limits: { zh: '当前等级与限额', en: 'Level and limits' },
  ladder_level: { zh: '等级', en: 'Level' },
  ladder_entered_at: { zh: '进入时间', en: 'Entered at' },
  ladder_notional_cap: { zh: '单笔名义上限', en: 'Notional per order' },
  equity_unit: { zh: '权益', en: 'equity' },
  ladder_orders_per_day: { zh: '每日笔数', en: 'Orders per day' },
  ladder_exposure: { zh: '单策略敞口', en: 'Strategy exposure' },
  ladder_by_risk_tier: { zh: '按账户风险等级', en: 'By account risk tier' },
  ladder_daily_loss_cap: { zh: '日亏损上限', en: 'Daily loss cap' },
  ladder_attempts_blocked: { zh: '实盘评估 / 被拦', en: 'Attempts / blocked' },
  ladder_last_transition: { zh: '最近迁移原因', en: 'Last transition' },
  ladder_confirm_enter_l1: { zh: '确认风险，进入 L1', en: 'Acknowledge risk and enter L1' },
  ladder_towards_l2: { zh: '距 L2 试运行', en: 'Towards L2' },
  ladder_towards_l3: { zh: '距 L3 生产', en: 'Towards L3' },
  ladder_top_level: { zh: '已是最高等级', en: 'Top level reached' },
  ladder_promotion_targets: { zh: '进入 L1 后的晋级目标', en: 'Promotion targets after entering L1' },
  ladder_closed_trades: { zh: '实盘平仓笔数', en: 'Closed trades' },
  ladder_stage_days: { zh: '阶段天数', en: 'Stage days' },
  ladder_mean_return: { zh: '平均收益', en: 'Mean return' },
  ladder_t_stat: { zh: 't 值', en: 't stat' },
  ladder_sharpe: { zh: '年化夏普', en: 'Annualized Sharpe' },
  ladder_max_drawdown: { zh: '最大回撤', en: 'Max drawdown' },
  ladder_rejection_rate: { zh: '风控拒绝率', en: 'Rejection rate' },
  ladder_consecutive_losses: { zh: '当前连亏', en: 'Consecutive losses' },
  ladder_today_pnl: { zh: '今日已实现盈亏', en: 'Today realized PnL' },
  ladder_unmet: { zh: '未满足项', en: 'Unmet conditions' },
  ladder_promotable_hint: {
    zh: '已满足全部自动晋级条件，等待定时评估晋升。',
    en: 'All promotion conditions met; awaiting scheduled evaluation.',
  },
  ladder_events: { zh: '最近迁移事件', en: 'Recent ladder events' },
  ladder_no_events: { zh: '暂无迁移记录', en: 'No transitions yet' },
  col_time: { zh: '时间', en: 'Time' },
  col_transition: { zh: '迁移', en: 'Transition' },
  col_reason: { zh: '原因', en: 'Reason' },
  ladder_modal_body: {
    zh: '进入 L1 后实盘下单将受限额约束——单笔名义 ≤ 1% 权益、每日 ≤ 3 笔、单策略敞口 ≤ 1% 权益、日亏损 ≤ 1%；连亏 3 笔或日亏超限会自动降级；连续两次降级将暂停实盘。',
    en: 'In L1, live orders are limited to notional ≤ 1% equity, ≤ 3 orders/day, strategy exposure ≤ 1% equity and daily loss ≤ 1%. Three consecutive losses or a daily-loss breach triggers automatic demotion; two demotions in a row suspend live trading.',
  },
  ladder_ack_label: { zh: '我已了解上述限额与自动降级规则', en: 'I understand the limits and demotion rules' },
  // 回测面板
  backtest_requires_active: { zh: '仅「运行中」状态可发起回测；当前：', en: 'Only ACTIVE strategies can run backtests; current: ' },
  backtest_error_prefix: { zh: '回测失败：', en: 'Backtest failed: ' },
  bt_label_instrument: { zh: '标的（instrumentId）', en: 'instrumentId' },
  // 任务中心
  task_kind_backtest: { zh: '回测', en: 'Backtest' },
  task_kind_recompute: { zh: '指标重算', en: 'Indicator recompute' },
  // 账户页交易所连接（需求 §15.7 R7 测试连接标识/批量清理、§15.1 Q6 深币）
  conn_deepcoin_option: { zh: '深币（DEEPCOIN）', en: 'DEEPCOIN' },
  conn_deepcoin_hint: {
    zh: '深币适配器尚未接入（计划 M6）：可先保存连接信息，但暂不支持连通性校验与实盘下单。',
    en: 'The Deepcoin adapter is not available yet (planned for M6): you can save the connection, but connectivity check and live trading are not supported.',
  },
  conn_test_badge: { zh: '测试', en: 'Test' },
  conn_test_badge_title: {
    zh: '名称以测试前缀开头（e2e- / chart-ref- / test / smoke- / pytest-），多为自动化测试或冒烟脚本留下的连接。',
    en: 'Label starts with a test prefix (e2e- / chart-ref- / test / smoke- / pytest-), usually left behind by automated tests or smoke scripts.',
  },
  conn_cleanup_button: { zh: '清理测试连接', en: 'Clean up test connections' },
  conn_cleanup_running: { zh: '清理中…', en: 'Cleaning…' },
  conn_cleanup_confirm: {
    zh: '将删除 {count} 条测试连接：{names}。此操作不可恢复，确定继续？',
    en: 'This will delete {count} test connection(s): {names}. This cannot be undone. Continue?',
  },
  conn_cleanup_confirm_more: { zh: ' 等 {count} 个', en: ' ({count} in total)' },
  conn_cleanup_done: { zh: '已清理 {count} 条测试连接', en: 'Cleaned up {count} test connection(s)' },
  conn_cleanup_partial: {
    zh: '已清理 {ok} 条，{fail} 条失败：{names}',
    en: 'Cleaned up {ok}, {fail} failed: {names}',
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
