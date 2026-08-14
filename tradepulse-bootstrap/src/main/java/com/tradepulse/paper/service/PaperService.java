package com.tradepulse.paper.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.dto.request.CreateAccountRequest;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.dto.request.UpdateAccountRequest;
import com.tradepulse.paper.dto.response.AccountDetailResponse;
import com.tradepulse.paper.dto.response.AccountListResponse;
import com.tradepulse.paper.dto.response.AccountSummaryResponse;
import com.tradepulse.paper.dto.response.OrderListResponse;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.dto.response.PositionResponse;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.support.PaperNotifyPublisher;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class PaperService {

    private static final String MODE_PAPER = "PAPER";
    private static final String STATUS_NEW = "NEW";
    private static final String STATUS_CANCELLED = "CANCELLED";
    private static final String SIDE_BUY = "BUY";
    private static final String SIDE_SELL = "SELL";

    private final AccountRepository accountRepository;
    private final PositionRepository positionRepository;
    private final OrderRepository orderRepository;
    private final FillRepository fillRepository;
    private final InstrumentRepository instrumentRepository;
    private final StrategyRepository strategyRepository;
    private final PaperNotifyPublisher notifyPublisher;

    @Transactional
    public AccountDetailResponse createAccount(
            AuthUserPrincipal principal, CreateAccountRequest request) {
        AssetClass assetClass = parseAssetClass(request.assetClass());
        BigDecimal cash = parsePositiveDecimal(request.cash(), "cash");
        String currency = assetClass == AssetClass.CN_STOCK ? "CNY" : "USDT";
        String name = normalizeName(request.name());
        Instant now = Instant.now();

        Account account =
                new Account(
                        UUID.randomUUID(),
                        principal.getUserId(),
                        MODE_PAPER,
                        assetClass.name(),
                        currency,
                        cash,
                        name,
                        now);
        accountRepository.save(account);
        return toDetailResponse(account, List.of());
    }

    @Transactional
    public AccountDetailResponse updateAccount(
            AuthUserPrincipal principal, String publicId, UpdateAccountRequest request) {
        Account account = requireOwnedAccount(principal, publicId);
        account.setName(normalizeName(request.name()));
        List<PositionResponse> positions =
                positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId()).stream()
                        .map(this::toPositionResponse)
                        .toList();
        return toDetailResponse(account, positions);
    }

    @Transactional
    public void deleteAccount(AuthUserPrincipal principal, String publicId) {
        Account account = requireOwnedAccount(principal, publicId);
        if (positionRepository.existsByAccountIdAndQuantityNot(account.getId(), BigDecimal.ZERO)) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Account has open positions");
        }
        if (orderRepository.existsByAccountIdAndStatus(account.getId(), STATUS_NEW)) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Account has NEW orders; cancel them first");
        }
        List<Order> orders = orderRepository.findByAccountIdOrderByCreatedAtDesc(account.getId());
        if (!orders.isEmpty()) {
            List<Long> orderIds = orders.stream().map(Order::getId).toList();
            fillRepository.deleteByOrderIdIn(orderIds);
            orderRepository.deleteByAccountId(account.getId());
        }
        accountRepository.delete(account);
    }

    @Transactional(readOnly = true)
    public AccountListResponse listAccounts(AuthUserPrincipal principal) {
        List<AccountSummaryResponse> items =
                accountRepository.findByUserIdOrderByCreatedAtDesc(principal.getUserId()).stream()
                        .map(this::toSummaryResponse)
                        .toList();
        return new AccountListResponse(items);
    }

    @Transactional(readOnly = true)
    public AccountDetailResponse getAccount(AuthUserPrincipal principal, String publicId) {
        Account account = requireOwnedAccount(principal, publicId);
        List<PositionResponse> positions =
                positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId()).stream()
                        .map(this::toPositionResponse)
                        .toList();
        return toDetailResponse(account, positions);
    }

    @Transactional
    public OrderResponse createOrder(AuthUserPrincipal principal, CreateOrderRequest request) {
        UUID accountPublicId = parseUuid(request.accountPublicId(), "accountPublicId");
        Account account =
                accountRepository
                        .findByPublicId(accountPublicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Account not found"));

        if (!account.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Account access denied");
        }

        String clientOrderId =
                request.clientOrderId() == null || request.clientOrderId().isBlank()
                        ? UUID.randomUUID().toString()
                        : request.clientOrderId().trim();

        var existing = orderRepository.findByClientOrderId(clientOrderId);
        if (existing.isPresent()) {
            Order order = existing.get();
            if (!order.getAccountId().equals(account.getId())) {
                throw new ApiException(
                        ErrorCode.CONFLICT,
                        HttpStatus.CONFLICT,
                        "clientOrderId already used");
            }
            return toOrderResponse(order, account.getPublicId());
        }

        Instrument instrument =
                instrumentRepository
                        .findByInstrumentId(request.instrumentId())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Instrument not found"));

        if (!instrument.getAssetClass().name().equals(account.getAssetClass())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "instrument assetClass must match account");
        }

        String side = parseSide(request.side());
        BigDecimal quantity = parsePositiveDecimal(request.quantity(), "quantity");
        BigDecimal price = parsePositiveDecimal(request.price(), "price");

        Instant now = Instant.now();
        Order order =
                new Order(
                        UUID.randomUUID(),
                        account.getId(),
                        instrument.getInstrumentId(),
                        side,
                        quantity,
                        price,
                        STATUS_NEW,
                        MODE_PAPER,
                        clientOrderId,
                        now,
                        now);
        orderRepository.save(order);
        notifyPublisher.publishOrderCreated(order.getPublicId());
        return toOrderResponse(order, account.getPublicId());
    }

    @Transactional(readOnly = true)
    public OrderListResponse listOrders(AuthUserPrincipal principal, String accountPublicId) {
        if (accountPublicId == null || accountPublicId.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "accountPublicId is required");
        }
        Account account = requireOwnedAccount(principal, accountPublicId);
        List<OrderResponse> items =
                orderRepository.findByAccountIdOrderByCreatedAtDesc(account.getId()).stream()
                        .map(o -> toOrderResponse(o, account.getPublicId()))
                        .toList();
        return new OrderListResponse(items);
    }

    @Transactional
    public OrderResponse cancelOrder(AuthUserPrincipal principal, String publicId) {
        UUID orderPublicId = parseUuid(publicId, "publicId");
        Order order =
                orderRepository
                        .findByPublicId(orderPublicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Order not found"));

        Account account =
                accountRepository
                        .findById(order.getAccountId())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Account not found"));

        if (!account.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Order access denied");
        }

        if (!STATUS_NEW.equals(order.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Only NEW orders can be cancelled");
        }

        order.setStatus(STATUS_CANCELLED);
        order.setUpdatedAt(Instant.now());
        return toOrderResponse(order, account.getPublicId());
    }

    private Account requireOwnedAccount(AuthUserPrincipal principal, String publicId) {
        UUID id = parseUuid(publicId, "publicId");
        return accountRepository
                .findByPublicIdAndUserId(id, principal.getUserId())
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Account not found"));
    }

    private AccountSummaryResponse toSummaryResponse(Account account) {
        return new AccountSummaryResponse(
                account.getPublicId(),
                account.getName() == null ? "" : account.getName(),
                account.getMode(),
                account.getAssetClass(),
                account.getCurrency(),
                decimalString(account.getCash()),
                account.getCreatedAt());
    }

    private AccountDetailResponse toDetailResponse(
            Account account, List<PositionResponse> positions) {
        return new AccountDetailResponse(
                account.getPublicId(),
                account.getName() == null ? "" : account.getName(),
                account.getMode(),
                account.getAssetClass(),
                account.getCurrency(),
                decimalString(account.getCash()),
                positions,
                account.getCreatedAt());
    }

    private PositionResponse toPositionResponse(Position position) {
        return new PositionResponse(
                position.getInstrumentId(),
                decimalString(position.getQuantity()),
                decimalString(position.getAvgPrice()));
    }

    private OrderResponse toOrderResponse(Order order, UUID accountPublicId) {
        UUID strategyPublicId =
                order.getStrategyId() == null
                        ? null
                        : strategyRepository
                                .findById(order.getStrategyId())
                                .map(Strategy::getPublicId)
                                .orElse(null);
        return new OrderResponse(
                order.getPublicId(),
                accountPublicId,
                order.getInstrumentId(),
                order.getSide(),
                decimalString(order.getQuantity()),
                decimalString(order.getPrice()),
                order.getStatus(),
                order.getMode(),
                order.getClientOrderId(),
                order.getRejectReason(),
                strategyPublicId,
                order.getCreatedAt(),
                order.getUpdatedAt());
    }

    private static String normalizeName(String raw) {
        if (raw == null) {
            return "";
        }
        String name = raw.trim();
        if (name.length() > 64) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "name must be <= 64 characters");
        }
        return name;
    }

    private static AssetClass parseAssetClass(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "assetClass is required");
        }
        try {
            return AssetClass.valueOf(raw.trim().toUpperCase(Locale.ROOT));
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "assetClass must be CN_STOCK or CRYPTO");
        }
    }

    private static String parseSide(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "side is required");
        }
        String side = raw.trim().toUpperCase(Locale.ROOT);
        if (!SIDE_BUY.equals(side) && !SIDE_SELL.equals(side)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "side must be BUY or SELL");
        }
        return side;
    }

    private static BigDecimal parsePositiveDecimal(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    field + " is required");
        }
        try {
            BigDecimal value = new BigDecimal(raw.trim());
            if (value.compareTo(BigDecimal.ZERO) <= 0) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        field + " must be > 0");
            }
            return value;
        } catch (NumberFormatException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    field + " must be a decimal string");
        }
    }

    private static UUID parseUuid(String raw, String field) {
        try {
            return UUID.fromString(raw.trim());
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    field + " must be a UUID");
        }
    }

    private static String decimalString(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }
}
