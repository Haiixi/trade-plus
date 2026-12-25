package com.tradepulse.chart.service;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import lombok.extern.slf4j.Slf4j;

/**
 * 进程本地图表会话登记表。会话、删除墓碑与幂等键记录都在内存
 * （进程重启即清空，客户端按契约重新创建/拉快照）。
 *
 * <ul>
 *   <li>DELETE 幂等：会话移除后保留短生命周期的属主墓碑，同一属主重复 DELETE 仍返回 204；</li>
 *   <li>每用户在册会话上限 20（超出 429 RATE_LIMITED）；</li>
 *   <li>幂等键：同属主 + 同键 + 字节一致请求体，10 分钟内重放返回同一会话。</li>
 *   <li>移除回调：DELETE / 回收在移除会话前通知 {@link ChartSessionRemovalListener}
 *       （WS 层借此发送 chart.reset），回调异常不影响移除。</li>
 * </ul>
 */
@Slf4j
@Component
public class ChartSessionRegistry {

    static final int MAX_SESSIONS_PER_USER = 20;
    static final long IDEMPOTENCY_TTL_SECONDS = 600; // 与 API 草案的幂等窗口一致（10 分钟）

    static final String RESET_SESSION_CLOSED = "SESSION_CLOSED";
    static final String RESET_SESSION_EXPIRED = "SESSION_EXPIRED";
    static final String RESET_REPLAY_EXPIRED = "REPLAY_EXPIRED";
    /** 来源被删除/撤权导致会话终止（客户端应移除该实例，而不是当作主动关闭）。 */
    public static final String RESET_ARTIFACT_REVOKED = "ARTIFACT_REVOKED";

    private final Map<String, ChartSession> sessions = new ConcurrentHashMap<>();
    private final Map<String, Tombstone> tombstones = new ConcurrentHashMap<>();
    private final Map<String, IdempotencyRecord> idempotency = new ConcurrentHashMap<>();

    private final List<ChartSessionRemovalListener> removalListeners;
    private final long idleTimeoutSeconds;
    private final long maxLifetimeSeconds;
    private final long tombstoneTtlSeconds;

    public ChartSessionRegistry(
            List<ChartSessionRemovalListener> removalListeners,
            @Value("${tradepulse.chart-studies.idle-timeout-seconds:1800}") long idleTimeoutSeconds,
            @Value("${tradepulse.chart-studies.max-lifetime-seconds:21600}") long maxLifetimeSeconds,
            @Value("${tradepulse.chart-studies.tombstone-ttl-seconds:900}") long tombstoneTtlSeconds) {
        this.removalListeners = removalListeners;
        this.idleTimeoutSeconds = idleTimeoutSeconds;
        this.maxLifetimeSeconds = maxLifetimeSeconds;
        this.tombstoneTtlSeconds = tombstoneTtlSeconds;
    }

    /** 注册会话；该属主在册会话已达上限时返回 false（调用方转 429）。 */
    public boolean register(ChartSession session) {
        long owned = sessions.values().stream().filter(s -> s.userId().equals(session.userId())).count();
        if (owned >= MAX_SESSIONS_PER_USER) {
            return false;
        }
        sessions.put(session.sessionId(), session);
        tombstones.remove(ownerKey(session.userId(), session.sessionId()));
        return true;
    }

    /** 属主校验的会话查找；找不到或非属主返回 null（统一 404）。 */
    public ChartSession findOwned(Long userId, String sessionId) {
        ChartSession session = sessions.get(sessionId);
        return session != null && session.userId().equals(userId) ? session : null;
    }

    /** 该属主是否存在未过期的删除墓碑（WS 订阅用于区分 NOT_FOUND 与 SESSION_EXPIRED）。 */
    public boolean hasOwnerTombstone(Long userId, String sessionId) {
        Tombstone tombstone = tombstones.get(ownerKey(userId, sessionId));
        return tombstone != null && tombstone.expiresAt().isAfter(Instant.now());
    }

    /** 该标的/周期下所有可流式（非历史 asOf）会话。 */
    List<ChartSession> liveStreamableSessions(String instrumentId, String interval) {
        return sessions.values().stream()
                .filter(s -> !s.historical()
                        && s.instrumentId().equals(instrumentId)
                        && s.interval().equals(interval))
                .toList();
    }

    /** 删除会话。返回 false = 未知的或他人的会话（统一 404）；true = 已删除或已删除过（幂等 204）。 */
    public boolean delete(Long userId, String sessionId) {
        String key = ownerKey(userId, sessionId);
        ChartSession session = sessions.get(sessionId);
        if (session != null) {
            if (!session.userId().equals(userId)) {
                return false;
            }
            notifyRemoval(session, RESET_SESSION_CLOSED);
            sessions.remove(sessionId, session);
            tombstones.put(key, new Tombstone(userId, Instant.now().plusSeconds(tombstoneTtlSeconds)));
            return true;
        }
        Tombstone tombstone = tombstones.get(key);
        return tombstone != null && tombstone.expiresAt().isAfter(Instant.now());
    }

    /** 该属主名下全部在册会话（删除产物/撤权时逐个检查引用）。 */
    List<ChartSession> ownedSessions(Long userId) {
        return sessions.values().stream()
                .filter(s -> s.userId().equals(userId))
                .toList();
    }

    /**
     * 按来源失效终止一个会话：带原因通知 WS 订阅者（chart.reset）并移除，保留短生命周期墓碑
     * （同一属主随后 GET 快照得到 404，删除操作仍幂等）。
     */
    public boolean revoke(Long userId, String sessionId, String reason) {
        ChartSession session = sessions.get(sessionId);
        if (session == null || !session.userId().equals(userId)) {
            return false;
        }
        notifyRemoval(session, reason);
        if (!sessions.remove(sessionId, session)) {
            return false;
        }
        tombstones.put(
                ownerKey(userId, sessionId), new Tombstone(userId, Instant.now().plusSeconds(tombstoneTtlSeconds)));
        return true;
    }

    /**
     * 删除策略后撤销所有把该策略当来源的会话（平台策略可被任意用户挂载，需全量扫描而非按属主）。
     * 每个会话带 {@link #RESET_ARTIFACT_REVOKED} 原因通知 WS 订阅者（chart.reset）后移除，
     * 返回撤销的会话数。
     */
    public int revokeAllReferencingStrategy(UUID strategyPublicId) {
        String pid = String.valueOf(strategyPublicId);
        int revoked = 0;
        for (ChartSession session : sessions.values()) {
            if (!session.referencesStrategy(pid)) {
                continue;
            }
            if (revoke(session.userId(), session.sessionId(), RESET_ARTIFACT_REVOKED)) {
                revoked++;
            }
        }
        return revoked;
    }

    public boolean putIdempotencyIfAbsent(Long userId, String key, String bodyDigest, String sessionId) {
        return idempotency.putIfAbsent(
                        ownerKey(userId, key), new IdempotencyRecord(bodyDigest, sessionId, idempotencyDeadline()))
                == null;
    }

    /** 幂等键重放：键未过期且请求体摘要一致 → 原会话；键存在但请求体不同 → CONFLICT。 */
    public Replay replay(Long userId, String key, String bodyDigest) {
        IdempotencyRecord record = idempotency.get(ownerKey(userId, key));
        if (record == null) {
            return Replay.MISS;
        }
        if (record.expiresAt().isBefore(Instant.now())) {
            idempotency.remove(ownerKey(userId, key), record);
            return Replay.MISS;
        }
        if (!record.bodyDigest().equals(bodyDigest)) {
            return Replay.CONFLICT;
        }
        ChartSession session = sessions.get(record.sessionId());
        if (session == null || !session.userId().equals(userId)) {
            // 会话已被删除/回收：视为未命中，覆盖记录后走正常创建。
            idempotency.remove(ownerKey(userId, key), record);
            return Replay.MISS;
        }
        return new Replay(record.sessionId(), session);
    }

    void replaceIdempotency(Long userId, String key, String bodyDigest, String sessionId) {
        idempotency.put(ownerKey(userId, key), new IdempotencyRecord(bodyDigest, sessionId, idempotencyDeadline()));
    }

    private Instant idempotencyDeadline() {
        return Instant.now().plusSeconds(IDEMPOTENCY_TTL_SECONDS);
    }

    /** 空闲/到期回收 + 墓碑与幂等键过期清理。 */
    @Scheduled(fixedDelayString = "${tradepulse.chart-studies.sweep-millis:60000}")
    public void sweep() {
        Instant now = Instant.now();
        for (Map.Entry<String, ChartSession> entry : sessions.entrySet()) {
            ChartSession session = entry.getValue();
            Instant last = session.lastAccess();
            boolean idle = last.isBefore(now.minusSeconds(idleTimeoutSeconds));
            boolean expired = session.createdAt().isBefore(now.minusSeconds(maxLifetimeSeconds));
            if (idle || expired) {
                notifyRemoval(session, RESET_SESSION_EXPIRED);
                if (sessions.remove(entry.getKey(), session)) {
                    tombstones.put(
                            ownerKey(session.userId(), entry.getKey()),
                            new Tombstone(session.userId(), now.plusSeconds(tombstoneTtlSeconds)));
                    log.info("chart session swept: sessionId={} idle={} lifetime={}", entry.getKey(), idle, expired);
                }
            }
        }
        tombstones.values().removeIf(t -> t.expiresAt().isBefore(now));
        idempotency.values().removeIf(r -> r.expiresAt().isBefore(now));
    }

    /** 移除会话前通知 WS 层发送 chart.reset（回调异常只记日志，不阻塞移除）。 */
    private void notifyRemoval(ChartSession session, String resetReason) {
        for (ChartSessionRemovalListener listener : removalListeners) {
            try {
                listener.onSessionRemoved(session, resetReason);
            } catch (Exception ex) {
                log.warn("chart session removal listener failed: {}", ex.getMessage());
            }
        }
    }

    List<String> liveSessionIds(Long userId) {
        return sessions.values().stream()
                .filter(s -> s.userId().equals(userId))
                .map(ChartSession::sessionId)
                .toList();
    }

    private static String ownerKey(Long userId, String key) {
        return userId + ":" + key;
    }

    private record Tombstone(Long userId, Instant expiresAt) {}

    private record IdempotencyRecord(String bodyDigest, String sessionId, Instant expiresAt) {}

    record Replay(String sessionId, ChartSession session) {
        static final Replay MISS = new Replay(null, null);
        static final Replay CONFLICT = new Replay(null, null);
        boolean isMiss() {
            return this == MISS;
        }

        boolean isConflict() {
            return this == CONFLICT;
        }
    }
}
