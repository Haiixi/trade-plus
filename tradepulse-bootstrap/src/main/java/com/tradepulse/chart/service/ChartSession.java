package com.tradepulse.chart.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ThreadLocalRandom;
import java.util.concurrent.atomic.AtomicLong;

import com.tradepulse.chart.support.ChartBarClock;
import com.tradepulse.indicator.dto.response.CustomIndicatorSeriesResponse.Point;
import tools.jackson.databind.JsonNode;

/**
 * 内存中的图表会话（进程本地，重启即失；客户端按契约重新拉快照）。
 *
 * <p>computedBars 自 historyStart 起完整保留（含预热段），每个 study 携带可续算的运行时
 * 状态（artifact study 的 Python state 检查点 + consumedCount；v1 study 的上一次稀疏点），
 * materialised 的已发布输出可无重算地重建快照，{@link #lock()} 为单会话互斥锁——收盘增量
 * 折叠、WS 订阅/补发与快照读取都必须持有该锁，保证状态替换与补发帧的原子性。
 *
 * <p>revision 从 1 起、单调递增；重算（SOURCE_REVISED / WINDOW_EXPIRED）换代 epoch 并
 * 清空重放缓冲。重放缓冲保留最近 {@link #REPLAY_BUFFER_MAX} 个 patch（revision → JSON），
 * 供 WS 订阅补发。
 */
public final class ChartSession {

    /** 每会话重放缓冲上限（保留最近 N 个 patch）。 */
    public static final int REPLAY_BUFFER_MAX = 512;

    private final String sessionId;
    private String epoch; // 重算时换代（rollEpoch）
    private final Long userId;
    private final String instrumentId;
    private final String interval;
    private final int limit;
    private final boolean historical;
    private final Instant requestedAsOf; // 仅历史（asOf）会话非空
    /** 创建时钉住的历史起点（未钉住为 null）：历史翻页不得越过它。 */
    private final Instant pinnedHistoryStart;
    private volatile List<ChartBar> computedBars; // 自 historyStart（或预热起点）起，升序不可变
    private volatile int firstPublishedIndex; // 发布窗口在 computedBars 中的起始下标
    private volatile List<ChartStudy> studies;
    private volatile Instant dataAsOf; // 计入 bar 的最大 candle.asOf
    private final ChartBarClock.CalendarMeta calendar;
    /** 本部署是否支持「未收盘 bar 预览」（只提供收盘行情的市场/部署可关掉，并在快照里显式声明）。 */
    private final boolean currentBarPreview;
    private final Instant createdAt;
    private final AtomicLong revision = new AtomicLong(1);
    private final ArrayDeque<ReplayPatch> replayBuffer = new ArrayDeque<>();
    private volatile long errorNotifiedRevision = -1; // 最近一次已通知过 chart.error 的 revision（防刷屏）
    private volatile Instant lastAccess;
    private final Object lock = new Object();

    ChartSession(
            String sessionId,
            Long userId,
            String instrumentId,
            String interval,
            int limit,
            boolean historical,
            Instant requestedAsOf,
            Instant pinnedHistoryStart,
            List<ChartBar> computedBars,
            int firstPublishedIndex,
            List<ChartStudy> studies,
            Instant dataAsOf,
            ChartBarClock.CalendarMeta calendar,
            boolean currentBarPreview) {
        this.sessionId = sessionId;
        this.epoch = randomEpoch();
        this.userId = userId;
        this.instrumentId = instrumentId;
        this.interval = interval;
        this.limit = limit;
        this.historical = historical;
        this.requestedAsOf = requestedAsOf;
        this.pinnedHistoryStart = pinnedHistoryStart;
        this.computedBars = List.copyOf(computedBars);
        this.firstPublishedIndex = firstPublishedIndex;
        this.studies = List.copyOf(studies);
        this.dataAsOf = dataAsOf;
        this.calendar = calendar;
        this.currentBarPreview = currentBarPreview;
        this.createdAt = Instant.now();
        this.lastAccess = createdAt;
    }

    /** 快照 token：sessionId:epoch:revision。 */
    public String snapshotToken() {
        return sessionId + ":" + epoch + ":" + revision.get();
    }

    /** 触碰访问时间（空闲回收依据）。 */
    public void touch() {
        lastAccess = Instant.now();
    }

    /** 单会话互斥锁：增量折叠、WS 订阅/补发/广播与快照读取都必须持有。 */
    /** 本部署是否支持未收盘 bar 预览（快照 capabilities.currentBarPreview 同源）。 */
    public boolean currentBarPreview() {
        return currentBarPreview;
    }

    public Object lock() {
        return lock;
    }

    // ------------------------------------------------------------------
    // 增量折叠 / 重算的状态替换（必须持 lock() 调用）

    /** 换代：丢弃旧 epoch，客户端按 REPLAY_EXPIRED 重新拉快照。 */
    void rollEpoch() {
        this.epoch = randomEpoch();
    }

    /** 原子替换整段计算状态（重算路径）。 */
    void replaceState(
            List<ChartBar> bars,
            int firstPublishedIndex,
            List<ChartStudy> studies,
            Instant dataAsOf) {
        this.computedBars = List.copyOf(bars);
        this.firstPublishedIndex = firstPublishedIndex;
        this.studies = List.copyOf(studies);
        this.dataAsOf = dataAsOf;
    }

    /** revision +1（增量折叠 / 重算路径）。 */
    long bumpRevision() {
        return revision.incrementAndGet();
    }

    /** 记录已广播 patch（重放缓冲，保留最近 REPLAY_BUFFER_MAX 个）。 */
    void recordPatch(long revision, String json) {
        replayBuffer.addLast(new ReplayPatch(revision, json));
        while (replayBuffer.size() > REPLAY_BUFFER_MAX) {
            replayBuffer.removeFirst();
        }
    }

    void clearReplayBuffer() {
        replayBuffer.clear();
    }

    /** 同一 revision 只通知一次 chart.error（重复失败不刷屏）。 */
    boolean markErrorNotified(long revision) {
        if (errorNotifiedRevision == revision) {
            return false;
        }
        errorNotifiedRevision = revision;
        return true;
    }

    // ------------------------------------------------------------------
    // Snapshot（完全由 materialised 状态重建，无任何重算；两次 GET 字节一致）

    public Map<String, Object> snapshot() {
        synchronized (lock) {
            Map<String, Object> out = new LinkedHashMap<>();
            long rev = revision.get();
            out.put("schemaVersion", 2);
            out.put("sessionId", sessionId);
            out.put("epoch", epoch);
            out.put("revision", rev);
            out.put("snapshotToken", sessionId + ":" + epoch + ":" + rev);
            out.put("instrumentId", instrumentId);
            out.put("interval", interval);
            out.put("mode", "confirmed");
            out.put("streamable", !historical);
            Instant firstComputed = computedBars.isEmpty() ? null : computedBars.get(0).openTime();
            out.put("historyStart", firstComputed == null ? null : ChartBarClock.format(firstComputed));
            Instant asOfValue;
            if (historical) {
                asOfValue = requestedAsOf;
            } else {
                asOfValue =
                        computedBars.isEmpty()
                                ? null
                                : computedBars.get(computedBars.size() - 1).closeTime();
            }
            out.put("asOf", asOfValue == null ? null : ChartBarClock.format(asOfValue));
            out.put("dataAsOf", dataAsOf == null ? null : ChartBarClock.format(dataAsOf));
            out.put("calendar", calendarMap());
            Map<String, Object> capabilities = new LinkedHashMap<>();
            // 只提供收盘行情的市场/部署：显式声明不支持盘中预览，客户端据此不提供预览入口。
            capabilities.put("currentBarPreview", currentBarPreview);
            out.put("capabilities", capabilities);
            Map<String, Object> page = new LinkedHashMap<>();
            page.put(
                    "beforeExclusive",
                    computedBars.isEmpty()
                            ? null
                            : ChartBarClock.format(computedBars.get(firstPublishedIndex).openTime()));
            page.put("hasMore", false);
            out.put("page", page);
            List<Map<String, Object>> candles = new ArrayList<>();
            for (int i = firstPublishedIndex; i < computedBars.size(); i++) {
                candles.add(computedBars.get(i).toSnapshotRow());
            }
            out.put("candles", candles);
            List<Map<String, Object>> studyFragments = new ArrayList<>();
            for (ChartStudy study : studies) {
                studyFragments.add(study.materialised());
            }
            out.put("studies", studyFragments);
            return out;
        }
    }

    private Map<String, Object> calendarMap() {
        Map<String, Object> calendarMap = new LinkedHashMap<>();
        calendarMap.put("id", calendar.id());
        calendarMap.put("version", calendar.version());
        calendarMap.put("timeZone", calendar.timeZone());
        return calendarMap;
    }

    private static String randomEpoch() {
        return String.format("%016x", ThreadLocalRandom.current().nextLong());
    }

    // ------------------------------------------------------------------
    // Accessors（增量服务在包内；WS 层通过公开只读访问器取 sessionId/epoch/revision 等状态）

    public String sessionId() {
        return sessionId;
    }

    public String epoch() {
        return epoch;
    }

    Long userId() {
        return userId;
    }

    String instrumentId() {
        return instrumentId;
    }

    String interval() {
        return interval;
    }

    int limit() {
        return limit;
    }

    /** 历史回放（asOf）会话不可流式订阅（WS 层判断用）。 */
    public boolean historical() {
        return historical;
    }

    Instant requestedAsOf() {
        return requestedAsOf;
    }

    /** 创建时钉住的历史起点（未钉住为 null）——历史翻页的绝对下界。 */
    public Instant pinnedHistoryStart() {
        return pinnedHistoryStart;
    }

    List<ChartBar> computedBars() {
        return computedBars;
    }

    int firstPublishedIndex() {
        return firstPublishedIndex;
    }

    List<ChartStudy> studies() {
        return studies;
    }

    Instant dataAsOf() {
        return dataAsOf;
    }

    Instant createdAt() {
        return createdAt;
    }

    Instant lastAccess() {
        return lastAccess;
    }

    /** 当前 revision（WS 层订阅补发判断用）。 */
    public long revision() {
        return revision.get();
    }

    /** 重放缓冲快照（须持 lock() 读取；patch 按 revision 升序、字节为广播原样）。 */
    public List<ReplayPatch> replayPatches() {
        return List.copyOf(replayBuffer);
    }

    /**
     * 该会话是否引用了给定产物（删除产物 / 撤权时用于定位要终止的会话）。
     *
     * <p>study 的 sourceRef 是编译时固定的回声：`{"kind":"artifact","artifactId":"<uuid>"}`。
     */
    public boolean referencesArtifact(String artifactPublicId) {
        if (artifactPublicId == null) {
            return false;
        }
        for (ChartStudy study : studies) {
            Map<String, Object> ref = study.sourceRef();
            if (ref == null || !"artifact".equals(String.valueOf(ref.get("kind")))) {
                continue;
            }
            if (artifactPublicId.equals(String.valueOf(ref.get("artifactId")))) {
                return true;
            }
        }
        return false;
    }

    /**
     * 该会话是否引用了给定策略（删除策略时定位要终止的会话，登记表据此全量撤销）。
     *
     * <p>strategy study 的 sourceRef 是解析时固定的回声：
     * {@code {"kind":"strategy","publicId":"<uuid>","versionNo":n}}。
     */
    public boolean referencesStrategy(String strategyPublicId) {
        if (strategyPublicId == null) {
            return false;
        }
        for (ChartStudy study : studies) {
            Map<String, Object> ref = study.sourceRef();
            if (ref == null || !"strategy".equals(String.valueOf(ref.get("kind")))) {
                continue;
            }
            if (strategyPublicId.equals(String.valueOf(ref.get("publicId")))) {
                return true;
            }
        }
        return false;
    }

    // ------------------------------------------------------------------
    // Nested state types

    /** 已物化的 K 线（价格/成交量保持 BigDecimal，渲染时 toPlainString）。 */
    public record ChartBar(
            Instant openTime,
            Instant closeTime,
            BigDecimal open,
            BigDecimal high,
            BigDecimal low,
            BigDecimal close,
            BigDecimal volume,
            Instant asOf) {

        public Map<String, Object> toSnapshotRow() {
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("openTime", ChartBarClock.format(openTime));
            row.put("closeTime", ChartBarClock.format(closeTime));
            row.put("open", open.toPlainString());
            row.put("high", high.toPlainString());
            row.put("low", low.toPlainString());
            row.put("close", close.toPlainString());
            row.put("volume", volume.toPlainString());
            row.put("state", "confirmed");
            return row;
        }
    }

    /**
     * 单个 study 实例的物化状态。{@code materialised} 是整段快照 fragment（含 series
     * points / fills / events），本轮创建时一次成型；runtime 状态（pythonState +
     * consumedCount 或 v1LastPoints）供后续收盘增量任务续算。
     */
    public static final class ChartStudy {

        private final String instanceId;
        private final String paneId;
        private final Map<String, Object> sourceRef;
        private final String sourceDigest;
        private final String status;
        private final Map<String, Object> params;
        private final int warmup;
        private final Map<String, Object> materialised;

        // 运行时状态（本轮只写入、快照不展示；增量任务读取）
        private final JsonNode pythonState;
        private final int consumedCount;
        private final List<Point> v1LastPoints;

        ChartStudy(
                String instanceId,
                String paneId,
                Map<String, Object> sourceRef,
                String sourceDigest,
                String status,
                Map<String, Object> params,
                int warmup,
                Map<String, Object> materialised,
                JsonNode pythonState,
                int consumedCount,
                List<Point> v1LastPoints) {
            this.instanceId = instanceId;
            this.paneId = paneId;
            this.sourceRef = sourceRef;
            this.sourceDigest = sourceDigest;
            this.status = status;
            this.params = params;
            this.warmup = warmup;
            this.materialised = materialised;
            this.pythonState = pythonState;
            this.consumedCount = consumedCount;
            this.v1LastPoints = v1LastPoints == null ? List.of() : List.copyOf(v1LastPoints);
        }

        public String instanceId() {
            return instanceId;
        }

        public String status() {
            return status;
        }

        public int warmup() {
            return warmup;
        }

        public Map<String, Object> materialised() {
            return materialised;
        }

        public JsonNode pythonState() {
            return pythonState;
        }

        public int consumedCount() {
            return consumedCount;
        }

        public List<Point> v1LastPoints() {
            return v1LastPoints;
        }

        // 增量折叠（同包 ChartIncrementService）需要读取的不可变描述

        String paneId() {
            return paneId;
        }

        Map<String, Object> sourceRef() {
            return sourceRef;
        }

        String sourceDigest() {
            return sourceDigest;
        }

        Map<String, Object> params() {
            return params;
        }
    }

    /** 重放缓冲条目：广播原样 JSON + 对应 revision（订阅补发按字节原样发送）。 */
    public record ReplayPatch(long revision, String json) {}
}
