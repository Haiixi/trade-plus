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
  nav_position: { zh: '仓位风控', en: 'Risk' },
  nav_alerts: { zh: '提醒', en: 'Alerts' },
  nav_tasks: { zh: '任务', en: 'Tasks' },
  nav_account: { zh: '设置', en: 'Settings' },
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
    zh: '持仓记录保存在模拟盘的持仓表里：页面顶部选中的账户就是归属账户，下方表格逐条列出它的持仓，每条都能看到来源（成交累积 / 历史数据）。\n持仓由买入成交逐笔累积、卖出成交逐笔抵扣，数量归零后这条记录才消失。所以「删不掉」通常只是因为还有剩余数量。\n清理方式一「平仓」：所有账户都可以用。填数量提交平仓单（A 股须为 100 股整数倍），撮合成交后持仓消失。\n清理方式二：先点「标记为测试账户」，然后可以「强制删除」单条持仓，或删除账户时选择「连同持仓删除」。\n历史留下的账户（名称以 e2e- / chart-ref- / test / smoke- / pytest- 开头、含「测试」、名为 agent-paper 或未命名）会被自动标记为测试账户。',
    en: 'Position records live in the paper position table: the account selected at the top is the owning account, and the table below lists its positions one by one, each with its source (fills / history).\nPositions grow with every buy fill and shrink with every sell fill; a record disappears only when the quantity reaches zero. "Cannot delete" usually just means there is quantity left.\nCleanup option 1 — Close: available to every account. Submit a close order with a quantity (A-Share must be a multiple of 100 shares); the position disappears once the order fills.\nCleanup option 2 — mark the account as a test account, then force-delete individual positions, or delete the account "with its positions".\nLegacy accounts (names starting with e2e- / chart-ref- / test / smoke- / pytest-, names containing 测试, or named agent-paper / unnamed) are marked as test accounts automatically.',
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
