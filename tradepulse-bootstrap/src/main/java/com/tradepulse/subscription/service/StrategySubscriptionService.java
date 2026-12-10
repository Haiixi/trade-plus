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
        if (request.status() != null && !request.status().isBlank()) {
            String status = request.status().trim().toUpperCase(Locale.ROOT);
            if (!STATUS_ACTIVE.equals(status) && !STATUS_PAUSED.equals(status)) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "status must be ACTIVE or PAUSED")
                        .withMessageZh("status 必须是 ACTIVE 或 PAUSED");
            }
            subscription.setStatus(status);
            changed = true;
        }
        if (request.mode() != null && !request.mode().isBlank()) {
            subscription.setExecutionJson(
                    executionConfigFactory.fromRequest(
                            principal,
                            strategy.getAssetClass(),
                            strategy.getId(),
                            new UpdateExecutionRequest(
                                    request.mode(),
                                    request.accountPublicId(),
                                    request.qty(),
                                    request.connectionPublicId(), null)));
            changed = true;
        }
        if (!changed) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "status or execution mode is required")
                    .withMessageZh("status 与执行配置至少提供一项");
        }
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
        subscription.setExecutionJson(executionJson);
        subscription.setUpdatedAt(Instant.now());
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
        return SubscriptionResponse.from(subscription, strategy);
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
