package com.tradepulse.exchange.service;

import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.UUID;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.client.RestClient;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.book.domain.Book;
import com.tradepulse.book.repo.BookRepository;
import com.tradepulse.exchange.crypto.SecretCrypto;
import com.tradepulse.exchange.crypto.SecretCrypto.CryptoException;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.domain.Secret;
import com.tradepulse.exchange.dto.request.CreateConnectionRequest;
import com.tradepulse.exchange.dto.response.ConnectionListResponse;
import com.tradepulse.exchange.dto.response.ConnectionResponse;
import com.tradepulse.exchange.okx.OkxVerifyClient;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.exchange.repo.SecretRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import com.tradepulse.paper.repo.OrderRepository;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class ExchangeConnectionService {

    private static final Set<String> VENUES = Set.of("BINANCE", "OKX", "OKX_DEMO", "DEEPCOIN");
    private static final Set<String> NETWORKS = Set.of("TESTNET", "MAINNET");
    private static final String STATUS_PENDING = "PENDING";
    private static final String STATUS_ACTIVE = "ACTIVE";
    private static final String STATUS_INVALID = "INVALID";

    private final ConnectionRepository connectionRepository;
    private final SecretRepository secretRepository;
    private final OrderRepository orderRepository;
    private final BookRepository bookRepository;
    private final StrategySubscriptionRepository subscriptionRepository;
    private final StrategyRepository strategyRepository;
    private final SecretCrypto secretCrypto;
    private final OkxVerifyClient okxVerifyClient;

    @Value("${tradepulse.exchange.live-verify:false}")
    private boolean liveVerify;

    @Transactional
    public ConnectionResponse create(AuthUserPrincipal principal, CreateConnectionRequest request) {
        String venue = parseEnum(
                request.venue(), VENUES, "venue",
                "venue must be BINANCE, OKX, OKX_DEMO, or DEEPCOIN",
                "venue 必须是 BINANCE、OKX、OKX_DEMO 或 DEEPCOIN");
        String network = parseEnum(
                request.network(), NETWORKS, "network",
                "network must be TESTNET or MAINNET",
                "network 必须是 TESTNET 或 MAINNET");
        String permissions = requirePermissions(request.permissions());
        rejectForbiddenPermissions(permissions);
        String apiKey = requireText(request.apiKey(), "apiKey");
        String apiSecret = requireText(request.apiSecret(), "apiSecret");
        String label = normalizeLabel(request.label());
        String passphrase = blankToNull(request.passphrase());
        if (isOkx(venue) && passphrase == null) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "passphrase is required for OKX")
                    .withMessageZh("OKX 必须提供 passphrase");
        }

        Instant now = Instant.now();
        Connection connection =
                new Connection(
                        UUID.randomUUID(),
                        principal.getUserId(),
                        venue,
                        network,
                        label,
                        permissions,
                        STATUS_PENDING,
                        null,
                        null,
                        now);
        connectionRepository.save(connection);

        Secret secret =
                new Secret(
                        connection.getId(),
                        secretCrypto.seal(apiKey),
                        secretCrypto.seal(apiSecret),
                        passphrase == null ? null : secretCrypto.seal(passphrase));
        secretRepository.save(secret);
        return toResponse(connection);
    }

    @Transactional(readOnly = true)
    public ConnectionListResponse list(AuthUserPrincipal principal) {
        List<ConnectionResponse> items =
                connectionRepository.findByUserIdOrderByCreatedAtDesc(principal.getUserId()).stream()
                        .map(ExchangeConnectionService::toResponse)
                        .toList();
        return new ConnectionListResponse(items);
    }

    @Transactional(readOnly = true)
    public ConnectionResponse get(AuthUserPrincipal principal, String publicId) {
        return toResponse(requireAccessible(principal, publicId));
    }

    /**
     * 删除交易所连接：绑定账户的连接（V50）不允许从设置页删除——请在账户中重新授权，
     * 或删除账户（账户删除会连同清理授权）。
     */
    @Transactional
    public void delete(AuthUserPrincipal principal, String publicId) {
        Connection connection = requireAccessible(principal, publicId);
        if (connection.getAccountId() != null) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Connection is bound to an account; re-authorize in the account or delete the account")
                    .withMessageZh("该交易所连接已绑定账户，请在账户中重新授权，或删除账户");
        }
        deleteConnection(connection);
    }

    /**
     * 删除连接的主体逻辑（供设置页删除与账户删除共用）：先停用绑定该连接的组合执行、
     * 把引用该连接的订阅与遗留策略执行配置重置为 OFF、解绑订单，再删密钥与连接本体
     * （订单是交易记录，行保留、connection_id 置空）。
     *
     * <p>public 供 {@code PaperService.deleteAccount} 在同一事务内调用，清理账户绑定的
     * 授权（需求 §4.2「绑定的授权一并清除」）。
     */
    @Transactional
    public void deleteConnection(Connection connection) {
        // 组合：库级 SET NULL 会触发 chk_strategy_books_execution_live
        // （enabled+LIVE 要求 connection 非空）违例导致删除 500，删除前先停用执行
        List<Book> boundBooks = bookRepository.findByConnectionId(connection.getId());
        for (Book book : boundBooks) {
            book.setExecutionEnabled(false);
            book.setUpdatedAt(Instant.now());
        }
        // 订阅/遗留策略 execution_json 的 LIVE 连接软引用：重置为 OFF，不静默失效、不留悬空引用
        String connectionPublicId = connection.getPublicId().toString();
        for (Long subscriptionId : subscriptionRepository.findIdsByExecutionConnectionPublicId(connectionPublicId)) {
            StrategySubscription subscription = subscriptionRepository.findById(subscriptionId).orElse(null);
            if (subscription == null) {
                continue;
            }
            subscription.setExecutionJson(ExecutionConfigFactory.defaultOff());
            subscription.setUpdatedAt(Instant.now());
        }
        for (Long strategyId : strategyRepository.findIdsByLegacyExecutionConnectionPublicId(connectionPublicId)) {
            Strategy strategy = strategyRepository.findById(strategyId).orElse(null);
            if (strategy == null) {
                continue;
            }
            strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
            strategy.setUpdatedAt(Instant.now());
        }
        orderRepository.clearConnection(connection.getId());
        secretRepository.deleteByConnectionId(connection.getId());
        connectionRepository.delete(connection);
    }

    @Transactional
    public ConnectionResponse verify(AuthUserPrincipal principal, String publicId) {
        Connection connection = requireAccessible(principal, publicId);
        return verifyConnection(connection);
    }

    /**
     * 校验连接的主体逻辑（供设置页校验与账户授权校验共用）：按交易所适配器做连通性
     * 校验，成功置 ACTIVE、失败置 INVALID 并记录原因。
     */
    @Transactional
    public ConnectionResponse verifyConnection(Connection connection) {
        // 深币暂无适配器：此前的通用 ping 会把 DEEPCOIN 误判成 OKX 地址并误标 ACTIVE，
        // 这里直接拒绝——不发任何网络请求、不改连接状态（保持 PENDING），待 M6 适配器接入
        if ("DEEPCOIN".equalsIgnoreCase(connection.getVenue())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "深币（DEEPCOIN）暂不支持连通性校验：适配器待 M6 接入，连接保持待校验");
        }
        if (containsForbiddenPermission(connection.getPermissions())) {
            return markInvalid(connection, "permissions must not include withdraw or transfer");
        }

        Secret secret =
                secretRepository
                        .findByConnectionId(connection.getId())
                        .orElse(null);
        if (secret == null) {
            return markInvalid(connection, "encrypted secrets are missing");
        }

        String apiKeyPlain;
        String apiSecretPlain;
        String passphrasePlain = null;
        try {
            apiKeyPlain = secretCrypto.open(secret.getApiKeyEnc());
            apiSecretPlain = secretCrypto.open(secret.getApiSecretEnc());
            if (secret.getPassphraseEnc() != null) {
                passphrasePlain = secretCrypto.open(secret.getPassphraseEnc());
            }
        } catch (CryptoException ex) {
            return markInvalid(connection, "failed to decrypt secrets");
        }

        if (isOkx(connection.getVenue())) {
            if (passphrasePlain == null) {
                return markInvalid(connection, "passphrase is required for OKX");
            }
            try {
                okxVerifyClient.verify(
                        apiKeyPlain, apiSecretPlain, passphrasePlain, isOkxDemo(connection));
            } catch (RuntimeException ex) {
                return markInvalid(connection, "exchange ping failed");
            }
        } else if (liveVerify) {
            try {
                pingExchange(connection.getVenue(), connection.getNetwork());
            } catch (RuntimeException ex) {
                return markInvalid(connection, "exchange ping failed");
            }
        }

        connection.setStatus(STATUS_ACTIVE);
        connection.setLastVerifiedAt(Instant.now());
        connection.setLastError(null);
        return toResponse(connection);
    }

    private Connection requireAccessible(AuthUserPrincipal principal, String publicIdRaw) {
        UUID publicId = parseUuid(publicIdRaw);
        Connection connection =
                connectionRepository
                        .findByPublicId(publicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Connection not found")
                                                .withMessageZh("交易所连接不存在"));
        if (!connection.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Connection access denied")
                    .withMessageZh("无权访问该交易所连接");
        }
        return connection;
    }

    private ConnectionResponse markInvalid(Connection connection, String lastError) {
        connection.setStatus(STATUS_INVALID);
        connection.setLastError(lastError);
        return toResponse(connection);
    }

    private void pingExchange(String venue, String network) {
        String url = pingUrl(venue, network);
        SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(Duration.ofSeconds(5));
        factory.setReadTimeout(Duration.ofSeconds(5));
        RestClient.builder().requestFactory(factory).build().get().uri(url).retrieve().toBodilessEntity();
    }

    private static String pingUrl(String venue, String network) {
        if ("BINANCE".equals(venue)) {
            return "TESTNET".equals(network)
                    ? "https://testnet.binance.vision/api/v3/ping"
                    : "https://api.binance.com/api/v3/ping";
        }
        return "https://www.okx.com/api/v5/public/time";
    }

    private static ConnectionResponse toResponse(Connection connection) {
        return new ConnectionResponse(
                connection.getPublicId(),
                connection.getVenue(),
                connection.getNetwork(),
                connection.getLabel(),
                connection.getPermissions(),
                connection.getStatus(),
                connection.getLastVerifiedAt(),
                connection.getLastError(),
                connection.getCreatedAt());
    }

    private static void rejectForbiddenPermissions(String permissions) {
        if (containsForbiddenPermission(permissions)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "permissions must not include withdraw or transfer")
                    .withMessageZh("permissions 不能包含 withdraw 或 transfer");
        }
    }

    static boolean isOkx(String venue) {
        return venue != null && venue.toUpperCase(Locale.ROOT).startsWith("OKX");
    }

    static boolean isOkxDemo(Connection connection) {
        String venue = connection.getVenue() == null ? "" : connection.getVenue().toUpperCase(Locale.ROOT);
        if ("OKX_DEMO".equals(venue)) {
            return true;
        }
        return "OKX".equals(venue) && "TESTNET".equalsIgnoreCase(connection.getNetwork());
    }

    static boolean containsForbiddenPermission(String permissions) {
        if (permissions == null) {
            return false;
        }
        String upper = permissions.toUpperCase(Locale.ROOT);
        return upper.contains("WITHDRAW") || upper.contains("TRANSFER");
    }

    private static String requirePermissions(String raw) {
        String permissions = requireText(raw, "permissions");
        if (permissions.length() > 128) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "permissions must be <= 128 characters")
                    .withMessageZh("permissions 长度不能超过 128 个字符");
        }
        return permissions;
    }

    private static String parseEnum(
            String raw, Set<String> allowed, String field, String message, String messageZh) {
        String value = requireText(raw, field).toUpperCase(Locale.ROOT);
        if (!allowed.contains(value)) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message)
                    .withMessageZh(messageZh);
        }
        return value;
    }

    private static String requireText(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, field + " is required")
                    .withMessageZh("必须提供 " + field);
        }
        return raw.trim();
    }

    private static String normalizeLabel(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String label = raw.trim();
        if (label.length() > 128) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "label must be <= 128 characters")
                    .withMessageZh("label 长度不能超过 128 个字符");
        }
        return label;
    }

    private static String blankToNull(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        return raw;
    }

    private static UUID parseUuid(String raw) {
        try {
            return UUID.fromString(raw.trim());
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "publicId must be a UUID")
                    .withMessageZh("publicId 必须是 UUID");
        }
    }
}
