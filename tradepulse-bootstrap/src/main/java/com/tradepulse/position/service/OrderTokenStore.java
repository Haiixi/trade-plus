package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

import org.springframework.stereotype.Component;

/**
 * 预检令牌：通过则签发，下单时消费；5 分钟有效、一次有效。
 *
 * <p>令牌绑定预检时的订单参数（标的、方向、数量、入场价）：执行时必须与计划参数一致，
 * 防止用极小数量通过预检后放大执行（设计 §6）。消费为原子操作，一个令牌只能被成功消费一次。
 *
 * <p>内存实现（单实例）。多实例部署时需替换为共享存储（如 Redis 或数据库表）。
 */
@Component
public class OrderTokenStore {

    public static final Duration TTL = Duration.ofMinutes(5);

    public record Token(
            String value,
            Long userId,
            Long accountId,
            String instrumentId,
            String side,
            BigDecimal qty,
            BigDecimal entry,
            Instant expiresAt,
            boolean used) {
    }

    private final Map<String, Token> tokens = new ConcurrentHashMap<>();
    private Clock clock = Clock.systemUTC();

    /** 注入时钟（供测试模拟过期）；生产路径走系统时钟。 */
    void useClock(Clock clock) {
        this.clock = clock;
    }

    /** 签发令牌，绑定本次预检的订单参数；顺带清理过期令牌。 */
    public String issue(
            Long userId,
            Long accountId,
            String instrumentId,
            String side,
            BigDecimal qty,
            BigDecimal entry) {
        purgeExpired();
        String value = "ot_" + UUID.randomUUID().toString().replace("-", "");
        Instant now = Instant.now(clock);
        tokens.put(value, new Token(
                value, userId, accountId, instrumentId, side, qty, entry, now.plus(TTL), false));
        return value;
    }

    /** 消费令牌（原子）：不存在 / 过期 / 已用 / 归属不符都返回 null；成功即移除，保证一次有效。 */
    public Token consume(String value, Long userId) {
        if (value == null || value.isBlank()) {
            return null;
        }
        Token[] consumed = {null};
        tokens.computeIfPresent(value, (key, token) -> {
            Instant now = Instant.now(clock);
            if (token.used() || token.expiresAt().isBefore(now)) {
                return null;
            }
            if (!token.userId().equals(userId)) {
                return token;
            }
            consumed[0] = token;
            return null;
        });
        return consumed[0];
    }

    /** 令牌与订单参数是否一致：标的/方向精确相等，数量与入场价按数值比较（1 == 1.00）。 */
    public static boolean matches(
            Token token, String instrumentId, String side, BigDecimal qty, BigDecimal entry) {
        if (token == null) {
            return false;
        }
        return same(token.instrumentId(), instrumentId)
                && same(token.side(), side)
                && sameValue(token.qty(), qty)
                && sameValue(token.entry(), entry);
    }

    public void purgeExpired() {
        Instant now = Instant.now(clock);
        tokens.entrySet().removeIf(entry -> entry.getValue().expiresAt().isBefore(now));
    }

    /** 当前存活令牌数（供测试观察过期清理）。 */
    int size() {
        return tokens.size();
    }

    private static boolean same(String a, String b) {
        return a == null ? b == null : a.equals(b);
    }

    private static boolean sameValue(BigDecimal a, BigDecimal b) {
        return a == null ? b == null : a.compareTo(b) == 0;
    }
}
