package com.tradepulse.chart;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;

import org.mockito.Mockito;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.WebSocketMessage;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.ws.MarketdataWsAttributes;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.ObjectNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 收盘增量 / WS 图表协议测试的公共支撑：与 ChartStudiesApiTest 同构的确定性 OHLC 生成器、
 * 种子数据装配、mock WS 会话（帧收集）与 patch 应用器（快照 + patches → 客户端态）。
 */
public abstract class ChartWsTestSupport {

    protected static final JsonMapper JSON = tools.jackson.databind.json.JsonMapper.builder().build();
    protected static final long GENERATOR_SEED = 20261127L;
    protected static final Instant GENERATOR_BASE = Instant.parse("2026-11-25T00:00:00Z");

    /** 超级趋势参考策略原文（与 ChartStudiesApiTest 相同仓根候选序读取）。 */
    protected static final String REFERENCE_SOURCE = loadReferenceSource();

    protected static final String SMA_SOURCE_TMPL =
            "META = {\n"
                    + "    \"overlay\": False,\n"
                    + "    \"warmup\": %d,\n"
                    + "    \"params\": [{\"key\": \"n\", \"type\": \"int\", \"default\": 5, \"min\": 2, \"max\": 50}],\n"
                    + "    \"series\": [{\"key\": \"sma\", \"type\": \"line\", \"color\": \"#f0b90b\"}],\n"
                    + "}\n"
                    + "\n"
                    + "def compute(ctx):\n"
                    + "    bars = ctx[\"bars\"]\n"
                    + "    n = int(ctx[\"params\"][\"n\"])\n"
                    + "    out = []\n"
                    + "    for i in range(len(bars)):\n"
                    + "        if i + 1 < n:\n"
                    + "            continue\n"
                    + "        window = [float(b[\"close\"]) for b in bars[i + 1 - n : i + 1]]\n"
                    + "        out.append({\"openTime\": bars[i][\"openTime\"], \"values\": {\"sma\": sum(window) / n}})\n"
                    + "    return out\n";

    @Autowired
    protected InstrumentRepository instrumentRepository;

    @Autowired
    protected CandleRepository candleRepository;

    @Autowired
    protected UserRepository userRepository;

    // ------------------------------------------------------------------
    // 种子数据

    /** CRYPTO 标的 + 5 分钟 K 线（与 ChartStudiesApiTest.seedCryptoInstrumentAndCandles 同口径）。 */
    protected List<Candle> seedCryptoInstrumentAndCandles(String instrumentId, int count) {
        Instant now = Instant.parse("2026-11-20T00:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CRYPTO,
                        "BINANCE",
                        instrumentId.substring(instrumentId.lastIndexOf(':') + 1),
                        "Chart Studies Test",
                        "BTC",
                        "USDT",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));
        List<Candle> candles = new ArrayList<>(count);
        for (int i = 0; i < count; i++) {
            candles.add(makeCandle(instrumentId, i));
        }
        return candleRepository.saveAll(candles);
    }

    /** 第 i 根 5 分钟 K 线（确定性生成器；续写第 count..N 根与 seedCryptoInstrumentAndCandles 无缝衔接）。 */
    protected Candle makeCandle(String instrumentId, int index) {
        double[] row = generateOhlc(index + 1, GENERATOR_SEED).get(index);
        Instant openTime = GENERATOR_BASE.plusSeconds(index * 300L);
        Instant now = Instant.parse("2026-11-20T00:00:00Z");
        return new Candle(
                instrumentId,
                "BINANCE",
                "5m",
                openTime,
                BigDecimal.valueOf(row[0]),
                BigDecimal.valueOf(row[1]),
                BigDecimal.valueOf(row[2]),
                BigDecimal.valueOf(row[3]),
                BigDecimal.valueOf(row[4]),
                "TEST",
                openTime.plusSeconds(300),
                now);
    }

    protected void cleanupInstrument(String instrumentId, List<Candle> seeded) {
        candleRepository.deleteAllInBatch(seeded);
        instrumentRepository.findByInstrumentId(instrumentId).ifPresent(instrumentRepository::delete);
    }

    /**
     * 与 runtime/python/tests/chart_testkit.py generate_dataset 同构的确定性 OHLC 生成器
     * （java.util.Random 驱动，逐分支等价移植；ChartStudiesApiTest 同款）。
     */
    protected static List<double[]> generateOhlc(int count, long seed) {
        Random rng = new Random(seed);
        double price = 100.0;
        String phase = "rise";
        int left = 18 + rng.nextInt(7);
        double drift = 0.16 + rng.nextDouble() * 0.10;
        double crashStep = 1.35 + rng.nextDouble() * 0.20;
        double[] transitionHighs = new double[6];
        double[] transitionLows = new double[6];
        List<double[]> rows = new ArrayList<>(count);
        while (rows.size() < count) {
            double baseVolume = 900.0 + rng.nextDouble() * 600.0 - 250.0;
            double open = price;
            double close;
            double high;
            double low;
            double volume;
            switch (phase) {
                case "rise" -> {
                    close = open + drift + (rng.nextDouble() * 0.44 - 0.22);
                    high = Math.max(open, close) + (rng.nextDouble() * 0.27 + 0.08);
                    low = Math.min(open, close) - (rng.nextDouble() * 0.20 + 0.05);
                    volume = baseVolume * (rng.nextDouble() < 0.3 ? 1.0 + rng.nextDouble() * 1.2 : 1.0);
                    price = close;
                    left--;
                    if (left <= 0) {
                        double spikeHigh = price + (rng.nextDouble() * 0.8 + 2.6);
                        high = spikeHigh;
                        low = open - (rng.nextDouble() * 0.2 + 0.1);
                        close = open - (rng.nextDouble() * 0.25 + 0.25);
                        price = close;
                        volume = baseVolume * (4.0 + rng.nextDouble() * 2.0);
                        for (int j = 0; j < 6; j++) {
                            transitionHighs[j] = spikeHigh - (0.35 + rng.nextDouble() * 0.25) * (j + 1);
                        }
                        phase = "crash";
                        left = 6;
                    }
                }
                case "crash" -> {
                    close = open - crashStep + (rng.nextDouble() * 0.36 - 0.18);
                    high =
                            left > 1
                                    ? transitionHighs[6 - left]
                                    : Math.max(open, close) + (rng.nextDouble() * 0.15 + 0.05);
                    high = Math.max(high, close + 0.02);
                    low = Math.min(open, close) - (rng.nextDouble() * 0.2 + 0.1);
                    volume = baseVolume * (1.6 + rng.nextDouble() * 1.4);
                    price = close;
                    left--;
                    if (left <= 0) {
                        phase = "fall";
                        left = 16 + rng.nextInt(7);
                        drift = 0.16 + rng.nextDouble() * 0.10;
                    }
                }
                case "fall" -> {
                    close = open - drift - (rng.nextDouble() * 0.4 - 0.2);
                    high = Math.max(open, close) + (rng.nextDouble() * 0.2 + 0.05);
                    low = Math.min(open, close) - (rng.nextDouble() * 0.22 + 0.08);
                    volume = baseVolume * (rng.nextDouble() < 0.3 ? 1.0 + rng.nextDouble() * 1.2 : 1.0);
                    price = close;
                    left--;
                    if (left <= 0) {
                        double spikeLow = price - (rng.nextDouble() * 0.8 + 2.6);
                        low = spikeLow;
                        high = open + (rng.nextDouble() * 0.2 + 0.1);
                        close = open + (rng.nextDouble() * 0.25 + 0.25);
                        price = close;
                        volume = baseVolume * (4.5 + rng.nextDouble() * 2.0);
                        for (int j = 0; j < 6; j++) {
                            transitionLows[j] = spikeLow + (0.35 + rng.nextDouble() * 0.25) * (j + 1);
                        }
                        phase = "rally";
                        left = 6;
                    }
                }
                case "rally" -> {
                    close = open + crashStep - (rng.nextDouble() * 0.36 - 0.18);
                    low =
                            left > 1
                                    ? transitionLows[6 - left]
                                    : Math.min(open, close) - (rng.nextDouble() * 0.15 + 0.05);
                    low = Math.min(low, close - 0.02);
                    high = Math.max(open, close) + (rng.nextDouble() * 0.2 + 0.1);
                    volume = baseVolume * (1.6 + rng.nextDouble() * 1.4);
                    price = close;
                    left--;
                    if (left <= 0) {
                        phase = "rise";
                        left = 16 + rng.nextInt(7);
                        drift = 0.16 + rng.nextDouble() * 0.10;
                    }
                }
                default -> throw new IllegalStateException(phase);
            }
            rows.add(new double[] {open, high, low, close, volume});
        }
        return rows;
    }

    private static String loadReferenceSource() {
        java.nio.file.Path[] candidates =
                new java.nio.file.Path[] {
                    java.nio.file.Path.of("runtime", "python", "tradepulse_runtime", "chart_scripts",
                            "supertrend_special_patterns.py"),
                    java.nio.file.Path.of("..", "runtime", "python", "tradepulse_runtime", "chart_scripts",
                            "supertrend_special_patterns.py"),
                    java.nio.file.Path.of("..", "..", "runtime", "python", "tradepulse_runtime", "chart_scripts",
                            "supertrend_special_patterns.py")
                };
        for (java.nio.file.Path candidate : candidates) {
            if (java.nio.file.Files.exists(candidate)) {
                try {
                    return java.nio.file.Files.readString(candidate, java.nio.charset.StandardCharsets.UTF_8);
                } catch (Exception ex) {
                    throw new IllegalStateException("failed to read reference chart script", ex);
                }
            }
        }
        throw new IllegalStateException("reference chart script not found");
    }

    // ------------------------------------------------------------------
    // 会话请求装配

    protected static Map<String, Object> baseSession(
            String instrumentId, Integer limit, String historyStart, String asOf,
            Map<String, Object>... studies) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("instrumentId", instrumentId);
        body.put("interval", "5m");
        body.put("mode", "confirmed");
        body.put("limit", limit);
        body.put("rendererCapabilities", List.of("line", "segments", "fillBetween", "marker", "histogram"));
        if (historyStart != null) {
            body.put("historyStart", historyStart);
        }
        if (asOf != null) {
            body.put("asOf", asOf);
        }
        body.put("studies", List.of(studies));
        return body;
    }

    protected static String sessionJson(
            String instrumentId, Integer limit, String historyStart, String asOf,
            Map<String, Object>... studies) {
        return JSON.writeValueAsString(baseSession(instrumentId, limit, historyStart, asOf, studies));
    }

    protected static Map<String, Object> artifactStudy(String instanceId, String artifactId, String paramsJson) {
        Map<String, Object> study = new LinkedHashMap<>();
        study.put("instanceId", instanceId);
        Map<String, Object> ref = new LinkedHashMap<>();
        ref.put("kind", "artifact");
        ref.put("artifactId", artifactId);
        study.put("sourceRef", ref);
        study.put("params", JSON.readValue(paramsJson, Map.class));
        study.put("paneId", "main");
        return study;
    }

    protected static Map<String, Object> indicatorStudy(String instanceId, String publicId, String paramsJson) {
        Map<String, Object> study = new LinkedHashMap<>();
        study.put("instanceId", instanceId);
        Map<String, Object> ref = new LinkedHashMap<>();
        ref.put("kind", "indicator");
        ref.put("publicId", publicId);
        study.put("sourceRef", ref);
        study.put("params", JSON.readValue(paramsJson, Map.class));
        study.put("paneId", "main");
        return study;
    }

    // ------------------------------------------------------------------
    // Mock WS 会话（帧收集）

    /** mock WS 会话 + 其收帧缓冲。 */
    protected record MockSocket(WebSocketSession session, List<String> frames) {

        /** 等待收满 count 帧（轮询，超时抛断言失败）。 */
        public List<String> awaitFrames(int count, long timeoutMillis) {
            long deadline = System.currentTimeMillis() + timeoutMillis;
            while (System.currentTimeMillis() < deadline) {
                if (frames.size() >= count) {
                    return frames;
                }
                try {
                    Thread.sleep(20);
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    break;
                }
            }
            throw new AssertionError("expected " + count + " frames but got " + frames.size()
                    + ": " + frames);
        }

        public List<JsonNode> framesOfType(String type) {
            List<JsonNode> out = new ArrayList<>();
            for (String frame : frames) {
                JsonNode node = JSON.readTree(frame);
                if (type.equals(node.path("type").asString(""))) {
                    out.add(node);
                }
            }
            return out;
        }
    }

    protected MockSocket mockSocket(AuthUserPrincipal principal) throws java.io.IOException {
        List<String> frames = new CopyOnWriteArrayList<>();
        WebSocketSession ws = Mockito.mock(WebSocketSession.class);
        Map<String, Object> attributes = new HashMap<>();
        if (principal != null) {
            attributes.put(MarketdataWsAttributes.PRINCIPAL, principal);
        }
        Mockito.when(ws.getId()).thenReturn("mock-ws-" + UUID.randomUUID());
        Mockito.when(ws.isOpen()).thenReturn(true);
        Mockito.when(ws.getAttributes()).thenReturn(attributes);
        Mockito.doAnswer(invocation -> {
            Object message = invocation.getArgument(0);
            if (message instanceof TextMessage textMessage) {
                frames.add(textMessage.getPayload());
            }
            return null;
        }).when(ws).sendMessage(Mockito.any(WebSocketMessage.class));
        return new MockSocket(ws, frames);
    }

    /** 由实体用户构造 mock 连接用的 principal（与握手拦截器写入的属性一致）。 */
    protected AuthUserPrincipal principalOf(User user) {
        return new AuthUserPrincipal(user.getPublicId(), user.getId(), user.getRole(), user.getTokenVersion());
    }

    // ------------------------------------------------------------------
    // 客户端侧 patch 应用（快照 + patches → 客户端态，用于「实时 == 全新」等价断言）

    /** 深拷贝快照的客户端可见部分（historyStart / asOf / page / candles / studies）。 */
    protected static ObjectNode clientModel(JsonNode snapshot) {
        ObjectNode model = JSON.createObjectNode();
        model.set("historyStart", snapshot.get("historyStart"));
        model.set("asOf", snapshot.get("asOf"));
        model.set("page", snapshot.get("page").deepCopy());
        model.set("candles", snapshot.get("candles").deepCopy());
        model.set("studies", snapshot.get("studies").deepCopy());
        return model;
    }

    /**
     * 滑出后 page.beforeExclusive 会在服务端前移；patch 不携带 page，应用后按首根 candle 刷新。
     * {@code hasMore} 是服务端按行情算的提示（发布窗口之前是否还有 bar），客户端模型不得改写它。
     */
    protected static void refreshPageFromCandles(ObjectNode model) {
        JsonNode candles = model.path("candles");
        ObjectNode page = (ObjectNode) model.path("page");
        page.put("beforeExclusive", candles.isEmpty() ? null : candles.get(0).path("openTime").asString(null));
    }

    /** 按 chart.patch 语义应用 ops：candle/point/event 的 upsert 按 (openTime|t|id) 幂等替换。 */
    protected static void applyPatch(ObjectNode model, JsonNode patch) {
        String asOf = patch.path("asOf").asString(null);
        if (asOf != null) {
            model.put("asOf", asOf);
        }
        for (JsonNode op : patch.path("ops")) {
            String kind = op.path("op").asString("");
            switch (kind) {
                case "candle.upsert" -> upsertByTime(model.withArray("candles"), op.path("row"), "openTime");
                case "candle.delete" -> deleteByTime(model.withArray("candles"), op.path("openTime").asString(), "openTime");
                case "series.point.upsert" -> {
                    ArrayNode points = pointsArray(model, op.path("instanceId").asString(), op.path("seriesId").asString());
                    upsertByTime(points, op.path("row"), "t");
                }
                case "series.point.delete" -> {
                    ArrayNode points = pointsArray(model, op.path("instanceId").asString(), op.path("seriesId").asString());
                    deleteByTime(points, op.path("t").asString(), "t");
                }
                case "event.upsert" -> {
                    ArrayNode events = eventsArray(model, op.path("instanceId").asString());
                    upsertById(events, op.path("row"));
                }
                case "event.delete" -> {
                    ArrayNode events = eventsArray(model, op.path("instanceId").asString());
                    String id = op.path("id").asString();
                    for (int i = events.size() - 1; i >= 0; i--) {
                        if (id.equals(events.get(i).path("id").asString(""))) {
                            events.remove(i);
                        }
                    }
                }
                case "object.upsert" -> {
                    ArrayNode objects = objectsArray(model, op.path("instanceId").asString());
                    JsonNode row = op.path("row");
                    if ("deleted".equals(row.path("status").asString(""))) {
                        String id = row.path("id").asString();
                        for (int i = objects.size() - 1; i >= 0; i--) {
                            if (id.equals(objects.get(i).path("id").asString(""))) {
                                objects.remove(i);
                            }
                        }
                    } else {
                        upsertById(objects, row);
                    }
                }
                case "object.delete" -> {
                    ArrayNode objects = objectsArray(model, op.path("instanceId").asString());
                    String id = op.path("id").asString();
                    for (int i = objects.size() - 1; i >= 0; i--) {
                        if (id.equals(objects.get(i).path("id").asString(""))) {
                            objects.remove(i);
                        }
                    }
                }
                case "study.status" -> {
                    String instanceId = op.path("instanceId").asString();
                    String status = op.path("status").asString();
                    boolean found = false;
                    for (JsonNode study : model.withArray("studies")) {
                        if (instanceId.equals(study.path("instanceId").asString())) {
                            ((ObjectNode) study).put("status", status);
                            found = true;
                            break;
                        }
                    }
                    if (!found) {
                        throw new AssertionError("study not found: " + instanceId);
                    }
                }
                default -> throw new AssertionError("unexpected op: " + kind);
            }
        }
    }

    private static ArrayNode pointsArray(ObjectNode model, String instanceId, String seriesId) {
        for (JsonNode study : model.withArray("studies")) {
            if (!instanceId.equals(study.path("instanceId").asString())) {
                continue;
            }
            for (JsonNode series : study.path("series")) {
                if (seriesId.equals(series.path("id").asString())) {
                    return (ArrayNode) series.withArray("points");
                }
            }
        }
        throw new AssertionError("series not found: " + instanceId + "/" + seriesId);
    }

    private static ArrayNode objectsArray(ObjectNode model, String instanceId) {
        for (JsonNode study : model.withArray("studies")) {
            if (instanceId.equals(study.path("instanceId").asString())) {
                return (ArrayNode) study.withArray("objects");
            }
        }
        throw new AssertionError("study not found: " + instanceId);
    }

    private static ArrayNode eventsArray(ObjectNode model, String instanceId) {
        for (JsonNode study : model.withArray("studies")) {
            if (instanceId.equals(study.path("instanceId").asString())) {
                return (ArrayNode) study.withArray("events");
            }
        }
        throw new AssertionError("study not found: " + instanceId);
    }

    private static void upsertByTime(ArrayNode array, JsonNode row, String timeField) {
        String t = row.path(timeField).asString();
        for (int i = 0; i < array.size(); i++) {
            if (t.equals(array.get(i).path(timeField).asString())) {
                array.set(i, row.deepCopy());
                return;
            }
        }
        array.add(row.deepCopy());
    }

    private static void deleteByTime(ArrayNode array, String t, String timeField) {
        for (int i = array.size() - 1; i >= 0; i--) {
            if (t.equals(array.get(i).path(timeField).asString(""))) {
                array.remove(i);
            }
        }
    }

    private static void upsertById(ArrayNode array, JsonNode row) {
        String id = row.path("id").asString();
        for (int i = 0; i < array.size(); i++) {
            if (id.equals(array.get(i).path("id").asString())) {
                array.set(i, row.deepCopy());
                return;
            }
        }
        array.add(row.deepCopy());
    }

    /** 事件不变式：id 唯一，同一 anchorTime 的 order 为 0..n-1 连续递增。 */
    protected static void assertEventInvariants(JsonNode model) {
        Set<String> ids = new HashSet<>();
        Map<String, List<Integer>> ordersByAnchor = new LinkedHashMap<>();
        for (JsonNode study : model.path("studies")) {
            for (JsonNode event : study.path("events")) {
                org.assertj.core.api.Assertions.assertThat(ids.add(event.path("id").asString())).isTrue();
                ordersByAnchor
                        .computeIfAbsent(event.path("anchorTime").asString(), k -> new ArrayList<>())
                        .add(event.path("order").asInt());
            }
        }
        for (List<Integer> orders : ordersByAnchor.values()) {
            orders.sort(Integer::compareTo);
            for (int i = 0; i < orders.size(); i++) {
                org.assertj.core.api.Assertions.assertThat(orders.get(i)).isEqualTo(i);
            }
        }
    }

    /** 快照对象计数（供断言文案）。 */
    protected static int count(JsonNode node) {
        return node == null || node.isNull() ? 0 : node.size();
    }
}
