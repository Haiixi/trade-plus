package com.tradepulse.alert.support;

import java.math.BigDecimal;
import java.util.regex.Pattern;

import com.tradepulse.paper.domain.Account;

/**
 * 提醒文案工具（需求 §16.0 / §16.7）：数字去尾零、已知英文码值映射中文。
 * 未知值一律原样返回，绝不把英文字段名 / 错误码当作解释输出给用户。
 */
public final class AlertTexts {

    private AlertTexts() {
    }

    /** 事件类型 → 中文名（与前端 enumLabels 的 ALERT_EVENT_TYPE_LABELS zh 一致）；未知「系统提醒」。 */
    public static String eventTypeZh(String eventType) {
        if (eventType == null || eventType.isBlank()) {
            return "系统提醒";
        }
        return switch (eventType.trim().toUpperCase()) {
            case "SIGNAL_CREATED" -> "信号创建";
            case "ORDER_FILLED" -> "订单成交";
            case "ORDER_REJECTED" -> "订单被拒";
            case "RISK_LIMIT_BREACH" -> "风控限额触发";
            case "DRAWDOWN_ALERT" -> "日亏损/回撤告警";
            case "RISK_LEVEL_CHANGED" -> "风险等级变化";
            case "SL_TP_TRIGGERED" -> "止损/止盈触发";
            case "DAILY_REPORT" -> "每日报告";
            case "LIQUIDITY_GATE_TRIGGERED" -> "流动性闸门触发";
            case "LADDER_PROMOTED" -> "策略阶梯晋级";
            case "LADDER_DEMOTED" -> "策略阶梯降级";
            case "PERMISSION_CHANGED" -> "入场权限变化";
            case "DIRECTION_VETOED" -> "方向被权限拦截";
            case "REVERSAL_WATCH" -> "权限转向观察";
            case "MTF_CONFLICT" -> "多周期冲突";
            case "POSITION_LIQUIDATED" -> "已强平";
            case "MARGIN_WARNING" -> "逼近强平";
            default -> "系统提醒";
        };
    }

    /** 数字去多余尾零：{@code 200.000000000000000000} → {@code 200}；非数字原样返回。 */
    public static String number(Object raw) {
        if (raw == null) {
            return "";
        }
        String text = String.valueOf(raw).trim();
        try {
            return new BigDecimal(text).stripTrailingZeros().toPlainString();
        } catch (NumberFormatException ex) {
            return text;
        }
    }

    /** 金额：数字 + 币种（币种缺失时只有数字）。 */
    public static String money(Object raw, String currency) {
        String number = number(raw);
        if (number.isEmpty() || currency == null || currency.isBlank()) {
            return number;
        }
        return number + " " + currency.trim();
    }

    /** 百分数：数字 + {@code %}（payload 里的 *Pct 键本身就是百分数）。 */
    public static String pct(Object raw) {
        String number = number(raw);
        return number.isEmpty() ? number : number + "%";
    }

    /** 倍数：数字 + 「倍」（敞口等；与仓位模块文案保持一致）。 */
    public static String multiple(Object raw) {
        String number = number(raw);
        return number.isEmpty() ? number : number + " 倍";
    }

    /**
     * 标的短码：按冒号分段不少于 3 段时取最后一段（内部编码的场所 / 产品段对用户无意义），
     * 如 {@code CN:SPOT:000019.SZ} → {@code 000019.SZ}、{@code BINANCE:SWAP:ETH-USDT} →
     * {@code ETH-USDT}；其余（含 null / 空白）原样返回。
     */
    public static String shortSymbol(String instrumentId) {
        if (instrumentId == null || instrumentId.isBlank()) {
            return instrumentId;
        }
        String[] parts = instrumentId.trim().split(":");
        if (parts.length >= 3) {
            String last = parts[parts.length - 1];
            return last.isBlank() ? instrumentId : last;
        }
        return instrumentId.trim();
    }

    /**
     * 历史事件标题读取时的人话化（需求 §16.7「展示全部中文」；标题是落库文本，历史行不改）。
     * 只认两种已知的历史格式，其余原样返回：
     * <ul>
     *   <li>{@code BUY · CN:SPOT:000768.SZ 1d} → {@code 买入 · 000768.SZ 1d}（信号事件，方向不分大小写）；</li>
     *   <li>{@code 订单被拒 BUY CN:SPOT:000019.SZ} → {@code 订单被拒 买入 000019.SZ}（订单事件）。</li>
     * </ul>
     */
    public static String humanizeTitle(String title) {
        if (title == null || title.isBlank()) {
            return title;
        }
        java.util.regex.Matcher signal = SIGNAL_TITLE_PATTERN.matcher(title.trim());
        if (signal.matches()) {
            return sideZh(signal.group(1)) + " · " + shortSymbol(signal.group(2)) + " " + signal.group(3);
        }
        java.util.regex.Matcher order = ORDER_TITLE_PATTERN.matcher(title.trim());
        if (order.matches()) {
            return order.group(1) + " " + sideZh(order.group(2)) + " " + shortSymbol(order.group(3));
        }
        return title;
    }

    /** 历史信号事件标题：{@code BUY · <标的> <周期>}（方向不分大小写）。 */
    private static final Pattern SIGNAL_TITLE_PATTERN =
            Pattern.compile("^(BUY|SELL)\\s*·\\s*(\\S+)\\s+(\\S+)$", Pattern.CASE_INSENSITIVE);

    /** 历史订单事件标题：{@code <已成交|订单被拒> <BUY|SELL> <标的>}（方向不分大小写）。 */
    private static final Pattern ORDER_TITLE_PATTERN =
            Pattern.compile("^(已成交|订单被拒)\\s+(BUY|SELL)\\s+(\\S+)$", Pattern.CASE_INSENSITIVE);

    private static final Pattern RISK_TIER_PATTERN = Pattern.compile("\\b(LOW|MEDIUM|HIGH)\\b");

    private static final Pattern PERIOD_TIER_PATTERN = Pattern.compile("\\b(SCALP|INTRADAY|SWING|POSITION)\\b");

    private static final Pattern MULTIPLE_PATTERN = Pattern.compile("(\\d+(?:\\.\\d+)?)x(?![\\w.])");

    /**
     * 中文句子里的原始记号 → 中文标签（与前端 positionZoneExplain 的 humanizeDetail 规则一致）：
     * 风险等级 LOW/MEDIUM/HIGH、周期档 SCALP/INTRADAY/SWING/POSITION、{@code R:R}、{@code 1.5x}。
     */
    public static String humanizeCodes(String text) {
        if (text == null || text.isBlank()) {
            return text;
        }
        String out = RISK_TIER_PATTERN.matcher(text).replaceAll(code -> riskTierZh(code.group(1)));
        out = PERIOD_TIER_PATTERN.matcher(out).replaceAll(code -> periodTierZh(code.group(1)));
        out = out.replaceAll("\\bR:R\\b", "盈亏比");
        return MULTIPLE_PATTERN.matcher(out).replaceAll("$1 倍");
    }

    private static String riskTierZh(String code) {
        return switch (code.toUpperCase()) {
            case "LOW" -> "低风险";
            case "MEDIUM" -> "中风险";
            case "HIGH" -> "高风险";
            default -> code;
        };
    }

    private static String periodTierZh(String code) {
        return switch (code.toUpperCase()) {
            case "SCALP" -> "剥头皮";
            case "INTRADAY" -> "短线";
            case "SWING" -> "波段";
            case "POSITION" -> "长线";
            default -> code;
        };
    }

    /** 持仓方向中文（需求 A12）：LONG → 做多、SHORT → 做空，其余原样。 */
    public static String directionZh(String raw) {
        if (raw == null) {
            return "";
        }
        String direction = raw.trim();
        return switch (direction.toUpperCase()) {
            case "LONG" -> "做多";
            case "SHORT" -> "做空";
            default -> direction;
        };
    }

    /** 方向：BUY → 买入、SELL → 卖出，其余原样。 */
    public static String sideZh(Object raw) {
        if (raw == null) {
            return "";
        }
        String side = String.valueOf(raw).trim();
        return switch (side.toUpperCase()) {
            case "BUY", "LONG" -> "买入";
            case "SELL", "SHORT" -> "卖出";
            default -> side;
        };
    }

    /** 市场 / 账户类别的人话：CN_STOCK → A 股模拟、CRYPTO → 加密货币模拟。 */
    public static String marketZh(String assetClass) {
        if (assetClass == null || assetClass.isBlank()) {
            return "模拟盘";
        }
        return switch (assetClass.trim().toUpperCase()) {
            case "CN_STOCK" -> "A 股模拟";
            case "CRYPTO" -> "加密货币模拟";
            default -> "模拟盘";
        };
    }

    /** 账户来源描述：账户「名」· A 股模拟。 */
    public static String accountSource(Account account) {
        if (account == null) {
            return "模拟盘";
        }
        String name = account.getName() == null || account.getName().isBlank() ? "未命名账户" : account.getName();
        return "账户「" + name + "」· " + marketZh(account.getAssetClass());
    }

    /**
     * 已知英文拒绝原因 → 中文（来源：执行引擎 matching.py 与风控 risk.py）。
     * 匹配不分大小写；未知值原样返回。
     */
    public static String reasonZh(String reason) {
        if (reason == null || reason.isBlank()) {
            return "未记录原因";
        }
        String key = reason.trim().toLowerCase();
        return switch (key) {
            case "insufficient cash" -> "现金不足";
            case "insufficient margin" -> "保证金不足";
            case "insufficient position" -> "持仓不足";
            case "position leverage mismatch" -> "持仓杠杆不一致";
            case "short not supported" -> "不支持做空";
            case "invalid leverage" -> "杠杆无效";
            case "side does not match direction" -> "方向与买卖方向不一致";
            case "quantity must be positive" -> "数量必须为正数";
            case "cn_stock quantity must be a positive multiple of 100" -> "A 股数量必须是 100 股的整数倍";
            case "risk_max_order_value" -> "单笔订单金额超限";
            case "risk_max_orders_per_minute" -> "每分钟下单次数超限";
            case "risk_max_position_value_per_instrument" -> "单标的持仓金额超限";
            case "risk_max_total_position_value" -> "总持仓金额超限";
            default -> reason.trim();
        };
    }

    /** 风控等级 / 阶梯档位的人话：LOW/MEDIUM/HIGH → 低/中/高，L1–L3 与 HALTED 原样（前端另有映射）。 */
    public static String riskLevelZh(Object raw) {
        if (raw == null) {
            return "";
        }
        String level = String.valueOf(raw).trim();
        return switch (level.toUpperCase()) {
            case "LOW" -> "低";
            case "MEDIUM" -> "中";
            case "HIGH" -> "高";
            default -> level;
        };
    }

    /** 风控检查码 → 中文；未知原样。 */
    public static String checkCodeZh(String code) {
        if (code == null || code.isBlank()) {
            return "";
        }
        return switch (code.trim().toUpperCase()) {
            case "LIQUIDITY_GATE" -> "流动性闸门";
            case "DAILY_LOSS_LIMIT" -> "日亏损上限";
            case "DRAWDOWN_LIMIT" -> "最大回撤上限";
            case "CONSECUTIVE_LOSSES" -> "连亏上限";
            case "RISK_MAX_ORDER_VALUE" -> "单笔订单金额超限";
            case "RISK_MAX_ORDERS_PER_MINUTE" -> "每分钟下单次数超限";
            case "RISK_MAX_POSITION_VALUE_PER_INSTRUMENT" -> "单标的持仓金额超限";
            case "RISK_MAX_TOTAL_POSITION_VALUE" -> "总持仓金额超限";
            default -> code.trim();
        };
    }

    /** 止损止盈类型：STOP_LOSS → 止损、TAKE_PROFIT → 止盈，其余原样。 */
    public static String slTpKindZh(Object raw) {
        if (raw == null) {
            return "";
        }
        String kind = String.valueOf(raw).trim();
        return switch (kind.toUpperCase()) {
            case "STOP_LOSS" -> "止损";
            case "TAKE_PROFIT" -> "止盈";
            default -> kind;
        };
    }
}
