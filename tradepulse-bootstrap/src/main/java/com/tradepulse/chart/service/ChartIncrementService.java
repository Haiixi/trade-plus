package com.tradepulse.chart.service;

import java.time.Instant;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import com.tradepulse.chart.service.ChartSession.ChartBar;
import com.tradepulse.chart.service.ChartSession.ChartStudy;
import com.tradepulse.chart.service.ChartPythonClient.ComputeOutcome;
import com.tradepulse.chart.service.ChartPythonClient.Point;
import com.tradepulse.chart.support.ChartBarClock;
import com.tradepulse.chart.ws.ChartWsFrames;
import com.tradepulse.chart.ws.ChartWsSubscriptions;
import com.tradepulse.chart.ws.WsSessionSend;
import com.tradepulse.indicator.dto.response.CustomIndicatorSeriesResponse;
import com.tradepulse.marketdata.service.CandleService;

import jakarta.annotation.PreDestroy;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.json.JsonMapper;

/**
 * 收盘增量：{@code candle_updated} 通知 → 重新读取 K 线 → 按会话折叠新 bar → 构造并广播
 * 一个 chart.patch。调用即刻返回（在小的虚拟线程有界池上执行），K 线监听线程永不被
 * Python 计算阻塞；计算失败只发 chart.error 并记日志，绝不抛回调用方。
 *
 * <p>每会话的处理全程持有 {@code session.lock()}：
 * <ul>
 *   <li>已有 bar 修订（缺失或 OHLCV 变化）→ 以最新读窗口整体重算，换代 epoch、revision 单调
 *       +1、清空重放缓冲、广播 chart.reset {SOURCE_REVISED, snapshot}；</li>
 *   <li>无新 bar 且无修订（重复通知）→ 不发帧、不改 revision（按状态幂等）；</li>
 *   <li>新 bar 且预算未超 → 逐 study 增量折叠（artifact 走 startState/consumedCount/stepFrom
 *       续算，v1 整窗重算后 diff），窗口滑出时先发删除 op、candle.upsert 只发最终发布窗口内的
 *       bar、study 状态变化随 study.status op 下发；revision +1、patch 进重放缓冲；</li>
 *   <li>新 bar 且预算超限 → 以最新 limit + W 根重算（与未钉 historyStart 的会话一致），广播
 *       chart.reset {WINDOW_EXPIRED, snapshot}。</li>
 * </ul>
 */
@Slf4j
@Component
public class ChartIncrementService {

    private final ChartSessionRegistry registry;
    private final ChartStudyService chartStudyService;
    private final CandleService candleService;
    private final ChartWsSubscriptions subscriptions;
    private final JsonMapper jsonMapper;
    /** 一次通知里最多预期到达的新 bar 数；超过的部分会被下一轮按「修订」路径整体 rebase。 */
    private static final int NEW_BAR_READ_BUDGET = 256;

    private final ExecutorService workers;

    public ChartIncrementService(
            ChartSessionRegistry registry,
            ChartStudyService chartStudyService,
            CandleService candleService,
            ChartWsSubscriptions subscriptions,
            JsonMapper jsonMapper,
            @Value("${tradepulse.chart-studies.increment-workers:4}") int workerCount) {
        this.registry = registry;
        this.chartStudyService = chartStudyService;
        this.candleService = candleService;
        this.subscriptions = subscriptions;
        this.jsonMapper = jsonMapper;
        // 并发窗口不宜过宽：10 个会话一起收盘时，太宽会同时起 10 个 Python worker 反而抢 CPU
        // （实测 16 并发把 p50 从 0.78 s 推到 1.25 s）；单飞负责合并*相同* payload。
        this.workers = Executors.newFixedThreadPool(
                Math.max(1, workerCount), Thread.ofVirtual().name("chart-increment-", 0).factory());
    }

    @PreDestroy
    void shutdown() {
        workers.shutdown();
    }

    /**
     * 一次收盘通知触发全部匹配会话的增量处理。future 在所有匹配的实时（非历史）会话处理
     * 完成后完成；意外失败在记日志后使 future 异常完成，绝不同步抛出。
     */
    public CompletableFuture<Void> onCandleChanged(String instrumentId, String interval, Instant notifiedOpenTime) {
        List<ChartSession> targets = registry.liveStreamableSessions(instrumentId, interval);
        if (targets.isEmpty()) {
            return CompletableFuture.completedFuture(null);
        }
        // 同一根 bar 的收盘通知要扇出到所有匹配会话：逐会话折叠彼此独立（各自持会话锁），
        // 并行处理才能把「最后一个会话收到 patch」的尾时延压下来（AC-11）；
        // 任一失败仍然让整体 future 异常完成，语义与串行版一致。
        // 同一次通知里所有会话共用一次「最新 K 线」有界读：10 个会话不再各查一遍库。
        java.util.concurrent.ConcurrentHashMap<String, List<ChartBar>> freshCache =
                new java.util.concurrent.ConcurrentHashMap<>();
        List<CompletableFuture<Void>> tasks = new ArrayList<>(targets.size());
        for (ChartSession session : targets) {
            tasks.add(CompletableFuture.runAsync(() -> processSession(session, freshCache), workers).handle((ignored, failure) -> {
                if (failure != null) {
                    log.warn("chart increment failed for session {}: {}",
                            session.sessionId(), failure.getMessage(), failure);
                    throw new java.util.concurrent.CompletionException(failure);
                }
                return null;
            }));
        }
        return CompletableFuture.allOf(tasks.toArray(CompletableFuture[]::new));
    }
    // ------------------------------------------------------------------
    // 单会话处理（持有会话锁）

    private void processSession(ChartSession session) {
        processSession(session, new java.util.concurrent.ConcurrentHashMap<>());
    }

    private void processSession(
            ChartSession session, java.util.concurrent.ConcurrentHashMap<String, List<ChartBar>> freshCache) {
        synchronized (session.lock()) {
            if (session.historical()) {
                return;
            }
            List<ChartBar> computed = session.computedBars();
            if (computed.isEmpty()) {
                return;
            }
            // 有界重读：只读到「会话窗口 + 一批新 bar」，而不是永远读满 maxComputedBars：
            // 数据库里的 bar 随运行时间增长，读满 5,000 根会让每轮的行映射/修订检测/GC 压力随之
            // 增长（长跑退化实测 p50 930→1,299 ms）。窗口大小由 limit + warmup 决定，多读的历史
            // 对增量折叠没有用处。
            int readLimit = Math.min(
                    chartStudyService.maxComputedBars(), computed.size() + NEW_BAR_READ_BUDGET);
            List<ChartBar> fresh = chartStudyService.toChartBars(
                    candleService.loadBarsForCompute(session.instrumentId(), session.interval(), null, null, readLimit),
                    session.interval());
            if (fresh.isEmpty()) {
                return;
            }
            if (detectRevision(session, fresh)) {
                rebase(session, revisionWindow(session, fresh), ChartWsFrames.RESET_SOURCE_REVISED);
                return;
            }
            Instant lastComputedOpen = computed.get(computed.size() - 1).openTime();
            List<ChartBar> newBars = fresh.stream()
                    .filter(bar -> bar.openTime().isAfter(lastComputedOpen))
                    .toList();
            if (newBars.isEmpty()) {
                return; // 重复通知：无新 bar 且无修订 → 不发帧、不改 revision
            }
            if (computed.size() + newBars.size() > chartStudyService.maxComputedBars()) {
                rebase(session, unpinnedStyleWindow(session, fresh), ChartWsFrames.RESET_WINDOW_EXPIRED);
                return;
            }
            long foldStart = System.nanoTime();
            fold(session, newBars, fresh);
            log.debug(
                    "chart increment timing bars={} fresh={} new={} foldMs={}",
                    computed.size(),
                    fresh.size(),
                    newBars.size(),
                    (System.nanoTime() - foldStart) / 1_000_000);
        }
    }

    // ------------------------------------------------------------------
    // 修订检测

    /** 会话 bar 相对最新读缺失或 OHLCV 变化，或窗口内补插了会话没有的 bar → 视为源数据修订。 */
    private boolean detectRevision(ChartSession session, List<ChartBar> fresh) {
        List<ChartBar> computed = session.computedBars();
        Map<String, ChartBar> freshByTime = new HashMap<>();
        for (ChartBar bar : fresh) {
            freshByTime.put(ChartBarClock.format(bar.openTime()), bar);
        }
        Set<String> sessionTimes = new HashSet<>();
        for (ChartBar bar : computed) {
            sessionTimes.add(ChartBarClock.format(bar.openTime()));
        }
        Instant readStart = fresh.get(0).openTime();
        for (ChartBar bar : computed) {
            ChartBar freshBar = freshByTime.get(ChartBarClock.format(bar.openTime()));
            if (freshBar == null) {
                // 早于有界读窗口的 bar 无法核对（接受）；覆盖范围内缺失 = 被删除 → 修订
                if (!bar.openTime().isBefore(readStart)) {
                    return true;
                }
                continue;
            }
            if (differs(bar, freshBar)) {
                return true;
            }
        }
        Instant lastComputedOpen = computed.get(computed.size() - 1).openTime();
        for (ChartBar freshBar : fresh) {
            String t = ChartBarClock.format(freshBar.openTime());
            // 仅会话窗口（[首根, 末根]）内的补插 bar 视为修订；晚于末根的是新 bar，走折叠路径
            if (!freshBar.openTime().isBefore(computed.get(0).openTime())
                    && !freshBar.openTime().isAfter(lastComputedOpen)
                    && !sessionTimes.contains(t)) {
                return true;
            }
        }
        return false;
    }

    private static boolean differs(ChartBar a, ChartBar b) {
        return a.open().compareTo(b.open()) != 0
                || a.high().compareTo(b.high()) != 0
                || a.low().compareTo(b.low()) != 0
                || a.close().compareTo(b.close()) != 0
                || a.volume().compareTo(b.volume()) != 0;
    }

    // ------------------------------------------------------------------
    // 重算（SOURCE_REVISED / WINDOW_EXPIRED）

    /** 修订重算窗口：有界读里自会话首个计算 bar 起的尾段；被截断时退化为未钉窗口。 */
    private List<ChartBar> revisionWindow(ChartSession session, List<ChartBar> fresh) {
        Instant firstComputedOpen = session.computedBars().get(0).openTime();
        for (int i = 0; i < fresh.size(); i++) {
            if (fresh.get(i).openTime().equals(firstComputedOpen)) {
                return fresh.subList(i, fresh.size());
            }
        }
        return unpinnedStyleWindow(session, fresh);
    }

    /** 与未钉 historyStart 会话一致的窗口：最新 limit + W 根（W = 各 study warmup 最大值）。 */
    private List<ChartBar> unpinnedStyleWindow(ChartSession session, List<ChartBar> fresh) {
        int warmupWindow = 0;
        for (ChartStudy study : session.studies()) {
            warmupWindow = Math.max(warmupWindow, study.warmup());
        }
        int size = Math.min(session.limit() + warmupWindow, fresh.size());
        return fresh.subList(fresh.size() - size, fresh.size());
    }

    private void rebase(ChartSession session, List<ChartBar> window, String reason) {
        List<ChartStudyService.ResolvedStudy> resolved = new ArrayList<>();
        for (ChartStudy study : session.studies()) {
            resolved.add(chartStudyService.reResolve(session.userId(), study));
        }
        ChartStudyService.ComputedWindow computed = chartStudyService.computeAll(resolved, window, session.limit());
        session.rollEpoch();
        session.replaceState(computed.bars(), computed.firstPublishedIndex(), computed.studies(), computed.dataAsOf());
        long revision = session.bumpRevision();
        session.clearReplayBuffer();
        String frame = ChartWsFrames.reset(
                jsonMapper, session.sessionId(), session.epoch(), reason, ChartWsFrames.ACTION_SNAPSHOT);
        broadcast(session, frame);
        log.info("chart session rebased: sessionId={} reason={} revision={} bars={}",
                session.sessionId(), reason, revision, computed.bars().size());
    }

    // ------------------------------------------------------------------
    // 折叠

    private void fold(ChartSession session, List<ChartBar> newBars, List<ChartBar> fresh) {
        List<ChartBar> computed = session.computedBars();
        int firstNewIndex = computed.size();
        int computedSize = firstNewIndex + newBars.size();
        int firstPublishedIndex = session.firstPublishedIndex();
        int slideCount = Math.max(0, (computedSize - firstPublishedIndex) - session.limit());
        int newFirstPublishedIndex = firstPublishedIndex + slideCount;
        List<ChartBar> full = new ArrayList<>(computedSize);
        full.addAll(computed);
        full.addAll(newBars);
        String slideCutoff = slideCount > 0
                ? ChartBarClock.format(full.get(newFirstPublishedIndex).openTime())
                : null;
        Set<String> slidTimes = new HashSet<>();
        for (int k = 0; k < slideCount; k++) {
            slidTimes.add(ChartBarClock.format(full.get(firstPublishedIndex + k).openTime()));
        }

        // 先完成全部 study 计算（任一失败则整体不动，仅发 chart.error）
        List<FoldOutcome> outcomes = new ArrayList<>();
        long foldStartedNanos = System.nanoTime();
        long artifactNanos = 0L;
        long v1Nanos = 0L;
        try {
            for (ChartStudy study : session.studies()) {
                boolean artifact = study.sourceRef().get("kind").equals("artifact");
                long studyStarted = System.nanoTime();
                outcomes.add(artifact
                        ? foldArtifactStudy(session, study, computed, firstNewIndex, newBars,
                                newFirstPublishedIndex, slideCutoff)
                        : foldV1Study(session, study, full, computedSize, newFirstPublishedIndex, slidTimes));
                if (artifact) {
                    artifactNanos += System.nanoTime() - studyStarted;
                } else {
                    v1Nanos += System.nanoTime() - studyStarted;
                }
            }
        } catch (ComputeFailure failure) {
            notifyComputeFailure(session, failure.code, failure.getMessage());
            return;
        }

        // 一个通知只发一个 patch；op 顺序：窗口滑出删除 → candle.upsert → series/event.upsert
        // → v1 diff → study.status
        List<Map<String, Object>> ops = new ArrayList<>();
        for (int k = 0; k < slideCount; k++) {
            ChartBar dropped = full.get(firstPublishedIndex + k);
            String t = ChartBarClock.format(dropped.openTime());
            ops.add(ChartWsFrames.candleDelete(t));
            appendSlideDeletes(ops, session, t);
        }
        // 整批新 bar 都已用于推进计算，但补丁只写落在最终发布窗口内的 bar：批内早于
        // newFirstPublishedIndex 的 bar 已被上面的滑出删除覆盖，重发会让客户端多出
        // 快照没有的蜡烛（删除在前、upsert 在后，同一 openTime 不会先删后加回）
        for (int i = 0; i < newBars.size(); i++) {
            if (firstNewIndex + i < newFirstPublishedIndex) {
                continue;
            }
            ops.add(ChartWsFrames.candleUpsert(newBars.get(i).toSnapshotRow()));
        }
        for (FoldOutcome outcome : outcomes) {
            if (outcome.seriesUpserts != null) {
                ops.addAll(outcome.seriesUpserts);
            }
            if (outcome.eventUpserts != null) {
                ops.addAll(outcome.eventUpserts);
            }
            if (outcome.objectOps != null) {
                ops.addAll(outcome.objectOps);
            }
        }
        for (FoldOutcome outcome : outcomes) {
            if (outcome.v1Upserts != null) {
                ops.addAll(outcome.v1Upserts);
            }
            if (outcome.v1Deletes != null) {
                ops.addAll(outcome.v1Deletes);
            }
        }
        for (FoldOutcome outcome : outcomes) {
            if (outcome.statusChange != null) {
                ops.add(ChartWsFrames.studyStatus(outcome.study().instanceId(), outcome.statusChange));
            }
        }

        long baseRevision = session.revision();
        long revision = session.bumpRevision();
        String asOf = ChartBarClock.format(full.get(full.size() - 1).closeTime());
        String json = ChartWsFrames.patch(
                jsonMapper, session.sessionId(), session.epoch(), baseRevision, revision, asOf, ops);
        session.replaceState(
                full,
                newFirstPublishedIndex,
                outcomes.stream().map(FoldOutcome::study).toList(),
                maxInstant(session.dataAsOf(), maxAsOf(newBars)));
        session.recordPatch(revision, json);
        long broadcastStarted = System.nanoTime();
        broadcast(session, json);
        log.debug(
                "chart fold timing session={} bars={} new={} artifactMs={} v1Ms={} totalMs={} broadcastMs={} ops={}",
                session.sessionId(),
                computedSize,
                newBars.size(),
                artifactNanos / 1_000_000,
                v1Nanos / 1_000_000,
                (System.nanoTime() - foldStartedNanos) / 1_000_000,
                (System.nanoTime() - broadcastStarted) / 1_000_000,
                ops.size());
    }

    /** 滑出删除：该时刻每个 study 每条序列的每个点、以及锚定在该时刻的事件。 */
    private void appendSlideDeletes(List<Map<String, Object>> ops, ChartSession session, String openTime) {
        for (ChartStudy study : session.studies()) {
            Map<String, Object> fragment = study.materialised();
            for (Map<String, Object> series : seriesList(fragment)) {
                String seriesId = String.valueOf(series.get("id"));
                boolean hasRowAtTime = false;
                for (Map<String, Object> row : pointsOf(series)) {
                    if (openTime.equals(row.get("t"))) {
                        hasRowAtTime = true;
                        break;
                    }
                }
                if (hasRowAtTime) {
                    ops.add(ChartWsFrames.seriesPointDelete(study.instanceId(), seriesId, openTime));
                }
            }
            for (Map<String, Object> event : eventRows(fragment)) {
                if (openTime.equals(event.get("anchorTime"))) {
                    ops.add(ChartWsFrames.eventDelete(study.instanceId(), String.valueOf(event.get("id"))));
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // artifact study 折叠

    private FoldOutcome foldArtifactStudy(
            ChartSession session,
            ChartStudy study,
            List<ChartBar> computed,
            int firstNewIndex,
            List<ChartBar> newBars,
            int newFirstPublishedIndex,
            String slideCutoff) {
        ChartStudyService.ResolvedStudy resolved = chartStudyService.reResolve(session.userId(), study);
        int warmup = study.warmup();
        int contextFrom = Math.max(0, firstNewIndex - warmup);
        List<ChartBar> context = computed.subList(contextFrom, firstNewIndex);
        List<Map<String, String>> bars = new ArrayList<>(context.size() + newBars.size());
        for (ChartBar bar : context) {
            bars.add(ChartStudyService.pythonBar(bar));
        }
        for (ChartBar bar : newBars) {
            bars.add(ChartStudyService.pythonBar(bar));
        }
        // 对象登记表：把本会话已累积的对象传回，增量调用才不会丢掉早期对象（AC-07/AC-08）
        List<Map<String, Object>> objectRegistry = objectRows(study.materialised());
        ComputeOutcome outcome = chartStudyService.pythonClient().compute(
                new ChartPythonClient.ComputeRequest(
                        resolved.artifact.getSourceText(),
                        resolved.effectiveParams,
                        study.pythonState(),
                        study.consumedCount(),
                        context.size(),
                        bars,
                        objectRegistry));
        if (!outcome.isOk()) {
            throw new ComputeFailure(
                    outcome.isUnavailable() ? "UPSTREAM_ERROR" : "VALIDATION_ERROR", outcome.message());
        }
        Map<String, Map<String, Point>> pointsByTime = new HashMap<>();
        for (Map.Entry<String, List<Point>> entry : outcome.series().entrySet()) {
            Map<String, Point> byTime = new LinkedHashMap<>();
            for (Point point : entry.getValue()) {
                byTime.put(point.t(), point);
            }
            pointsByTime.put(entry.getKey(), byTime);
        }
        List<String> declaredSeriesIds = chartStudyService.declaredSeriesIds(resolved.artifact.getMeta());

        // 新 bar 的发布状态：compute index ≥ warmup 且位于发布窗口内
        int consumed = study.consumedCount();
        Map<String, List<Map<String, Object>>> appendedBySeries = new LinkedHashMap<>();
        List<Map<String, Object>> seriesUpserts = new ArrayList<>();
        for (String seriesId : declaredSeriesIds) {
            Map<String, Point> byTime = pointsByTime.getOrDefault(seriesId, Map.of());
            List<Map<String, Object>> appended = new ArrayList<>();
            for (int i = 0; i < newBars.size(); i++) {
                int computeIndex = consumed + i;
                int fullIndex = firstNewIndex + i;
                if (computeIndex < warmup || fullIndex < newFirstPublishedIndex) {
                    continue;
                }
                String t = ChartBarClock.format(newBars.get(i).openTime());
                Point point = byTime.get(t);
                Map<String, Object> row = new LinkedHashMap<>();
                row.put("t", t);
                row.put("v", point == null ? null : point.v());
                row.put("segmentId", point == null ? null : point.segmentId());
                appended.add(row);
                seriesUpserts.add(ChartWsFrames.seriesPointUpsert(study.instanceId(), seriesId, row));
            }
            appendedBySeries.put(seriesId, appended);
        }
        List<Map<String, Object>> eventUpserts = new ArrayList<>();
        List<Map<String, Object>> appendedEvents = new ArrayList<>();
        for (ChartPythonClient.Event event : outcome.events()) {
            int barPosition = eventBarPosition(event.anchorTime(), newBars);
            if (barPosition < 0) {
                continue;
            }
            int computeIndex = consumed + barPosition;
            if (computeIndex < warmup || firstNewIndex + barPosition < newFirstPublishedIndex) {
                continue;
            }
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("id", event.id());
            row.put("kind", event.kind());
            row.put("order", event.order());
            row.put("anchorTime", event.anchorTime());
            row.put("observedAt", event.observedAt());
            row.put("confirmedAt", event.confirmedAt());
            row.put("state", event.state());
            row.put("marker", event.marker());
            appendedEvents.add(row);
            eventUpserts.add(ChartWsFrames.eventUpsert(study.instanceId(), row));
        }

        // 物化片段：滑出裁剪 + 追加新发布行
        Map<String, Object> oldFragment = study.materialised();
        Map<String, Object> newFragment = new LinkedHashMap<>(oldFragment);
        List<Map<String, Object>> newSeriesFragments = new ArrayList<>();
        for (Map<String, Object> series : seriesList(oldFragment)) {
            String seriesId = String.valueOf(series.get("id"));
            Map<String, Object> copy = new LinkedHashMap<>(series);
            List<Map<String, Object>> points = new ArrayList<>();
            for (Map<String, Object> row : pointsOf(series)) {
                if (slideCutoff == null || String.valueOf(row.get("t")).compareTo(slideCutoff) >= 0) {
                    points.add(row);
                }
            }
            points.addAll(appendedBySeries.getOrDefault(seriesId, List.of()));
            copy.put("points", points);
            newSeriesFragments.add(copy);
        }
        newFragment.put("series", newSeriesFragments);
        List<Map<String, Object>> events = new ArrayList<>();
        for (Map<String, Object> row : eventRows(oldFragment)) {
            if (slideCutoff == null || String.valueOf(row.get("anchorTime")).compareTo(slideCutoff) >= 0) {
                events.add(row);
            }
        }
        events.addAll(appendedEvents);
        newFragment.put("events", events);
        // 对象：登记表整体替换（Python 侧已按 id 更新 / deleted 撤销）。这里**不**按滑动窗口裁剪：
        // 快照侧也不裁剪，两侧必须用同一份集合，否则「逐根增量 vs 重连重建」会不一致；
        // 时间范围外的对象客户端不绘制，登记表本身由 Python 侧的 MAX_REGISTRY_OBJECTS 限流。
        List<Map<String, Object>> objectOps = new ArrayList<>();
        Map<String, Map<String, Object>> previousObjects = new HashMap<>();
        for (Map<String, Object> row : objectRows(oldFragment)) {
            if (row.get("id") instanceof String id) {
                previousObjects.put(id, row);
            }
        }
        List<Map<String, Object>> registry = new ArrayList<>(outcome.objects());
        for (Map<String, Object> row : registry) {
            Object rawId = row.get("id");
            if (!(rawId instanceof String id)) {
                continue;
            }
            Map<String, Object> previous = previousObjects.get(id);
            if (previous == null || !previous.equals(row)) {
                objectOps.add(ChartWsFrames.objectUpsert(study.instanceId(), row));
            }
        }
        for (String id : previousObjects.keySet()) {
            boolean stillPresent = registry.stream().anyMatch(row -> id.equals(row.get("id")));
            if (!stillPresent) {
                objectOps.add(ChartWsFrames.objectDelete(study.instanceId(), id));
            }
        }
        newFragment.put("objects", registry);
        newFragment.put(
                "status",
                ChartStudyService.hasPublishedBar(computed.size() + newBars.size(), newFirstPublishedIndex, warmup)
                        ? "ready"
                        : "warmingUp");
        ChartStudy updated = new ChartStudy(
                study.instanceId(),
                study.paneId(),
                study.sourceRef(),
                study.sourceDigest(),
                (String) newFragment.get("status"),
                study.params(),
                warmup,
                newFragment,
                outcome.state(),
                outcome.consumedCount(),
                List.of());
        return new FoldOutcome(
                updated,
                seriesUpserts,
                eventUpserts,
                objectOps,
                null,
                null,
                statusChange(study, newFragment));
    }

    /** 新旧状态不同时返回新状态（供 study.status op），否则返回 null。 */
    private static String statusChange(ChartStudy oldStudy, Map<String, Object> newFragment) {
        Object newStatus = newFragment.get("status");
        if (newStatus == null || newStatus.equals(oldStudy.status())) {
            return null;
        }
        return String.valueOf(newStatus);
    }

    private static int eventBarPosition(String anchorTime, List<ChartBar> newBars) {
        for (int i = 0; i < newBars.size(); i++) {
            if (ChartBarClock.format(newBars.get(i).openTime()).equals(anchorTime)) {
                return i;
            }
        }
        return -1;
    }

    // ------------------------------------------------------------------
    // v1 study 折叠

    private FoldOutcome foldV1Study(
            ChartSession session,
            ChartStudy study,
            List<ChartBar> full,
            int computedSize,
            int newFirstPublishedIndex,
            Set<String> slidTimes) {
        ChartStudyService.ResolvedStudy resolved = chartStudyService.reResolve(session.userId(), study);
        int warmup = study.warmup();
        int publishedCount = computedSize - newFirstPublishedIndex;
        int barCount = Math.min(computedSize, publishedCount + warmup);
        List<Map<String, String>> bars = new ArrayList<>(barCount);
        for (int i = computedSize - barCount; i < computedSize; i++) {
            bars.add(ChartStudyService.v1Bar(full.get(i)));
        }
        List<String> seriesKeys =
                resolved.indicator.getSeries().stream().map(s -> String.valueOf(s.get("key"))).toList();
        var outcome = chartStudyService.runtimeClient().compute(
                resolved.indicator.getSourceText(), bars, resolved.effectiveParams, seriesKeys, publishedCount);
        if (outcome.error() != null) {
            throw new ComputeFailure(outcome.upstream() ? "UPSTREAM_ERROR" : "VALIDATION_ERROR", outcome.error());
        }
        Map<String, Object> newFragment =
                chartStudyService.buildV1Fragment(resolved, outcome.points(), full, newFirstPublishedIndex);

        // 与旧片段 diff：新/变 → upsert，消失 → delete（滑出时刻已由滑出删除覆盖）
        List<Map<String, Object>> v1Upserts = new ArrayList<>();
        List<Map<String, Object>> v1Deletes = new ArrayList<>();
        Map<String, List<Map<String, Object>>> oldBySeries = new LinkedHashMap<>();
        for (Map<String, Object> series : seriesList(study.materialised())) {
            oldBySeries.put(String.valueOf(series.get("id")), pointsOf(series));
        }
        for (Map<String, Object> series : seriesList(newFragment)) {
            String seriesId = String.valueOf(series.get("id"));
            Map<String, Map<String, Object>> oldRows = new LinkedHashMap<>();
            for (Map<String, Object> row : oldBySeries.getOrDefault(seriesId, List.of())) {
                oldRows.put(String.valueOf(row.get("t")), row);
            }
            // 差异用「time → row」索引一次做完：原实现对每个旧点线性扫新点，
            // 2,000 根 × 3 条序列时会退化成 O(n²)，是收盘→推送剩余成本的主因（AC-11）。
            Map<String, Map<String, Object>> newRows = new LinkedHashMap<>();
            for (Map<String, Object> row : pointsOf(series)) {
                newRows.put(String.valueOf(row.get("t")), row);
            }
            for (Map.Entry<String, Map<String, Object>> entry : newRows.entrySet()) {
                Map<String, Object> old = oldRows.get(entry.getKey());
                if (old == null || !valuesEqual(old, entry.getValue())) {
                    v1Upserts.add(
                            ChartWsFrames.seriesPointUpsert(study.instanceId(), seriesId, entry.getValue()));
                }
            }
            for (String t : oldRows.keySet()) {
                if (slidTimes.contains(t) || newRows.containsKey(t)) {
                    continue;
                }
                v1Deletes.add(ChartWsFrames.seriesPointDelete(study.instanceId(), seriesId, t));
            }
        }
        ChartStudy updated = new ChartStudy(
                study.instanceId(),
                study.paneId(),
                study.sourceRef(),
                (String) newFragment.get("sourceDigest"),
                (String) newFragment.get("status"),
                study.params(),
                warmup,
                newFragment,
                null,
                0,
                outcome.points());
        return new FoldOutcome(updated, null, null, null, v1Upserts, v1Deletes, statusChange(study, newFragment));
    }

    private static boolean valuesEqual(Map<String, Object> old, Map<String, Object> current) {
        return java.util.Objects.equals(old.get("v"), current.get("v"))
                && java.util.Objects.equals(old.get("segmentId"), current.get("segmentId"));
    }

    // ------------------------------------------------------------------
    // 广播与错误

    /** 广播（须持会话锁调用）：逐订阅者经共享发送锁写出。 */
    private void broadcast(ChartSession session, String json) {
        // 有订阅者在收补丁就说明会话在被使用：刷新 lastAccess，别让空闲回收把「正在实时更新的会话」扫掉
        // （长跑实测：订阅者只收不发，30 分钟就被 sweep 掉，之后所有收盘都不再产生 patch）。
        session.touch();
        for (org.springframework.web.socket.WebSocketSession ws : subscriptions.subscribersOf(session.sessionId())) {
            WsSessionSend.send(ws, json);
        }
    }

    /** 计算失败：不改动会话，同一 revision 只发一次 chart.error。 */
    private void notifyComputeFailure(ChartSession session, String code, String message) {
        if (!session.markErrorNotified(session.revision())) {
            log.debug("chart increment failure already reported for revision {}: {}",
                    session.revision(), message);
            return;
        }
        broadcast(session, ChartWsFrames.error(jsonMapper, session.sessionId(), code, message));
        log.warn("chart increment compute failed: sessionId={} code={} message={}",
                session.sessionId(), code, message);
    }

    // ------------------------------------------------------------------
    // helpers

    private static Instant maxAsOf(List<ChartBar> bars) {
        Instant max = null;
        for (ChartBar bar : bars) {
            max = maxInstant(max, bar.asOf());
        }
        return max;
    }

    private static Instant maxInstant(Instant a, Instant b) {
        if (a == null) {
            return b;
        }
        return b == null || a.isAfter(b) ? a : b;
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> seriesList(Map<String, Object> fragment) {
        Object series = fragment.get("series");
        return series instanceof List ? (List<Map<String, Object>>) series : List.of();
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> pointsOf(Map<String, Object> series) {
        Object points = series.get("points");
        return points instanceof List ? (List<Map<String, Object>>) points : List.of();
    }

    /** 研究片段里的对象登记表（快照/增量都存成 List<Map>）。 */
    private static List<Map<String, Object>> objectRows(Map<String, Object> fragment) {
        Object raw = fragment == null ? null : fragment.get("objects");
        if (!(raw instanceof List<?> list)) {
            return List.of();
        }
        List<Map<String, Object>> rows = new ArrayList<>(list.size());
        for (Object entry : list) {
            if (entry instanceof Map<?, ?> map) {
                rows.add((Map<String, Object>) map);
            }
        }
        return rows;
    }

    private static List<Map<String, Object>> eventRows(Map<String, Object> fragment) {
        Object events = fragment.get("events");
        return events instanceof List ? (List<Map<String, Object>>) events : List.of();
    }

    /** 单 study 折叠产物：新 study 状态 + 该 study 对 patch 的 op 贡献（statusChange 仅在变化时非空）。 */
    private record FoldOutcome(
            ChartStudy study,
            List<Map<String, Object>> seriesUpserts,
            List<Map<String, Object>> eventUpserts,
            List<Map<String, Object>> objectOps,
            List<Map<String, Object>> v1Upserts,
            List<Map<String, Object>> v1Deletes,
            String statusChange) {}

    /** 计算失败（Python 用户错误或不可用）：中断本次折叠并映射为 chart.error。 */
    private static final class ComputeFailure extends RuntimeException {
        final String code;

        ComputeFailure(String code, String message) {
            super(message);
            this.code = code;
        }
    }
}
