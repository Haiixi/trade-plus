package com.tradepulse.position.service;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.Iterator;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

import org.springframework.stereotype.Component;

/**
 * 自动单连续被风控拒绝的进程内计数（需求 §6.1 第 6 条）：键为
 * {@code (accountId, instrumentId)}（计划无策略号），值是连续被拒次数与最近一次失败信息。
 *
 * <p>口径：自动执行链路里模式检查通过后的每次风控拒绝记一次（{@link #recordRejection}），
 * 成功下单清零（{@link #recordSuccess}）；不同标的互不影响；距上次失败超过 24 小时的条目
 * 失效（重新从 0 计）。缓存有界：超过 {@value #MAX_ENTRIES} 条时先清理过期项。
 *
 * <p><b>进程重启后计数从零开始</b>——连续被拒是短期保护信号，不做持久化。
 */
@Component
public class AutoExecuteRejectionTracker {

    static final int MAX_ENTRIES = 10_000;
    static final Duration ENTRY_TTL = Duration.ofHours(24);

    private final ConcurrentHashMap<Key, Entry> rejections = new ConcurrentHashMap<>();
    private final Clock clock;

    public AutoExecuteRejectionTracker() {
        this(Clock.systemUTC());
    }

    /** 测试用：注入可控制的时钟验证 24 小时失效。 */
    AutoExecuteRejectionTracker(Clock clock) {
        this.clock = clock;
    }

    /** 计数键：账户 + 标的。 */
    record Key(Long accountId, String instrumentId) {
    }

    /** 连续被拒次数与最近一次失败时间 / 原因。 */
    record Entry(int count, Instant lastAt, String lastReason) {
    }

    /**
     * 记一次自动单被风控拒绝，返回当前连续次数（过期条目从 1 重新计）。
     *
     * @param reason 最近一次被拒原因（用于降级告警）
     */
    public int recordRejection(Long accountId, String instrumentId, String reason) {
        if (accountId == null || instrumentId == null || instrumentId.isBlank()) {
            return 0;
        }
        evictIfNeeded();
        Instant now = clock.instant();
        Entry updated = rejections.compute(
                new Key(accountId, instrumentId),
                (key, existing) -> {
                    if (existing == null || isExpired(existing, now)) {
                        return new Entry(1, now, reason);
                    }
                    return new Entry(existing.count() + 1, now, reason);
                });
        return updated.count();
    }

    /** 自动单下单成功：清除该 (账户, 标的) 的连续计数。 */
    public void recordSuccess(Long accountId, String instrumentId) {
        if (accountId == null || instrumentId == null || instrumentId.isBlank()) {
            return;
        }
        rejections.remove(new Key(accountId, instrumentId));
    }

    /** 当前连续次数（过期条目视为 0）。 */
    public int consecutiveRejections(Long accountId, String instrumentId) {
        if (accountId == null || instrumentId == null || instrumentId.isBlank()) {
            return 0;
        }
        Entry entry = rejections.get(new Key(accountId, instrumentId));
        if (entry == null || isExpired(entry, clock.instant())) {
            return 0;
        }
        return entry.count();
    }

    private boolean isExpired(Entry entry, Instant now) {
        return entry.lastAt().plus(ENTRY_TTL).isBefore(now);
    }

    /** 有界缓存：超过上限时清理过期项；清理后仍超限则丢弃最旧的一半，避免无界增长。 */
    private void evictIfNeeded() {
        if (rejections.size() < MAX_ENTRIES) {
            return;
        }
        Instant now = clock.instant();
        for (Iterator<Map.Entry<Key, Entry>> it = rejections.entrySet().iterator(); it.hasNext();) {
            if (isExpired(it.next().getValue(), now)) {
                it.remove();
            }
        }
        if (rejections.size() >= MAX_ENTRIES) {
            rejections.entrySet().stream()
                    .sorted(Map.Entry.comparingByValue((a, b) -> a.lastAt().compareTo(b.lastAt())))
                    .limit(rejections.size() / 2)
                    .forEach(entry -> rejections.remove(entry.getKey()));
        }
    }
}
