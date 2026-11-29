package com.tradepulse.position.service;

import java.time.Duration;
import java.time.Instant;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

import org.springframework.stereotype.Component;

/**
 * 预检令牌：通过则签发，下单时消费；5 分钟有效、一次有效。
 *
 * <p>内存实现（单实例）。多实例部署时需替换为共享存储（如 Redis 或数据库表）。
 */
@Component
public class OrderTokenStore {

    public static final Duration TTL = Duration.ofMinutes(5);

    public record Token(String value, Long userId, Long accountId, Instant expiresAt, boolean used) {
    }

    private final Map<String, Token> tokens = new ConcurrentHashMap<>();

    public String issue(Long userId, Long accountId) {
        String value = "ot_" + UUID.randomUUID().toString().replace("-", "");
        tokens.put(value, new Token(value, userId, accountId, Instant.now().plus(TTL), false));
        return value;
    }

    /** 消费令牌：不存在 / 过期 / 已用 / 归属不符都返回 null。 */
    public Token consume(String value, Long userId) {
        if (value == null || value.isBlank()) {
            return null;
        }
        Token token = tokens.get(value);
        if (token == null || token.used() || token.expiresAt().isBefore(Instant.now())) {
            return null;
        }
        if (!token.userId().equals(userId)) {
            return null;
        }
        Token consumed = new Token(value, token.userId(), token.accountId(), token.expiresAt(), true);
        tokens.put(value, consumed);
        return token;
    }

    public void purgeExpired() {
        Instant now = Instant.now();
        tokens.entrySet().removeIf(entry -> entry.getValue().expiresAt().isBefore(now));
    }
}
