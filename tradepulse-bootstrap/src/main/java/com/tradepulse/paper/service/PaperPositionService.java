package com.tradepulse.paper.service;

import java.math.BigDecimal;
import java.util.Optional;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.dto.request.ClosePositionRequest;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.service.AccountValuationService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 模拟盘持仓清理（需求 §16.6）：
 *
 * <ul>
 *   <li><b>平仓</b>：创建一笔减仓 SELL 订单（走既有下单流程，PAPER + MARKET + autoExecuted=false），
 *       由执行引擎撮合成交后持仓自动消失；熔断 / 冷静期与限额矩阵对减仓放行，故平仓不受影响；</li>
 *   <li><b>强制删除持仓</b>：仅测试账户——直接删 positions 行，不调整现金（不结算盈亏），写审计。</li>
 * </ul>
 *
 * <p>依赖方向：paper.controller → 本类 → PaperService（下单）+ PaperAuditService（审计）；
 * PaperService 不反向依赖本类（持仓增强在 {@link PaperPositionViewService}），无 Bean 循环。
 */
@Service
@RequiredArgsConstructor
public class PaperPositionService {

    private static final String SIDE_SELL = "SELL";
    private static final String STATUS_NEW = "NEW";
    private static final String ASSET_CLASS_CN_STOCK = "CN_STOCK";
    /** A 股一手股数：数量必须是 100 的整数倍（与执行引擎撮合规则一致）。 */
    private static final BigDecimal CN_LOT_SIZE = BigDecimal.valueOf(100);

    private final AccountRepository accountRepository;
    private final PositionRepository positionRepository;
    private final OrderRepository orderRepository;
    private final AccountValuationService valuationService;
    private final PaperService paperService;
    private final PaperAuditService auditService;

    /**
     * 平仓：quantity 缺省为全部持仓；price 缺省为现价（candles 最新收盘，取不到则 400）。
     * 返回 201 与创建的 SELL 订单（NEW，等执行引擎成交）。
     */
    @Transactional
    public OrderResponse closePosition(
            AuthUserPrincipal principal, String publicId, String instrumentId, ClosePositionRequest request) {
        Account account = requireAccessibleAccount(principal, publicId);
        Position position = requirePosition(account, instrumentId);

        BigDecimal held = position.getQuantity();
        BigDecimal quantity = resolveQuantity(request, held);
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
        BigDecimal price = resolvePrice(request, instrumentId);
        if (orderRepository.existsByAccountIdAndInstrumentIdAndSideAndStatus(
                account.getId(), instrumentId, SIDE_SELL, STATUS_NEW)) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "A NEW closing order is already pending")
                    .withMessageZh("已有一笔平仓单在等待成交，请稍候");
        }

        // 走既有下单流程：PAPER + MARKET + autoExecuted=false；熔断与限额矩阵对减仓（SELL 且有持仓）放行
        return paperService.createOrder(principal, new CreateOrderRequest(
                account.getPublicId().toString(),
                instrumentId,
                SIDE_SELL,
                decimalString(quantity),
                decimalString(price),
                "MARKET",
                null,
                null,
                "PAPER",
                null));
    }

    /**
     * 强制删除持仓（仅测试账户）：直接删 positions 行，不调整 cash（不结算盈亏），写审计留痕。
     */
    @Transactional
    public void forceDeletePosition(
            AuthUserPrincipal principal, String publicId, String instrumentId) {
        Account account = requireAccessibleAccount(principal, publicId);
        requireTestAccount(account);
        Position position = requirePosition(account, instrumentId);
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

    private Position requirePosition(Account account, String instrumentId) {
        Position position = positionRepository
                .findByAccountIdAndInstrumentId(account.getId(), instrumentId)
                .orElse(null);
        if (position == null || position.getQuantity() == null || position.getQuantity().signum() <= 0) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND,
                    HttpStatus.NOT_FOUND,
                    "Position not found for this account and instrument")
                    .withMessageZh("该账户没有这个标的的持仓");
        }
        return position;
    }

    /** 平仓数量：缺省为全部持仓；显式传入必须为正数且不超过持仓。 */
    private static BigDecimal resolveQuantity(ClosePositionRequest request, BigDecimal held) {
        String raw = request == null ? null : request.quantity();
        if (raw == null || raw.isBlank()) {
            return held;
        }
        return parsePositiveDecimal(raw, "quantity");
    }

    /** 平仓价格：缺省为现价（最新价 latestClose，退估值口径 markPrice，取不到 400）；显式传入必须为正数。 */
    private BigDecimal resolvePrice(ClosePositionRequest request, String instrumentId) {
        String raw = request == null ? null : request.price();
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
