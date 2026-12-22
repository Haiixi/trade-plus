package com.tradepulse.paper.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Locale;
import java.util.Objects;
import java.util.Optional;
import java.util.TreeSet;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.execution.ExecutionBucketGate;
import com.tradepulse.execution.ExecutionBucketKeyResolver;
import com.tradepulse.execution.RealExecutionPreflightService;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.dto.request.ClosePositionRequest;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.AccountValuationService;
import com.tradepulse.protection.repo.PositionProtectionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import lombok.RequiredArgsConstructor;

/**
 * 模拟盘持仓清理（需求 §16.6）：
 *
 * <ul>
 *   <li><b>平仓</b>：创建一笔平仓订单（走既有下单流程，PAPER + MARKET + autoExecuted=false），
 *       多头 SELL、空头 BUY，由执行引擎撮合成交后持仓自动消失；熔断 / 冷静期与限额矩阵对减仓放行，
 *       故平仓不受影响；</li>
 *   <li><b>强制删除持仓</b>：仅测试账户——直接删 positions 行，不调整现金（不结算盈亏），写审计。</li>
 * </ul>
 *
 * <p>持仓定位（需求 A12 / V66 D3）：逻辑键是「账户、标的、资金桶（可空）、方向、交易归属（可空）」，
 * 平仓与强删按方向 + 可选资金桶定位候选；命中多条时 409 要求显式指定 positionId，不任选一行。
 * 内部调用方（反向预平、计划只平仓、停用并平仓）按份额行调用 {@link #closePositionShare}，
 * 订单落库即带该份额的 allocation_id 与 trade_task_id。
 *
 * <p>依赖方向：paper.controller → 本类 → PaperService（下单）+ PaperAuditService（审计）；
 * PaperService 不反向依赖本类（持仓增强在 {@link PaperPositionViewService}），无 Bean 循环。
 */
@Service
@RequiredArgsConstructor
public class PaperPositionService {

    private static final String SIDE_SELL = "SELL";
    private static final String SIDE_BUY = "BUY";
    private static final String DIRECTION_LONG = "LONG";
    private static final String DIRECTION_SHORT = "SHORT";
    private static final String EFFECT_CLOSE = "CLOSE";
    private static final String STATUS_NEW = "NEW";
    private static final String ASSET_CLASS_CN_STOCK = "CN_STOCK";
    /** A 股一手股数：数量必须是 100 的整数倍（与执行引擎撮合规则一致）。 */
    private static final BigDecimal CN_LOT_SIZE = BigDecimal.valueOf(100);

    private final AccountRepository accountRepository;
    private final PositionRepository positionRepository;
    private final OrderRepository orderRepository;
    private final StrategyAllocationRepository allocationRepository;
    private final AccountValuationService valuationService;
    private final PaperService paperService;
    private final PaperAuditService auditService;
    private final ExecutionBucketGate bucketGate;
    private final ExecutionBucketKeyResolver bucketKeyResolver;
    private final TradeTaskRepository tradeTaskRepository;
    private final PositionProtectionRepository positionProtectionRepository;

    @PersistenceContext
    private EntityManager entityManager;

    /**
     * 平仓：quantity 缺省为全部持仓；price 缺省为现价（candles 最新收盘，取不到则 400）。
     * 返回 201 与创建的平仓订单（NEW，等执行引擎成交）。
     *
     * <p>V66 D3：按候选定位（可选 positionId 消歧）；订单落库即带目标份额的桶与交易归属。
     */
    @Transactional
    public OrderResponse closePosition(
            AuthUserPrincipal principal, String publicId, String instrumentId, ClosePositionRequest request) {
        Account account = requireAccessibleAccount(principal, publicId);
        String direction = parseDirection(request == null ? null : request.direction());
        // 按设计文档的规划假设：A 股保持现货，只能平多
        requireCnNotShort(account, direction);
        Long allocationId = resolveAllocationId(account, request == null ? null : request.allocationPublicId());
        Position position = paperService.requireCloseTarget(
                account.getId(), instrumentId, direction, allocationId,
                request == null ? null : request.positionId());
        return executeClose(
                principal, account, position,
                request == null ? null : request.quantity(),
                request == null ? null : request.price());
    }

    /**
     * 内部入口（V66 D3）：调用方已持有本交易份额行，按该行 + 数量平仓。
     * 订单落库即带份额的 allocation_id、trade_task_id 与杠杆；quantity 为空按整份平仓。
     */
    @Transactional
    public OrderResponse closePositionShare(
            AuthUserPrincipal principal,
            String accountPublicId,
            Position share,
            BigDecimal quantity) {
        Account account = requireAccessibleAccount(principal, accountPublicId);
        String direction = directionOf(share);
        requireCnNotShort(account, direction);
        Position target = paperService.requireCloseTarget(
                account.getId(), share.getInstrumentId(), direction, share.getAllocationId(), share.getId());
        return executeClose(
                principal, account, target,
                quantity == null ? null : decimalString(quantity),
                null);
    }

    /** 内部入口（F-34）：disable 等外层已持门并完成预检录制时复用预检上下文建真实平仓单。 */
    @Transactional
    public OrderResponse closePositionShareWithPreflight(
            AuthUserPrincipal principal,
            String accountPublicId,
            Position share,
            BigDecimal quantity,
            RealExecutionPreflightService.RealExecutionPreflight preflight) {
        Account account = requireAccessibleAccount(principal, accountPublicId);
        String direction = directionOf(share);
        requireCnNotShort(account, direction);
        Position target = paperService.requireCloseTarget(
                account.getId(), share.getInstrumentId(), direction, share.getAllocationId(), share.getId());
        return executeClose(
                principal, account, target,
                quantity == null ? null : decimalString(quantity),
                null,
                preflight);
    }

    private OrderResponse executeClose(
            AuthUserPrincipal principal,
            Account account,
            Position position,
            String quantityRaw,
            String priceRaw) {
        return executeClose(principal, account, position, quantityRaw, priceRaw, null);
    }

    private OrderResponse executeClose(
            AuthUserPrincipal principal,
            Account account,
            Position position,
            String quantityRaw,
            String priceRaw,
            RealExecutionPreflightService.RealExecutionPreflight preflight) {
        String direction = directionOf(position);
        String instrumentId = position.getInstrumentId();
        BigDecimal held = position.getQuantity();
        BigDecimal quantity = resolveQuantityRaw(quantityRaw, held);
        if (quantity.compareTo(held) > 0) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "close quantity exceeds position quantity")
                    .withMessageZh("平仓数量不能超过持仓数量");
        }
        // A07：A 股零股允许「一次全平」——只有部分平仓才要求整手。
        boolean fullClose = quantity.compareTo(held) == 0;
        if (ASSET_CLASS_CN_STOCK.equals(account.getAssetClass())
                && !fullClose
                && quantity.remainder(CN_LOT_SIZE).signum() != 0) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "CN_STOCK close quantity must be a multiple of 100")
                    .withMessageZh("A 股平仓数量必须是 100 股的整数倍");
        }
        BigDecimal price = resolvePriceRaw(priceRaw, instrumentId);
        if (hasPendingCloseOrder(account, position)) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "A NEW closing order is already pending")
                    .withMessageZh("已有一笔平仓单在等待成交，请稍候");
        }

        // 走既有下单流程：PAPER + MARKET + autoExecuted=false；熔断与限额矩阵对显式 CLOSE 放行。
        // 多头平仓 SELL、空头平仓 BUY；方向 / 开平 / 杠杆显式传给下单链路。
        // V66 D3：createCloseOrder 以目标份额行 id 落库桶与交易归属，不再事后补写。
        String side = DIRECTION_SHORT.equals(direction) ? SIDE_BUY : SIDE_SELL;
        CreateOrderRequest closeRequest = new CreateOrderRequest(
                account.getPublicId().toString(),
                instrumentId,
                side,
                decimalString(quantity),
                decimalString(price),
                "MARKET",
                null,
                null,
                "PAPER",
                null,
                direction,
                EFFECT_CLOSE,
                position.getLeverage());
        OrderResponse response = preflight != null
                ? paperService.createCloseOrderWithPreflight(
                        principal, closeRequest, position.getId(), preflight)
                : paperService.createCloseOrder(
                        principal, closeRequest, position.getId());
        // R29 F-44/C1：只有本次平仓单将使该任务在该标的上的真实持仓全部归零时才标记撤腿
        // （本次＝持仓行全量，且同任务同标的其余持仓行 quantity>0 合计为 0）。部分平仓/减仓不置位。
        if (fullClose) {
            markProtectionCancelRequested(position);
        }
        return response;
    }

    private void markProtectionCancelRequested(Position position) {
        Long taskId = position.getTradeTaskId();
        if (taskId == null) {
            return;
        }
        TradeTask task = tradeTaskRepository.findById(taskId).orElse(null);
        if (task == null || !TradeTask.EXECUTION_CHANNEL_REAL.equals(task.getExecutionChannel())) {
            return;
        }
        BigDecimal otherRowsQuantity = positionRepository
                .findByAccountIdAndInstrumentIdAndTradeTaskIdOrderByIdAsc(
                        position.getAccountId(), position.getInstrumentId(), taskId)
                .stream()
                .filter(row -> !Objects.equals(row.getId(), position.getId()))
                .map(Position::getQuantity)
                .filter(qty -> qty != null && qty.signum() > 0)
                .reduce(BigDecimal.ZERO, BigDecimal::add);
        if (otherRowsQuantity.signum() > 0) {
            return;
        }
        positionProtectionRepository.markCancelRequested(taskId, Instant.now());
    }

    /**
     * 强制删除持仓（仅测试账户）：直接删 positions 行，不调整 cash（不结算盈亏），写审计留痕。
     */
    @Transactional
    public void forceDeletePosition(
            AuthUserPrincipal principal,
            String publicId,
            String instrumentId,
            String directionRaw,
            String allocationPublicId) {
        forceDeletePosition(principal, publicId, instrumentId, directionRaw, allocationPublicId, null);
    }

    /** 强制删除持仓（V66 D3）：可选 positionId 消歧，只删选中的那一行。 */
    @Transactional
    public void forceDeletePosition(
            AuthUserPrincipal principal,
            String publicId,
            String instrumentId,
            String directionRaw,
            String allocationPublicId,
            Long positionId) {
        Account account = requireAccessibleAccount(principal, publicId);
        requireTestAccount(account);
        String direction = parseDirection(directionRaw);
        Long allocationId = resolveAllocationId(account, allocationPublicId);
        Position position = paperService.requireCloseTarget(
                account.getId(), instrumentId, direction, allocationId, positionId);
        Long targetPositionId = position.getId();
        List<ExecutionBucketGate.BucketKey> gateKeys;
        try {
            gateKeys = bucketKeyResolver.resolvePositionKeys(
                    new ExecutionBucketKeyResolver.PositionRef(
                            position.getAllocationId(), position.getTradeTaskId()),
                    account.getId());
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, ex.code())
                    .withMessageZh(ex.messageZh());
        }
        // F-34：删除 REAL 持仓会移除桶 margin 贡献，必须先取规范桶门再重读后删除。
        bucketGate.lockAll(gateKeys);
        entityManager.flush();
        entityManager.clear();
        account = requireAccessibleAccount(principal, publicId);
        requireTestAccount(account);
        position = paperService.requireCloseTarget(
                account.getId(), instrumentId, direction, allocationId, targetPositionId);
        List<ExecutionBucketGate.BucketKey> freshKeys;
        try {
            freshKeys = bucketKeyResolver.resolvePositionKeys(
                    new ExecutionBucketKeyResolver.PositionRef(
                            position.getAllocationId(), position.getTradeTaskId()),
                    account.getId());
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, ex.code())
                    .withMessageZh(ex.messageZh());
        }
        if (!new TreeSet<>(gateKeys).containsAll(freshKeys)) {
            throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, "BUCKET_CHANGED")
                    .withMessageZh("持仓资金桶归属在等待期间发生变化，请重试");
        }
        auditService.recordPositionForceDelete(account, position);
        positionRepository.delete(position);
    }

    // ------------------------------------------------------------------
    // helpers

    /** 账户存在性（404）与访问权（403）：新接口按契约对非本人返回 403「无权访问该账户」。 */
    private Account requireAccessibleAccount(AuthUserPrincipal principal, String publicId) {
        UUID id = parseUuid(publicId);
        Account account = accountRepository
                .findByPublicId(id)
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Account not found")
                                        .withMessageZh("账户不存在"));
        if (!account.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Account access denied")
                    .withMessageZh("无权访问该账户");
        }
        return account;
    }

    private void requireTestAccount(Account account) {
        if (!account.isTestAccount()) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN,
                    HttpStatus.FORBIDDEN,
                    "Only test accounts can force delete positions")
                    .withMessageZh("只有测试账户可以强制删除持仓。请先把账户标记为测试账户，或改用「平仓」");
        }
    }

    private void requireCnNotShort(Account account, String direction) {
        if (ASSET_CLASS_CN_STOCK.equals(account.getAssetClass()) && DIRECTION_SHORT.equals(direction)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "CN_STOCK accounts do not support shorting")
                    .withMessageZh("A 股账户不支持做空");
        }
    }

    /** 持仓方向：direction 列为准；空白按 LONG（旧持仓）。 */
    private static String directionOf(Position position) {
        String raw = position.getDirection();
        if (raw == null || raw.isBlank()) {
            return DIRECTION_LONG;
        }
        String normalized = raw.trim().toUpperCase(Locale.ROOT);
        return DIRECTION_SHORT.equals(normalized) ? DIRECTION_SHORT : DIRECTION_LONG;
    }

    /** 资金桶定位：缺省返回 null（不限桶）；publicId 非法 400、不存在或不属于该账户 404。 */
    private Long resolveAllocationId(Account account, String allocationPublicId) {
        if (allocationPublicId == null || allocationPublicId.isBlank()) {
            return null;
        }
        UUID publicId = parseUuid(allocationPublicId);
        var allocation = allocationRepository.findByPublicIdAndUserId(publicId, account.getUserId())
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Allocation not found")
                        .withMessageZh("资金桶不存在"));
        if (!allocation.getAccountId().equals(account.getId())) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND,
                    HttpStatus.NOT_FOUND,
                    "Allocation does not belong to this account")
                    .withMessageZh("资金桶不存在");
        }
        return allocation.getId();
    }

    /**
     * 是否已有等待成交的平仓单（需求 A12 / V66 D3）：同账户、同标的、同方向、状态 NEW 且开平为
     * CLOSE（旧订单 position_effect 为空且 side = SELL 也算平多单），且订单的资金桶与
     * trade_task_id 都与份额 NULL 安全相等——别的交易 / 归属未定的待成交单不挡本份额，
     * 计划无桶 / 无归属时也只匹配无桶 / 无归属订单。
     */
    private boolean hasPendingCloseOrder(Account account, Position position) {
        String direction = directionOf(position);
        List<Order> news = orderRepository.findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                account.getId(), position.getInstrumentId(), direction, STATUS_NEW);
        for (Order order : news) {
            if (!Objects.equals(position.getAllocationId(), order.getAllocationId())
                    || !Objects.equals(position.getTradeTaskId(), order.getTradeTaskId())) {
                continue;
            }
            String effect = order.getPositionEffect();
            boolean closing = effect != null && !effect.isBlank()
                    ? EFFECT_CLOSE.equalsIgnoreCase(effect.trim())
                    // 旧订单：position_effect 为空且 side = SELL（多头平仓）才算平仓单
                    : SIDE_SELL.equals(order.getSide());
            if (closing) {
                return true;
            }
        }
        return false;
    }

    /** 平仓方向：缺省 LONG；非法取值 400。 */
    private static String parseDirection(String raw) {
        if (raw == null || raw.isBlank()) {
            return DIRECTION_LONG;
        }
        String direction = raw.trim().toUpperCase(java.util.Locale.ROOT);
        if (!DIRECTION_LONG.equals(direction) && !DIRECTION_SHORT.equals(direction)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "direction must be LONG or SHORT")
                    .withMessageZh("持仓方向必须是 LONG 或 SHORT");
        }
        return direction;
    }

    /** 平仓数量：缺省为全部持仓；显式传入必须为正数且不超过持仓。 */
    private static BigDecimal resolveQuantityRaw(String raw, BigDecimal held) {
        if (raw == null || raw.isBlank()) {
            return held;
        }
        return parsePositiveDecimal(raw, "quantity");
    }

    /** 平仓价格：缺省为现价（最新价 latestClose，退估值口径 markPrice，取不到 400）；显式传入必须为正数。 */
    private BigDecimal resolvePriceRaw(String raw, String instrumentId) {
        if (raw == null || raw.isBlank()) {
            Optional<BigDecimal> mark = valuationService.latestClose(instrumentId)
                    .or(() -> valuationService.markPrice(instrumentId));
            if (mark.isEmpty()) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "MARK_PRICE_UNAVAILABLE: no candle price for instrument")
                        .withMessageZh("无法获取现价，请指定平仓价格");
            }
            return mark.get();
        }
        return parsePositiveDecimal(raw, "price");
    }

    /** 平仓参数校验的中文说法（需求 §16.0：提示里不夹英文字段名）。 */
    private static String fieldLabelZh(String field) {
        return "quantity".equals(field) ? "平仓数量" : "平仓价格";
    }

    private static BigDecimal parsePositiveDecimal(String raw, String field) {
        String labelZh = fieldLabelZh(field);
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    field + " is required")
                    .withMessageZh("请填写" + labelZh);
        }
        try {
            BigDecimal value = new BigDecimal(raw.trim());
            if (value.compareTo(BigDecimal.ZERO) <= 0) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        field + " must be > 0")
                        .withMessageZh(labelZh + "必须大于 0");
            }
            return value;
        } catch (NumberFormatException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    field + " must be a decimal string")
                    .withMessageZh(labelZh + "必须是数字");
        }
    }

    private static UUID parseUuid(String raw) {
        try {
            return UUID.fromString(raw.trim());
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "publicId must be a UUID")
                    .withMessageZh("账户标识格式不正确");
        }
    }

    private static String decimalString(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }
}
