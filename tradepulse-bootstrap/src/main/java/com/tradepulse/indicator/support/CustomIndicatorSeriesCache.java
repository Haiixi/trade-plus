package com.tradepulse.indicator.support;

import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicLong;

import org.springframework.stereotype.Component;

import com.tradepulse.indicator.dto.response.CustomIndicatorSeriesResponse.Point;

/**
 * 自定义指标序列的计算结果缓存（进程内 LRU）。series() 每次请求都要拉 K 线并经 Python
 * Runtime 执行 compute；但同一 (指标源码, 参数, 标的, 周期, limit) 在最新一根 K 线未变化时
 * 结果必然一致——以「最新源 K 线 openTime」为新鲜度锚点即可直接回放。
 *
 * <p>键含指标 publicId + 源码 SHA-256：指标被编辑后摘要变化自然失效，无需主动失效；
 * 锚点变化（新 K 线落库）同理。上限 {@link #MAX_ENTRIES} 条防内存膨胀（每条最多 2000 点）。
 */
@Component
public class CustomIndicatorSeriesCache {

    public record CacheKey(
            UUID publicId,
            String sourceDigest,
            String instrumentId,
            String interval,
            int limit,
            String paramsKey,
            Instant anchor) {}

    public record CachedSeries(Instant asOf, List<Point> points) {}

    private static final int MAX_ENTRIES = 256;

    private final Map<CacheKey, CachedSeries> store =
            new LinkedHashMap<>(64, 0.75f, true) {
                @Override
                protected boolean removeEldestEntry(Map.Entry<CacheKey, CachedSeries> eldest) {
                    return size() > MAX_ENTRIES;
                }
            };

    private final AtomicLong hits = new AtomicLong();
    private final AtomicLong misses = new AtomicLong();

    public synchronized Optional<CachedSeries> get(CacheKey key) {
        CachedSeries cached = store.get(key);
        if (cached == null) {
            misses.incrementAndGet();
            return Optional.empty();
        }
        hits.incrementAndGet();
        return Optional.of(cached);
    }

    public synchronized void put(CacheKey key, CachedSeries value) {
        store.put(key, value);
    }

    public synchronized void clear() {
        store.clear();
    }

    public long hits() {
        return hits.get();
    }

    public long misses() {
        return misses.get();
    }
}
