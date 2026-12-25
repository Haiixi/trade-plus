package com.tradepulse.trade.service;

import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.backtest.dto.request.CreateBacktestRequest;
import com.tradepulse.backtest.dto.response.BacktestJobResponse;
import com.tradepulse.backtest.service.BacktestService;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 交易参数回测（需求 §5.6 / T12）：用交易当前的策略、标的、周期和金额创建一次回测，
 * 让用户在投入资金前先验证这套参数。
 *
 * <p>默认区间为最近 180 天（按 UTC 对齐到天），初始资金取交易的金额；结果进入既有
 * 回测任务队列，前端跳到策略详情的「回测」页签查看进度与结果。
 */
@Service
@RequiredArgsConstructor
public class TradeTaskBacktestService {

    private static final Duration DEFAULT_RANGE = Duration.ofDays(180);

    private final TradeTaskQueryService queryService;
    private final StrategyRepository strategyRepository;
    private final BacktestService backtestService;

    public BacktestJobResponse createForTrade(AuthUserPrincipal principal, String publicId) {
        TradeTask task = queryService.requireOwned(principal.getUserId(), publicId);
        Strategy strategy = strategyRepository.findById(task.getStrategyId())
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Strategy not found")
                        .withMessageZh("交易关联的策略不存在"));

        Instant end = Instant.now().truncatedTo(ChronoUnit.DAYS);
        Instant start = end.minus(DEFAULT_RANGE);
        String initialCash = task.getAmount() == null
                ? "10000"
                : task.getAmount().stripTrailingZeros().toPlainString();

        return backtestService.create(principal, new CreateBacktestRequest(
                strategy.getPublicId().toString(),
                start,
                end,
                initialCash,
                false,
                false,
                task.getInstrumentId(),
                task.getBarInterval(),
                null));
    }
}
