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
  nav_paper: { zh: '账户', en: 'Accounts' },
  nav_trades: { zh: '交易管理', en: 'Trading' },
  nav_position: { zh: '仓位风控', en: 'Risk' },
  nav_alerts: { zh: '提醒', en: 'Alerts' },
  nav_tasks: { zh: '任务', en: 'Tasks' },
  nav_account: { zh: '设置', en: 'Settings' },
  nav_research: { zh: '研究', en: 'Research' },
  nav_run: { zh: '运行', en: 'Execution' },
  tab_paper: { zh: '账户', en: 'Accounts' },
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
  // ---- 后端区域面板（需求 B10 / B36 / B38） ----
  market_zone_title: { zh: '区域', en: 'Zones' },
  market_zone_source_backend: { zh: '后端区域', en: 'Backend zones' },
  market_zone_source_loading: { zh: '区域加载中', en: 'Loading zones' },
  market_zone_source_empty: { zh: '后端无区域', en: 'No backend zones' },
  market_zone_source_error: { zh: '后端不可用', en: 'Backend unavailable' },
  market_zone_show: { zh: '显示后端区域', en: 'Show backend zones' },
  market_zone_local_preview: { zh: '本地预览', en: 'Local preview' },
  market_zone_local_preview_hint: {
    zh: '把本地研究层的订单块、缺口、摆动点与突破线以预览样式叠加；本地与后端不是同一算法。',
    en: 'Overlay local order blocks, FVGs, swings and structure lines in preview style; local and backend are not the same algorithm.',
  },
  market_zone_retry: { zh: '重试', en: 'Retry' },
  market_zone_col_type: { zh: '类型', en: 'Type' },
  market_zone_col_direction: { zh: '方向', en: 'Direction' },
  market_zone_col_status: { zh: '状态', en: 'Status' },
  market_zone_col_range: { zh: '价格区间', en: 'Price range' },
  market_zone_col_anchor: { zh: '锚点时间', en: 'Anchor time' },
  market_zone_col_countdown: { zh: '有效期', en: 'Expires in' },
  market_zone_col_invalidation: { zh: '失效价', en: 'Invalidation' },
  market_zone_no_expiry: { zh: '无有效期', en: 'No expiry' },
  market_zone_expired: { zh: '已过期', en: 'Expired' },
  market_zone_invalidation_hint: {
    zh: '失效价显示区域沿：看涨取区域下沿、看跌取区域上沿。真实的收盘失效价还要叠加缓冲，缓冲未落库，因此这里只是近似值。',
    en: 'Invalidation shows the zone edge: bottom for bullish, top for bearish. The real close-based invalidation adds a buffer that is not persisted, so this is an approximation.',
  },
  market_zone_partial_notice: {
    zh: '仅显示最近 {shown} 条，共 {total} 条。',
    en: 'Showing the latest {shown} of {total} zones.',
  },
  market_zone_local_algorithm_notice: {
    zh: '显示的是本地研究层计算结果，与后端区域不是同一算法。',
    en: 'Showing local study-layer output — not the same algorithm as backend zones.',
  },
  market_zone_fallback_notice: {
    zh: '后端区域不可用，已回退到本地研究层。',
    en: 'Backend zones unavailable — fell back to the local study layer.',
  },
  market_zone_countdown_days: { zh: '{n} 天', en: '{n}d' },
  market_zone_countdown_hours: { zh: '{n} 小时', en: '{n}h' },
  market_zone_countdown_minutes: { zh: '{n} 分', en: '{n}m' },
  market_zone_countdown_seconds: { zh: '{n} 秒', en: '{n}s' },
  market_zone_empty: {
    zh: '后端还没有该标的与周期的区域。',
    en: 'The backend has no zones for this instrument and interval yet.',
  },
  market_zone_count_label: { zh: '{n} 条', en: '{n}' },
  market_zone_expand: { zh: '展开区域面板', en: 'Expand zone panel' },
  market_zone_collapse: { zh: '折叠区域面板', en: 'Collapse zone panel' },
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
  // A 股的 qty 是股数：界面写「手数」会差 100 倍，切到「数量（股）」（M2）
  zone_qty_cn: { zh: '数量（股）', en: 'Qty' },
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
  // ---- §16.1 独立浮窗 ----
  zone_window_translucent: { zh: '半透明', en: 'Translucent' },
  zone_window_collapse: { zh: '收起', en: 'Collapse' },
  zone_window_expand: { zh: '展开策略仓位', en: 'Expand position panel' },
  zone_window_close: { zh: '关闭', en: 'Close' },
  // ---- §16.2 重置 ----
  zone_reset: { zh: '重置', en: 'Reset' },
  zone_reset_confirm: {
    zh: '确定恢复到最近一次生成的点位吗？未重新生成的修改将被丢弃。',
    en: 'Restore the last generated levels? Changes made after it will be dropped.',
  },
  zone_reset_title_generated: {
    zh: '恢复到最近一次「按当前策略生成」的入场 / 止损 / 止盈 / 杠杆',
    en: 'Restore entry / stop / target / leverage from the last generation',
  },
  zone_reset_title_default: {
    zh: '还没有生成记录，将恢复默认值',
    en: 'Nothing generated yet — this restores the defaults',
  },
  zone_reset_disabled_title: {
    zh: '当前已是最近一次生成的点位',
    en: 'Already at the last generated levels',
  },
  // ---- §16.3 计算详情 ----
  zone_detail: { zh: '计算详情', en: 'How it is calculated' },
  zone_detail_seed: { zh: '详情', en: 'Details' },
  zone_detail_back: { zh: '返回', en: 'Back' },
  zone_detail_origin: { zh: '这个点位怎么来的', en: 'Where the levels come from' },
  zone_detail_sizing: { zh: '仓位和手数怎么算的', en: 'How the size is calculated' },
  // A 股：数量单位是股（M2，en 沿用 Qty 不区分）
  zone_detail_sizing_cn: { zh: '仓位和数量怎么算的', en: 'How the size is calculated' },
  zone_detail_rules: { zh: '被哪条规则拦下', en: 'Which rule blocked it' },
  zone_detail_rules_none: { zh: '没有规则拦下这笔交易。', en: 'No rule blocked this trade.' },
  zone_detail_loading: { zh: '正在计算…', en: 'Calculating…' },
  zone_detail_failed: { zh: '计算失败，请稍后重试。', en: 'Calculation failed — please retry.' },
  zone_detail_no_account: {
    zh: '还没有账户，算不出仓位。',
    en: 'No account yet, so the size cannot be calculated.',
  },
  zone_detail_goto_paper: { zh: '去模拟盘创建账户', en: 'Create a paper account' },
  zone_detail_manual_levels: {
    zh: '三个价格都是手动填写的：入场 {entry} / 止损 {stop} / 止盈 {target}。',
    en: 'All three levels are entered manually: entry {entry} / stop {stop} / target {target}.',
  },
  zone_detail_manual_edit: {
    zh: '你手动改过点位，下面的手数按改后的值计算：入场 {entry} / 止损 {stop} / 止盈 {target}。',
    en: 'You changed the levels manually — the size below is calculated from the edited values: entry {entry} / stop {stop} / target {target}.',
  },
  // A 股：单位是股（M7，en 沿用）
  zone_detail_manual_edit_cn: {
    zh: '你手动改过点位，下面的数量按改后的值计算：入场 {entry} / 止损 {stop} / 止盈 {target}。',
    en: 'You changed the levels manually — the size below is calculated from the edited values: entry {entry} / stop {stop} / target {target}.',
  },
  zone_explain_entry_signal: {
    zh: '入场取信号出现那根 K 线（{time}）的收盘价 {price}。',
    en: 'Entry = the close {price} of the signal candle ({time}).',
  },
  zone_explain_entry_last: {
    zh: '没有可用信号，入场取最新收盘价 {price}。',
    en: 'No signal available — entry = the latest close {price}.',
  },
  zone_explain_stop_ob_own_long: {
    zh: '止损放在做多订单块的下沿 {price} —— 这是策略自己给出的结构位，跌破它说明看涨的理由失效了。',
    en: 'Stop at the bottom {price} of the bullish order block from this strategy — losing this structure invalidates the long setup.',
  },
  zone_explain_stop_ob_own_short: {
    zh: '止损放在做空订单块的上沿 {price} —— 这是策略自己给出的结构位，突破它说明看跌的理由失效了。',
    en: 'Stop at the top {price} of the bearish order block from this strategy — losing this structure invalidates the short setup.',
  },
  zone_explain_stop_ob_other_long: {
    zh: '这个策略实例没有可用的订单块，借用其它策略的做多订单块，止损放在其下沿 {price}。',
    en: 'No usable block in this strategy instance — the stop borrows a bullish block from another strategy, at its bottom {price}.',
  },
  zone_explain_stop_ob_other_short: {
    zh: '这个策略实例没有可用的订单块，借用其它策略的做空订单块，止损放在其上沿 {price}。',
    en: 'No usable block in this strategy instance — the stop borrows a bearish block from another strategy, at its top {price}.',
  },
  zone_explain_stop_ob_any_long: {
    zh: '图表上有一个看涨订单块，止损放在它的下沿 {price}。',
    en: 'A bullish order block exists on the chart — the stop sits at its bottom {price}.',
  },
  zone_explain_stop_ob_any_short: {
    zh: '图表上有一个看跌订单块，止损放在它的上沿 {price}。',
    en: 'A bearish order block exists on the chart — the stop sits at its top {price}.',
  },
  zone_explain_stop_ob_buffered_long: {
    zh: '止损 = 做多订单块下沿 {edge} + 区域缓冲 {buffer} = {stop}。缓冲取 ATR、区域高度与 tick 三项最大值，避免价格刚碰区域边缘就误触发。',
    en: 'Stop = bullish order block bottom {edge} + zone buffer {buffer} = {stop}. The buffer uses the larger of ATR, zone height and tick size so a touch of the edge does not stop out prematurely.',
  },
  zone_explain_stop_ob_buffered_short: {
    zh: '止损 = 做空订单块上沿 {edge} + 区域缓冲 {buffer} = {stop}。缓冲取 ATR、区域高度与 tick 三项最大值，避免价格刚碰区域边缘就误触发。',
    en: 'Stop = bearish order block top {edge} + zone buffer {buffer} = {stop}. The buffer uses the larger of ATR, zone height and tick size so a touch of the edge does not stop out prematurely.',
  },
  zone_explain_stop_atr_long: {
    zh: '没找到可用的订单块，按最近 14 根 K 线的平均波动推算：入场价 {entry} − 波动 {atr}，止损定在 {stop}。',
    en: 'No usable order block — estimated from the average range of the last 14 candles: entry {entry} − range {atr}, stop at {stop}.',
  },
  zone_explain_stop_atr_short: {
    zh: '没找到可用的订单块，按最近 14 根 K 线的平均波动推算：入场价 {entry} + 波动 {atr}，止损定在 {stop}。',
    en: 'No usable order block — estimated from the average range of the last 14 candles: entry {entry} + range {atr}, stop at {stop}.',
  },
  zone_explain_stop_pct: {
    zh: '图表上没有任何结构信号，按入场价 {entry} 预留 {pct} 兜底，止损定在 {stop}。',
    en: 'No structure signal on the chart at all — a fallback of {pct} around entry {entry}, stop at {stop}.',
  },
  zone_explain_target_minrr_long: {
    zh: '止盈 = 入场价 {entry} + 止损距离 {risk} × {minRr}（「{tier}」周期的最小盈亏比）= {target}。',
    en: 'Target = entry {entry} + stop distance {risk} × {minRr} (the {tier} minimum reward-to-risk) = {target}.',
  },
  zone_explain_target_minrr_short: {
    zh: '止盈 = 入场价 {entry} − 止损距离 {risk} × {minRr}（「{tier}」周期的最小盈亏比）= {target}。',
    en: 'Target = entry {entry} − stop distance {risk} × {minRr} (the {tier} minimum reward-to-risk) = {target}.',
  },
  zone_explain_target_minrr_plain_long: {
    zh: '止盈 = 入场价 {entry} + 止损距离 {risk} × {minRr}（该周期档的最小盈亏比）= {target}。',
    en: 'Target = entry {entry} + stop distance {risk} × {minRr} (the minimum reward-to-risk for this period) = {target}.',
  },
  zone_explain_target_minrr_plain_short: {
    zh: '止盈 = 入场价 {entry} − 止损距离 {risk} × {minRr}（该周期档的最小盈亏比）= {target}。',
    en: 'Target = entry {entry} − stop distance {risk} × {minRr} (the minimum reward-to-risk for this period) = {target}.',
  },
  zone_explain_budget: {
    zh: '这笔最多亏 {budget}：账户权益 {equity} × 单笔风险 {riskPct}。',
    en: 'Max loss for this trade {budget} = equity {equity} × risk per trade {riskPct}.',
  },
  zone_explain_per_unit_long: {
    zh: '每一份的亏损 = 入场价 {entry} − 止损价 {stop} = {distance}（止损幅度 {stopPct}）。',
    en: 'Loss per unit = entry {entry} − stop {stop} = {distance} ({stopPct} away).',
  },
  // A 股：单位是股，措辞整体切「数量 / 每股」（M2，en 沿用不区分）
  zone_explain_per_unit_long_cn: {
    zh: '每一股的亏损 = 入场价 {entry} − 止损价 {stop} = {distance}（止损幅度 {stopPct}）。',
    en: 'Loss per unit = entry {entry} − stop {stop} = {distance} ({stopPct} away).',
  },
  zone_explain_per_unit_short: {
    zh: '每一份的亏损 = 止损价 {stop} − 入场价 {entry} = {distance}（止损幅度 {stopPct}）。',
    en: 'Loss per unit = stop {stop} − entry {entry} = {distance} ({stopPct} away).',
  },
  zone_explain_per_unit_short_cn: {
    zh: '每一股的亏损 = 止损价 {stop} − 入场价 {entry} = {distance}（止损幅度 {stopPct}）。',
    en: 'Loss per unit = stop {stop} − entry {entry} = {distance} ({stopPct} away).',
  },
  zone_explain_qty_single: {
    zh: '可开仓手数 = 最多亏 {budget} ÷ 每份亏损 {distance} = {qty}。',
    en: 'Qty = max loss {budget} ÷ loss per unit {distance} = {qty}.',
  },
  zone_explain_qty_single_cn: {
    zh: '可开仓数量 = 最多亏 {budget} ÷ 每股亏损 {distance} = {qty} 股。',
    en: 'Qty = max loss {budget} ÷ loss per unit {distance} = {qty}.',
  },
  // 整手取整把数量压成 0（M4）：不再说「实际按 0 股执行」，直接说明无法开仓
  zone_explain_qty_zero_cn: {
    zh: '可开仓数量 = 最多亏 {budget} ÷ 每股亏损 {distance} = {theoretical} 股，但不足最小下单量（A 股一手 100 股），取整后为 0，无法开仓。',
    en: 'Qty = max loss {budget} ÷ loss per unit {distance} = {theoretical}, but below the minimum order size — it rounds down to 0.',
  },
  zone_explain_qty_zero: {
    zh: '可开仓手数 = 最多亏 {budget} ÷ 每份亏损 {distance} = {theoretical}，但不足最小下单量，取整后为 0，无法开仓。',
    en: 'Qty = max loss {budget} ÷ loss per unit {distance} = {theoretical}, but below the minimum order size — it rounds down to 0.',
  },
  zone_explain_qty: {
    zh: '可开仓手数 = 最多亏 {budget} ÷ 每份亏损 {distance} = {theoretical}（理论手数），实际按 {qty} 执行。',
    en: 'Qty = max loss {budget} ÷ loss per unit {distance} = {theoretical} (theoretical), executed as {qty}.',
  },
  zone_explain_qty_cn: {
    zh: '可开仓数量 = 最多亏 {budget} ÷ 每股亏损 {distance} = {theoretical} 股（理论数量），实际按 {qty} 股执行。',
    en: 'Qty = max loss {budget} ÷ loss per unit {distance} = {theoretical} (theoretical), executed as {qty}.',
  },
  zone_explain_converged: {
    zh: '这样算出来的保证金会超过占用上限 {cap}，已自动把手数降到 {qty}。',
    en: 'This margin would exceed the {cap} usage cap — the qty was reduced to {qty}.',
  },
  zone_explain_converged_cn: {
    zh: '这样算出来的保证金会超过占用上限 {cap}，已自动把数量降到 {qty} 股。',
    en: 'This margin would exceed the {cap} usage cap — the qty was reduced to {qty}.',
  },
  zone_explain_converged_generic: {
    zh: '已按账户约束自动把手数调整到 {qty}。',
    en: 'The qty was auto-adjusted to {qty} to fit account limits.',
  },
  zone_explain_converged_generic_cn: {
    zh: '已按账户约束自动把数量调整到 {qty} 股。',
    en: 'The qty was auto-adjusted to {qty} to fit account limits.',
  },
  zone_explain_notional: {
    zh: '名义价值 = 手数 {qty} × 入场价 {entry} = {notional}。',
    en: 'Notional = qty {qty} × entry {entry} = {notional}.',
  },
  zone_explain_notional_cn: {
    zh: '名义价值 = 数量 {qty} 股 × 入场价 {entry} = {notional}。',
    en: 'Notional = qty {qty} × entry {entry} = {notional}.',
  },
  zone_explain_margin: {
    zh: '保证金占用 = 名义价值 {notional} ÷ 杠杆 {leverage} 倍 = {margin}，占权益 {usage}（上限 {cap}）。',
    en: 'Margin = notional {notional} ÷ {leverage}× leverage = {margin}, {usage} of equity (cap {cap}).',
  },
  zone_explain_rr_calc_long: {
    zh: '盈亏比 =（止盈 {target} − 入场 {entry}）÷（入场 {entry} − 止损 {stop}）= {rr}。',
    en: 'Reward-to-risk = (target {target} − entry {entry}) ÷ (entry {entry} − stop {stop}) = {rr}.',
  },
  zone_explain_rr_calc_short: {
    zh: '盈亏比 =（入场 {entry} − 止盈 {target}）÷（止损 {stop} − 入场 {entry}）= {rr}。',
    en: 'Reward-to-risk = (entry {entry} − target {target}) ÷ (stop {stop} − entry {entry}) = {rr}.',
  },
  zone_explain_pnl: {
    zh: '到止盈约赚 {profit}，到止损约亏 {loss}（都已扣掉来回手续费 {fees}）。',
    en: 'About +{profit} at the target, −{loss} at the stop (round-trip fees of {fees} already included).',
  },
  zone_explain_fees: {
    zh: '其中来回手续费约 {fees}（按买入和卖出两边的成交额估算）。',
    en: 'Round-trip fees are about {fees} (estimated from both the buy and the sell notional).',
  },
  // ---- §16.5 生成结果解释 ----
  zone_explanation_stale: {
    zh: '参数已修改，下面的结论和数字是修改前的；请重新点「按当前策略生成」。',
    en: 'Parameters changed — the verdict and numbers below are from before your edit; press "Generate from strategy" again.',
  },
  zone_result_why: { zh: '为什么？', en: 'Why?' },
  zone_result_pass: { zh: '可以按这个方案开仓。', en: 'You can open this position as planned.' },
  zone_result_warned: {
    zh: '可以开仓，但有 {count} 点需要注意。',
    en: 'You can trade, but {count} point(s) need attention.',
  },
  zone_result_blocked: { zh: '暂时不能开仓：{reason}', en: 'Cannot trade yet: {reason}' },
  zone_result_local: {
    zh: '已按当前策略画出交易区域；还没选账户，暂时算不出手数。',
    en: 'Zone drawn from the strategy; pick an account to calculate the size.',
  },
  zone_result_local_rr_ok: {
    zh: '本地方案的盈亏比 {rr}，不低于该周期档要求的 {min}。',
    en: 'Local reward-to-risk {rr} meets the {min} minimum for this period.',
  },
  zone_result_local_rr_low: {
    zh: '本地方案的盈亏比 {rr}，低于该周期档要求的 {min}，建议把止盈再放远一些。',
    en: 'Local reward-to-risk {rr} is below the {min} minimum — consider a farther target.',
  },
  zone_result_cond_strategy_long: {
    zh: '策略「{name}」在 {time} 给出做多信号，方向与点位跟随这条信号。',
    en: 'Strategy "{name}" signaled long at {time}; the side and levels follow this signal.',
  },
  zone_result_cond_strategy_short: {
    zh: '策略「{name}」在 {time} 给出做空信号，方向与点位跟随这条信号。',
    en: 'Strategy "{name}" signaled short at {time}; the side and levels follow this signal.',
  },
  zone_result_cond_manual_side: {
    zh: '方向是你手动选择的（不来自策略信号）。',
    en: 'The side was chosen manually (not from a strategy signal).',
  },
  zone_result_cond_risk: {
    zh: '这笔最多亏 {loss}（约权益的 {riskPct}）。',
    en: 'Max loss {loss} (about {riskPct} of equity).',
  },
  zone_result_cond_stop_pct: { zh: '止损幅度 {stopPct}。', en: 'Stop distance {stopPct}.' },
  zone_result_cond_rr: {
    zh: '盈亏比 {rr}，达到最低要求 {min}。',
    en: 'Reward-to-risk {rr} meets the {min} minimum.',
  },
  zone_result_cond_margin: {
    zh: '保证金占用 {usage}，在上限 {cap} 以内。',
    en: 'Margin usage {usage} stays within the {cap} cap.',
  },
  zone_result_cond_cash: {
    zh: '保证金 {margin} 不超过权益 {equity}。',
    en: 'Margin {margin} fits within equity {equity}.',
  },
  zone_check_liq_buffer: {
    zh: '止损放得太远：价格会先到强平价再到止损价，止损形同虚设。',
    en: 'The stop is too far: price would hit the liquidation price before the stop, making it useless.',
  },
  zone_check_risk_tier_match: {
    zh: '这笔的风险或仓位超过了当前风险等级允许的上限。',
    en: 'The risk or size exceeds what the current risk tier allows.',
  },
  zone_check_rr_min: {
    zh: '赚得太少：盈亏比低于最低要求，亏一次要赚很多次才能回本。',
    en: 'Reward too small: reward-to-risk is below the minimum — one loss takes many wins to recover.',
  },
  zone_check_min_qty: {
    zh: '按单笔风险算出来的仓位小于最小下单量（止损太远，能买的数量太少）。',
    en: 'The size from your risk budget is below the minimum order quantity (the stop is too far).',
  },
  zone_check_min_notional: {
    zh: '仓位金额太小，达不到最小下单金额。',
    en: 'The order value is below the minimum notional.',
  },
  zone_check_cash_sufficient: {
    zh: '需要的保证金超过了账户权益。',
    en: 'The margin needed exceeds the account equity.',
  },
  zone_check_margin_cap: {
    zh: '保证金占用超过了账户允许的上限。',
    en: 'Margin usage exceeds the account cap.',
  },
  zone_check_entry_outside_zone: { zh: '入场偏离区域', en: 'Entry outside zone' },
  zone_check_stop_distance_deviation: { zh: '止损距离偏离', en: 'Stop distance deviation' },
  zone_check_concentration: { zh: '单标的集中度', en: 'Concentration' },
  zone_check_correlation: { zh: '相关性', en: 'Correlation' },
  zone_check_unknown: {
    zh: '有一项账户规则检查没有通过。',
    en: 'One of the account rule checks failed.',
  },
  zone_result_adjust: { zh: '可以这样调整', en: 'Possible adjustments' },
  zone_adjust_leverage: { zh: '把杠杆改成 {value} 倍', en: 'Change leverage to {value}×' },
  zone_adjust_stop: { zh: '把止损收近到 {value}', en: 'Tighten the stop to {value}' },
  zone_adjust_target: { zh: '把止盈移到 {value}', en: 'Move the target to {value}' },
  zone_adjust_switch: { zh: '换一个入场点', en: 'Try another entry' },
  zone_adjust_give_up: { zh: '放弃这个方案', en: 'Discard this plan' },
  zone_adjust_apply: { zh: '应用', en: 'Apply' },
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
  // ---- 后端信号（需求 B37：信号箭头与 thesis 图例） ----
  market_signal_thesis_trend_exec: { zh: '执行周期趋势', en: 'Exec trend' },
  market_signal_thesis_trend_htf: { zh: '高周期趋势', en: 'HTF trend' },
  market_signal_thesis_trigger: { zh: '触发结构', en: 'Trigger' },
  market_signal_thesis_zone_type: { zh: '区域类型', en: 'Zone type' },
  market_signal_thesis_zone_status: { zh: '区域状态', en: 'Zone status' },
  market_signal_source_unknown: { zh: '未知来源', en: 'Unknown source' },
  market_signal_trend_bull: { zh: '看涨', en: 'Bullish' },
  market_signal_trend_bear: { zh: '看跌', en: 'Bearish' },
  market_signal_trigger_bos: { zh: '突破', en: 'BOS' },
  market_signal_trigger_choch: { zh: '结构反转', en: 'CHoCH' },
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
    zh: '平台内置源码只读；复制为我的策略后，到「概览 → 执行账户」绑定账户才会自动下单。',
    en: 'Read-only; copy it, then bind an account under Overview → Execution account.',
  },
  loading_failed: { zh: '加载失败', en: 'Load failed' },
  loading_general: { zh: '加载中…', en: 'Loading…' },

  // ---- 策略页 ----
  strategies_eyebrow: { zh: '策略实验室', en: 'Strategy Lab' },
  strategies_title: { zh: '策略工作区', en: 'Strategy Workspace' },
  strategies_subtitle: {
    zh: '编写、回测与订阅自动化交易策略。挂载标的与执行配置在模拟盘的「策略订阅」。',
    en: 'Write, backtest and subscribe trading strategies. Instruments and execution live in Paper → Strategy subscriptions.',
  },
  new_strategy: { zh: '新建策略', en: 'New strategy' },
  strategy_list: { zh: '策略列表', en: 'Strategies' },
  platform_strategies: { zh: '平台策略', en: 'Platform Strategies' },
  platform_more_title: { zh: '对照基线与策略组模板', en: 'Baselines & group slot templates' },
  platform_details_show: { zh: '展开详情', en: 'Show details' },
  platform_details_hide: { zh: '收起详情', en: 'Hide details' },
  platform_details_collapsed_hint: {
    zh: '规则、参数说明与只读源码已收起；点击「展开详情」查看，或直接复制后到「交易管理」新建交易。',
    en: 'Rules, parameter details and read-only source are collapsed. Click "Show details" to view, or copy the strategy and create a trade in Trading.',
  },
  tab_about: { zh: '概览', en: 'Overview' },
  tab_code: { zh: '代码', en: 'Code' },
  tab_signals: { zh: '信号', en: 'Signals' },
  tab_backtest: { zh: '回测', en: 'Backtest' },
  tab_screening: { zh: '选标的', en: 'Screener' },
  copy_as_my_strategy: { zh: '复制为我的策略', en: 'Copy as my strategy' },
    copy_and_bind_account: { zh: '复制并绑定账户', en: 'Copy & bind account' },
    copy_and_bind_hint: { zh: '平台策略只读：复制为我的策略后，在「概览 → 执行账户」里绑定账户才会自动下单。', en: 'Read-only: after copying, bind an account under Overview → Execution account to enable orders.' },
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
    zh: '暂无策略。点击右上角「新建策略」创建第一个策略。',
    en: 'No strategies yet. Click "New strategy" in the top right to create your first one.',
  },
  strategies_create_hint: {
    zh: '提交后会立即校验；若语法有误，策略会保存为「错误」状态，可修改后重试。',
    en: 'The strategy is checked on submit; syntax errors save it in ERROR state so you can fix and retry.',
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
    zh: '深币交易接口尚未接入：可先保存连接信息，但暂不支持连通性校验与实盘下单。',
    en: 'The Deepcoin trading API is not available yet: you can save the connection, but connectivity checks and live trading are not supported.',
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

  // ---- §16.4 实时持仓面板 ----
  live_pos_card_title: { zh: '当前持仓', en: 'Current positions' },
  live_pos_no_account: {
    zh: '先选择一个账户，这里会显示它的实时持仓。',
    en: 'Pick an account first — its live positions will show up here.',
  },
  live_pos_empty: {
    zh: '当前没有持仓。下单成交后会在这里实时显示。',
    en: 'No positions yet. They will appear here in real time once an order is filled.',
  },
  live_pos_loading: { zh: '持仓加载中…', en: 'Loading positions…' },
  live_pos_load_failed: { zh: '持仓加载失败', en: 'Failed to load positions' },
  live_pos_retry: { zh: '重试', en: 'Retry' },
  live_pos_col_instrument: { zh: '标的', en: 'Instrument' },
  live_pos_col_side: { zh: '方向', en: 'Side' },
  live_pos_col_qty: { zh: '数量', en: 'Qty' },
  live_pos_col_avg_price: { zh: '开仓均价', en: 'Avg entry' },
  live_pos_col_mark_price: { zh: '现价', en: 'Last price' },
  live_pos_col_pnl: { zh: '浮动盈亏', en: 'Unrealized PnL' },
  live_pos_col_sl_tp: { zh: '止损 / 止盈', en: 'Stop / Target' },
  live_pos_col_source: { zh: '来源', en: 'Source' },
  live_pos_col_actions: { zh: '操作', en: 'Actions' },
  live_pos_sl_tp_none_title: {
    zh: '由已执行的计划带入；这里没有值表示这笔持仓不带止损 / 止盈。',
    en: 'Brought in by the executed plan; empty means this position has no stop / target.',
  },
  live_pos_mark_candle_title: {
    zh: '现价取最新收盘价，随行情刷新。',
    en: 'Last price = the latest close, refreshed with the market.',
  },
  live_pos_mark_avg_title: {
    zh: '暂时取不到最新收盘价，现价用开仓均价代填（带 * 号），盈亏暂时为 0。',
    en: 'Latest close unavailable — the avg entry price (marked *) is used for now, so PnL shows 0.',
  },
  live_pos_mark_na_title: {
    zh: '暂时取不到现价：当前后端版本没有这个字段，升级后可显示现价与浮盈。',
    en: 'Last price unavailable: this backend version does not provide it yet — it will show after the backend upgrade.',
  },
  live_pos_source_fills_title: {
    zh: '由成交累积（{count} 笔成交，最近 {date}）。',
    en: 'Accumulated from fills ({count} fills, last on {date}).',
  },
  live_pos_source_legacy_title: {
    zh: '历史数据（没有成交记录），多为此前测试或导入留下。',
    en: 'Historical data (no fill records), usually left by earlier tests or imports.',
  },
  live_pos_close: { zh: '平仓', en: 'Close' },
  live_pos_force_delete: { zh: '强制删除', en: 'Force delete' },
  live_pos_total_market_value: { zh: '持仓市值', en: 'Position value' },
  live_pos_total_pnl: { zh: '浮动盈亏合计', en: 'Total unrealized PnL' },
  live_pos_col_leverage: { zh: '杠杆', en: 'Leverage' },
  live_pos_col_margin: { zh: '保证金', en: 'Margin' },
  live_pos_col_liquidation: { zh: '强平价', en: 'Liquidation' },
  live_pos_col_margin_return: { zh: '保证金收益率', en: 'Margin return' },

  // ---- 模拟盘做空与杠杆（下单表单；仅 marginTrading 账户出现） ----
  paper_order_direction: { zh: '开仓方向', en: 'Open direction' },
  paper_order_action_long: { zh: '做多', en: 'Long' },
  paper_order_action_short: { zh: '开空', en: 'Short' },
  paper_order_leverage: { zh: '杠杆', en: 'Leverage' },
  paper_order_leverage_option: { zh: '{value} 倍', en: '{value}×' },
  paper_order_margin_estimate: { zh: '预计占用保证金', en: 'Estimated margin' },
  paper_order_margin_hint: {
    zh: '保证金 = 数量 × 价格 ÷ 杠杆；逐仓，多空可并存。',
    en: 'Margin = qty × price ÷ leverage. Isolated margin; long and short positions may coexist.',
  },
  paper_order_leverage_invalid: {
    zh: '杠杆须为 1 到 10 之间的整数。',
    en: 'Leverage must be an integer between 1 and 10.',
  },

  // ---- §16.4 / §16.6 平仓弹窗 ----
  paper_close_title: { zh: '平仓', en: 'Close position' },
  paper_close_qty_label: { zh: '平仓数量', en: 'Qty to close' },
  paper_close_qty_hint: {
    zh: '已按全部持仓填好，可改成部分平仓。',
    en: 'Pre-filled with the whole position — edit to close partially.',
  },
  paper_close_qty_cn_lots: {
    zh: 'A 股须为 100 股整数倍，且不超过持仓数量。',
    en: 'Must be a multiple of 100 shares and no more than the position.',
  },
  paper_close_price_label: { zh: '成交价', en: 'Fill price' },
  paper_close_price_hint: {
    zh: '模拟盘按这个价格成交；留空按现价。',
    en: 'The paper engine fills at exactly this price; leave empty for the last price.',
  },
  paper_close_proceeds: { zh: '预计回收金额', en: 'Estimated proceeds' },
  paper_close_pnl: { zh: '本次盈亏', en: 'PnL of this close' },
  paper_close_qty_not_positive: {
    zh: '平仓数量须大于 0。',
    en: 'Qty to close must be greater than 0.',
  },
  paper_close_qty_over: {
    zh: '平仓数量不能超过持仓数量。',
    en: 'Qty to close cannot exceed the position size.',
  },
  paper_close_price_not_positive: {
    zh: '成交价须大于 0。',
    en: 'Fill price must be greater than 0.',
  },
  paper_close_submit: { zh: '提交平仓单', en: 'Submit close order' },
  paper_close_submitting: { zh: '提交中…', en: 'Submitting…' },
  paper_close_ok: {
    zh: '平仓单已提交，等待成交；成交后持仓会立刻消失。',
    en: 'Close order submitted — the position will disappear as soon as it fills.',
  },

  // ---- §16.6 测试账户与清理入口 ----
  paper_test_badge: { zh: '测试账户', en: 'Test account' },
  paper_test_badge_title: {
    zh: '测试账户可以「强制删除」单条持仓，删除账户时可以「连同持仓删除」。',
    en: 'Test accounts can force-delete individual positions and delete the account together with its positions.',
  },
  paper_test_mark: { zh: '标记为测试账户', en: 'Mark as test account' },
  paper_test_unmark: { zh: '取消测试标记', en: 'Unmark test account' },
  paper_test_mark_confirm: {
    zh: '确定把这个账户标记为测试账户？标记后可以强制删除单条持仓、删除账户时可以连同持仓一起删除。',
    en: 'Mark this account as a test account? Test accounts can force-delete positions and delete the account together with its positions.',
  },
  paper_test_unmark_confirm: {
    zh: '确定取消测试标记？取消后不再提供「强制删除持仓」「连同持仓删除账户」入口。',
    en: 'Remove the test mark? The force-delete entries will disappear afterwards.',
  },
  paper_test_mark_ok: { zh: '已标记为测试账户。', en: 'Marked as test account.' },
  paper_test_unmark_ok: { zh: '已取消测试标记。', en: 'Test mark removed.' },
  paper_force_delete_pos_confirm: {
    zh: '确定强制删除持仓「{instrument}」？只删除这条持仓记录、不结算现金，请确认它是测试数据。',
    en: 'Force-delete the position "{instrument}"? This removes the position record only — no cash settlement. Make sure it is test data.',
  },
  paper_force_delete_ok: { zh: '已强制删除该持仓。', en: 'Position deleted.' },
  paper_delete_force_btn: { zh: '连同持仓删除', en: 'Delete with positions' },
  paper_delete_force_confirm: {
    zh: '确定删除账户「{name}」？将同时删除 {count} 条持仓和全部订单记录，且不可恢复。',
    en: 'Delete account "{name}"? This also removes {count} position(s) and all order records. This cannot be undone.',
  },
  paper_delete_force_prompt: {
    zh: '请输入账户名「{name}」以确认删除（输入错误或不填则不会删除）。',
    en: 'Type the account name "{name}" to confirm deletion (anything else cancels it).',
  },
  paper_delete_force_ok: {
    zh: '已删除账户及其持仓。',
    en: 'Account and its positions deleted.',
  },

  // ---- §16.6 操作记录（审计） ----
  paper_audit_title: { zh: '操作记录', en: 'Activity log' },
  paper_audit_col_action: { zh: '操作', en: 'Action' },
  paper_audit_col_detail: { zh: '详情', en: 'Detail' },
  paper_audit_empty: { zh: '暂无记录。', en: 'No entries yet.' },
  paper_audit_load_failed: { zh: '操作记录加载失败。', en: 'Failed to load the activity log.' },

  // ---- §16.6 持仓来源说明 ----
  paper_help_summary: {
    zh: '持仓从哪里来？删不掉怎么办？',
    en: 'Where do positions come from? What if one cannot be removed?',
  },
  paper_help_body: {
    zh: '持仓记录保存在模拟盘的持仓表里：页面顶部选中的账户就是归属账户，下方表格逐条列出它的持仓，每条都能看到来源（成交累积 / 历史数据）。\n多头持仓由买入成交逐笔累积、卖出成交逐笔抵扣；空头持仓相反，由卖出成交累积、买入成交抵扣（仅加密货币账户可开空）。数量归零后这条记录才消失。所以「删不掉」通常只是因为还有剩余数量。\n清理方式一「平仓」：所有账户都可以用。填数量提交平仓单（A 股须为 100 股整数倍），撮合成交后持仓消失。\n清理方式二：先点「标记为测试账户」，然后可以「强制删除」单条持仓，或删除账户时选择「连同持仓删除」。\n历史留下的账户（名称以 e2e- / chart-ref- / test / smoke- / pytest- 开头、含「测试」、名为 agent-paper 或未命名）会被自动标记为测试账户。',
    en: 'Position records live in the paper position table: the account selected at the top is the owning account, and the table below lists its positions one by one, each with its source (fills / history).\nA long position grows with every buy fill and shrinks with every sell fill; a short position is the reverse — it grows on sells and shrinks on buys (short selling is available on crypto accounts only). A record disappears only when the quantity reaches zero. "Cannot delete" usually just means there is quantity left.\nCleanup option 1 — Close: available to every account. Submit a close order with a quantity (A-Share must be a multiple of 100 shares); the position disappears once the order fills.\nCleanup option 2 — mark the account as a test account, then force-delete individual positions, or delete the account "with its positions".\nLegacy accounts (names starting with e2e- / chart-ref- / test / smoke- / pytest-, names containing 测试, or named agent-paper / unnamed) are marked as test accounts automatically.',
  },
  live_pos_stale_error: {
    zh: '刷新失败，显示的是上一次的数据：{reason}',
    en: 'Refresh failed — showing the last known data: {reason}',
  },

  // ---- §16.7 提醒中心：分类查询 + 全中文 + 理由详情 ----
  alerts_events_title: { zh: '事件', en: 'Events' },
  alerts_unread_only: { zh: '只看未读', en: 'Unread only' },
  alerts_mark_all_read: { zh: '全部标记已读', en: 'Mark all as read' },
  alerts_mark_all_ok: { zh: '已标记 {n} 条为已读。', en: 'Marked {n} alerts as read.' },
  alerts_filter_level: { zh: '级别', en: 'Level' },
  alerts_filter_level_all: { zh: '全部', en: 'All' },
  alerts_filter_market: { zh: '市场', en: 'Market' },
  alerts_filter_market_all: { zh: '全部市场', en: 'All markets' },
  alerts_filter_instrument: { zh: '标的', en: 'Instrument' },
  alerts_filter_instrument_all: { zh: '全部标的', en: 'All instruments' },
  alerts_filter_type: { zh: '类型', en: 'Type' },
  alerts_filter_type_all: { zh: '全部类型', en: 'All types' },
  alerts_filter_range: { zh: '时间', en: 'Time' },
  alerts_range_all: { zh: '全部时间', en: 'All time' },
  alerts_range_today: { zh: '今天', en: 'Today' },
  alerts_range_7d: { zh: '近 7 天', en: 'Last 7 days' },
  alerts_range_30d: { zh: '近 30 天', en: 'Last 30 days' },
  alerts_range_custom: { zh: '自定义', en: 'Custom' },
  alerts_filter_from: { zh: '开始时间', en: 'From' },
  alerts_filter_to: { zh: '结束时间', en: 'To' },
  alerts_range_error: {
    zh: '自定义时间没有生效：开始和结束都要填写，且开始要早于结束。请补全两边时间后重新选择「自定义」。',
    en: 'Custom range not applied: both the start and end are required, and the start must be earlier than the end. Fill in both and pick Custom again.',
  },
  alerts_q_placeholder: { zh: '搜索标题或内容', en: 'Search title or body' },
  alerts_filter_clear: { zh: '清除筛选', en: 'Clear filters' },
  alerts_legacy_notice: {
    zh: '分类筛选需要后端升级到最新版本后生效，当前只能用「级别」和「只看未读」。',
    en: 'Category filters need the backend upgraded to the latest version. Only Level and Unread-only work for now.',
  },
  alerts_result_summary: { zh: '共 {total} 条 · 未读 {unread} 条', en: '{total} alerts · {unread} unread' },
  alerts_loading: { zh: '加载中…', en: 'Loading…' },
  alerts_load_failed: {
    zh: '提醒没有加载出来：可能是网络中断或服务暂时不可用。请稍后点「重试」再试一次。',
    en: 'The alerts did not load — the network may have dropped or the service is temporarily unavailable. Wait a moment and try Retry.',
  },
  alerts_retry: { zh: '重试', en: 'Retry' },
  alerts_empty: { zh: '暂无提醒', en: 'No alerts yet' },
  alerts_empty_filtered: { zh: '没有符合条件的提醒', en: 'No alerts match the filters' },
  alerts_col_level: { zh: '级别', en: 'Level' },
  alerts_col_content: { zh: '内容', en: 'Content' },
  alerts_col_type: { zh: '类型', en: 'Type' },
  alerts_col_status: { zh: '状态', en: 'Status' },
  alerts_col_time: { zh: '时间', en: 'Time' },
  alerts_col_actions: { zh: '操作', en: 'Actions' },
  alerts_reason_btn: { zh: '理由', en: 'Why' },
  alerts_detail_trigger: { zh: '触发条件', en: 'Trigger' },
  alerts_detail_facts: { zh: '关键数值', en: 'Key numbers' },
  alerts_detail_source: { zh: '来源', en: 'Source' },
  alerts_detail_action: { zh: '建议动作', en: 'Suggested action' },
  alerts_detail_raw: { zh: '原文', en: 'Raw text' },
  alerts_detail_missing: {
    zh: '这条提醒没有结构化详情，下方显示原始内容。',
    en: 'This alert has no structured details — the raw text is shown below.',
  },
  alerts_open_link: { zh: '打开', en: 'Open' },
  alerts_mark_read: { zh: '标为已读', en: 'Mark as read' },
  alerts_page_size_aria: { zh: '每页条数', en: 'Page size' },
  alerts_per_page: { zh: '每页 {n} 条', en: '{n} per page' },
  alerts_page_info: { zh: '共 {total} 条 · 第 {page} / {pages} 页', en: '{total} alerts · page {page} of {pages}' },
  alerts_prev_page: { zh: '上一页', en: 'Previous' },
  alerts_next_page: { zh: '下一页', en: 'Next' },
  // 走查 X3：总数为 0 时不显示页码
  alerts_page_info_empty: { zh: '共 0 条', en: '0 alerts' },
  // 走查 X5：操作记录改为全部账户，新增「账户」列与未命名兜底
  paper_audit_col_account: { zh: '账户', en: 'Account' },
  paper_audit_account_unnamed: { zh: '未命名账户', en: 'Unnamed account' },
  // 走查 P1：审计列表分页
  paper_audit_load_more: { zh: '加载更多', en: 'Load more' },
  paper_audit_total: { zh: '共 {total} 条记录', en: '{total} records' },
  paper_audit_retry: { zh: '重试', en: 'Retry' },

  // ---- 账户管理（阶段一）：列表 / 筛选 / 分页 ----
  accounts_upgrade_notice: {
    zh: '账户管理的新功能需要后端升级后可用；当前原有功能照常使用。',
    en: 'New account-management features need a backend upgrade first; everything else keeps working.',
  },
  accounts_search_placeholder: { zh: '搜索账户名称', en: 'Search account name' },
  accounts_filter_category: { zh: '类别', en: 'Category' },
  accounts_filter_mode: { zh: '模式', en: 'Mode' },
  accounts_filter_status: { zh: '状态', en: 'Status' },
  accounts_filter_all: { zh: '全部', en: 'All' },
  accounts_sort_label: { zh: '排序', en: 'Sort' },
  accounts_sort_created: { zh: '创建时间（最新）', en: 'Newest first' },
  accounts_sort_equity_desc: { zh: '权益（高→低）', en: 'Equity (high → low)' },
  accounts_sort_equity_asc: { zh: '权益（低→高）', en: 'Equity (low → high)' },
  accounts_row_equity: { zh: '权益', en: 'Equity' },
  accounts_row_available: { zh: '可用', en: 'Available' },
  accounts_empty_filtered: { zh: '没有符合条件的账户', en: 'No accounts match the filters' },
  accounts_other_market_hint: {
    zh: '{market}市场还有 {count} 个账户，切换查看',
    en: '{count} more account(s) in {market}; switch to view',
  },
  accounts_page_prev: { zh: '上一页', en: 'Previous' },
  accounts_page_next: { zh: '下一页', en: 'Next' },
  accounts_page_info: {
    zh: '共 {total} 个 · 第 {page} / {pages} 页',
    en: '{total} accounts · page {page} of {pages}',
  },
  accounts_action_failed: { zh: '操作失败', en: 'Operation failed' },
  accounts_action_confirm: { zh: '确认', en: 'Confirm' },

  // ---- 三步新建账户 ----
  accounts_create_title: { zh: '新建账户', en: 'Create account' },
  accounts_create_step_category: { zh: '第 1 步 · 选择类别', en: 'Step 1 · Pick a category' },
  accounts_create_step_mode: { zh: '第 2 步 · 选择模式', en: 'Step 2 · Pick a mode' },
  accounts_create_step_info: { zh: '第 3 步 · 填写信息', en: 'Step 3 · Details' },
  accounts_create_next: { zh: '下一步', en: 'Next' },
  accounts_create_back: { zh: '上一步', en: 'Back' },
  accounts_cat_own_desc: {
    zh: '平台内部的模拟资金账户，不连接外部机构。',
    en: 'A paper account inside the platform — no external institution.',
  },
  accounts_cat_crypto_desc: {
    zh: '连接交易所的账户，可模拟或实盘。',
    en: 'An exchange-linked account, paper or live.',
  },
  accounts_cat_ashare_unavailable: { zh: '暂未开放', en: 'Not available yet' },
  accounts_cat_ashare_hint: {
    zh: 'A 股的模拟需求可用「自有账户 · A 股市场」承接。',
    en: 'For A-Share paper trading, use an own account with the A-Share market.',
  },
  accounts_mode_own_fixed: {
    zh: '自有账户固定为模拟，不需要选择。',
    en: 'Own accounts are paper-only; nothing to choose.',
  },
  accounts_mode_paper_hint: {
    zh: '模拟使用平台自己的撮合，不动真实资金。',
    en: 'Paper uses the platform matching engine — real money is never touched.',
  },
  accounts_mode_live_hint: {
    zh: '实盘对接真实资金账户：需要录入交易所授权，交易动作会影响真实资金。',
    en: 'Live connects a real funds account: exchange authorization is required and orders affect real money.',
  },
  accounts_field_name: { zh: '名称', en: 'Name' },
  accounts_field_name_required: { zh: '名称必填', en: 'Name is required' },
  accounts_field_market: { zh: '市场', en: 'Market' },
  accounts_cash_label: { zh: '金额', en: 'Amount' },
  accounts_cash_paper_label: { zh: '虚拟资金', en: 'Virtual funds' },
  accounts_cash_live_label: { zh: '金额（手动录入）', en: 'Amount (entered manually)' },
  accounts_cash_live_hint: {
    zh: '实盘余额以交易所为准；适配器就绪前先手动录入。',
    en: 'A live balance comes from the exchange; enter it manually until the adapter is ready.',
  },
  accounts_cash_invalid: { zh: '金额须大于 0', en: 'Amount must be greater than 0' },
  accounts_field_venue: { zh: '交易所', en: 'Exchange' },
  accounts_venue_required: { zh: '请选择交易所', en: 'Pick an exchange' },
  accounts_field_network: { zh: '网络', en: 'Network' },
  accounts_auth_source_new: { zh: '新录 API Key', en: 'New API key' },
  accounts_auth_source_existing: { zh: '复用已有连接', en: 'Reuse existing connection' },
  accounts_conn_none_reusable: {
    zh: '该交易所暂无可复用的连接，请新录 API Key',
    en: 'No reusable connection for this exchange yet — enter a new API key.',
  },
  accounts_conn_pick_required: {
    zh: '请选择一个要复用的连接',
    en: 'Pick a connection to reuse',
  },
  accounts_conn_load_failed: {
    zh: '连接列表加载失败，请改用「新录 API Key」。',
    en: 'Failed to load connections — enter a new API key instead.',
  },
  accounts_field_api_key: { zh: 'API Key', en: 'API Key' },
  accounts_field_api_secret: { zh: 'Secret Key', en: 'Secret Key' },
  accounts_field_passphrase: { zh: 'Passphrase（口令）', en: 'Passphrase' },
  accounts_field_notes: { zh: '备注（选填）', en: 'Notes (optional)' },
  accounts_auth_keys_required: {
    zh: '请填写 API Key 和 Secret Key',
    en: 'API Key and Secret Key are required',
  },
  accounts_auth_passphrase_required: {
    zh: '该交易所需要 Passphrase（口令）',
    en: 'This exchange requires a passphrase',
  },
  accounts_live_ack_label: {
    zh: '我已了解：本平台只申请交易与只读权限，不申请提现和划转。',
    en: 'I understand: this platform only requests trade and read-only permissions — never withdrawals or transfers.',
  },
  accounts_live_ack_required: {
    zh: '请先勾选确认权限说明',
    en: 'Please confirm the permission note first',
  },
  accounts_guide_toggle: { zh: '如何获取 API Key？', en: 'How to get an API Key?' },
  accounts_guide_deepcoin: {
    zh: '1. 登录深币官网，点右上角头像，进入【账户设置】→【API 管理】（需先绑定手机号和邮箱）。\n2. 点【创建API】，填写备注名和密码（6–18 位，含大小写字母、数字和特殊符号）。\n3. 绑定 IP 地址：填平台出口 IP（多个用半角逗号分隔）。\n4. 权限勾选【交易】（不要勾选提现）。\n5. 输入手机或邮箱验证码提交，拿到 APIKey、SecretKey 和 Passphrase（创建时自己设的密码，忘了只能重建）。',
    en: '1. Sign in to Deepcoin, open the avatar menu, go to Account settings → API management (a phone and email must be bound first).\n2. Click Create API, fill in the label and the passphrase (6–18 chars with upper/lowercase letters, digits and symbols).\n3. Bind IP addresses: use the platform egress IPs below (comma-separated).\n4. Tick the Trade permission (never withdrawals).\n5. Submit the verification code; keep the APIKey, SecretKey and the passphrase you set (it cannot be recovered).',
  },
  accounts_guide_binance: {
    zh: '1. 登录币安，点右上角头像，进入【账户】→【API 管理】。\n2. 点【创建API】，填写标签并完成两步验证。\n3. 选择「系统生成（HMAC）」，拿到 API Key 和 Secret Key。\n4. 权限勾选「读取」和「现货交易」，不要勾选提现；建议绑定平台出口 IP。',
    en: '1. Sign in to Binance, open the avatar menu, go to Account → API Management.\n2. Click Create API, set a label and finish two-factor verification.\n3. Choose System generated (HMAC) to get an API Key and Secret Key.\n4. Enable Read and Spot Trading (never withdrawals); binding the platform egress IPs is recommended.',
  },
  accounts_guide_okx: {
    zh: '1. 登录 OKX，点右上角头像，进入【API 管理】。\n2. 创建 API，填写名称并自设口令（Passphrase）。\n3. 权限选择「交易」，不要勾选提现和划转；建议绑定平台出口 IP。\n4. 完全验证后，把 API Key、Secret Key、Passphrase 填到本页。',
    en: '1. Sign in to OKX, open the avatar menu, go to API management.\n2. Create an API, set a name and your own passphrase.\n3. Choose the Trade permission (never withdrawals or transfers); binding the platform egress IPs is recommended.\n4. After full verification, fill the API Key, Secret Key and Passphrase here.',
  },
  accounts_egress_title: { zh: '平台出口 IP', en: 'Platform egress IPs' },
  accounts_egress_hint: {
    zh: '在交易所给 API Key 绑定 IP 时，填写下面的平台出口 IP。',
    en: 'Bind these platform egress IPs to your API key at the exchange.',
  },
  accounts_egress_empty: {
    zh: '请联系管理员获取平台出口 IP',
    en: 'Please contact the administrator for the platform egress IPs',
  },
  accounts_doc_link: { zh: '官方文档', en: 'Official docs' },
  accounts_help_link: { zh: '帮助中心', en: 'Help center' },
  accounts_create_submit: { zh: '创建账户', en: 'Create account' },
  accounts_create_failed: { zh: '创建失败', en: 'Failed to create account' },

  // ---- 冻结 / 解冻 ----
  accounts_freeze_btn: { zh: '冻结', en: 'Freeze' },
  accounts_unfreeze_btn: { zh: '解冻', en: 'Unfreeze' },
  accounts_freeze_title: { zh: '冻结账户', en: 'Freeze account' },
  accounts_unfreeze_title: { zh: '解冻账户', en: 'Unfreeze account' },
  accounts_freeze_body: {
    zh: '冻结后停止这个账户的一切新开仓和自动交易；持仓查看、平仓、撤单、改备注和授权不受影响。',
    en: 'Freezing stops all new orders and auto trading on this account; viewing, closing, cancelling, notes and authorization still work.',
  },
  accounts_unfreeze_body: {
    zh: '解冻后恢复开仓。因冻结而暂停的交易不会自动恢复，需要到「交易管理」里恢复。实盘账户需要授权有效才能解冻。',
    en: 'Unfreezing restores new orders. Trades paused by the freeze do not resume automatically — restore them in Trading Management. Live accounts need an active authorization to unfreeze.',
  },
  accounts_freeze_confirm: { zh: '确认冻结「{name}」？', en: 'Freeze "{name}"?' },
  accounts_unfreeze_confirm: { zh: '确认解冻「{name}」？', en: 'Unfreeze "{name}"?' },
  accounts_freeze_reason_label: { zh: '原因', en: 'Reason' },
  accounts_freeze_reason_placeholder: { zh: '可补充说明（选填）', en: 'Optional details' },
  accounts_freeze_reason_watch: { zh: '暂停观察', en: 'Pause for review' },
  accounts_freeze_reason_rekey: { zh: '密钥更换', en: 'Key rotation' },
  accounts_freeze_reason_security: { zh: '安全事件', en: 'Security incident' },
  accounts_freeze_reason_other: { zh: '其他', en: 'Other' },
  accounts_freeze_cancel_orders: { zh: '同时撤销未成交挂单', en: 'Also cancel unfilled orders' },
  accounts_freeze_ok: {
    zh: '已冻结账户，撤销未成交挂单 {count} 笔。',
    en: 'Account frozen; {count} unfilled order(s) cancelled.',
  },
  accounts_freeze_ok_none: {
    zh: '已冻结账户，没有需要撤销的挂单。',
    en: 'Account frozen — nothing to cancel.',
  },
  accounts_freeze_live_open: {
    zh: '已冻结账户，但交易所在途挂单 {count} 笔未能自动撤销，请到交易所手动撤单。',
    en: 'Account frozen, but {count} open order(s) on the exchange could not be cancelled automatically — cancel them at the exchange.',
  },
  accounts_unfreeze_ok: { zh: '已解冻。', en: 'Account unfrozen.' },
  accounts_unfreeze_auth_hint: {
    zh: '实盘账户需要授权有效才能解冻，请先重新授权并校验。',
    en: 'Live accounts need an active authorization to unfreeze — re-authorize and verify first.',
  },
  accounts_frozen_banner: {
    zh: '账户已冻结：不能开新仓与自动交易，只能平仓 / 减仓。',
    en: 'Account frozen: no new orders or auto trading — closing / reducing only.',
  },
  accounts_frozen_reason: { zh: '冻结原因', en: 'Frozen reason' },
  accounts_frozen_at: { zh: '冻结时间', en: 'Frozen at' },

  // ---- 资金（入金 / 出金 / 重置 + 流水） ----
  accounts_cash_title: { zh: '资金', en: 'Funds' },
  accounts_cash_balance: { zh: '余额', en: 'Balance' },
  accounts_balance_source_label: { zh: '余额来源', en: 'Balance source' },
  accounts_cash_deposit: { zh: '入金', en: 'Deposit' },
  accounts_cash_withdraw: { zh: '出金', en: 'Withdraw' },
  accounts_cash_reset: { zh: '重置', en: 'Reset' },
  accounts_cash_withdraw_hint: {
    zh: '出金后余额不能低于已分配给策略的资金；不够时会被拒绝并提示该金额。',
    en: 'After a withdrawal the balance must stay above the funds allocated to strategies; otherwise it is rejected with that amount.',
  },
  accounts_cash_deposit_confirm: {
    zh: '确认入金 {amount} {currency}？',
    en: 'Deposit {amount} {currency}?',
  },
  accounts_cash_withdraw_confirm: {
    zh: '确认出金 {amount} {currency}？出金后余额不能低于已分配给策略的资金。',
    en: 'Withdraw {amount} {currency}? The balance must stay above the funds allocated to strategies.',
  },
  accounts_cash_reset_confirm: {
    zh: '确认把余额重置为 {amount} {currency}？原余额会被覆盖。',
    en: 'Reset the balance to {amount} {currency}? The current balance will be overwritten.',
  },
  accounts_cash_deposit_ok: { zh: '入金完成。', en: 'Deposit completed.' },
  accounts_cash_withdraw_ok: { zh: '出金完成。', en: 'Withdrawal completed.' },
  accounts_cash_reset_ok: { zh: '余额已重置。', en: 'Balance reset.' },
  accounts_cash_live_only_reset: {
    zh: '实盘账户余额以交易所为准，只支持重置。',
    en: 'A live account balance comes from the exchange — only reset is available.',
  },
  accounts_cash_frozen_hint: {
    zh: '冻结期间不能入金 / 出金 / 重置。',
    en: 'Deposits, withdrawals and resets are disabled while frozen.',
  },
  accounts_ledger_title: { zh: '资金流水', en: 'Cash ledger' },
  accounts_ledger_empty: { zh: '暂无资金流水。', en: 'No cash movements yet.' },
  accounts_ledger_col_type: { zh: '类型', en: 'Type' },
  accounts_ledger_col_amount: { zh: '变动金额', en: 'Change' },
  accounts_ledger_col_balance_after: { zh: '变动后余额', en: 'Balance after' },
  accounts_ledger_col_note: { zh: '备注', en: 'Note' },

  // ---- 授权（仅实盘币圈账户） ----
  accounts_auth_title: { zh: '授权', en: 'Authorization' },
  accounts_auth_last_verified: { zh: '最近校验', en: 'Last verified' },
  accounts_auth_last_error: { zh: '最近错误', en: 'Last error' },
  accounts_auth_invalid_notice: {
    zh: '授权已失效：实盘下单被暂停。请重新授权并校验。',
    en: 'Authorization is invalid: live orders are paused. Re-authorize and verify.',
  },
  accounts_auth_pending_notice: {
    zh: '授权待校验：校验通过前不能实盘下单。',
    en: 'Authorization is pending: live orders stay disabled until it verifies.',
  },
  accounts_auth_unconfigured_notice: {
    zh: '还没有录入授权信息，实盘下单不可用。',
    en: 'No authorization yet — live orders are unavailable.',
  },
  accounts_reauth_title: { zh: '重新授权', en: 'Re-authorize' },
  accounts_reauth_hint: {
    zh: '密钥加密保存、永不回显，提交后输入框清空。Passphrase 在交易所忘记后找不回，需先在交易所重建 Key。',
    en: 'Keys are encrypted and never shown; inputs are cleared after submit. A forgotten passphrase cannot be recovered — recreate the key at the exchange first.',
  },
  accounts_auth_submit: { zh: '保存授权', en: 'Save authorization' },
  accounts_auth_saved: {
    zh: '已保存新授权，状态变为「待校验」。',
    en: 'Authorization saved — status is now pending verification.',
  },
  accounts_auth_test_btn: { zh: '测试连接', en: 'Test connection' },
  accounts_auth_test_ok: { zh: '校验通过。', en: 'Verification passed.' },
  accounts_auth_test_unsupported: {
    zh: '该交易所暂不支持连通性校验：密钥可先保存，校验与实盘下单将在接口接入后开放。',
    en: 'Connectivity checks are not supported for this exchange yet: you can save keys now, and verification plus live trading will unlock once the integration ships.',
  },
  accounts_auth_adapter_pending: {
    zh: '接口未接入',
    en: 'Integration pending',
  },

  // ---- 实盘账户下单限制 / 备注编辑 ----
  accounts_order_live_locked: {
    zh: '实盘账户只能下实盘单。',
    en: 'Live accounts can only place live orders.',
  },
  accounts_order_auth_required: {
    zh: '授权未生效，暂时不能下单：请先完成授权与校验。',
    en: 'Authorization is not active yet — orders are disabled until it verifies.',
  },
  accounts_order_frozen_hint: {
    zh: '账户已冻结，只能平仓/减仓。',
    en: 'Account frozen — only closing / reducing positions.',
  },
  accounts_order_connection_bound: {
    zh: '使用账户绑定的交易所连接',
    en: 'Using the exchange connection bound to this account',
  },
  accounts_notes_label: { zh: '备注', en: 'Notes' },
  accounts_notes_placeholder: {
    zh: '记录这个账户的用途、机构等',
    en: 'What is this account for?',
  },
  accounts_rename_saved: { zh: '已保存。', en: 'Saved.' },
  accounts_rename_failed: { zh: '保存失败', en: 'Failed to save' },

  // ---- 账户级每边手续费率（A02，仅用于估算） ----
  account_fee_rate_label: { zh: '每边手续费率（%）', en: 'Fee rate per side (%)' },
  account_fee_rate_placeholder: { zh: '默认 0.05%', en: 'Default 0.05%' },
  account_fee_rate_hint: {
    zh: '留空使用默认费率；只用于仓位计算与盈亏估算，不会实际扣费。',
    en: 'Leave empty to use the default rate; it only feeds position sizing and P&L estimates — no real fee is charged.',
  },
  account_fee_rate_invalid: { zh: '不是数字', en: 'Not a number' },
  account_fee_rate_range: {
    zh: '超出范围：须大于等于 0 且小于 100%',
    en: 'Out of range: must be ≥ 0 and < 100%',
  },
  account_fee_rate_precision: {
    zh: '小数位过多：最多 4 位小数',
    en: 'Too many decimals: at most 4 decimal places',
  },
  account_fee_rate_default: { zh: '默认费率', en: 'Default rate' },
  account_fee_rate_row_label: { zh: '费率', en: 'Fee' },

  accounts_delete_live_prompt: {
    zh: '该账户是实盘账户：删除后，绑定的交易所授权会一并清除。请输入账户名「{name}」以确认删除（输入错误或不填则不会删除）。',
    en: 'This is a live account: deleting it also removes the bound exchange authorization. Type the account name "{name}" to confirm (anything else cancels).',
  },

  // ---- 设置页：交易所连接只读 + 跳转（Q-9） ----
  settings_conn_readonly_note: {
    zh: '此处只读展示；新增、授权与校验请到「账户」页的实盘账户操作。',
    en: 'Read-only here; create, authorize and verify connections from a live account on the Accounts page.',
  },
  settings_conn_goto_accounts: { zh: '前往「账户」页', en: 'Go to Accounts' },

  // ---- 交易管理（阶段二，需求 §5；Q-10/Q-11/Q-13） ----
  trades_page_title: { zh: '交易管理', en: 'Trading' },
  trades_page_sub: {
    zh: '一个交易 = 账户 + 策略 + 标的 + 周期 + 金额；开启后按策略自动运行。',
    en: 'A trade = account + strategy + instrument + interval + amount; enable it to run the strategy automatically.',
  },
  trades_backend_upgrade: {
    zh: '交易管理需要后端升级后可用。当前后端还没有交易管理接口，升级部署后即可新建与开启交易。',
    en: 'Trading requires a backend upgrade. The current backend has no trading API yet — deploy the new backend to create and enable trades.',
  },
  trades_loading: { zh: '加载中…', en: 'Loading…' },
  trades_error_generic: { zh: '交易管理加载失败，请稍后重试', en: 'Failed to load trading — please retry' },
  trades_summary_running: { zh: '运行中', en: 'Running' },
  trades_summary_paused: { zh: '已暂停', en: 'Paused' },
  trades_summary_shadow: { zh: '影子运行', en: 'Shadow' },
  trades_summary_off: { zh: '未开启', en: 'Off' },
  trades_summary_today_orders: { zh: '今日订单数', en: 'Orders today' },
  trades_summary_today_pnl: { zh: '今日盈亏', en: 'P&L today' },
  trades_summary_total_pnl: { zh: '累计盈亏', en: 'Total P&L' },
  trades_summary_pnl_breakdown: {
    zh: '已实现 {realized} · 浮动 {unrealized} · 手续费 {fees}',
    en: 'Realized {realized} · Unrealized {unrealized} · Fees {fees}',
  },
  trades_summary_win_rate_context: {
    zh: '已平仓 {closed} 笔 · 盈利 {wins} 笔',
    en: '{closed} closed · {wins} winners',
  },
  trades_create_btn: { zh: '新建交易', en: 'New trade' },
  trades_filter_status: { zh: '状态', en: 'Status' },
  trades_filter_all: { zh: '全部', en: 'All' },
  trades_filter_account: { zh: '账户', en: 'Account' },
  trades_filter_strategy: { zh: '策略', en: 'Strategy' },
  trades_filter_interval: { zh: '周期', en: 'Interval' },
  trades_filter_instrument: { zh: '标的', en: 'Instrument' },
  trades_filter_instrument_placeholder: { zh: '标的编码', en: 'Instrument code' },
  trades_filter_mode: { zh: '模式', en: 'Mode' },
  trades_filter_origin: { zh: '来源', en: 'Origin' },
  trades_filter_archived: { zh: '已归档', en: 'Archived' },
  trades_filter_from: { zh: '起始日期', en: 'From' },
  trades_filter_to: { zh: '结束日期', en: 'To' },
  trades_filter_sort: { zh: '排序', en: 'Sort' },
  trades_sort_created: { zh: '创建时间（最新）', en: 'Newest first' },
  trades_sort_total_pnl_desc: { zh: '累计盈亏（高→低）', en: 'Total P&L (high → low)' },
  trades_sort_total_pnl_asc: { zh: '累计盈亏（低→高）', en: 'Total P&L (low → high)' },
  trades_sort_today_pnl_desc: { zh: '今日盈亏（高→低）', en: 'P&L today (high → low)' },
  trades_sort_win_rate_desc: { zh: '胜率（高→低）', en: 'Win rate (high → low)' },
  trades_sort_name_asc: { zh: '名称（A→Z）', en: 'Name (A → Z)' },
  trades_archived_no: { zh: '未归档', en: 'Not archived' },
  trades_archived_yes: { zh: '已归档', en: 'Archived' },
  trades_archived_all: { zh: '全部', en: 'All' },
  trades_filter_search_placeholder: { zh: '名称关键字', en: 'Name keyword' },
  trades_htf_short: { zh: 'HTF {htf}', en: 'HTF {htf}' },
  trades_more_close_first: {
    zh: '开启中的交易需先关闭，才能归档或删除。',
    en: 'Close an enabled trade before archiving or deleting it.',
  },
  trades_htf_auto_note: {
    zh: '趋势 + SMC 类策略的 HTF 按执行周期自动换算：1m→5m、5m→15m、15m→1h、1h→4h、4h→1d、1d→1w。',
    en: 'Trend + SMC HTF is derived from the execution interval: 1m→5m, 5m→15m, 15m→1h, 1h→4h, 4h→1d, 1d→1w.',
  },
  trades_htf_auto: {
    zh: '执行周期 {execution} · 高周期 HTF 自动使用 {htf}',
    en: 'Execution {execution} · HTF automatically uses {htf}',
  },
  trades_template_name_note: {
    zh: '策略名里的 MTF / HTF 是平台模板名称，不代表固定周期；实际按这里选择的交易周期运行。',
    en: 'MTF / HTF in a strategy name is a platform template label, not a fixed interval; execution uses the trade interval selected here.',
  },
  trades_shadow_interval_note: {
    zh: '影子订单使用与信号相同的执行周期（当前 {interval}），不会按策略模板名固定到其他周期。',
    en: 'Shadow orders use the same execution interval as signals ({interval}), not a fixed interval from the strategy template name.',
  },
  trades_shadow_col_interval: { zh: '周期', en: 'Interval' },
  trades_clear_filters: { zh: '清除筛选', en: 'Clear filters' },
  trades_filters_toggle: { zh: '筛选条件', en: 'Filters' },
  trades_filters_hide: { zh: '收起筛选', en: 'Hide filters' },
  trades_filters_active: { zh: '已筛选', en: 'Active' },
  trades_col_name: { zh: '名称', en: 'Name' },
  trades_col_strategy: { zh: '策略', en: 'Strategy' },
  trades_col_instrument: { zh: '标的', en: 'Instrument' },
  trades_col_interval: { zh: '周期', en: 'Interval' },
  trades_col_account: { zh: '账户', en: 'Account' },
  trades_col_amount: { zh: '金额（已用 / 额度）', en: 'Amount (used / quota)' },
  trades_col_status: { zh: '状态', en: 'Status' },
  trades_col_last_signal: { zh: '最近信号', en: 'Last signal' },
  trades_col_pnl: { zh: '累计盈亏', en: 'Total P&L' },
  trades_col_win_rate: { zh: '胜率', en: 'Win rate' },
  trades_col_created: { zh: '创建时间', en: 'Created' },
  trades_col_actions: { zh: '操作', en: 'Actions' },
  trades_no_bucket: { zh: '未建桶', en: 'No bucket' },
  trades_pause_reason_prefix: { zh: '暂停原因', en: 'Paused: ' },
  trades_shadow_badge: { zh: '影子运行，未真实下单', en: 'Shadow run — no real orders' },
  trades_empty: { zh: '没有符合条件的交易', en: 'No trades match the filters' },
  trades_list_failed: { zh: '交易列表加载失败', en: 'Failed to load trades' },
  trades_page_prev: { zh: '上一页', en: 'Prev' },
  trades_page_next: { zh: '下一页', en: 'Next' },
  trades_page_of: { zh: '第 {page} / {pages} 页', en: 'Page {page} / {pages}' },
  trades_page_size_label: { zh: '每页', en: 'Per page' },
  trades_action_detail: { zh: '明细', en: 'Detail' },
  trades_action_edit: { zh: '编辑', en: 'Edit' },
  trades_action_more: { zh: '更多', en: 'More' },
  trades_action_archive: { zh: '归档', en: 'Archive' },
  trades_action_unarchive: { zh: '取消归档', en: 'Unarchive' },
  trades_action_delete: { zh: '删除', en: 'Delete' },
  trades_archive_ok: { zh: '已归档', en: 'Archived' },
  trades_unarchive_ok: { zh: '已取消归档', en: 'Unarchived' },
  trades_archive_failed: { zh: '操作失败', en: 'Action failed' },
  trades_delete_title: { zh: '删除交易', en: 'Delete trade' },
  trades_delete_body: {
    zh: '确定删除交易「{name}」？删除后不可恢复。有运行记录（信号 / 计划 / 订单）的交易不能删除，只能归档。',
    en: 'Delete the trade "{name}"? This cannot be undone. Trades with records (signals / plans / orders) cannot be deleted — archive them instead.',
  },
  trades_delete_release_allocation: {
    zh: '同时释放该交易占用的资金额度',
    en: 'Also release the capital quota used by this trade',
  },
  trades_delete_ok: { zh: '已删除', en: 'Deleted' },
  trades_delete_failed: { zh: '删除失败', en: 'Failed to delete' },
  trades_switch_enable: { zh: '开启', en: 'Enable' },
  trades_switch_disable: { zh: '关闭', en: 'Disable' },
  trades_switch_resume: { zh: '恢复', en: 'Resume' },
  trades_switch_busy: { zh: '处理中…', en: 'Working…' },
  trades_enable_confirm_title: { zh: '开启实盘交易', en: 'Enable live trade' },
  trades_enable_confirm_body: {
    zh: '该交易绑定实盘账户，开启后将按策略自动交易。',
    en: 'This trade is bound to a live account — enabling it starts automated trading.',
  },
  trades_enable_shadow_note: {
    zh: '真实自动下单尚未开放时进入影子运行，不真实下单。',
    en: 'Until live auto-trading is available, the trade runs in shadow mode without real orders.',
  },
  trades_enable_risk_ack: {
    zh: '我已了解自动交易风险，同意开启',
    en: 'I understand the risks of automated trading and agree to enable it',
  },
  trades_enable_ok: { zh: '已开启', en: 'Enabled' },
  trades_disable_ok: { zh: '已关闭', en: 'Disabled' },
  trades_disable_confirm_title: { zh: '关闭交易', en: 'Disable trade' },
  trades_disable_confirm_body: {
    zh: '确定关闭交易「{name}」？未成交挂单会被撤销，已有持仓默认保留。',
    en: 'Disable the trade "{name}"? Unfilled orders are cancelled; existing positions are kept by default.',
  },
  trades_disable_close_positions: {
    zh: '同时平掉该交易的持仓（按最新收盘价生成平仓单）',
    en: 'Also close this trade\'s position (closing order at the latest close)',
  },
  trades_disable_close_positions_hint: {
    zh: '仅模拟账户有效；实盘持仓请在账户页处理。取不到最新行情时会提示稍后重试。',
    en: 'Paper accounts only; live positions are closed from the account page. Needs a latest candle.',
  },
  trades_batch_disable_btn: { zh: '关闭全部（{count}）', en: 'Disable all ({count})' },
  trades_batch_disable_title: { zh: '关闭全部交易', en: 'Disable all trades' },
  trades_batch_disable_body: {
    zh: '将关闭该账户 {count} 个开启中的交易：停止自动下单并撤销未成交挂单，已有持仓默认保留。',
    en: 'Disable {count} enabled trades on this account: stop automation and cancel unfilled orders; positions are kept by default.',
  },
  trades_batch_disable_confirm: { zh: '全部关闭', en: 'Disable all' },
  trades_batch_disable_ok: { zh: '已关闭 {count} 个交易', en: 'Disabled {count} trades' },
  trades_batch_disable_partial: {
    zh: '已关闭 {ok} / {total} 个，失败 {failed} 个（失败的交易保持原状态）',
    en: 'Disabled {ok} of {total}; {failed} failed and kept their state',
  },
  trades_batch_enable_btn: { zh: '全部开启（{count}）', en: 'Enable all ({count})' },
  trades_batch_enable_title: { zh: '全部开启交易', en: 'Enable all trades' },
  trades_batch_enable_body: {
    zh: '将逐条校验并开启该账户 {count} 个未开启的交易；校验未通过的保持原状态。',
    en: 'Validate and enable {count} disabled trades on this account one by one; failed ones keep their state.',
  },
  trades_batch_enable_live_hint: {
    zh: '其中 {count} 个实盘交易，必须勾选风险声明；实盘自动下单未就绪时按影子运行',
    en: '{count} live trade(s) require the risk acknowledgement; live automation runs in shadow mode until ready',
  },
  trades_batch_enable_confirm: { zh: '全部开启', en: 'Enable all' },
  trades_batch_enable_ok: { zh: '已开启 {count} 个交易', en: 'Enabled {count} trades' },
  trades_batch_enable_partial: {
    zh: '已开启 {ok} / {total} 个，失败 {failed} 个（失败的交易保持原状态）',
    en: 'Enabled {ok} of {total}; {failed} failed and kept their state',
  },
  trades_enable_failed_title: { zh: '开启校验未通过', en: 'Enable checks failed' },
  trades_enable_hint_prefix: { zh: '改法', en: 'How to fix' },
  trades_enable_fix_account: { zh: '前往账户处理', en: 'Fix it in Accounts' },
  trades_enable_fix_strategy: { zh: '前往策略处理', en: 'Fix it in Strategies' },
  trades_enable_fix_edit: { zh: '修改交易', en: 'Edit the trade' },
  trades_enable_error_generic: { zh: '开启失败，请稍后重试', en: 'Failed to enable — please retry' },
  trades_resume_btn: { zh: '恢复因冻结暂停的交易', en: 'Resume frozen-paused trades' },
  trades_resume_title: { zh: '批量恢复', en: 'Resume trades' },
  trades_resume_body: {
    zh: '选择账户，恢复该账户下因「账户冻结」暂停的交易。解冻后不会自动恢复，这里可以批量开启。',
    en: 'Pick an account to resume its trades paused by "account frozen". Resuming is not automatic after unfreezing — do it here.',
  },
  trades_resume_account_label: { zh: '账户（必填）', en: 'Account (required)' },
  trades_resume_reason_label: { zh: '恢复原因', en: 'Resume reason' },
  trades_resume_reason_value: { zh: '账户已解冻（因冻结暂停）', en: 'Account unfrozen (paused by freeze)' },
  trades_resume_submit: { zh: '立即恢复', en: 'Resume now' },
  trades_resume_result: { zh: '恢复 {resumed} 个，失败 {failed} 个', en: 'Resumed {resumed}, failed {failed}' },
  trades_resume_failed_items: { zh: '失败明细', en: 'Failures' },
  trades_resume_failed: { zh: '恢复失败', en: 'Failed to resume' },
  trades_create_title: { zh: '新建交易', en: 'New trade' },
  trades_edit_title: { zh: '编辑交易', en: 'Edit trade' },
  trades_field_account: { zh: '账户', en: 'Account' },
  trades_account_placeholder: { zh: '选择账户', en: 'Pick an account' },
  trades_account_card_title: { zh: '账户信息', en: 'Account info' },
  trades_account_card_category: { zh: '类别', en: 'Category' },
  trades_account_card_mode: { zh: '模式', en: 'Mode' },
  trades_account_card_currency: { zh: '币种', en: 'Currency' },
  trades_account_card_balance: { zh: '余额', en: 'Balance' },
  trades_account_card_available: { zh: '可用（未分配）', en: 'Available (unallocated)' },
  trades_account_card_status: { zh: '状态', en: 'Status' },
  trades_account_card_auth: { zh: '授权状态', en: 'Authorization' },
  trades_account_frozen_disabled: { zh: '已冻结，先解冻才能选', en: 'Frozen — unfreeze first' },
  trades_account_auth_invalid_disabled: {
    zh: '授权失效，先修复授权才能选',
    en: 'Authorization invalid — fix it first',
  },
  trades_account_info_failed: { zh: '账户可用金额取不到', en: 'Available amount unavailable' },
  trades_strategy_placeholder: { zh: '选择策略', en: 'Pick a strategy' },
  trades_strategy_platform_disabled: {
    zh: '平台内置策略只读，请先复制',
    en: 'Platform strategies are read-only — duplicate one first',
  },
  trades_strategy_none_hint: {
    zh: '没有可用的策略：需要「我的策略」、市场一致、状态运行中且转译成功。',
    en: 'No eligible strategy: needs one of your own, same market, active and transpiled.',
  },
  trades_instrument_search_placeholder: { zh: '代码或名称', en: 'Code or name' },
  trades_instrument_searching: { zh: '搜索中…', en: 'Searching…' },
  trades_instrument_required: { zh: '请搜索并选择标的', en: 'Search and pick an instrument' },
  trades_instrument_selected: { zh: '已选', en: 'Selected' },
  trades_field_interval: { zh: '周期', en: 'Interval' },
  trades_field_amount: { zh: '金额', en: 'Amount' },
  trades_amount_required: { zh: '金额必填', en: 'Amount is required' },
  trades_amount_invalid: { zh: '金额必须大于 0', en: 'Amount must be greater than 0' },
  trades_amount_decimals_invalid: { zh: '金额最多 8 位小数', en: 'At most 8 decimal places' },
  trades_amount_bucket_note: {
    zh: '同一账户同一策略的多个交易共用一个资金桶；第一个交易的金额成为桶的金额，之后的交易在桶的剩余额度内设子额度。',
    en: 'Trades of the same account and strategy share one capital bucket; the first trade sets the bucket size, later trades take sub-quotas within what is left.',
  },
  trades_bucket_shared: {
    zh: '使用整个资金桶，不占独立额度',
    en: 'Uses the whole bucket — no separate sub-quota',
  },
  trades_bucket_shared_tag: { zh: '整桶', en: 'Whole bucket' },
  trades_field_execution: { zh: '执行方式', en: 'Execution' },
  trades_execution_auto: { zh: '自动执行', en: 'Auto' },
  trades_execution_manual: { zh: '人工确认', en: 'Manual confirm' },
  trades_advanced: { zh: '高级', en: 'Advanced' },
  trades_field_risk_pct: { zh: '单笔风险比例（%）', en: 'Risk per trade (%)' },
  trades_field_max_notional: { zh: '单笔名义上限', en: 'Max notional per order' },
  trades_field_max_orders_per_day: { zh: '每日自动下单笔数上限', en: 'Max auto orders per day' },
  trades_field_scheduled_start: { zh: '定时开启', en: 'Scheduled start' },
  trades_field_scheduled_start_hint: {
    zh: '到点自动开启；仅模拟账户执行，实盘仍需手动开启',
    en: 'Auto-start at this time for paper accounts; live accounts still need manual enable',
  },
  trades_field_expires_at: { zh: '有效期至', en: 'Expires at' },
  trades_field_expires_at_hint: {
    zh: '到点自动关闭并撤销未成交挂单，持仓保留',
    en: 'Auto-disable at this time and cancel unfilled orders; positions are kept',
  },
  trades_schedule_invalid_order: {
    zh: '有效期必须晚于定时开启时间',
    en: 'Expiry must be after the scheduled start',
  },
  trades_schedule_expires_past: {
    zh: '有效期必须晚于当前时间',
    en: 'Expiry must be in the future',
  },
  trades_field_notes: { zh: '备注', en: 'Notes' },
  trades_notes_placeholder: { zh: '记录这笔交易的意图', en: 'Why this trade exists' },
  trades_field_name: { zh: '名称（选填）', en: 'Name (optional)' },
  trades_name_placeholder: { zh: '留空默认「策略 · 标的 · 周期」', en: 'Defaults to "strategy · instrument · interval"' },
  trades_name_too_long: { zh: '名称不超过 64 字', en: 'Name is limited to 64 characters' },
  trades_locked_fields_note: {
    zh: '开启中的交易：账户、策略、标的、周期要先关闭再改；其余字段可直接调整。',
    en: 'Enabled trades: account, strategy, instrument and interval require disabling first; other fields can be adjusted directly.',
  },
  trades_submit_create: { zh: '创建', en: 'Create' },
  trades_submit_save: { zh: '保存', en: 'Save' },
  trades_submitting: { zh: '提交中…', en: 'Submitting…' },
  trades_created_ok: { zh: '已创建，默认未开启', en: 'Created — disabled by default' },
  trades_saved_ok: { zh: '已保存', en: 'Saved' },
  trades_save_failed: { zh: '保存失败', en: 'Failed to save' },
  trades_required_account: { zh: '请选择账户', en: 'Pick an account' },
  trades_required_strategy: { zh: '请选择策略', en: 'Pick a strategy' },
  trades_required_interval: { zh: '请选择周期', en: 'Pick an interval' },
  trades_detail_title: { zh: '交易明细', en: 'Trade detail' },
  trades_detail_back: { zh: '返回列表', en: 'Back to list' },
  trades_detail_load_failed: { zh: '交易明细加载失败', en: 'Failed to load trade detail' },
  trades_detail_not_found: { zh: '交易不存在', en: 'Trade not found' },
  trades_detail_created: { zh: '创建时间', en: 'Created' },
  trades_detail_last_signal: { zh: '最近信号时间', en: 'Last signal' },
  trades_detail_scheduled_start: { zh: '定时开启', en: 'Scheduled start' },
  trades_detail_expires_at: { zh: '有效期至', en: 'Expires at' },
  trades_summary_realized: { zh: '已实现盈亏', en: 'Realized P&L' },
  trades_summary_unrealized: { zh: '浮动盈亏', en: 'Unrealized P&L' },
  trades_summary_fees: { zh: '手续费', en: 'Fees' },
  trades_summary_net: { zh: '净盈亏', en: 'Net P&L' },
  trades_summary_win_rate: { zh: '胜率', en: 'Win rate' },
  trades_summary_orders: { zh: '订单数', en: 'Orders' },
  trades_summary_max_drawdown: { zh: '最大回撤', en: 'Max drawdown' },
  trades_summary_max_drawdown_hint: {
    zh: '按已实现盈亏曲线的峰值回撤（初始峰值按 0）',
    en: 'Peak-to-trough drawdown of realized P&L (initial peak at 0)',
  },
  trades_summary_blocked: { zh: '风控拦截', en: 'Blocked' },
  trades_summary_blocked_hint: {
    zh: '被风控 / 规则拦下且未执行的次数，详见运行日志',
    en: 'Risk/rule-blocked attempts; see the logs tab',
  },
  trades_summary_profit_factor: { zh: '盈亏比', en: 'Profit factor' },
  trades_summary_profit_factor_hint: {
    zh: '盈利总额 ÷ 亏损总额；无亏损时显示 ∞',
    en: 'Gross profit ÷ gross loss; ∞ when there are no losing trades',
  },
  trades_summary_expectancy: { zh: '单笔期望', en: 'Expectancy' },
  trades_summary_expectancy_hint: {
    zh: '已实现盈亏 ÷ 平仓笔数，衡量每笔交易的平均贡献',
    en: 'Realized P&L ÷ closed trades — average contribution per trade',
  },
  trades_diagnosis_title: { zh: '运行诊断', en: 'Diagnosis' },
  trades_diagnosis_status_healthy: { zh: '正常', en: 'Healthy' },
  trades_diagnosis_status_warning: { zh: '有风险', en: 'Warning' },
  trades_diagnosis_status_blocked: { zh: '不会下单', en: 'Blocked' },
  trades_diagnosis_level_ok: { zh: '正常', en: 'OK' },
  trades_diagnosis_level_info: { zh: '说明', en: 'Info' },
  trades_diagnosis_level_warn: { zh: '注意', en: 'Warn' },
  trades_diagnosis_level_block: { zh: '阻断', en: 'Block' },
  trades_diagnosis_flow_title: { zh: '最近一次执行链路', en: 'Latest execution chain' },
  trades_diagnosis_flow_signal: { zh: '信号', en: 'Signal' },
  trades_diagnosis_flow_plan: { zh: '计划', en: 'Plan' },
  trades_diagnosis_flow_order: { zh: '订单', en: 'Order' },
  trades_diagnosis_flow_shadow: { zh: '最近拦截', en: 'Latest block' },
  trades_export_csv: { zh: '导出 CSV', en: 'Export CSV' },
  trades_action_copy: { zh: '复制', en: 'Copy' },
  trades_copy_title: { zh: '复制交易', en: 'Copy trade' },
  trades_copy_hint: {
    zh: '沿用源交易的账户、策略、执行方式与风险参数；每行一个目标标的，可多个。目标不能与原交易同标的同周期。',
    en: 'Reuse the source account, strategy, execution mode and risk settings. One target instrument per line; target cannot match the source instrument and interval.',
  },
  trades_copy_instruments: { zh: '目标标的', en: 'Target instruments' },
  trades_copy_instruments_required: { zh: '请至少填写一个目标标的', en: 'Enter at least one target instrument' },
  trades_copy_name_prefix: { zh: '名称前缀', en: 'Name prefix' },
  trades_copy_confirm: { zh: '开始复制', en: 'Copy' },
  trades_copy_item_ok: { zh: '已创建（默认未开启）', en: 'Created (disabled by default)' },
  trades_copy_item_failed: { zh: '复制失败', en: 'Copy failed' },
  trades_copy_ok: { zh: '已复制 {count} 个交易（默认未开启）', en: 'Copied {count} trade(s), disabled by default' },
  trades_backtest_btn: { zh: '回测该交易', en: 'Backtest this trade' },
  trades_backtest_hint: {
    zh: '用当前交易的策略 / 标的 / 周期 / 金额创建回测（最近 180 天）',
    en: 'Backtest with this trade\'s strategy, instrument, interval and amount (last 180 days)',
  },
  trades_backtest_disabled_hint: {
    zh: '策略当前不是 ACTIVE，修复后再回测',
    en: 'The strategy is not ACTIVE; fix it before backtesting',
  },
  trades_tab_signals: { zh: '信号', en: 'Signals' },
  trades_tab_plans: { zh: '计划', en: 'Plans' },
  trades_tab_orders: { zh: '订单', en: 'Orders' },
  trades_tab_fills: { zh: '成交', en: 'Fills' },
  trades_tab_positions: { zh: '持仓', en: 'Positions' },
  trades_tab_shadow_orders: { zh: '影子订单', en: 'Shadow orders' },
  trades_tab_logs: { zh: '运行日志', en: 'Logs' },
  trades_tab_empty: { zh: '暂无记录', en: 'No records yet' },
  trades_tab_load_failed: { zh: '加载失败', en: 'Failed to load' },
  trades_refresh: { zh: '刷新', en: 'Refresh' },
  trades_sig_col_bar_time: { zh: 'K 线时间', en: 'Bar time' },
  trades_sig_col_time: { zh: '时间', en: 'Time' },
  trades_sig_col_side: { zh: '方向', en: 'Side' },
  trades_sig_col_strength: { zh: '强度', en: 'Strength' },
  trades_sig_col_reason: { zh: '触发原因', en: 'Reason' },
  trades_sig_col_stop: { zh: '止损', en: 'Stop' },
  trades_sig_col_target: { zh: '止盈', en: 'Target' },
  trades_plan_col_time: { zh: '时间', en: 'Time' },
  trades_plan_col_side: { zh: '方向', en: 'Side' },
  trades_plan_col_entry: { zh: '入场', en: 'Entry' },
  trades_plan_col_stop: { zh: '止损', en: 'Stop' },
  trades_plan_col_target: { zh: '止盈', en: 'Target' },
  trades_plan_col_qty: { zh: '手数', en: 'Qty' },
  trades_plan_col_status: { zh: '状态', en: 'Status' },
  trades_plan_col_note: { zh: '结论', en: 'Outcome' },
  trades_order_col_time: { zh: '时间', en: 'Time' },
  trades_order_col_instrument: { zh: '标的', en: 'Instrument' },
  trades_order_col_side: { zh: '方向', en: 'Side' },
  trades_order_col_type: { zh: '类型', en: 'Type' },
  trades_order_col_price: { zh: '价格', en: 'Price' },
  trades_order_col_qty: { zh: '数量', en: 'Qty' },
  trades_order_col_status: { zh: '状态', en: 'Status' },
  trades_order_col_reject: { zh: '拒绝原因', en: 'Reject reason' },
  trades_order_col_signal: { zh: '关联信号', en: 'Signal' },
  trades_order_col_source: { zh: '来源', en: 'Source' },
  trades_order_source_auto: { zh: '自动', en: 'Auto' },
  trades_order_source_manual: { zh: '手动', en: 'Manual' },
  trades_fill_col_time: { zh: '时间', en: 'Time' },
  trades_fill_col_order: { zh: '所属订单', en: 'Order' },
  trades_fill_col_side: { zh: '方向', en: 'Side' },
  trades_fill_col_price: { zh: '价格', en: 'Price' },
  trades_fill_col_qty: { zh: '数量', en: 'Qty' },
  trades_fill_col_fee: { zh: '手续费', en: 'Fee' },
  trades_pos_col_instrument: { zh: '标的', en: 'Instrument' },
  trades_pos_col_side: { zh: '方向', en: 'Side' },
  trades_pos_col_qty: { zh: '数量', en: 'Qty' },
  trades_pos_col_avg: { zh: '开仓均价', en: 'Avg price' },
  trades_pos_col_mark: { zh: '现价', en: 'Mark' },
  trades_pos_col_pnl: { zh: '浮动盈亏', en: 'Unrealized P&L' },
  trades_shadow_col_opened: { zh: '开仓时间', en: 'Opened' },
  trades_shadow_col_closed: { zh: '平仓时间', en: 'Closed' },
  trades_shadow_col_side: { zh: '方向', en: 'Side' },
  trades_shadow_col_entry: { zh: '开仓价', en: 'Entry' },
  trades_shadow_col_stop: { zh: '止损价', en: 'Stop' },
  trades_shadow_col_target: { zh: '止盈价', en: 'Target' },
  trades_shadow_col_qty: { zh: '数量', en: 'Qty' },
  trades_shadow_col_notional: { zh: '名义', en: 'Notional' },
  trades_shadow_col_pnl: { zh: '盈亏', en: 'P&L' },
  trades_shadow_col_ret: { zh: '收益率', en: 'Return' },
  trades_shadow_col_status: { zh: '状态', en: 'Status' },
  trades_shadow_col_close_reason: { zh: '平仓原因', en: 'Close reason' },
  trades_log_col_time: { zh: '时间', en: 'Time' },
  trades_log_col_event: { zh: '事件', en: 'Event' },
  trades_log_col_level: { zh: '等级', en: 'Level' },
  trades_log_col_message: { zh: '说明', en: 'Message' },
  trades_panel_title: { zh: '关联交易', en: 'Linked trades' },
  trades_panel_view_all: { zh: '查看全部', en: 'View all' },
  trades_panel_create: { zh: '新建交易', en: 'New trade' },
  trades_panel_empty: { zh: '该账户暂无交易', en: 'No trades on this account yet' },
  trades_panel_load_failed: { zh: '关联交易加载失败', en: 'Failed to load linked trades' },
  trades_legacy_readonly_note: {
    zh: '开启 / 关闭与执行配置已统一移到「交易管理」，这里只读展示；新建与删除订阅仍可使用。',
    en: 'Enable / disable and execution config moved to Trading — shown read-only here; creating and deleting subscriptions still work.',
  },
  trades_goto_trades: { zh: '去交易管理开启/关闭', en: 'Enable/disable in Trading' },
  trades_legacy_mode_chip: { zh: '执行配置', en: 'Execution' },
  trades_position_readonly_title: { zh: '自动执行方式', en: 'Auto-execution' },
  trades_position_readonly_note: {
    zh: '自动执行方式已统一移到「交易管理」，这里只读展示当前配置。',
    en: 'Auto-execution moved to Trading — the current setting is shown read-only here.',
  },
  trades_goto_trades_short: { zh: '前往「交易管理」', en: 'Open Trading' },
  // ---- 后端区域 / 图表信号（B36-B39） ----
  market_zone_panel_title: { zh: '后端区域', en: 'Backend zones' },
  market_zone_loading: { zh: '区域加载中…', en: 'Loading zones…' },
  market_zone_error: { zh: '区域读取失败', en: 'Failed to load zones' },
  market_zone_status_provisional: { zh: '候选', en: 'Provisional' },
  market_zone_status_active: { zh: '有效', en: 'Active' },
  market_zone_status_mitigated: { zh: '已缓解', en: 'Mitigated' },
  market_zone_status_invalidated: { zh: '已失效', en: 'Invalidated' },
  market_zone_status_expired: { zh: '已过期', en: 'Expired' },
  market_zone_type_order_block: { zh: '订单块', en: 'Order block' },
  market_zone_type_fvg: { zh: '公允价值缺口', en: 'FVG' },
  market_zone_type_swing: { zh: '摆动点', en: 'Swing' },
  market_zone_type_structure: { zh: '结构', en: 'Structure' },
  market_zone_demand: { zh: '需求', en: 'Demand' },
  market_zone_supply: { zh: '供给', en: 'Supply' },
  market_zone_anchor: { zh: '锚点', en: 'Anchor' },
  market_zone_expires_in: { zh: '剩余', en: 'Expires in' },
  market_zone_invalidation: { zh: '失效价', en: 'Invalidation' },
  market_zone_source: { zh: '来源', en: 'Source' },
  market_zone_count: { zh: '个区域', en: 'zones' },
  plan_stop_source: { zh: '止损来源', en: 'Stop source' },
  plan_stop_source_zone: { zh: '区域', en: 'Zone' },
  plan_stop_source_manual: { zh: '手动', en: 'Manual' },
  plan_stop_source_atr: { zh: 'ATR', en: 'ATR' },
  plan_zone: { zh: '区域', en: 'Zone' },
  plan_risk_budget: { zh: '风险金额', en: 'Risk amount' },
  plan_size_derivation: { zh: '手数推导', en: 'Size derivation' },
  plan_risk_pct: { zh: '风险占比', en: 'Risk %' },
  permission_title: { zh: '入场权限', en: 'Entry permission' },
  permission_state_long_only: { zh: '仅多', en: 'Long only' },
  permission_state_short_only: { zh: '仅空', en: 'Short only' },
  permission_state_observe: { zh: '只观察', en: 'Observe' },
  permission_state_both_reduced: { zh: '多空半仓', en: 'Both reduced' },
  permission_state_range_bound: { zh: '区间边缘', en: 'Range edge' },
  permission_state_veto_long: { zh: '禁止做多', en: 'Long veto' },
  permission_state_veto_short: { zh: '禁止做空', en: 'Short veto' },
  permission_size: { zh: '仓位', en: 'Size' },
  permission_no_state: { zh: '暂无权限状态', en: 'No permission state yet' },
  strategy_role_trend: { zh: '趋势', en: 'Trend' },
  strategy_role_structure: { zh: '结构', en: 'Structure' },
  strategy_role_trend_structure: { zh: '趋势+结构', en: 'Trend + structure' },
  strategy_timeframe_execution: { zh: '执行周期', en: 'Execution' },
  strategy_timeframe_mtf: { zh: '中周期', en: 'MTF' },
  strategy_timeframe_htf: { zh: '大周期', en: 'HTF' },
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
