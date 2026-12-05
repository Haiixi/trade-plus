package com.tradepulse.strategy.ladder;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.support.OrderRiskEvaluationRequest;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.ClosedTradeCalculator;
import com.tradepulse.position.domain.ClosedTradeCalculator.ClosedTrade;
import com.tradepulse.position.service.AccountValuationService;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.position.domain.Decimals;

import lombok.RequiredArgsConstructor;

/**
 * 实盘信号下单的策略阶梯校验（需求 §6.2）：仅 source = SIGNAL 且 mode = LIVE 时调用
 * （判定在 {@link com.tradepulse.paper.support.OrderRiskEvaluationRequest#ladderApplies()}）。
 * 直接下单 / 计划单 / precheck / PAPER 信号一律不进入本类，也不写阶梯状态。
 *
 * <p>检查项（全部 blocking，追加在 LIQUIDITY_GATE 之后）：
 * {@code LADDER_LIVE_GATE → LADDER_NOTIONAL → LADDER_ORDERS_PER_DAY → LADDER_EXPOSURE
 * → LADDER_DAILY_LOSS}。限额全部按下单账户权益的百分比（可等比缩放）。
 */
@Service
@RequiredArgsConstructor
public class StrategyLadderCheckService {

    public static final String CODE_LIVE_GATE = "LADDER_LIVE_GATE";
    public static final String CODE_NOTIONAL = "LADDER_NOTIONAL";
    public static final String CODE_ORDERS_PER_DAY = "LADDER_ORDERS_PER_DAY";
    public static final String CODE_EXPOSURE = "LADDER_EXPOSURE";
    public static final String CODE_DAILY_LOSS = "LADDER_DAILY_LOSS";

    private final StrategyRepository strategyRepository;
    private final StrategyLadderStateService stateService;
    private final OrderRepository orderRepository;
    private final AccountValuationService valuationService;

    /** 组合信号（无 strategyId）是否允许实盘下单；默认关闭，仅策略信号可实盘。 */
    @Value("${tradepulse.ladder.allow-book-live:false}")
    private boolean allowBookLive;

    /** 单项检查的结构化结果（由评估入口映射为 CheckResult，全部 blocking）。 */
    public record LadderCheck(String code, boolean pass, String detail) {
    }

    /**
     * 校验结果：{@code level} 非空表示闸门放行且处于 L1–L3（调用方据此外推限额检查并记计数）；
     * {@code limitsFailed} = 除 {@code LADDER_LIVE_GATE} 外任一项失败（供 consecutive_blocks 计数）。
     */
    public record LadderCheckOutcome(LadderLevel level, List<LadderCheck> checks, boolean limitsFailed) {

        public String suggestion() {
            if (!limitsFailed || level == null) {
                return null;
            }
            return "策略处于 " + level.name() + " " + level.label() + "期：" + level.limitsSummary()
                    + "；可在策略页查看阶梯进度";
        }
    }

    /**
     * 执行阶梯校验。{@code notional} 为本单名义（qty × entry），{@code equity} 为下单账户权益
     * （评估入口已保证为正）。
     */
    public LadderCheckOutcome check(Long strategyId, Long accountId, String instrumentId,
                                    BigDecimal notional, BigDecimal equity) {
        List<LadderCheck> checks = new ArrayList<>();
        if (strategyId == null) {
            checks.add(new LadderCheck(
                    CODE_LIVE_GATE,
                    allowBookLive,
                    allowBookLive
                            ? "组合信号实盘下单已启用（tradepulse.ladder.allow-book-live=true）"
                            : "组合信号实盘下单未启用（tradepulse.ladder.allow-book-live="
                                    + allowBookLive + "），仅策略信号可实盘下单"));
            return new LadderCheckOutcome(null, checks, false);
        }
        Strategy strategy = strategyRepository.findById(strategyId).orElse(null);
        if (strategy == null) {
            checks.add(new LadderCheck(CODE_LIVE_GATE, false, "策略不存在"));
            return new LadderCheckOutcome(null, checks, false);
        }
        StrategyLadderState state = stateService.stateOf(strategyId);
        LadderLevel level = state.levelEnum();
        if (level == LadderLevel.L0) {
            checks.add(new LadderCheck(
                    CODE_LIVE_GATE,
                    false,
                    "策略阶梯 L0（纸面）：新建策略默认禁止实盘下单，请在策略页确认风险后进入 L1"));
            return new LadderCheckOutcome(null, checks, false);
        }
        if (level == LadderLevel.HALTED) {
            String note = state.getNote() == null || state.getNote().isBlank()
                    ? "未记录原因" : state.getNote();
            checks.add(new LadderCheck(CODE_LIVE_GATE, false, "策略阶梯已暂停实盘（HALTED）：" + note));
            return new LadderCheckOutcome(null, checks, false);
        }
        checks.add(new LadderCheck(
                CODE_LIVE_GATE, true, "策略阶梯等级 " + level.name() + "（" + level.label() + "）"));

        boolean limitsFailed = false;
        limitsFailed |= appendNotional(checks, level, notional, equity);
        limitsFailed |= appendOrdersPerDay(checks, strategyId, level);
        limitsFailed |= appendExposure(checks, accountId, strategyId, instrumentId, level, equity);
        limitsFailed |= appendDailyLoss(checks, strategyId, level, equity);
        return new LadderCheckOutcome(level, checks, limitsFailed);
    }

    private boolean appendNotional(List<LadderCheck> checks, LadderLevel level,
                                   BigDecimal notional, BigDecimal equity) {
        BigDecimal usedPct = notional.divide(equity, Decimals.MC).multiply(Decimals.HUNDRED);
        BigDecimal cap = level.getOrderNotionalPct();
        boolean ok = usedPct.compareTo(cap) <= 0;
        checks.add(new LadderCheck(
                CODE_NOTIONAL,
                ok,
                "本单名义 " + Decimals.money(notional) + " USDT 占权益 " + Decimals.pct(usedPct) + "% "
                        + (ok ? "≤" : ">") + " 上限 " + Decimals.pct(cap) + "%（"
                        + level.name() + " " + level.label() + "）"));
        return !ok;
    }

    private boolean appendOrdersPerDay(List<LadderCheck> checks, Long strategyId, LadderLevel level) {
        Instant dayStart = LocalDate.now(ZoneOffset.UTC).atStartOfDay().toInstant(ZoneOffset.UTC);
        long today = orderRepository.countByStrategyIdAndModeAndStatusNotAndCreatedAtAfter(
                strategyId, OrderRiskEvaluationRequest.MODE_LIVE, "REJECTED", dayStart);
        Integer cap = level.getOrdersPerDay();
        boolean ok = BigDecimal.valueOf(today).compareTo(BigDecimal.valueOf(cap)) < 0;
        checks.add(new LadderCheck(
                CODE_ORDERS_PER_DAY,
                ok,
                "今日该策略已下实盘单 " + today + " 笔，上限 " + cap + " 笔（"
                        + level.name() + " " + level.label() + "）"));
        return !ok;
    }

    /**
     * 单策略敞口：本账户内该策略 LIVE FILLED 订单按标的净数量（ΣBUY − ΣSELL），
     * 价格取标记价、取不到用该标的最近一笔成交价；Σ|净数量 × 价格| / 权益 × 100 ≤ 上限。
     * L3 直接通过（敞口按账户风险等级限额，不设策略级上限）。
     */
    private boolean appendExposure(List<LadderCheck> checks, Long accountId, Long strategyId,
                                   String instrumentId, LadderLevel level, BigDecimal equity) {
        if (level == LadderLevel.L3) {
            checks.add(new LadderCheck(CODE_EXPOSURE, true, "L3 按账户风险等级限额，不设策略级敞口上限"));
            return false;
        }
        List<Order> orders = orderRepository
                .findByAccountIdAndStrategyIdAndModeAndStatusOrderByIdAsc(
                        accountId, strategyId, OrderRiskEvaluationRequest.MODE_LIVE, "FILLED");
        Map<String, BigDecimal> netQty = new LinkedHashMap<>();
        Map<String, BigDecimal> lastPrice = new HashMap<>();
        for (Order order : orders) {
            BigDecimal signed = "BUY".equals(order.getSide())
                    ? order.getQuantity()
                    : order.getQuantity().negate();
            netQty.merge(order.getInstrumentId(), signed, BigDecimal::add);
            lastPrice.put(order.getInstrumentId(), order.getPrice());
        }
        BigDecimal exposure = BigDecimal.ZERO;
        for (Map.Entry<String, BigDecimal> entry : netQty.entrySet()) {
            if (entry.getValue().signum() == 0) {
                continue;
            }
            Optional<BigDecimal> mark = valuationService.markPrice(entry.getKey());
            BigDecimal price = mark.orElseGet(() -> lastPrice.get(entry.getKey()));
            if (price == null) {
                continue;
            }
            exposure = exposure.add(entry.getValue().abs().multiply(price));
        }
        BigDecimal cap = level.getExposurePct();
        BigDecimal usedPct = exposure.divide(equity, Decimals.MC).multiply(Decimals.HUNDRED);
        boolean ok = usedPct.compareTo(cap) <= 0;
        checks.add(new LadderCheck(
                CODE_EXPOSURE,
                ok,
                "策略实盘净敞口 " + Decimals.money(exposure) + " USDT 占权益 " + Decimals.pct(usedPct) + "% "
                        + (ok ? "≤" : ">") + " 上限 " + Decimals.pct(cap) + "%（"
                        + level.name() + " " + level.label() + "）"));
        return !ok;
    }

    /**
     * 日亏损：该策略今日（UTC，按 closedAt）的 LIVE 已实现盈亏——订单按账户分组后分别 FIFO，
     * 再汇总；亏损% = −盈亏 / 权益 × 100 超过阶段上限则失败。
     */
    private boolean appendDailyLoss(List<LadderCheck> checks, Long strategyId, LadderLevel level,
                                    BigDecimal equity) {
        Instant dayStart = LocalDate.now(ZoneOffset.UTC).atStartOfDay().toInstant(ZoneOffset.UTC);
        List<Order> orders = orderRepository
                .findByStrategyIdAndModeAndStatusOrderByIdAsc(
                        strategyId, OrderRiskEvaluationRequest.MODE_LIVE, "FILLED");
        BigDecimal pnl = BigDecimal.ZERO;
        for (List<Order> accountOrders : groupByAccount(orders).values()) {
            for (ClosedTrade trade : ClosedTradeCalculator.calculate(accountOrders)) {
                if (trade.closedAt() != null && !trade.closedAt().isBefore(dayStart)) {
                    pnl = pnl.add(trade.pnl());
                }
            }
        }
        BigDecimal lossPct = pnl.signum() < 0
                ? pnl.negate().divide(equity, Decimals.MC).multiply(Decimals.HUNDRED)
                : BigDecimal.ZERO;
        BigDecimal cap = level.getDailyLossPct();
        boolean ok = lossPct.compareTo(cap) <= 0;
        checks.add(new LadderCheck(
                CODE_DAILY_LOSS,
                ok,
                "该策略今日实盘已实现盈亏 " + Decimals.money(pnl) + " USDT（亏损 "
                        + Decimals.pct(lossPct) + "% " + (ok ? "≤" : ">") + " 上限 "
                        + Decimals.pct(cap) + "%，" + level.name() + " " + level.label() + "）"));
        return !ok;
    }

    private static Map<Long, List<Order>> groupByAccount(List<Order> orders) {
        Map<Long, List<Order>> byAccount = new LinkedHashMap<>();
        for (Order order : orders) {
            byAccount.computeIfAbsent(order.getAccountId(), k -> new ArrayList<>()).add(order);
        }
        return byAccount;
    }

}
