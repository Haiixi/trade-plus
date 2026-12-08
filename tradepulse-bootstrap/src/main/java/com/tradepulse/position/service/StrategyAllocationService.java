package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.dto.request.CreateStrategyAllocationRequest;
import com.tradepulse.position.dto.request.UpdateStrategyAllocationRequest;
import com.tradepulse.position.dto.response.AccountAllocationsResponse;
import com.tradepulse.position.dto.response.AllocationStats;
import com.tradepulse.position.dto.response.AllocationView;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 策略资金桶（设计：strategy-capital-allocation-design §4/§6）。
 *
 * <p>账户是资金池，桶是「账户 + 策略」的预算上限；分配总额不得超过账户现金。
 * P0 只做预算与可见性，持仓/订单的桶归属与按桶撮合在 P0b/P1 接入。
 */
@Service
@RequiredArgsConstructor
public class StrategyAllocationService {

    private static final BigDecimal MAX_RISK_PCT = new BigDecimal("10");
    private static final BigDecimal ZERO = BigDecimal.ZERO;
    private static final int SCALE = 8;

    private final StrategyAllocationRepository allocationRepository;
    private final AccountRepository accountRepository;
    private final StrategyRepository strategyRepository;
    private final PositionRepository positionRepository;
    private final OrderRepository orderRepository;
    private final PositionPlanRepository planRepository;

    @Transactional(readOnly = true)
    public AccountAllocationsResponse list(Long userId, String accountPublicId) {
        Account account = requireAccount(userId, accountPublicId);
        BigDecimal cash = scale(account.getCash());
        BigDecimal allocated = scale(allocationRepository.sumAllocatedByAccount(account.getId()));
        List<AllocationView> items = new ArrayList<>();
        for (StrategyAllocation allocation : allocationRepository.findByAccountIdOrderByCreatedAtAsc(account.getId())) {
            items.add(view(allocation));
        }
        BigDecimal unallocated = cash.subtract(allocated).max(ZERO);
        return new AccountAllocationsResponse(account.getPublicId(), cash, allocated, unallocated, items);
    }

    @Transactional
    public AllocationView create(Long userId, CreateStrategyAllocationRequest request) {
        Account account = requireAccount(userId, request.accountPublicId());
        Strategy strategy = requireOwnedStrategy(userId, request.strategyPublicId());
        requireSameAssetClass(account, strategy);

        BigDecimal amount = dec(request.allocatedAmount(), "allocatedAmount");
        if (amount.signum() <= 0) {
            throw bad("分配金额必须大于 0");
        }
        BigDecimal riskPct = optionalPct(request.riskPct());
        BigDecimal maxNotional = request.maxPositionNotional() == null || request.maxPositionNotional().isBlank()
                ? null
                : dec(request.maxPositionNotional(), "maxPositionNotional");

        allocationRepository.findByAccountIdAndStrategyId(account.getId(), strategy.getId())
                .ifPresent(existing -> {
                    throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT,
                            "该账户已为该策略分配资金，请直接调整");
                });

        BigDecimal current = scale(allocationRepository.sumAllocatedByAccount(account.getId()));
        if (current.add(amount).compareTo(scale(account.getCash())) > 0) {
            throw bad("分配总额超出账户现金：已分配 " + current.toPlainString()
                    + "，账户现金 " + scale(account.getCash()).toPlainString());
        }

        StrategyAllocation allocation = StrategyAllocation.of(
                userId, account.getId(), strategy.getId(), scale(amount), StrategyAllocation.ORIGIN_MANUAL);
        allocation.setRiskPct(riskPct);
        allocation.setMaxPositionNotional(maxNotional == null ? null : scale(maxNotional));
        return view(allocationRepository.save(allocation));
    }

    @Transactional
    public AllocationView update(Long userId, String publicId, UpdateStrategyAllocationRequest request) {
        StrategyAllocation allocation = requireOwned(userId, publicId);
        Account account = accountRepository.findById(allocation.getAccountId())
                .orElseThrow(() -> notFound("账户不存在"));

        if (request.allocatedAmount() != null && !request.allocatedAmount().isBlank()) {
            BigDecimal amount = dec(request.allocatedAmount(), "allocatedAmount");
            if (amount.signum() <= 0) {
                throw bad("分配金额必须大于 0");
            }
            BigDecimal current = scale(allocationRepository.sumAllocatedByAccount(account.getId()));
            BigDecimal previous = StrategyAllocation.STATUS_CLOSED.equals(allocation.getStatus())
                    ? ZERO
                    : scale(allocation.getAllocatedAmount());
            BigDecimal nextTotal = current.subtract(previous).add(amount);
            if (nextTotal.compareTo(scale(account.getCash())) > 0) {
                throw bad("分配总额超出账户现金：调整后 " + nextTotal.toPlainString()
                        + "，账户现金 " + scale(account.getCash()).toPlainString());
            }
            allocation.setAllocatedAmount(scale(amount));
        }
        if (request.riskPct() != null) {
            allocation.setRiskPct(request.riskPct().isBlank() ? null : optionalPct(request.riskPct()));
        }
        if (request.maxPositionNotional() != null) {
            allocation.setMaxPositionNotional(request.maxPositionNotional().isBlank()
                    ? null
                    : scale(dec(request.maxPositionNotional(), "maxPositionNotional")));
        }
        if (request.status() != null && !request.status().isBlank()) {
            String status = StrategyAllocation.normalizeStatus(request.status());
            if (StrategyAllocation.STATUS_CLOSED.equals(status)) {
                requireNoExposure(allocation, "有持仓或在途计划，不能关闭资金桶");
            }
            allocation.setStatus(status);
        }
        allocation.touch();
        return view(allocationRepository.save(allocation));
    }

    @Transactional
    public void delete(Long userId, String publicId) {
        StrategyAllocation allocation = requireOwned(userId, publicId);
        requireNoExposure(allocation, "有持仓或在途计划，不能删除资金桶");
        allocationRepository.delete(allocation);
    }

    @Transactional(readOnly = true)
    public AllocationStats stats(Long userId, String publicId) {
        StrategyAllocation allocation = requireOwned(userId, publicId);
        BigDecimal allocated = scale(allocation.getAllocatedAmount());
        BigDecimal used = usedOf(allocation.getId());
        Pnl pnl = realizedFor(allocation.getId());
        long orders = orderRepository.countByAllocation(allocation.getId());
        return new AllocationStats(
                allocation.getPublicId(),
                allocated,
                used,
                allocated.subtract(used).max(ZERO),
                allocated,
                pnl.realized(),
                ZERO,
                ZERO,
                pnl.closedTrades(),
                pnl.winCount(),
                pnl.winRate(),
                ZERO,
                orders);
    }

    // ---- helpers ----

    private AllocationView view(StrategyAllocation allocation) {
        BigDecimal allocated = scale(allocation.getAllocatedAmount());
        BigDecimal used = usedOf(allocation.getId());
        Pnl pnl = realizedFor(allocation.getId());
        String strategyName = strategyRepository.findById(allocation.getStrategyId())
                .map(Strategy::getName)
                .orElse(null);
        UUID strategyPublicId = strategyRepository.findById(allocation.getStrategyId())
                .map(Strategy::getPublicId)
                .orElse(null);
        return new AllocationView(
                allocation.getPublicId(),
                strategyPublicId,
                strategyName,
                allocated,
                used,
                allocated.subtract(used).max(ZERO),
                pnl.realized(),
                allocated.add(pnl.realized()),
                allocation.getRiskPct(),
                allocation.getMaxPositionNotional(),
                allocation.getStatus(),
                allocation.getOrigin(),
                allocation.getCreatedAt(),
                allocation.getUpdatedAt());
    }

    /** 桶级 FIFO 已实现盈亏（P0：不含手续费；未平仓按成本计 0 浮动）。 */
    private Pnl realizedFor(Long allocationId) {
        if (allocationId == null) {
            return new Pnl(ZERO, 0, 0, null);
        }
        java.util.ArrayDeque<BigDecimal[]> lots = new java.util.ArrayDeque<>();
        BigDecimal realized = ZERO;
        int closed = 0;
        int wins = 0;
        for (com.tradepulse.paper.domain.Order order : orderRepository
                .findByAllocationIdOrderByCreatedAtAsc(allocationId)) {
            if (!"FILLED".equalsIgnoreCase(order.getStatus())) {
                continue;
            }
            String side = order.getSide() == null ? "" : order.getSide().trim().toUpperCase();
            BigDecimal qty = order.getQuantity();
            BigDecimal price = order.getPrice();
            if (qty == null || price == null || qty.signum() <= 0) {
                continue;
            }
            if ("BUY".equals(side)) {
                lots.addLast(new BigDecimal[] {qty, price});
                continue;
            }
            if (!"SELL".equals(side)) {
                continue;
            }
            BigDecimal remaining = qty;
            boolean won = false;
            while (remaining.signum() > 0 && !lots.isEmpty()) {
                BigDecimal[] lot = lots.peekFirst();
                BigDecimal take = lot[0].min(remaining);
                BigDecimal diff = price.subtract(lot[1]).multiply(take);
                realized = realized.add(diff);
                if (diff.signum() > 0) {
                    won = true;
                }
                lot[0] = lot[0].subtract(take);
                remaining = remaining.subtract(take);
                if (lot[0].signum() <= 0) {
                    lots.removeFirst();
                }
            }
            closed++;
            if (won) {
                wins++;
            }
        }
        BigDecimal winRate = closed == 0
                ? null
                : BigDecimal.valueOf(wins).divide(BigDecimal.valueOf(closed), 4, RoundingMode.HALF_UP);
        return new Pnl(scale(realized), closed, wins, winRate);
    }

    private record Pnl(BigDecimal realized, int closedTrades, int winCount, BigDecimal winRate) {
    }

    private BigDecimal usedOf(Long allocationId) {
        return scale(positionRepository.usedNotionalByAllocation(allocationId));
    }

    private void requireNoExposure(StrategyAllocation allocation, String message) {
        if (positionRepository.countOpenByAllocation(allocation.getId()) > 0
                || planRepository.countActiveByAllocation(allocation.getId()) > 0) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, message);
        }
    }

    private StrategyAllocation requireOwned(Long userId, String publicId) {
        UUID id = parseUuid(publicId);
        return allocationRepository.findByPublicIdAndUserId(id, userId)
                .orElseThrow(() -> notFound("资金桶不存在"));
    }

    private Account requireAccount(Long userId, String publicId) {
        UUID id = parseUuid(publicId);
        return accountRepository.findByPublicIdAndUserId(id, userId)
                .orElseThrow(() -> notFound("账户不存在"));
    }

    private Strategy requireOwnedStrategy(Long userId, String publicId) {
        UUID id = parseUuid(publicId);
        Strategy strategy = strategyRepository.findByPublicIdAndUserId(id, userId)
                .orElseThrow(() -> notFound("策略不存在"));
        if (strategy.isPlatform()) {
            throw bad("平台内置策略只读，请先复制为我的策略");
        }
        return strategy;
    }

    private static void requireSameAssetClass(Account account, Strategy strategy) {
        String a = account.getAssetClass() == null ? "" : account.getAssetClass().trim().toUpperCase();
        String s = strategy.getAssetClass() == null ? "" : strategy.getAssetClass().trim().toUpperCase();
        if (!a.equals(s)) {
            throw bad("策略与账户的资产类别不一致：" + s + " vs " + a);
        }
    }

    private static BigDecimal dec(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw bad("参数「" + field + "」不能为空");
        }
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw bad("参数「" + field + "」不是合法数字");
        }
    }

    private static BigDecimal optionalPct(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        BigDecimal value = dec(raw, "riskPct");
        if (value.signum() <= 0 || value.compareTo(MAX_RISK_PCT) > 0) {
            throw bad("riskPct 必须在 0–10 之间");
        }
        return value.setScale(4, RoundingMode.HALF_UP);
    }

    private static BigDecimal scale(BigDecimal value) {
        return value == null ? ZERO : value.setScale(SCALE, RoundingMode.HALF_UP);
    }

    private static UUID parseUuid(String raw) {
        try {
            return UUID.fromString(raw == null ? "" : raw.trim());
        } catch (IllegalArgumentException ex) {
            throw bad("publicId 非法");
        }
    }

    private static ApiException bad(String message) {
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message).withMessageZh(message);
    }

    private static ApiException notFound(String message) {
        return new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, message).withMessageZh(message);
    }
}
