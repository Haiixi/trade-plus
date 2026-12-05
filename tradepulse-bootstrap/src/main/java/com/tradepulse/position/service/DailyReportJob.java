package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.List;

import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.ClosedTradeCalculator;
import com.tradepulse.position.domain.Decimals;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 每日报告（需求 §3.3）：UTC 0:10 汇总昨日（UTC）创建过订单的账户。
 *
 * <p>内容：昨日平仓笔数 / 胜场 / 已实现盈亏（{@link ClosedTradeCalculator} FIFO 口径，
 * 按 {@code closedAt} 落在昨日过滤）、昨日订单数、当前权益、当前持仓数。
 * 没有任何订单的账户不发；单个账户出错只记日志。核心方法 {@link #reportFor(LocalDate)}
 * 把日期作为参数，便于测试。调度必须显式 UTC（服务器时区 +08:00）。
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class DailyReportJob {

    public static final String TYPE_DAILY_REPORT = "DAILY_REPORT";

    private static final DateTimeFormatter DAY_KEY = DateTimeFormatter.ISO_LOCAL_DATE;

    private final AccountRepository accountRepository;
    private final OrderRepository orderRepository;
    private final PositionRepository positionRepository;
    private final AccountValuationService valuation;
    private final AlertEventService alertEventService;

    /** 每天 UTC 0:10 报告昨日；cron 与时区可用 {@code tradepulse.position.daily-report-cron} 覆盖。 */
    @Scheduled(cron = "${tradepulse.position.daily-report-cron:0 10 0 * * *}", zone = "UTC")
    public void run() {
        reportFor(LocalDate.now(ZoneOffset.UTC).minusDays(1));
    }

    /** 对指定 UTC 日期创建过订单的每个账户发一条日报（无订单的账户不发）。 */
    public void reportFor(LocalDate day) {
        Instant from = day.atStartOfDay().toInstant(ZoneOffset.UTC);
        Instant to = day.plusDays(1).atStartOfDay().toInstant(ZoneOffset.UTC);
        for (Long accountId : orderRepository.findAccountIdsWithOrdersBetween(from, to)) {
            try {
                reportAccount(accountId, day, from, to);
            } catch (RuntimeException ex) {
                log.warn("账户 {} 每日报告生成失败：{}", accountId, ex.getMessage());
            }
        }
    }

    private void reportAccount(Long accountId, LocalDate day, Instant from, Instant to) {
        Account account = accountRepository.findById(accountId).orElse(null);
        if (account == null) {
            return;
        }
        // 昨日平仓：FIFO 口径 + closedAt 落在昨日
        List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator
                .calculate(orderRepository.findByAccountIdAndStatusOrderByIdAsc(accountId, "FILLED"))
                .stream()
                .filter(trade -> !trade.closedAt().isBefore(from) && trade.closedAt().isBefore(to))
                .toList();
        int closed = trades.size();
        long wins = trades.stream().filter(trade -> trade.pnl().signum() > 0).count();
        long losses = trades.stream().filter(trade -> trade.pnl().signum() < 0).count();
        BigDecimal realizedPnl = trades.stream()
                .map(ClosedTradeCalculator.ClosedTrade::pnl)
                .reduce(BigDecimal.ZERO, BigDecimal::add);
        long orderCount = orderRepository
                .countByAccountIdAndCreatedAtGreaterThanEqualAndCreatedAtLessThan(accountId, from, to);
        BigDecimal equity = valuation.equityOf(account);
        long openPositions = positionRepository
                .findByAccountIdOrderByInstrumentIdAsc(accountId).stream()
                .filter(position -> position.getQuantity().signum() != 0)
                .count();
        BigDecimal winRate = closed == 0
                ? BigDecimal.ZERO
                : BigDecimal.valueOf(wins * 100L).divide(BigDecimal.valueOf(closed), Decimals.MC);

        String dayKey = DAY_KEY.format(day);
        try {
            alertEventService.publish(
                    account.getUserId(),
                    TYPE_DAILY_REPORT,
                    AlertLevel.INFO,
                    "日报 " + dayKey + "：已实现盈亏 " + Decimals.money(realizedPnl)
                            + "（" + closed + " 笔，胜率 " + Decimals.pct(winRate) + "%）",
                    "平仓 " + closed + " 笔（胜 " + wins + " / 负 " + losses + "）；昨日订单 "
                            + orderCount + " 笔；当前权益 " + Decimals.money(equity)
                            + "；当前持仓 " + openPositions + " 个",
                    "{\"accountId\":" + accountId
                            + ",\"date\":\"" + dayKey + "\""
                            + ",\"closedTrades\":" + closed
                            + ",\"wins\":" + wins
                            + ",\"realizedPnl\":\"" + realizedPnl.toPlainString() + "\""
                            + ",\"orderCount\":" + orderCount
                            + ",\"openPositions\":" + openPositions + "}",
                    "daily-report:" + accountId + ":" + dayKey);
        } catch (RuntimeException ex) {
            // 报告发送失败不影响其它账户
            log.warn("账户 {} 每日报告发送失败：{}", accountId, ex.getMessage());
        }
    }
}
