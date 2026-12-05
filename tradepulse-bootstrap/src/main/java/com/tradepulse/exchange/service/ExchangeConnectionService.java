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
    private final SecretCrypto secretCrypto;
    private final OkxVerifyClient okxVerifyClient;

    @Value("${tradepulse.exchange.live-verify:false}")
    private boolean liveVerify;

    @Transactional
    public ConnectionResponse create(AuthUserPrincipal principal, CreateConnectionRequest request) {
        String venue = parseEnum(request.venue(), VENUES, "venue", "venue must be BINANCE, OKX, or OKX_DEMO");
        String network = parseEnum(request.network(), NETWORKS, "network", "network must be TESTNET or MAINNET");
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
                    "passphrase is required for OKX");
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

    @Transactional
    public void delete(AuthUserPrincipal principal, String publicId) {
        Connection connection = requireAccessible(principal, publicId);
        orderRepository.clearConnection(connection.getId());
        secretRepository.deleteByConnectionId(connection.getId());
        connectionRepository.delete(connection);
    }

    @Transactional
    public ConnectionResponse verify(AuthUserPrincipal principal, String publicId) {
        Connection connection = requireAccessible(principal, publicId);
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
                                                "Connection not found"));
        if (!connection.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Connection access denied");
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
                    "permissions must not include withdraw or transfer");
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
                    "permissions must be <= 128 characters");
        }
        return permissions;
    }

    private static String parseEnum(String raw, Set<String> allowed, String field, String message) {
        String value = requireText(raw, field).toUpperCase(Locale.ROOT);
        if (!allowed.contains(value)) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message);
        }
        return value;
    }

    private static String requireText(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, field + " is required");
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
                    "label must be <= 128 characters");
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
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "publicId must be a UUID");
        }
    }
}
