package com.tradepulse.subscription.service;

import java.time.Instant;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;

import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.dto.request.UpdateExecutionRequest;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;
import com.tradepulse.strategy.support.StrategyNotifyPublisher;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.dto.request.CreateSubscriptionRequest;
import com.tradepulse.subscription.dto.request.PatchSubscriptionRequest;
import com.tradepulse.subscription.dto.response.SubscriptionListResponse;
import com.tradepulse.subscription.dto.response.SubscriptionResponse;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.service.AccountMembershipLock;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class StrategySubscriptionService {

    private static final String STATUS_ACTIVE = "ACTIVE";
    private static final String STATUS_PAUSED = "PAUSED";

    private final StrategySubscriptionRepository subscriptionRepository;
    private final StrategyRepository strategyRepository;
    private final InstrumentRepository instrumentRepository;
    private final ExecutionConfigFactory executionConfigFactory;
    private final StrategyNotifyPublisher strategyNotifyPublisher;
    private final com.tradepulse.trade.repo.TradeTaskRepository tradeTaskRepository;
    private final AccountRepository accountRepository;
    private final AccountMembershipLock accountMembershipLock;

    @Transactional
    public SubscriptionResponse create(
            AuthUserPrincipal principal, CreateSubscriptionRequest request) {
        Strategy strategy = requireOwnedStrategy(principal.getUserId(), request.strategyPublicId());
        Instrument instrument =
                instrumentRepository
                        .findByInstrumentId(request.instrumentId().trim())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Instrument not found")
                                                .withMessageZh("标的不存在"));
        if (!instrument.getAssetClass().name().equals(strategy.getAssetClass())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "instrument assetClass must match strategy")
                    .withMessageZh("标的的 assetClass 必须与策略一致");
        }
        String interval = ExecutionConfigFactory.requireInterval(request.interval());
        if (subscriptionRepository.existsByStrategyIdAndInstrumentIdAndBarInterval(
                strategy.getId(), instrument.getInstrumentId(), interval)) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Subscription already exists for this strategy, instrument, and interval")
                    .withMessageZh("该策略、标的与周期下的订阅已存在");
        }

        Instant now = Instant.now();
        StrategySubscription subscription =
                new StrategySubscription(
                        UUID.randomUUID(),
                        strategy.getId(),
                        principal.getUserId(),
                        instrument.getInstrumentId(),
                        interval,
                        STATUS_ACTIVE,
                        ExecutionConfigFactory.defaultOff(),
                        now,
                        now);
        try {
            subscriptionRepository.saveAndFlush(subscription);
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Subscription already exists for this strategy, instrument, and interval")
                    .withMessageZh("该策略、标的与周期下的订阅已存在");
        }
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
        return SubscriptionResponse.from(subscription, strategy);
    }

    @Transactional(readOnly = true)
    public SubscriptionListResponse list(AuthUserPrincipal principal, String strategyPublicId) {
        List<StrategySubscription> rows;
        if (strategyPublicId == null || strategyPublicId.isBlank()) {
            rows = subscriptionRepository.findByUserIdOrderByUpdatedAtDesc(principal.getUserId());
        } else {
            Strategy strategy = requireOwnedStrategy(principal.getUserId(), strategyPublicId);
            rows =
                    subscriptionRepository.findByUserIdAndStrategyIdOrderByUpdatedAtDesc(
                            principal.getUserId(), strategy.getId());
        }
        List<SubscriptionResponse> items =
                rows.stream()
                        .map(
                                sub -> {
                                    Strategy strategy =
                                            strategyRepository
                                                    .findById(sub.getStrategyId())
                                                    .orElseThrow(
                                                            () ->
                                                                    new ApiException(
                                                                            ErrorCode.NOT_FOUND,
                                                                            HttpStatus.NOT_FOUND,
                                                                            "Strategy not found")
                                                                            .withMessageZh("策略不存在"));
                                    return SubscriptionResponse.from(sub, strategy);
                                })
                        .toList();
        return new SubscriptionListResponse(items);
    }

    @Transactional
    public SubscriptionResponse patch(
            AuthUserPrincipal principal, String publicId, PatchSubscriptionRequest request) {
        StrategySubscription subscription = requireOwned(principal.getUserId(), publicId);
        Strategy strategy = requireStrategy(subscription.getStrategyId());
        boolean changed = false;
        String resultingStatus = subscription.getStatus();
        Map<String, Object> resultingExecution = subscription.getExecutionJson();
        if (request.status() != null && !request.status().isBlank()) {
            String status = request.status().trim().toUpperCase(Locale.ROOT);
            if (!STATUS_ACTIVE.equals(status) && !STATUS_PAUSED.equals(status)) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "status must be ACTIVE or PAUSED")
                        .withMessageZh("status 必须是 ACTIVE 或 PAUSED");
            }
            resultingStatus = status;
            changed = true;
        }
        if (request.mode() != null && !request.mode().isBlank()) {
            resultingExecution =
                    executionConfigFactory.fromRequest(
                            principal,
                            strategy.getAssetClass(),
                            strategy.getId(),
                            new UpdateExecutionRequest(
                                    request.mode(),
                                    request.accountPublicId(),
                                    request.qty(),
                                    request.connectionPublicId(), null));
            changed = true;
        }
        if (!changed) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "status or execution mode is required")
                    .withMessageZh("status 与执行配置至少提供一项");
        }
        // F-10（第 11 轮）：旧入口不得把订阅在账户冻结期间写成运行状态（ACTIVE + PAPER/LIVE +
        // 绑定账户）。按写入后的结果状态判断：非运行状态（mode=OFF、status=PAUSED）与未冻结账户
        // 照旧允许；账户咨询锁是本事务第一把锁，取锁后刷新账户读取最新已提交状态。
        rejectIfRunningOnFrozenAccount(principal.getUserId(), resultingStatus, resultingExecution);
        subscription.setStatus(resultingStatus);
        subscription.setExecutionJson(resultingExecution);
        subscription.setUpdatedAt(Instant.now());
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
        return SubscriptionResponse.from(subscription, strategy);
    }

    @Transactional
    public SubscriptionResponse updateExecution(
            AuthUserPrincipal principal, String publicId, UpdateExecutionRequest request) {
        StrategySubscription subscription = requireOwned(principal.getUserId(), publicId);
        Strategy strategy = requireStrategy(subscription.getStrategyId());
        Map<String, Object> executionJson =
                executionConfigFactory.fromRequest(
                        principal, strategy.getAssetClass(), strategy.getId(), request);
        // F-10（第 11 轮）：与 patch 相同，按写入后的结果状态拒绝冻结账户下的运行配置。
        rejectIfRunningOnFrozenAccount(principal.getUserId(), subscription.getStatus(), executionJson);
        subscription.setExecutionJson(executionJson);
        subscription.setUpdatedAt(Instant.now());
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
        return SubscriptionResponse.from(subscription, strategy);
    }

    /**
     * 第 11 轮（F-10）：写入后的订阅状态为运行中（status=ACTIVE 且 execution_json.mode ∈
     * {PAPER, LIVE} 且带 accountPublicId）时，对目标账户取账户咨询锁并刷新，若账户已冻结则按
     * 既有领域错误码写法返回 422（code=VALIDATION_ERROR、message=ACCOUNT_FROZEN、messageZh 中文提示）。
     * 其余情况（PAUSED / OFF / 无绑定账户）不做冻结拦截、也不取锁。
     */
    private void rejectIfRunningOnFrozenAccount(
            Long userId, String status, Map<String, Object> execution) {
        if (!STATUS_ACTIVE.equals(status) || execution == null) {
            return;
        }
        String mode = String.valueOf(execution.getOrDefault("mode", "OFF")).toUpperCase(Locale.ROOT);
        if (!"PAPER".equals(mode) && !"LIVE".equals(mode)) {
            return;
        }
        Object accountPublicIdRaw = execution.get("accountPublicId");
        if (accountPublicIdRaw == null || String.valueOf(accountPublicIdRaw).isBlank()) {
            return;
        }
        UUID accountPublicId;
        try {
            accountPublicId = UUID.fromString(String.valueOf(accountPublicIdRaw).trim());
        } catch (IllegalArgumentException ex) {
            return;
        }
        Account account = accountRepository.findByPublicIdAndUserId(accountPublicId, userId).orElse(null);
        if (account == null) {
            return;
        }
        accountMembershipLock.lock(account.getId());
        accountMembershipLock.refresh(account);
        if (Account.STATUS_FROZEN.equals(account.getStatus())) {
            throw new ApiException(
                            ErrorCode.VALIDATION_ERROR,
                            HttpStatus.UNPROCESSABLE_ENTITY,
                            "ACCOUNT_FROZEN")
                    .withMessageZh("账户已冻结，暂不能开启自动交易，请先解冻账户");
        }
    }

    @Transactional
    public void delete(AuthUserPrincipal principal, String publicId) {
        StrategySubscription subscription = requireOwned(principal.getUserId(), publicId);
        Strategy strategy = requireStrategy(subscription.getStrategyId());
        // 交易管理（V51）：订阅已被交易引用时不能直接删——订阅 ↔ 交易一一对应
        if (tradeTaskRepository.existsBySubscriptionId(subscription.getId())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Subscription is used by a trade task")
                    .withMessageZh("该订阅已被交易使用，请在交易管理中处理");
        }
        subscriptionRepository.delete(subscription);
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
    }

    private StrategySubscription requireOwned(Long userId, String publicIdRaw) {
        UUID publicId = parsePublicId(publicIdRaw, "Subscription not found", "订阅不存在");
        StrategySubscription subscription =
                subscriptionRepository
                        .findByPublicId(publicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Subscription not found")
                                                .withMessageZh("订阅不存在"));
        if (!subscription.getUserId().equals(userId)) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Subscription access denied")
                    .withMessageZh("无权访问该订阅");
        }
        return subscription;
    }

    private Strategy requireOwnedStrategy(Long userId, String publicIdRaw) {
        UUID publicId = parsePublicId(publicIdRaw, "Strategy not found", "策略不存在");
        Strategy strategy =
                strategyRepository
                        .findByPublicId(publicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Strategy not found")
                                                .withMessageZh("策略不存在"));
        if (!strategy.getUserId().equals(userId)) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Strategy access denied")
                    .withMessageZh("无权访问该策略");
        }
        return strategy;
    }

    private Strategy requireStrategy(Long strategyId) {
        return strategyRepository
                .findById(strategyId)
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Strategy not found")
                                        .withMessageZh("策略不存在"));
    }

    private static UUID parsePublicId(
            String publicId, String notFoundMessage, String notFoundMessageZh) {
        try {
            return UUID.fromString(publicId);
        } catch (IllegalArgumentException ex) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, notFoundMessage)
                    .withMessageZh(notFoundMessageZh);
        }
    }
}
