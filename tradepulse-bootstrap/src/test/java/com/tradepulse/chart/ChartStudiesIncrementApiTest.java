package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.web.socket.CloseStatus;

import com.tradepulse.auth.domain.User;
import com.tradepulse.chart.service.ChartIncrementService;
import com.tradepulse.chart.ws.ChartWsDispatcher;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.dto.response.CandleResponse;
import com.tradepulse.marketdata.ws.CandlePushService;
import com.tradepulse.marketdata.ws.MarketdataWsHandler;

import tools.jackson.databind.JsonNode;

/**
 * 收盘增量与 WS 图表协议契约测试（监听关闭，直接调用增量服务并 join 返回的 future）。
 * 覆盖：单 bar patch、重复通知幂等、SOURCE_REVISED 重算等价、实时+patches == 全新钉住会话、
 * 重连补发、REPLAY_EXPIRED、鉴权与历史会话拒绝、旧 action 协议共存、窗口滑出与 DELETE reset。
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartStudiesIncrementApiTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ChartIncrementService chartIncrementService;

    @Autowired
    private ChartWsDispatcher chartWsDispatcher;

    @Autowired
    private MarketdataWsHandler marketdataWsHandler;

    @Autowired
    private CandlePushService candlePushService;

    private final List<Runnable> cleanups = new ArrayList<>();

    @AfterEach
    void cleanup() {
        for (int i = cleanups.size() - 1; i >= 0; i--) {
            try {
                cleanups.get(i).run();
            } catch (Exception ignored) {
                // 清理尽力而为
            }
        }
        cleanups.clear();
    }

    private void cleanupInstrumentLater(String instrumentId, List<Candle> seeded) {
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
    }

    // ------------------------------------------------------------------
    // 场景 1：一根新收盘 bar → 恰一个 patch；重复通知 → 无帧
    @Test
    void oneNewClosedBar_emitsExactlyOnePatch_thenDuplicateIsSilent() throws Exception {
        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 150);
        cleanupInstrumentLater(instrumentId, seeded);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        String smaPublicId = createSmaIndicator(token, 10);
        cleanups.add(() -> deleteIndicatorQuietly(token, smaPublicId));

        JsonNode created = createSession(token, sessionJson(instrumentId, 300,
                seeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}"),
                indicatorStudy("ma", smaPublicId, "{\"n\":5}")));
        String sessionId = created.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));
        assertThat(created.path("revision").asInt()).isEqualTo(1);

        User owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        MockSocket socket = mockSocket(principalOf(owner));
        subscribe(socket, sessionId, created.path("epoch").asString(), 1);

        // 探针：在临时标的上用同一生成器找首个 ≥150 的形态事件 bar（确定性生成器 → 事件 bar 已知）
        int eventBarIndex = probeFirstEventBarAtOrAfter(150);

        // 逐根顺序插入 150..eventBarIndex（收盘 bar 连续到达）：每个通知恰一个 patch；
        // 首个 patch 断言结构与 revision 推进，末个（选定事件 bar）断言事件行
        Candle bar = null;
        JsonNode patch = null;
        for (int insertIndex = 150; insertIndex <= eventBarIndex; insertIndex++) {
            bar = makeCandle(instrumentId, insertIndex);
            candleRepository.save(bar);
            int framesBefore = socket.frames().size();
            chartIncrementService.onCandleChanged(instrumentId, "5m", bar.getOpenTime()).join();
            socket.awaitFrames(framesBefore + 1, 30_000);
            patch = lastPatchSince(socket, insertIndex - 149);
            assertThat(patch.path("schemaVersion").asInt()).isEqualTo(2);
            assertThat(patch.path("sessionId").asString()).isEqualTo(sessionId);
            assertThat(patch.path("baseRevision").asInt()).isEqualTo(insertIndex - 149);
            assertThat(patch.path("revision").asInt()).isEqualTo(insertIndex - 148);
            List<JsonNode> currentOps = asList(patch.path("ops"));
            List<JsonNode> candleUpserts = opsOf(currentOps, "candle.upsert");
            assertThat(candleUpserts).hasSize(1);
            assertThat(candleUpserts.get(0).path("row").path("openTime").asString())
                    .isEqualTo(bar.getOpenTime().toString());
            assertThat(candleUpserts.get(0).path("row").path("state").asString()).isEqualTo("confirmed");
            // 每条声明序列恰一个 series.point.upsert（supertrend 3 条 + sma 1 条）
            List<JsonNode> pointUpserts = opsOf(currentOps, "series.point.upsert");
            assertThat(pointUpserts).hasSize(4);
            Map<String, Integer> bySeries = new LinkedHashMap<>();
            for (JsonNode op : pointUpserts) {
                bySeries.merge(op.path("seriesId").asString(), 1, Integer::sum);
                assertThat(op.path("row").path("t").asString()).isEqualTo(bar.getOpenTime().toString());
            }
            assertThat(bySeries).containsEntry("bull", 1).containsEntry("bear", 1)
                    .containsEntry("hl2", 1).containsEntry("sma", 1);
        }
        List<JsonNode> ops = asList(patch.path("ops"));
        // 选定事件 bar 的补丁带事件行：锚定时间 = 该 bar
        List<JsonNode> eventUpserts = opsOf(ops, "event.upsert");
        assertThat(eventUpserts).as("选定 bar（探针首个事件 bar）上必有形态事件").isNotEmpty();
        for (JsonNode op : eventUpserts) {
            assertThat(op.path("row").path("anchorTime").asString()).isEqualTo(bar.getOpenTime().toString());
        }

        // patch 上的事件行与全新会话在同一 bar 的事件完全一致（解析后 JSON 相等）
        JsonNode fresh = createSession(token, sessionJson(instrumentId, 300,
                seeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}"),
                indicatorStudy("ma", smaPublicId, "{\"n\":5}")));
        cleanups.add(() -> deleteSessionQuietly(token, fresh.path("sessionId").asString()));
        String barOpenTime = bar.getOpenTime().toString();
        List<JsonNode> freshEvents = new ArrayList<>();
        for (JsonNode event : fresh.path("studies").get(0).path("events")) {
            if (barOpenTime.equals(event.path("anchorTime").asString())) {
                freshEvents.add(event);
            }
        }
        List<JsonNode> patchEventRows = new ArrayList<>(opsOf(ops, "event.upsert"))
                .stream().map(op -> op.path("row")).toList();
        assertThat(patchEventRows).isEqualTo(freshEvents);

        // 重复通知（同一 openTime）：无帧、revision 不变
        int framesBeforeDup = socket.frames().size();
        chartIncrementService.onCandleChanged(instrumentId, "5m", bar.getOpenTime()).join();
        Thread.sleep(300);
        assertThat(socket.frames().size()).isEqualTo(framesBeforeDup);
        JsonNode snapshot = getSessionSnapshot(token, sessionId);
        assertThat(snapshot.path("revision").asInt()).isEqualTo(eventBarIndex - 148);
    }

    // ------------------------------------------------------------------
    // 场景 2：修订最后一根 / 更早一根 → SOURCE_REVISED 重算，快照与全新钉住会话相等
    @Test
    void revisedBar_resetsWithNewEpoch_andSnapshotEqualsFreshPinnedSession() throws Exception {
        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 150);
        cleanupInstrumentLater(instrumentId, seeded);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);

        JsonNode created = createSession(token, sessionJson(instrumentId, 300,
                seeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        String sessionId = created.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));
        String oldEpoch = created.path("epoch").asString();

        User owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        MockSocket socket = mockSocket(principalOf(owner));
        subscribe(socket, sessionId, oldEpoch, 1);

        // 修订最后一根（改收盘价与成交量）
        Candle last = seeded.get(149);
        last.setClose(new BigDecimal("777.5"));
        last.setVolume(new BigDecimal("12345.6"));
        candleRepository.save(last);
        chartIncrementService.onCandleChanged(instrumentId, "5m", last.getOpenTime()).join();

        socket.awaitFrames(2, 30_000);
        JsonNode reset = socket.framesOfType("chart.reset").get(0);
        assertThat(reset.path("reason").asString()).isEqualTo("SOURCE_REVISED");
        assertThat(reset.path("action").asString()).isEqualTo("snapshot");
        assertThat(reset.path("epoch").asString()).isNotEqualTo(oldEpoch);
        assertThat(socket.framesOfType("chart.patch")).isEmpty();

        JsonNode snapshot = getSessionSnapshot(token, sessionId);
        assertThat(snapshot.path("revision").asInt()).isEqualTo(2);
        assertThat(snapshot.path("epoch").asString()).isEqualTo(reset.path("epoch").asString());

        // 与同一 historyStart 的全新会话逐字段等价（candles 与 studies 深度相等）
        JsonNode fresh = createSession(token, sessionJson(instrumentId, 300,
                seeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        cleanups.add(() -> deleteSessionQuietly(token, fresh.path("sessionId").asString()));
        assertThatSnapshotStateEquals(snapshot, fresh);

        // 修订更早一根（bar 5）→ 同样的重算语义
        MockSocket socket2 = mockSocket(principalOf(owner));
        subscribe(socket2, sessionId, snapshot.path("epoch").asString(), 2);
        Candle older = seeded.get(5);
        older.setOpen(new BigDecimal("1.25"));
        candleRepository.save(older);
        chartIncrementService.onCandleChanged(instrumentId, "5m", older.getOpenTime()).join();
        socket2.awaitFrames(1, 30_000);
        JsonNode reset2 = socket2.framesOfType("chart.reset").get(0);
        assertThat(reset2.path("reason").asString()).isEqualTo("SOURCE_REVISED");
        JsonNode snapshot2 = getSessionSnapshot(token, sessionId);
        assertThat(snapshot2.path("revision").asInt()).isEqualTo(3);
        JsonNode fresh2 = createSession(token, sessionJson(instrumentId, 300,
                seeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        cleanups.add(() -> deleteSessionQuietly(token, fresh2.path("sessionId").asString()));
        assertThatSnapshotStateEquals(snapshot2, fresh2);
    }

    // ------------------------------------------------------------------
    // 场景 3：实时快照 + 应用 patches == 全新钉住会话（深度相等 + 事件不变式）
    @Test
    void liveSnapshotPlusPatches_equalsFreshPinnedSession() throws Exception {
        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 150);
        cleanupInstrumentLater(instrumentId, seeded);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        String smaPublicId = createSmaIndicator(token, 10);
        cleanups.add(() -> deleteIndicatorQuietly(token, smaPublicId));

        JsonNode created = createSession(token, sessionJson(instrumentId, 300,
                seeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}"),
                indicatorStudy("ma", smaPublicId, "{\"n\":5}")));
        String sessionId = created.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));

        User owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        MockSocket socket = mockSocket(principalOf(owner));
        subscribe(socket, sessionId, created.path("epoch").asString(), 1);

        // 初始快照 + 逐 bar 应用 patches
        var model = clientModel(getSessionSnapshot(token, sessionId));
        List<String> patchPayloads = new ArrayList<>();
        for (int i = 150; i < 153; i++) {
            Candle bar = makeCandle(instrumentId, i);
            candleRepository.save(bar);
            chartIncrementService.onCandleChanged(instrumentId, "5m", bar.getOpenTime()).join();
            JsonNode patch = lastPatchSince(socket, patchPayloads.size() + 1);
            patchPayloads.add(patch.toString());
            applyPatch(model, patch);
        }
        refreshPageFromCandles(model);
        assertEventInvariants(model);

        // 全新钉住会话（相同 studies / historyStart）
        JsonNode fresh = createSession(token, sessionJson(instrumentId, 300,
                seeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}"),
                indicatorStudy("ma", smaPublicId, "{\"n\":5}")));
        cleanups.add(() -> deleteSessionQuietly(token, fresh.path("sessionId").asString()));
        assertThat(model.path("candles")).isEqualTo(fresh.path("candles"));
        assertThat(model.path("studies")).isEqualTo(fresh.path("studies"));
        assertThat(model.path("asOf").asString()).isEqualTo(fresh.path("asOf").asString());
        assertThat(model.path("historyStart").asString()).isEqualTo(fresh.path("historyStart").asString());
        assertThat(model.path("page")).isEqualTo(fresh.path("page"));

        // 同一会话的服务端快照（revision=4）与全新会话全字段等价（剥离会话标识后）
        JsonNode live = getSessionSnapshot(token, sessionId);
        assertThat(live.path("revision").asInt()).isEqualTo(4);
        assertThatSnapshotStateEquals(live, fresh);
    }

    // ------------------------------------------------------------------
    // 场景 4：重连/补发/断连隔离
    @Test
    void reconnect_replaysBufferedPatches_andDisconnectStopsDelivery() throws Exception {
        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 150);
        cleanupInstrumentLater(instrumentId, seeded);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);

        JsonNode created = createSession(token, sessionJson(instrumentId, 300,
                seeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        String sessionId = created.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));

        User owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        MockSocket socketA = mockSocket(principalOf(owner));
        MockSocket socketB = mockSocket(principalOf(owner));
        subscribe(socketA, sessionId, created.path("epoch").asString(), 1);
        subscribe(socketB, sessionId, created.path("epoch").asString(), 1);

        // A 断连（经 handler 钩子摘除图表订阅）→ 插三根 bar → B 收三个 patch，A 无
        marketdataWsHandler.afterConnectionClosed(socketA.session(), CloseStatus.NORMAL);
        List<String> patchesToB = new ArrayList<>();
        for (int i = 150; i < 153; i++) {
            Candle bar = makeCandle(instrumentId, i);
            candleRepository.save(bar);
            chartIncrementService.onCandleChanged(instrumentId, "5m", bar.getOpenTime()).join();
            JsonNode patch = lastPatchSince(socketB, i - 149);
            patchesToB.add(patch.toString());
        }
        Thread.sleep(300);
        int aPatches = socketA.framesOfType("chart.patch").size();
        assertThat(aPatches).as("断连后 A 不再收到 patch").isZero();

        // 新订阅者 C 携断连前水位 afterRevision=1 → subscribed{1, 4} + 三帧字节一致补发
        MockSocket socketC = mockSocket(principalOf(owner));
        chartWsDispatcher.handle(socketC.session(), JSON.readTree(
                "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                        + "\",\"epoch\":\"" + created.path("epoch").asString()
                        + "\",\"afterRevision\":1}"));
        socketC.awaitFrames(4, 30_000);
        JsonNode subscribed = socketC.framesOfType("chart.subscribed").get(0);
        assertThat(subscribed.path("afterRevision").asInt()).isEqualTo(1);
        assertThat(subscribed.path("headRevision").asInt()).isEqualTo(4);
        List<JsonNode> replayed = socketC.framesOfType("chart.patch");
        assertThat(replayed).hasSize(3);
        for (int i = 0; i < 3; i++) {
            assertThat(socketC.frames().get(i + 1)).isEqualTo(patchesToB.get(i));
        }
    }

    // ------------------------------------------------------------------
    // 场景 5：越界/错误 epoch → REPLAY_EXPIRED；他人/历史会话/坏帧
    @Test
    void subscribeGuardRails_replayExpiredNotFoundHistoricalAndBadFrames() throws Exception {
        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 150);
        cleanupInstrumentLater(instrumentId, seeded);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);

        JsonNode created = createSession(token, sessionJson(instrumentId, 300,
                seeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        String sessionId = created.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));
        String epoch = created.path("epoch").asString();

        User owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();

        // afterRevision 超前于 head → REPLAY_EXPIRED / snapshot
        MockSocket stale = mockSocket(principalOf(owner));
        chartWsDispatcher.handle(stale.session(), JSON.readTree(
                "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                        + "\",\"epoch\":\"" + epoch + "\",\"afterRevision\":99}"));
        stale.awaitFrames(1, 5_000);
        assertThat(stale.framesOfType("chart.reset").get(0).path("reason").asString())
                .isEqualTo("REPLAY_EXPIRED");
        assertThat(stale.framesOfType("chart.subscribed")).isEmpty();

        // 错误 epoch → reset（返回当前 epoch 供重新拉快照再订阅）
        MockSocket wrongEpoch = mockSocket(principalOf(owner));
        chartWsDispatcher.handle(wrongEpoch.session(), JSON.readTree(
                "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                        + "\",\"epoch\":\"deadbeefdeadbeef\",\"afterRevision\":0}"));
        wrongEpoch.awaitFrames(1, 5_000);
        JsonNode epochReset = wrongEpoch.framesOfType("chart.reset").get(0);
        assertThat(epochReset.path("reason").asString()).isEqualTo("REPLAY_EXPIRED");
        assertThat(epochReset.path("epoch").asString()).isEqualTo(epoch);

        // 他人会话 → NOT_FOUND
        MockSocket foreign = mockSocket(principalOf(registerUser()));
        chartWsDispatcher.handle(foreign.session(), JSON.readTree(
                "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                        + "\",\"epoch\":\"" + epoch + "\",\"afterRevision\":0}"));
        foreign.awaitFrames(1, 5_000);
        assertThat(foreign.framesOfType("chart.error").get(0).path("code").asString()).isEqualTo("NOT_FOUND");

        // 历史会话（asOf）→ HISTORICAL_SESSION（asOf 取 bar 100 的收盘时刻，过去时刻）
        String asOf = seeded.get(100).getOpenTime().plusSeconds(300).toString();
        JsonNode historical = createSession(token, sessionJson(instrumentId, 300,
                seeded.get(0).getOpenTime().toString(), asOf,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        cleanups.add(() -> deleteSessionQuietly(token, historical.path("sessionId").asString()));
        assertThat(historical.path("streamable").asBoolean()).isFalse();
        MockSocket histSocket = mockSocket(principalOf(owner));
        chartWsDispatcher.handle(histSocket.session(), JSON.readTree(
                "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + historical.path("sessionId").asString()
                        + "\",\"epoch\":\"" + historical.path("epoch").asString()
                        + "\",\"afterRevision\":0}"));
        histSocket.awaitFrames(1, 5_000);
        assertThat(histSocket.framesOfType("chart.error").get(0).path("code").asString())
                .isEqualTo("HISTORICAL_SESSION");

        // 未知 type / 坏形状帧 → chart.error VALIDATION_ERROR，连接不关；缺 type 的垃圾走旧协议被忽略
        MockSocket bad = mockSocket(principalOf(owner));
        chartWsDispatcher.handle(bad.session(), JSON.readTree("{\"type\":\"chart.nonsense\"}"));
        chartWsDispatcher.handle(bad.session(), JSON.readTree(
                "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId + "\",\"afterRevision\":0}"));
        bad.awaitFrames(2, 5_000);
        List<JsonNode> errors = bad.framesOfType("chart.error");
        assertThat(errors).hasSize(2);
        assertThat(errors.get(0).path("code").asString()).isEqualTo("VALIDATION_ERROR");
        assertThat(errors.get(1).path("code").asString()).isEqualTo("VALIDATION_ERROR");
        // MarketdataWsHandler 上的畸形 JSON 与旧协议未知 action 不关连接、不发帧
        marketdataWsHandler.handleTextMessage(bad.session(),
                new org.springframework.web.socket.TextMessage("{malformed"));
        marketdataWsHandler.handleTextMessage(bad.session(),
                new org.springframework.web.socket.TextMessage("{\"action\":\"explode\"}"));
        Thread.sleep(200);
        assertThat(bad.frames().size()).isEqualTo(2);
        assertThat(bad.session().isOpen()).isTrue();
    }

    // ------------------------------------------------------------------
    // 场景 6：旧 action 协议共存（同一连接仍收 type:"candle"）
    @Test
    void legacyActionSubscribe_stillReceivesCandlePush() throws Exception {
        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 10);
        cleanupInstrumentLater(instrumentId, seeded);
        User owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        MockSocket socket = mockSocket(principalOf(owner));

        marketdataWsHandler.handleTextMessage(socket.session(),
                new org.springframework.web.socket.TextMessage(
                        "{\"action\":\"subscribe\",\"instrumentId\":\"" + instrumentId + "\",\"interval\":\"5m\"}"));

        Candle bar = seeded.get(9);
        candlePushService.publish(CandleResponse.from(bar));
        socket.awaitFrames(1, 5_000);
        JsonNode frame = JSON.readTree(socket.frames().get(0));
        assertThat(frame.path("type").asString()).isEqualTo("candle");
        assertThat(frame.path("payload").path("instrumentId").asString()).isEqualTo(instrumentId);
    }

    // ------------------------------------------------------------------
    // 场景 7：退订 → ack，且不再收 patch
    @Test
    void unsubscribe_acksAndStopsPatches() throws Exception {
        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 150);
        cleanupInstrumentLater(instrumentId, seeded);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);

        JsonNode created = createSession(token, sessionJson(instrumentId, 300,
                seeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        String sessionId = created.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));

        User owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        MockSocket socket = mockSocket(principalOf(owner));
        subscribe(socket, sessionId, created.path("epoch").asString(), 1);

        chartWsDispatcher.handle(socket.session(), JSON.readTree(
                "{\"type\":\"chart.unsubscribe\",\"sessionId\":\"" + sessionId + "\"}"));
        socket.awaitFrames(2, 5_000);
        JsonNode unsubscribed = socket.framesOfType("chart.unsubscribed").get(0);
        assertThat(unsubscribed.path("sessionId").asString()).isEqualTo(sessionId);

        Candle bar = makeCandle(instrumentId, 150);
        candleRepository.save(bar);
        chartIncrementService.onCandleChanged(instrumentId, "5m", bar.getOpenTime()).join();
        Thread.sleep(300);
        assertThat(socket.framesOfType("chart.patch")).isEmpty();
    }

    // ------------------------------------------------------------------
    // 场景 8：窗口滑出（limit == 种子数）→ candle.delete + 点/事件删除，快照恰 limit 根
    @Test
    void windowSlide_patchCarriesDeletes_snapshotKeepsLimitCandles() throws Exception {
        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 200);
        cleanupInstrumentLater(instrumentId, seeded);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        String smaPublicId = createSmaIndicator(token, 10);
        cleanups.add(() -> deleteIndicatorQuietly(token, smaPublicId));

        // limit 80：发布窗口 80 根（计算窗口 = min(200, 80+120) = 200，supertrend 预热后有输出与事件）
        JsonNode created = createSession(token, sessionJson(instrumentId, 80,
                null, null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}"),
                indicatorStudy("ma", smaPublicId, "{\"n\":5}")));
        String sessionId = created.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));
        assertThat(created.path("candles").size()).isEqualTo(80);
        String oldestPublished = created.path("candles").get(0).path("openTime").asString();

        User owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        MockSocket socket = mockSocket(principalOf(owner));
        subscribe(socket, sessionId, created.path("epoch").asString(), 1);

        Candle bar = makeCandle(instrumentId, 200);
        candleRepository.save(bar);
        chartIncrementService.onCandleChanged(instrumentId, "5m", bar.getOpenTime()).join();
        socket.awaitFrames(2, 30_000);
        JsonNode patch = socket.framesOfType("chart.patch").get(0);
        List<JsonNode> ops = asList(patch.path("ops"));

        assertThat(ops.get(0).path("op").asString()).isEqualTo("candle.delete");
        assertThat(ops.get(0).path("openTime").asString()).isEqualTo(oldestPublished);

        // 滑出 bar 上每条有序列点的序列都有 series.point.delete（sma 每发布 bar 一点）
        List<String> deletedSeries = new ArrayList<>();
        List<String> deletedEvents = new ArrayList<>();
        for (JsonNode op : ops) {
            if ("series.point.delete".equals(op.path("op").asString())) {
                assertThat(op.path("t").asString()).isEqualTo(oldestPublished);
                deletedSeries.add(op.path("seriesId").asString());
            }
            if ("event.delete".equals(op.path("op").asString())) {
                deletedEvents.add(op.path("id").asString());
            }
        }
        assertThat(deletedSeries).contains("sma");
        // 初始快照中锚定在滑出 bar 上的事件必须出现在 event.delete
        List<String> anchoredEventIds = new ArrayList<>();
        for (JsonNode event : created.path("studies").get(0).path("events")) {
            if (oldestPublished.equals(event.path("anchorTime").asString())) {
                anchoredEventIds.add(event.path("id").asString());
            }
        }
        assertThat(deletedEvents).containsExactlyInAnyOrderElementsOf(anchoredEventIds);

        // 快照恰好 limit 根且旧 bar 已滑出
        JsonNode snapshot = getSessionSnapshot(token, sessionId);
        assertThat(snapshot.path("candles").size()).isEqualTo(80);
        assertThat(snapshot.path("candles").get(0).path("openTime").asString()).isNotEqualTo(oldestPublished);
        assertThat(snapshot.path("revision").asInt()).isEqualTo(2);

        // 快照-after-patches == 初始快照 + patches（同一会话）
        var model = clientModel(created);
        applyPatch(model, patch);
        refreshPageFromCandles(model);
        assertThat(model.path("candles")).isEqualTo(snapshot.path("candles"));
        assertThat(model.path("studies")).isEqualTo(snapshot.path("studies"));
        assertThat(model.path("asOf").asString()).isEqualTo(snapshot.path("asOf").asString());
        assertThat(model.path("page")).isEqualTo(snapshot.path("page"));
    }

    // ------------------------------------------------------------------
    // 场景 9：DELETE 带订阅者 → chart.reset SESSION_CLOSED / session
    @Test
    void deleteSession_notifiesSubscribersWithSessionClosed() throws Exception {
        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 60);
        cleanupInstrumentLater(instrumentId, seeded);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);

        JsonNode created = createSession(token, sessionJson(instrumentId, 300,
                seeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        String sessionId = created.path("sessionId").asString();

        User owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        MockSocket socket = mockSocket(principalOf(owner));
        subscribe(socket, sessionId, created.path("epoch").asString(), 1);

        mockMvc.perform(delete("/api/v1/chart-studies/sessions/" + sessionId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        socket.awaitFrames(2, 5_000);
        JsonNode reset = socket.framesOfType("chart.reset").get(0);
        assertThat(reset.path("reason").asString()).isEqualTo("SESSION_CLOSED");
        assertThat(reset.path("action").asString()).isEqualTo("session");
    }

    // ------------------------------------------------------------------
    // helpers

    /**
     * 探针：在临时标的上以同一确定性生成器创建 pinned 会话，返回首个 ≥ afterIndex 的
     * supertrend 事件锚 bar 下标（临时标的与其数据随后整体清理）。用于确定「下一根有事件的
     * 新收盘 bar」，避免盲目扫描。
     */
    private int probeFirstEventBarAtOrAfter(int afterIndex) throws Exception {
        String probeInstrument = "BINANCE:SPOT:PROBE" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> probeSeeded = seedCryptoInstrumentAndCandles(probeInstrument, afterIndex + 60);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        JsonNode probe = createSession(token, sessionJson(probeInstrument, 300,
                probeSeeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        try {
            Instant base = Instant.parse(probeSeeded.get(0).getOpenTime().toString());
            int best = -1;
            for (JsonNode event : probe.path("studies").get(0).path("events")) {
                long index = java.time.Duration.between(base, Instant.parse(event.path("anchorTime").asString()))
                        .getSeconds() / 300;
                if (index >= afterIndex && (best == -1 || index < best)) {
                    best = (int) index;
                }
            }
            assertThat(best).as("探针标的中 ≥%d 处必有形态事件", afterIndex).isNotEqualTo(-1);
            return best;
        } finally {
            deleteSessionQuietly(token, probe.path("sessionId").asString());
            cleanupInstrument(probeInstrument, probeSeeded);
        }
    }

    private void subscribe(MockSocket socket, String sessionId, String epoch, long afterRevision) {
        chartWsDispatcher.handle(socket.session(), JSON.readTree(
                "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                        + "\",\"epoch\":\"" + epoch + "\",\"afterRevision\":" + afterRevision + "}"));
        socket.awaitFrames(1, 5_000);
        JsonNode subscribed = socket.framesOfType("chart.subscribed").get(0);
        assertThat(subscribed.path("sessionId").asString()).isEqualTo(sessionId);
        assertThat(subscribed.path("headRevision").asLong()).isGreaterThanOrEqualTo(afterRevision);
    }

    private static JsonNode lastPatchSince(MockSocket socket, int patchIndex) {
        List<JsonNode> patches = socket.framesOfType("chart.patch");
        assertThat(patches.size()).isGreaterThanOrEqualTo(patchIndex);
        return patches.get(patchIndex - 1);
    }

    private static List<JsonNode> asList(JsonNode array) {
        List<JsonNode> out = new ArrayList<>();
        array.forEach(out::add);
        return out;
    }

    private static List<JsonNode> opsOf(List<JsonNode> ops, String opName) {
        return ops.stream().filter(op -> opName.equals(op.path("op").asString("")))
                .map(op -> op)
                .toList();
    }

    /** 快照等价（剥离 sessionId/epoch/revision/snapshotToken 后整对象相等）。 */
    private static void assertThatSnapshotStateEquals(JsonNode live, JsonNode fresh) {
        for (String field : List.of("schemaVersion", "instrumentId", "interval", "mode", "streamable",
                "historyStart", "asOf", "dataAsOf", "calendar", "page", "candles", "studies")) {
            assertThat(live.path(field))
                    .as("field %s", field)
                    .isEqualTo(fresh.path(field));
        }
    }

    private String compileReferenceArtifact(String token) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(compileBody("strategy", REFERENCE_SOURCE)))
                .andExpect(status().is2xxSuccessful())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("artifactId").asString();
    }

    private static String compileBody(String studyKind, String sourceText) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("studyKind", studyKind);
        body.put("language", "python");
        body.put("sourceText", sourceText);
        return JSON.writeValueAsString(body);
    }

    private JsonNode createSession(String token, String body) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isCreated())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString());
    }

    private JsonNode getSessionSnapshot(String token, String sessionId) throws Exception {
        MvcResult result = mockMvc.perform(get("/api/v1/chart-studies/sessions/" + sessionId + "/snapshot")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString());
    }

    private void deleteSessionQuietly(String token, String sessionId) {
        if (sessionId == null || sessionId.isBlank()) {
            return;
        }
        try {
            mockMvc.perform(delete("/api/v1/chart-studies/sessions/" + sessionId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().is(204));
        } catch (Exception ignored) {
            // 清理尽力而为
        }
    }

    private String createSmaIndicator(String token, int warmup) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/custom-indicators")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"name\":\"SMA\",\"sourceText\":"
                                + jsonString(String.format(SMA_SOURCE_TMPL, warmup)) + "}"))
                .andExpect(status().isCreated())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("publicId").asString();
    }

    private void deleteIndicatorQuietly(String token, String publicId) {
        if (publicId == null || publicId.isBlank()) {
            return;
        }
        try {
            mockMvc.perform(delete("/api/v1/custom-indicators/" + publicId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isNoContent());
        } catch (Exception ignored) {
            // 清理尽力而为
        }
    }

    private User registerUser() throws Exception {
        String email = "ci-" + UUID.randomUUID().toString().substring(0, 8) + "@test.local";
        mockMvc.perform(post("/api/v1/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"secret123\"}"))
                .andExpect(status().isCreated());
        return userRepository.findByEmailIgnoreCase(email).orElseThrow();
    }

    private String loginAccessToken() throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + SEED_EMAIL + "\",\"password\":\"" + SEED_PASSWORD + "\"}"))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("accessToken").asString();
    }

    private static String jsonString(String raw) {
        StringBuilder sb = new StringBuilder("\"");
        for (char c : raw.toCharArray()) {
            switch (c) {
                case '"' -> sb.append("\\\"");
                case '\\' -> sb.append("\\\\");
                case '\n' -> sb.append("\\n");
                case '\r' -> sb.append("\\r");
                case '\t' -> sb.append("\\t");
                default -> {
                    if (c < 0x20) {
                        sb.append(String.format("\\u%04x", (int) c));
                    } else {
                        sb.append(c);
                    }
                }
            }
        }
        return sb.append('"').toString();
    }
}
