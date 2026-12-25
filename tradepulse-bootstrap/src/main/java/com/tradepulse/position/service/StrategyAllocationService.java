package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.execution.ExecutionBucketGate;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Fill;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.SizingInput;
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

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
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
    private final FillRepository fillRepository;
    private final PositionPlanRepository planRepository;
    private final ExecutionBucketGate bucketGate;

    @PersistenceContext
    private EntityManager entityManager;

    @Transactional(readOnly = true)
    public AccountAllocationsResponse list(Long userId, String accountPublicId) {
        Account account = requireAccount(userId, accountPublicId);
        BigDecimal cash = scale(account.getCash());
        BigDecimal allocated = scale(allocationRepository.sumAllocatedByAccount(account.getId()));
        List<AllocationView> items = new ArrayList<>();
        for (StrategyAllocation allocation : allocationRepository.findByAccountIdOrderByCreatedAtAsc(account.getId())) {
            items.add(view(allocation, account));
        }
        BigDecimal unallocated = cash.subtract(allocated).max(ZERO);
        BigDecimal totalRealized = ZERO;
        BigDecimal totalUnrealized = ZERO;
        BigDecimal totalFees = ZERO;
        for (AllocationView item : items) {
            totalRealized = totalRealized.add(item.realizedPnl());
            totalUnrealized = totalUnrealized.add(item.unrealizedPnl());
            totalFees = totalFees.add(item.fees());
        }
        return new AccountAllocationsResponse(account.getPublicId(), cash, allocated, unallocated,
                totalRealized, totalUnrealized, totalFees, items);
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

        // F-34：先取规范桶门（无任何业务行锁/写），门后清缓存重读最新账户/桶，再做唯一性与总额校验。
        long gatedAccountId = account.getId();
        long gatedStrategyId = strategy.getId();
        bucketGate.lockAll(List.of(new ExecutionBucketGate.BucketKey(
                gatedAccountId, gatedStrategyId)));
        entityManager.flush();
        entityManager.clear();
        account = requireAccount(userId, request.accountPublicId());
        strategy = requireOwnedStrategy(userId, request.strategyPublicId());
        requireSameAssetClass(account, strategy);
        if (account.getId() != gatedAccountId || strategy.getId() != gatedStrategyId) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, "BUCKET_CHANGED")
                    .withMessageZh("资金桶归属在等待期间发生变化，请重试");
        }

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
        return view(allocationRepository.save(allocation), account);
    }

    @Transactional
    public AllocationView update(Long userId, String publicId, UpdateStrategyAllocationRequest request) {
        StrategyAllocation allocation = requireOwned(userId, publicId);
        // F-34：金额/状态变更必须先取规范桶门，门后清缓存重读最新桶/账户/敞口。
        Long allocationId = allocation.getId();
        Long gatedAccountId = allocation.getAccountId();
        Long gatedStrategyId = allocation.getStrategyId();
        bucketGate.lockAll(List.of(new ExecutionBucketGate.BucketKey(
                gatedAccountId, gatedStrategyId)));
        entityManager.flush();
        entityManager.clear();
        allocation = allocationRepository.findById(allocationId)
                .filter(fresh -> userId.equals(fresh.getUserId()))
                .orElseThrow(() -> notFound("资金桶不存在"));
        if (!java.util.Objects.equals(allocation.getAccountId(), gatedAccountId)
                || !java.util.Objects.equals(allocation.getStrategyId(), gatedStrategyId)) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, "BUCKET_CHANGED")
                    .withMessageZh("资金桶归属在等待期间发生变化，请重试");
        }
        Account account = accountRepository.findById(allocation.getAccountId())
                .orElseThrow(() -> notFound("账户不存在"));

        // F-42：按「最终状态 + 最终金额」统一复核账户分配合计（账户门已在上面取得并重读最新账户/桶）。
        boolean amountProvided = request.allocatedAmount() != null && !request.allocatedAmount().isBlank();
        BigDecimal finalAmount = scale(allocation.getAllocatedAmount());
        if (amountProvided) {
            BigDecimal amount = dec(request.allocatedAmount(), "allocatedAmount");
            if (amount.signum() <= 0) {
                throw bad("分配金额必须大于 0");
            }
            finalAmount = scale(amount);
        }
        boolean statusProvided = request.status() != null && !request.status().isBlank();
        String finalStatus = allocation.getStatus();
        if (statusProvided) {
            finalStatus = StrategyAllocation.normalizeStatus(request.status());
            if (StrategyAllocation.STATUS_CLOSED.equals(finalStatus)) {
                requireNoExposure(allocation, "有持仓或在途计划，不能关闭资金桶");
            }
        }
        boolean previousContributes = !StrategyAllocation.STATUS_CLOSED.equals(allocation.getStatus());
        boolean finalContributes = !StrategyAllocation.STATUS_CLOSED.equals(finalStatus);
        if (amountProvided || previousContributes != finalContributes) {
            BigDecimal current = scale(allocationRepository.sumAllocatedByAccount(account.getId()));
            BigDecimal previous = previousContributes ? scale(allocation.getAllocatedAmount()) : ZERO;
            BigDecimal newContribution = finalContributes ? finalAmount : ZERO;
            BigDecimal nextTotal = current.subtract(previous).add(newContribution);
            if (finalContributes && nextTotal.compareTo(scale(account.getCash())) > 0) {
                throw bad("分配总额超出账户现金：调整后 " + nextTotal.toPlainString()
                        + "，账户现金 " + scale(account.getCash()).toPlainString());
            }
        }
        if (amountProvided) {
            allocation.setAllocatedAmount(finalAmount);
        }
        if (request.riskPct() != null) {
            allocation.setRiskPct(request.riskPct().isBlank() ? null : optionalPct(request.riskPct()));
        }
        if (request.maxPositionNotional() != null) {
            allocation.setMaxPositionNotional(request.maxPositionNotional().isBlank()
                    ? null
                    : scale(dec(request.maxPositionNotional(), "maxPositionNotional")));
        }
        if (statusProvided) {
            allocation.setStatus(finalStatus);
        }
        allocation.touch();
        return view(allocationRepository.save(allocation), account);
    }

    @Transactional
    public void delete(Long userId, String publicId) {
        StrategyAllocation allocation = requireOwned(userId, publicId);
        // F-34：删除桶行改变桶占用贡献，先取规范桶门，门后重读最新敞口再删除。
        Long allocationId = allocation.getId();
        Long gatedAccountId = allocation.getAccountId();
        Long gatedStrategyId = allocation.getStrategyId();
        bucketGate.lockAll(List.of(new ExecutionBucketGate.BucketKey(
                gatedAccountId, gatedStrategyId)));
        entityManager.flush();
        entityManager.clear();
        allocation = allocationRepository.findById(allocationId)
                .filter(fresh -> userId.equals(fresh.getUserId()))
                .orElseThrow(() -> notFound("资金桶不存在"));
        if (!java.util.Objects.equals(allocation.getAccountId(), gatedAccountId)
                || !java.util.Objects.equals(allocation.getStrategyId(), gatedStrategyId)) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, "BUCKET_CHANGED")
                    .withMessageZh("资金桶归属在等待期间发生变化，请重试");
        }
        requireNoExposure(allocation, "有持仓或在途计划，不能删除资金桶");
        allocationRepository.delete(allocation);
    }

    @Transactional(readOnly = true)
    public AllocationStats stats(Long userId, String publicId) {
        StrategyAllocation allocation = requireOwned(userId, publicId);
        BigDecimal allocated = scale(allocation.getAllocatedAmount());
        BigDecimal used = usedOf(allocation.getId());
        Pnl pnl = realizedFor(allocation.getId(), feeRateOf(allocation.getAccountId()));
        long orders = orderRepository.countByAllocation(allocation.getId());
        return new AllocationStats(
                allocation.getPublicId(),
                allocated,
                used,
                allocated.subtract(used).max(ZERO),
                allocated,
                pnl.realized(),
                pnl.unrealized(),
                pnl.fees(),
                pnl.closedTrades(),
                pnl.winCount(),
                pnl.winRate(),
                ZERO,
                orders);
    }

    // ---- helpers ----

    private AllocationView view(StrategyAllocation allocation, Account account) {
        BigDecimal allocated = scale(allocation.getAllocatedAmount());
        BigDecimal used = usedOf(allocation.getId());
        Pnl pnl = realizedFor(allocation.getId(), feeRateOf(account));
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
                pnl.unrealized(),
                pnl.fees(),
                allocated.add(pnl.realized()).add(pnl.unrealized()),
                pnl.closedTrades(),
                pnl.winCount(),
                pnl.winRate(),
                allocation.getRiskPct(),
                allocation.getMaxPositionNotional(),
                allocation.getStatus(),
                allocation.getOrigin(),
                allocation.getCreatedAt(),
                allocation.getUpdatedAt());
    }

    /**
     * 桶级盈亏：已实现（FIFO，扣手续费）+ 浮动（最新收盘价）+ 手续费合计。
     *
     * <p>需求 A12：按「标的 + 方向」分别配对手数；开仓（显式 OPEN，或旧订单买入）入队，
     * 平仓（显式 CLOSE，或旧订单卖出）只与同「标的 + 方向」的手数配对；多头盈亏
     * (平仓价 − 手数价) × 数量，空头 (手数价 − 平仓价) × 数量。
     */
    private Pnl realizedFor(Long allocationId, BigDecimal feeRate) {
        if (allocationId == null) {
            return new Pnl(ZERO, ZERO, ZERO, 0, 0, null);
        }
        List<com.tradepulse.paper.domain.Order> allOrders =
                orderRepository.findByAllocationIdOrderByCreatedAtAsc(allocationId);
        List<com.tradepulse.paper.domain.Order> paperOrders = new ArrayList<>();
        List<Long> realOrderIds = new ArrayList<>();
        Map<Long, com.tradepulse.paper.domain.Order> realOrdersById = new LinkedHashMap<>();
        for (com.tradepulse.paper.domain.Order order : allOrders) {
            if (isRealOrder(order)) {
                if (order.getId() != null) {
                    realOrderIds.add(order.getId());
                    realOrdersById.put(order.getId(), order);
                }
            } else {
                paperOrders.add(order);
            }
        }

        // PAPER：保持原 FIFO + 账户 feeRate 估算逻辑（仅 FILLED 订单参与配对）
        java.util.Map<String, java.util.ArrayDeque<BigDecimal[]>> lotsByKey = new HashMap<>();
        BigDecimal paperGross = ZERO;
        BigDecimal paperFees = ZERO;
        int paperClosed = 0;
        int paperWins = 0;
        for (com.tradepulse.paper.domain.Order order : paperOrders) {
            if (!"FILLED".equalsIgnoreCase(order.getStatus())) {
                continue;
            }
            String direction = com.tradepulse.position.domain.ClosedTradeCalculator.directionOf(order);
            String positionEffect = com.tradepulse.position.domain.ClosedTradeCalculator
                    .positionEffectOf(order, direction);
            BigDecimal qty = order.getQuantity();
            BigDecimal price = order.getPrice();
            if (qty == null || price == null || qty.signum() <= 0) {
                continue;
            }
            paperFees = paperFees.add(qty.multiply(price).multiply(feeRate));
            String key = order.getInstrumentId() + "|" + direction;
            java.util.ArrayDeque<BigDecimal[]> lots =
                    lotsByKey.computeIfAbsent(key, k -> new java.util.ArrayDeque<>());
            if ("OPEN".equals(positionEffect)) {
                lots.addLast(new BigDecimal[] {qty, price});
                continue;
            }
            BigDecimal remaining = qty;
            boolean won = false;
            while (remaining.signum() > 0 && !lots.isEmpty()) {
                BigDecimal[] lot = lots.peekFirst();
                BigDecimal take = lot[0].min(remaining);
                BigDecimal diff = "LONG".equals(direction)
                        ? price.subtract(lot[1]).multiply(take)
                        : lot[1].subtract(price).multiply(take);
                paperGross = paperGross.add(diff);
                if (diff.signum() > 0) {
                    won = true;
                }
                lot[0] = lot[0].subtract(take);
                remaining = remaining.subtract(take);
                if (lot[0].signum() <= 0) {
                    lots.removeFirst();
                }
            }
            paperClosed++;
            if (won) {
                paperWins++;
            }
        }

        // REAL（F-24）：只读实际成交 fills 的 fee / realized_pnl，不按订单 qty/price/feeRate 估算；
        // 部分成交后撤单的订单同样按其实际成交归因；没有 fills 的 REAL 订单按 0 处理。
        BigDecimal realGross = ZERO;
        BigDecimal realFees = ZERO;
        Set<Long> realCloseOrderIds = new HashSet<>();
        Map<Long, BigDecimal> realClosePnlByOrder = new LinkedHashMap<>();
        if (!realOrderIds.isEmpty()) {
            for (Fill fill : fillRepository.findByOrderIdIn(realOrderIds)) {
                if (fill == null) {
                    continue;
                }
                // 非 USDT 计价费用不做近似换算（Python 侧对此类成交 BOOKING_HELD，不落账）
                String feeCcy = fill.getFeeCcy();
                if (feeCcy != null && !feeCcy.isBlank() && !"USDT".equalsIgnoreCase(feeCcy.trim())) {
                    continue;
                }
                BigDecimal fee = fill.getFee() == null ? ZERO : fill.getFee();
                BigDecimal realized = fill.getRealizedPnl() == null ? ZERO : fill.getRealizedPnl();
                realFees = realFees.add(fee);
                realGross = realGross.add(realized);
                com.tradepulse.paper.domain.Order order =
                        fill.getOrderId() == null ? null : realOrdersById.get(fill.getOrderId());
                if (order != null && isCloseOrder(order)) {
                    realCloseOrderIds.add(order.getId());
                    realClosePnlByOrder.merge(order.getId(), realized, BigDecimal::add);
                }
            }
        }
        int realClosed = realCloseOrderIds.size();
        int realWins = (int) realClosePnlByOrder.values().stream()
                .filter(value -> value.signum() > 0)
                .count();

        BigDecimal gross = paperGross.add(realGross);
        BigDecimal fees = paperFees.add(realFees);
        int closed = paperClosed + realClosed;
        int wins = paperWins + realWins;
        BigDecimal realized = scale(gross.subtract(fees));
        BigDecimal unrealized = unrealizedFor(allocationId);
        BigDecimal winRate = closed == 0
                ? null
                : BigDecimal.valueOf(wins).divide(BigDecimal.valueOf(closed), 4, RoundingMode.HALF_UP);
        return new Pnl(realized, scale(unrealized), scale(fees), closed, wins, winRate);
    }

    /** 真实执行订单：DEEPCOIN + LIVE（F-24）；其余一律按 PAPER 估算口径。 */
    private static boolean isRealOrder(com.tradepulse.paper.domain.Order order) {
        return "DEEPCOIN".equalsIgnoreCase(order.getVenue())
                && "LIVE".equalsIgnoreCase(order.getMode());
    }

    private static boolean isCloseOrder(com.tradepulse.paper.domain.Order order) {
        String direction = com.tradepulse.position.domain.ClosedTradeCalculator.directionOf(order);
        String effect = com.tradepulse.position.domain.ClosedTradeCalculator.positionEffectOf(order, direction);
        return "CLOSE".equals(effect);
    }

    /** 桶内浮动盈亏（需求 A12）：多头 Σ 数量 ×（最新收盘价 − 开仓均价），空头取反。 */
    private BigDecimal unrealizedFor(Long allocationId) {
        BigDecimal total = ZERO;
        for (com.tradepulse.paper.domain.Position position : positionRepository.findByAllocationId(allocationId)) {
            BigDecimal qty = position.getQuantity();
            BigDecimal avg = position.getAvgPrice();
            if (qty == null || avg == null || qty.signum() <= 0) {
                continue;
            }
            BigDecimal mark = positionRepository.latestClose(position.getInstrumentId());
            if (mark == null) {
                mark = avg;
            }
            boolean isShort = "SHORT".equalsIgnoreCase(position.getDirection());
            total = total.add(isShort
                    ? avg.subtract(mark).multiply(qty)
                    : mark.subtract(avg).multiply(qty));
        }
        return total;
    }

    private record Pnl(BigDecimal realized, BigDecimal unrealized, BigDecimal fees,
                       int closedTrades, int winCount, BigDecimal winRate) {
    }

    /** 桶所属账户的费率；账户查不到或未设置费率时回退 DEFAULT_FEE_RATE（A02）。 */
    private BigDecimal feeRateOf(Long accountId) {
        if (accountId == null) {
            return SizingInput.DEFAULT_FEE_RATE;
        }
        return accountRepository.findById(accountId)
                .map(this::feeRateOf)
                .orElse(SizingInput.DEFAULT_FEE_RATE);
    }

    private BigDecimal feeRateOf(Account account) {
        return account == null || account.getFeeRate() == null
                ? SizingInput.DEFAULT_FEE_RATE
                : account.getFeeRate();
    }

    private BigDecimal usedOf(Long allocationId) {
        return scale(positionRepository.usedNotionalByAllocation(allocationId));
    }

    private void requireNoExposure(StrategyAllocation allocation, String message) {
        if (positionRepository.countOpenByAllocation(allocation.getId()) > 0
                || planRepository.countActiveByAllocation(allocation.getId()) > 0) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, message).withMessageZh(message);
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
