package com.tradepulse.strategy.ladder;

import java.math.BigDecimal;
import java.math.MathContext;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.springframework.stereotype.Service;

import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.ClosedTradeCalculator;
import com.tradepulse.position.domain.ClosedTradeCalculator.ClosedTrade;
import com.tradepulse.position.service.AccountValuationService;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 阶梯样本统计（需求 §6.2 晋级 / 降级判据的口径，唯一事实源）：
 * 样本只认 {@code entered_at} 之后的 LIVE 实盘平仓（晋升样本不认 PAPER），订单按账户分组后
 * 分别 FIFO（{@link ClosedTradeCalculator} 要求同一账户内 id 升序），再按平仓时间合并。
 *
 * <p>近似口径说明（需求未定义处以注释为准）：需求以「账户权益」为分母，但没有权益历史——
 * 回撤% 的分母取「评估时主账户权益」（主账户 = 该策略最近一笔实盘平仓所在账户），属近似值；
 * 每笔收益率 r_i = pnl_i / notional_i 为自有口径。
 */
@Service
@RequiredArgsConstructor
@Slf4j
public class StrategyLadderStatsService {

    /** t 检验显著阈值（需求：期望值在 95% 置信下显著）。 */
    public static final BigDecimal T_THRESHOLD = new BigDecimal("1.96");

    private final OrderRepository orderRepository;
    private final AccountRepository accountRepository;
    private final AccountValuationService valuationService;

    /**
     * 统计结果。{@code drawdownPct / equity} 在主账户不存在（如被删除）时为 null——
     * 调用方不得把 null 当 0 参与回撤类比较（无法核实回撤时既不自动降级也不自动晋级）。
     */
    public record LadderStats(
            int closedTrades,
            BigDecimal meanReturn,
            BigDecimal tStat,
            BigDecimal sharpe,
            BigDecimal drawdownUsdt,
            BigDecimal drawdownPct,
            int consecutiveLosses,
            BigDecimal todayRealizedPnl,
            int stageDays,
            BigDecimal equity) {
    }

    /** 统计 {@code enteredAt} 之后（closedAt > enteredAt）的 LIVE 平仓样本。 */
    public LadderStats stats(Long strategyId, Instant enteredAt) {
        List<Order> orders = orderRepository.findByStrategyIdAndModeAndStatusOrderByIdAsc(
                strategyId, "LIVE", "FILLED");
        List<ClosedTrade> trades = new ArrayList<>();
        Map<Long, Long> accountIdByOrderId = new HashMap<>();
        for (List<Order> accountOrders : groupByAccount(orders).values()) {
            for (ClosedTrade trade : ClosedTradeCalculator.calculate(accountOrders)) {
                if (trade.closedAt() != null && trade.closedAt().isAfter(enteredAt)) {
                    trades.add(trade);
                }
            }
            for (Order order : accountOrders) {
                accountIdByOrderId.put(order.getId(), order.getAccountId());
            }
        }
        trades.sort(Comparator.comparing(ClosedTrade::closedAt).thenComparing(ClosedTrade::orderId));

        BigDecimal equity = null;
        if (!trades.isEmpty()) {
            // 主账户 = 最近一笔实盘平仓所在账户（见类注释的近似口径说明）
            Long primaryAccountId =
                    accountIdByOrderId.get(trades.get(trades.size() - 1).orderId());
            if (primaryAccountId != null) {
                equity = accountRepository.findById(primaryAccountId)
                        .map(valuationService::equityOf)
                        .orElse(null);
            }
        }

        BigDecimal meanReturn = meanReturn(trades);
        BigDecimal drawdownUsdt = maxDrawdown(trades);
        BigDecimal drawdownPct = equity == null || equity.signum() <= 0
                ? null
                : drawdownUsdt.divide(equity, MathContext.DECIMAL64).multiply(BigDecimal.valueOf(100));
        return new LadderStats(
                trades.size(),
                meanReturn,
                tStat(trades, meanReturn),
                annualizedSharpe(trades, enteredAt),
                drawdownUsdt,
                drawdownPct,
                consecutiveLosses(trades),
                todayRealizedPnl(trades),
                stageDays(enteredAt),
                equity);
    }

    /** 均值 r_i（分数，非百分比）；notional ≤ 0 的样本跳过，无有效样本记 0。 */
    private static BigDecimal meanReturn(List<ClosedTrade> trades) {
        List<BigDecimal> returns = perTradeReturns(trades);
        if (returns.isEmpty()) {
            return BigDecimal.ZERO;
        }
        BigDecimal sum = returns.stream().reduce(BigDecimal.ZERO, BigDecimal::add);
        return sum.divide(BigDecimal.valueOf(returns.size()), MathContext.DECIMAL64);
    }

    /** t 值 = 均值 / (样本标准差 / √n)；样本 < 2 或标准差为 0 记 0（按任务口径）。 */
    private static BigDecimal tStat(List<ClosedTrade> trades, BigDecimal mean) {
        List<BigDecimal> returns = perTradeReturns(trades);
        int n = returns.size();
        if (n < 2) {
            return BigDecimal.ZERO;
        }
        BigDecimal squared = BigDecimal.ZERO;
        for (BigDecimal r : returns) {
            BigDecimal diff = r.subtract(mean);
            squared = squared.add(diff.multiply(diff));
        }
        double std = Math.sqrt(
                squared.divide(BigDecimal.valueOf(n - 1), MathContext.DECIMAL64).doubleValue());
        if (std == 0) {
            return BigDecimal.ZERO;
        }
        return BigDecimal.valueOf(mean.doubleValue() / (std / Math.sqrt(n)));
    }

    /** 累计盈亏曲线最大回撤（USDT）：峰值从 0 起算，只亏不赚的策略回撤 = 最大累计亏损。 */
    private static BigDecimal maxDrawdown(List<ClosedTrade> trades) {
        BigDecimal cum = BigDecimal.ZERO;
        BigDecimal peak = BigDecimal.ZERO;
        BigDecimal maxDd = BigDecimal.ZERO;
        for (ClosedTrade trade : trades) {
            cum = cum.add(trade.pnl());
            if (cum.compareTo(peak) > 0) {
                peak = cum;
            }
            BigDecimal dd = peak.subtract(cum);
            if (dd.compareTo(maxDd) > 0) {
                maxDd = dd;
            }
        }
        return maxDd;
    }

    /** 当前连亏笔数：从最新一笔往前数 pnl < 0 的记录；pnl ≥ 0 打断（0 盈亏视为打断连亏）。 */
    private static int consecutiveLosses(List<ClosedTrade> trades) {
        int streak = 0;
        for (int i = trades.size() - 1; i >= 0; i--) {
            if (trades.get(i).pnl().signum() < 0) {
                streak++;
            } else {
                break;
            }
        }
        return streak;
    }

    /** 今日（UTC，按 closedAt）已实现盈亏汇总。 */
    private static BigDecimal todayRealizedPnl(List<ClosedTrade> trades) {
        Instant dayStart = LocalDate.now(ZoneOffset.UTC).atStartOfDay().toInstant(ZoneOffset.UTC);
        BigDecimal pnl = BigDecimal.ZERO;
        for (ClosedTrade trade : trades) {
            if (trade.closedAt() != null && !trade.closedAt().isBefore(dayStart)) {
                pnl = pnl.add(trade.pnl());
            }
        }
        return pnl;
    }

    /**
     * 年化夏普：日盈亏序列（entered_at 的 UTC 日到今天，无交易日补 0）的
     * 日均值 / 日标准差 × √365；标准差为 0 或不足 2 天记 0。
     */
    private static BigDecimal annualizedSharpe(List<ClosedTrade> trades, Instant enteredAt) {
        LocalDate start = enteredAt.atZone(ZoneOffset.UTC).toLocalDate();
        LocalDate today = LocalDate.now(ZoneOffset.UTC);
        if (start.isAfter(today)) {
            start = today;
        }
        Map<LocalDate, BigDecimal> daily = new LinkedHashMap<>();
        for (LocalDate d = start; !d.isAfter(today); d = d.plusDays(1)) {
            daily.put(d, BigDecimal.ZERO);
        }
        for (ClosedTrade trade : trades) {
            if (trade.closedAt() == null) {
                continue;
            }
            daily.merge(trade.closedAt().atZone(ZoneOffset.UTC).toLocalDate(), trade.pnl(), BigDecimal::add);
        }
        int days = daily.size();
        if (days < 2) {
            return BigDecimal.ZERO;
        }
        BigDecimal sum = daily.values().stream().reduce(BigDecimal.ZERO, BigDecimal::add);
        double mean = sum.doubleValue() / days;
        double squared = 0;
        for (BigDecimal v : daily.values()) {
            double diff = v.doubleValue() - mean;
            squared += diff * diff;
        }
        double std = Math.sqrt(squared / (days - 1));
        if (std == 0) {
            return BigDecimal.ZERO;
        }
        return BigDecimal.valueOf(mean / std * Math.sqrt(365));
    }

    /** 当前阶段自然日数（UTC 日期差；entered_at 当日记 0）。 */
    private static int stageDays(Instant enteredAt) {
        LocalDate entered = enteredAt.atZone(ZoneOffset.UTC).toLocalDate();
        return (int) ChronoUnit.DAYS.between(entered, LocalDate.now(ZoneOffset.UTC));
    }

    private static List<BigDecimal> perTradeReturns(List<ClosedTrade> trades) {
        List<BigDecimal> returns = new ArrayList<>(trades.size());
        for (ClosedTrade trade : trades) {
            if (trade.notional().signum() <= 0) {
                continue;
            }
            returns.add(trade.pnl().divide(trade.notional(), MathContext.DECIMAL64));
        }
        return returns;
    }

    private static Map<Long, List<Order>> groupByAccount(List<Order> orders) {
        Map<Long, List<Order>> byAccount = new LinkedHashMap<>();
        for (Order order : orders) {
            byAccount.computeIfAbsent(order.getAccountId(), k -> new ArrayList<>()).add(order);
        }
        return byAccount;
    }
}
