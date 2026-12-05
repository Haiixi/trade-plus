package com.tradepulse.strategy.ladder;

import java.math.BigDecimal;

/**
 * 策略额度阶梯（需求 §6.2）：限额与迁移阈值的事实源，全部按下单账户权益的百分比
 * （「以 10,000 USDT 权益为例……可按权益等比缩放」）。
 *
 * <ul>
 *   <li>L0 纸面：新建策略默认等级，禁止实盘下单（PAPER 不限）；</li>
 *   <li>L1 孵化：人工确认进入（不以 PAPER 笔数为门槛）；</li>
 *   <li>L2 试运行 / L3 生产：满足样本量、EV 显著为正、回撤、拒绝率等条件自动晋升；</li>
 *   <li>HALTED：连续两次自动降级后的暂停实盘，仅人工确认可重新进入 L1。</li>
 * </ul>
 *
 * <p>限额为 null 表示该阶段不设此项上限（如 L3 敞口按账户风险等级、L1 无回撤降级）。
 * 滑点相关条件（降级滑点 &gt; 0.3%、晋升条件⑤滑点/手续费占比）暂无数据来源，不执行。
 */
public enum LadderLevel {

    /** 纸面：禁止实盘，PAPER 不限。 */
    L0(null, null, null, null, 0, null, null, null, null),
    /** 孵化：1% / 3 笔 / 敞口 1% / 日亏 1%；连亏 3 笔或日亏超限降级。 */
    L1(pct("1"), 3, pct("1"), pct("1"), 3, null, pct("6"), 60L, null),
    /** 试运行：5% / 10 笔 / 敞口 5% / 日亏 2%；连亏 4 笔、回撤 > 6% 降级；晋升另需夏普≥1。 */
    L2(pct("5"), 10, pct("5"), pct("2"), 4, pct("6"), pct("10"), 120L, new BigDecimal("1.0")),
    /** 生产：20% / 20 笔 / 敞口按账户风险等级 / 日亏 4%；连亏 5 笔、回撤 > 15% 降级。 */
    L3(pct("20"), 20, null, pct("4"), 5, pct("15"), null, null, null),
    /** 暂停实盘：连续两次自动降级的结果，仅人工确认风险后重新进入 L1。 */
    HALTED(null, null, null, null, 0, null, null, null, null);

    private final BigDecimal orderNotionalPct;
    private final Integer ordersPerDay;
    private final BigDecimal exposurePct;
    private final BigDecimal dailyLossPct;
    private final int consecutiveLossLimit;
    private final BigDecimal drawdownDemotePct;
    private final BigDecimal promoteDrawdownCapPct;
    private final Long requiredTrades;
    private final BigDecimal requiredSharpe;

    LadderLevel(
            BigDecimal orderNotionalPct,
            Integer ordersPerDay,
            BigDecimal exposurePct,
            BigDecimal dailyLossPct,
            int consecutiveLossLimit,
            BigDecimal drawdownDemotePct,
            BigDecimal promoteDrawdownCapPct,
            Long requiredTrades,
            BigDecimal requiredSharpe) {
        this.orderNotionalPct = orderNotionalPct;
        this.ordersPerDay = ordersPerDay;
        this.exposurePct = exposurePct;
        this.dailyLossPct = dailyLossPct;
        this.consecutiveLossLimit = consecutiveLossLimit;
        this.drawdownDemotePct = drawdownDemotePct;
        this.promoteDrawdownCapPct = promoteDrawdownCapPct;
        this.requiredTrades = requiredTrades;
        this.requiredSharpe = requiredSharpe;
    }

    public static LadderLevel parse(String raw) {
        if (raw == null || raw.isBlank()) {
            return L0;
        }
        return valueOf(raw.trim().toUpperCase());
    }

    /** 实盘下单是否放行到限额校验（只有 L1–L3 允许实盘）。 */
    public boolean liveAllowed() {
        return this == L1 || this == L2 || this == L3;
    }

    /** 单笔名义上限（权益%）。 */
    public BigDecimal getOrderNotionalPct() {
        return orderNotionalPct;
    }

    /** 每日自动笔数上限。 */
    public Integer getOrdersPerDay() {
        return ordersPerDay;
    }

    /** 单策略敞口上限（权益%）；L3 为 null = 按账户风险等级，不设策略级上限。 */
    public BigDecimal getExposurePct() {
        return exposurePct;
    }

    /** 日亏损上限（权益%）。 */
    public BigDecimal getDailyLossPct() {
        return dailyLossPct;
    }

    /** 连亏降级阈值（笔）。 */
    public int getConsecutiveLossLimit() {
        return consecutiveLossLimit;
    }

    /** 回撤降级阈值（权益%）；L1 按需求表格不设回撤降级。 */
    public BigDecimal getDrawdownDemotePct() {
        return drawdownDemotePct;
    }

    /** 晋级回撤上限（权益%）；L3 / HALTED 无下一级为 null。 */
    public BigDecimal getPromoteDrawdownCapPct() {
        return promoteDrawdownCapPct;
    }

    /** 晋级所需实盘平仓样本数；L3 / HALTED 无下一级为 null。 */
    public Long getRequiredTrades() {
        return requiredTrades;
    }

    /** 晋级所需年化夏普下限；仅 L2 → L3 要求 ≥ 1.0。 */
    public BigDecimal getRequiredSharpe() {
        return requiredSharpe;
    }

    /** 自动晋级目标；L2 → L3、L3 / HALTED 无。 */
    public LadderLevel nextLevel() {
        return switch (this) {
            case L1 -> L2;
            case L2 -> L3;
            default -> null;
        };
    }

    /** 自动降级目标；L1 → L0（回到纸面），L0 / HALTED 无。 */
    public LadderLevel previousLevel() {
        return switch (this) {
            case L3 -> L2;
            case L2 -> L1;
            case L1 -> L0;
            default -> null;
        };
    }

    /** 中文名：纸面 / 孵化 / 试运行 / 生产 / 已暂停。 */
    public String label() {
        return switch (this) {
            case L0 -> "纸面";
            case L1 -> "孵化";
            case L2 -> "试运行";
            case L3 -> "生产";
            case HALTED -> "已暂停";
        };
    }

    /** 下单拦截建议与告警正文共用的限额摘要（笔数 + 单笔名义）。 */
    public String limitsSummary() {
        return switch (this) {
            case L1 -> "单笔名义 ≤ 1% 权益、每日 ≤ 3 笔";
            case L2 -> "单笔名义 ≤ 5% 权益、每日 ≤ 10 笔";
            case L3 -> "单笔名义 ≤ 20% 权益、每日 ≤ 20 笔";
            default -> "禁止实盘下单";
        };
    }

    /** 降级告警正文用的全量限额说明。 */
    public String limitsDetail() {
        return switch (this) {
            case L0 -> "L0（纸面）：禁止实盘下单，仅 PAPER 撮合";
            case L1 -> "L1（孵化）：单笔名义 ≤ 1% 权益、每日 ≤ 3 笔、单策略敞口 ≤ 1% 权益、日亏损 ≤ 1%";
            case L2 -> "L2（试运行）：单笔名义 ≤ 5% 权益、每日 ≤ 10 笔、单策略敞口 ≤ 5% 权益、日亏损 ≤ 2%";
            case L3 -> "L3（生产）：单笔名义 ≤ 20% 权益、每日 ≤ 20 笔、敞口按账户风险等级限额、日亏损 ≤ 4%";
            case HALTED -> "HALTED（暂停实盘）：需人工确认风险后重新进入 L1";
        };
    }

    private static BigDecimal pct(String value) {
        return new BigDecimal(value);
    }
}
