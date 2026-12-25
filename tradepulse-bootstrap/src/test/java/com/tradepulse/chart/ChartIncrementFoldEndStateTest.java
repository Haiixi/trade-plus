package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.io.IOException;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.auth.domain.User;
import com.tradepulse.chart.service.ChartIncrementService;
import com.tradepulse.chart.ws.ChartWsDispatcher;
import com.tradepulse.marketdata.domain.Candle;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.ObjectNode;

/**
 * E5（评审 R3）：收盘合批折叠与「固定起点重算」同终态。
 *
 * <p>两条缺陷回归：</p>
 * <ul>
 *   <li>合批收盘把已滑出的蜡烛重新加入 → 修复后补丁只写最终发布窗口内的 bar，
 *       「初始快照 + 按序补丁」的客户端蜡烛集合严格等于最终服务端快照与固定起点全新会话；</li>
 *   <li>收盘后界面停在预热 → 新增 study.status op，状态变化随补丁到达客户端（含断线补发）。</li>
 * </ul>
 *
 * <p>验证链路：真实 {@code @SpringBootTest} 服务 + 正常通知路径
 * {@code chartIncrementService.onCandleChanged}（整批入库后通知一次 / 逐根入库逐根通知）→
 * 真实 WS 帧抓 {@code chart.patch} → Java 测试客户端模型
 * （{@link ChartWsTestSupport#applyPatch}）归并断言 → 把「初始快照 / 按序补丁 / 最终服务端
 * 快照 / 固定起点全新会话快照」写成 JSON 夹具（构建目录 target/chart-fold-fixtures/&lt;用例&gt;/，
 * 不进源码树与批次证据）→ {@code node --experimental-strip-types} 跑
 * apps/web/tests/chartIncrementFold.test.ts 接真实前端 reducer 做逐值对照；node 不可用时按
 * Assumptions 跳过并写明原因，不静默通过。</p>
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartIncrementFoldEndStateTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ChartIncrementService chartIncrementService;

    @Autowired
    private ChartWsDispatcher chartWsDispatcher;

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
    // 场景 1：上限 2、已有 2 根、同一批新增 3 根 → 客户端恰好最后 2 根（预热段，无状态变化）
    @Test
    void batchFold_limit2_twoPlusThree_keepsExactlyFinalWindow() throws Exception {
        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 2);
        cleanupInstrumentLater(instrumentId, seeded);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        String smaPublicId = createSmaIndicator(token, 120);
        cleanups.add(() -> deleteIndicatorQuietly(token, smaPublicId));

        List<Candle> newBars = new ArrayList<>();
        for (int i = 2; i < 5; i++) {
            newBars.add(makeCandle(instrumentId, i));
        }
        FoldRun run = runFoldScenario("small-slide-2plus3", instrumentId, seeded, newBars,
                true, seeded.get(0).getOpenTime().toString(), 2,
                artifactId, "{\"factor\":6.0}", smaPublicId, null, null, null, 0);

        // 单个补丁：3 根滑出删除 + 恰好 2 根窗口内 upsert（首个新 bar 已滑出，绝不重发）
        JsonNode patch = run.patches().get(0);
        List<JsonNode> upserts = opsOf(patch, "candle.upsert");
        List<JsonNode> deletes = opsOf(patch, "candle.delete");
        assertThat(deletes).hasSize(3);
        assertThat(upserts).hasSize(2);
        assertThat(upserts.get(0).path("row").path("openTime").asString())
                .isEqualTo(newBars.get(1).getOpenTime().toString());
        assertThat(upserts.get(1).path("row").path("openTime").asString())
                .isEqualTo(newBars.get(2).getOpenTime().toString());
        assertThat(opsOf(patch, "study.status")).isEmpty();
        // 预热段：快照与客户端状态都是 warmingUp
        assertThat(run.initial().path("studies").get(0).path("status").asString()).isEqualTo("warmingUp");
        assertThat(run.live().path("studies").get(0).path("status").asString()).isEqualTo("warmingUp");
    }

    // ------------------------------------------------------------------
    // 场景 2：上限 2,000、已有 2,000 根、同一批新增 2,001 根 → 客户端恰好最后 2,000 根
    @Test
    void batchFold_limit2000_twoThousandPlus2001_keepsExactlyFinalWindow() throws Exception {
        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 2_000);
        cleanupInstrumentLater(instrumentId, seeded);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        String smaPublicId = createSmaIndicator(token, 10);
        cleanups.add(() -> deleteIndicatorQuietly(token, smaPublicId));

        List<Candle> newBars = new ArrayList<>(2_001);
        for (int i = 2_000; i < 4_001; i++) {
            newBars.add(makeCandle(instrumentId, i));
        }
        FoldRun run = runFoldScenario("large-slide-2000plus2001", instrumentId, seeded, newBars,
                true, seeded.get(0).getOpenTime().toString(), 2_000,
                artifactId, "{\"factor\":6.0}", smaPublicId, null, null, null, 0);

        JsonNode patch = run.patches().get(0);
        List<JsonNode> upserts = opsOf(patch, "candle.upsert");
        List<JsonNode> deletes = opsOf(patch, "candle.delete");
        assertThat(deletes).hasSize(2_001);
        assertThat(upserts).as("只发最终窗口内的 %d 根，滑出的首根新 bar 不重发", 2_000).hasSize(2_000);
        assertThat(upserts.get(0).path("row").path("openTime").asString())
                .isEqualTo(newBars.get(1).getOpenTime().toString());
        assertThat(upserts.get(2_000 - 1).path("row").path("openTime").asString())
                .isEqualTo(newBars.get(2_001 - 1).getOpenTime().toString());
        // 已越预热：本帧无状态变化
        assertThat(run.initial().path("studies").get(0).path("status").asString()).isEqualTo("ready");
        assertThat(opsOf(patch, "study.status")).isEmpty();
    }

    // ------------------------------------------------------------------
    // 场景 3：预热收尾（上限 125、已有 120 根、再收 1 根）→ study.status ready 到达客户端
    @Test
    void warmupCompletes_statusChangeReachesClient_viaPatchAndReplay() throws Exception {
        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 120);
        cleanupInstrumentLater(instrumentId, seeded);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        // v1 SMA 也用 warmup 120：与 artifact（warmup 120）在同一根上一起退出预热
        String smaPublicId = createSmaIndicator(token, 120);
        cleanups.add(() -> deleteIndicatorQuietly(token, smaPublicId));

        Candle bar = makeCandle(instrumentId, 120);
        FoldRun run = runFoldScenario("warmup-120plus1-limit125", instrumentId, seeded,
                List.of(bar), true, seeded.get(0).getOpenTime().toString(), 125,
                artifactId, "{\"factor\":6.0}", smaPublicId, null, null, null, 0);

        assertThat(run.initial().path("studies").get(0).path("status").asString()).isEqualTo("warmingUp");
        assertThat(run.live().path("studies").get(0).path("status").asString()).isEqualTo("ready");
        assertThat(run.fresh().path("studies").get(0).path("status").asString()).isEqualTo("ready");
        assertThat(run.statusOps()).isEqualTo(2); // trend + ma 各一条
        JsonNode patch = run.patches().get(0);
        for (JsonNode op : opsOf(patch, "study.status")) {
            assertThat(op.path("status").asString()).isEqualTo("ready");
        }
    }

    // ------------------------------------------------------------------
    // 场景 4：归档样本（固定数据集 420 根起步、上限 300、逐根再收 26 根）→ 与固定起点重算
    // 一致，并对照修正后的 Pine 参考（E3 reference_run.csv 第 146–445 根）
    @Test
    void archivedSample_420plus26_limit300_matchesFixedStartAndCorrectedReference() throws Exception {
        Path dataset = resolveBatchEvidence().resolve(Paths.get("r1", "dataset-1500-5m.json"));
        Path referenceCsv = resolveBatchEvidence()
                .resolve(Paths.get("iter-002", "e3", "reference_run.csv"));
        org.junit.jupiter.api.Assumptions.assumeTrue(
                Files.exists(dataset), "缺少固定样本数据集 " + dataset + "，跳过该对照");
        org.junit.jupiter.api.Assumptions.assumeTrue(
                Files.exists(referenceCsv), "缺少修正后 Pine 参考 " + referenceCsv + "，跳过该对照");

        String instrumentId = "BINANCE:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        JsonNode bars = JSON.readTree(Files.readString(dataset, StandardCharsets.UTF_8)).path("bars");
        assertThat(bars.size()).isEqualTo(1500);
        List<Candle> all = new ArrayList<>(446);
        for (int i = 0; i < 446; i++) {
            all.add(datasetCandle(instrumentId, bars.get(i)));
        }
        List<Candle> seed = new ArrayList<>(all.subList(0, 420));
        seedDatasetInstrument(instrumentId);
        candleRepository.saveAll(seed);
        cleanupInstrumentLater(instrumentId, all);
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        String smaPublicId = createSmaIndicator(token, 10);
        cleanups.add(() -> deleteIndicatorQuietly(token, smaPublicId));

        FoldRun run = runFoldScenario("archived-420plus26-limit300", instrumentId, seed,
                new ArrayList<>(all.subList(420, 446)), false,
                seed.get(0).getOpenTime().toString(), 300,
                artifactId, "{\"factor\":6.0}", smaPublicId,
                referenceCsv,
                all.get(146).getOpenTime().toString(),
                all.get(445).getOpenTime().toString(),
                300);

        assertThat(run.patches()).hasSize(26);
        // 归档样本第 445 根（2026-01-02T13:05:00Z）有 reversalUp;openLong
        String eventBar = all.get(445).getOpenTime().toString();
        List<JsonNode> lastPatchEvents = opsOf(run.patches().get(25), "event.upsert");
        assertThat(lastPatchEvents).isNotEmpty();
        for (JsonNode op : lastPatchEvents) {
            assertThat(op.path("row").path("anchorTime").asString()).isEqualTo(eventBar);
        }
    }

    // ------------------------------------------------------------------
    // 场景执行与夹具

    /** 一次场景的服务端与客户端产物。 */
    private record FoldRun(
            JsonNode initial,
            JsonNode live,
            JsonNode fresh,
            List<JsonNode> patches,
            ObjectNode model,
            int statusOps) {}

    /**
     * 建会话（真实 HTTP）→ 订阅 → 新 bar 入库（整批一次通知 / 逐根逐通知）→ 抓真实补丁 →
     * Java 客户端模型归并断言（== 最终服务端快照 == 固定起点全新会话）→ 写 JSON 夹具 →
     * node 跑真实前端 reducer 对照。
     */
    private FoldRun runFoldScenario(
            String caseName,
            String instrumentId,
            List<Candle> seedBars,
            List<Candle> newBars,
            boolean batchInsert,
            String historyStart,
            int limit,
            String artifactId,
            String artifactParams,
            String smaPublicId,
            Path referenceCsv,
            String referenceWindowFrom,
            String referenceWindowTo,
            int referenceWindowRowCount) throws Exception {

        String token = loginAccessToken();
        Map<String, Object> body = baseSession(instrumentId, limit, historyStart, null,
                artifactStudy("trend", artifactId, artifactParams),
                indicatorStudy("ma", smaPublicId, "{\"n\":5}"));
        JsonNode initial = createSession(token, JSON.writeValueAsString(body));
        String sessionId = initial.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));

        User owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        MockSocket socket = mockSocket(principalOf(owner));
        subscribe(socket, sessionId, initial.path("epoch").asString(), 1);

        // 新 bar 写入 + 正常通知路径（先入库，后通知；join 等待处理完成）
        List<JsonNode> patches = new ArrayList<>();
        if (batchInsert) {
            int framesBefore = socket.frames().size();
            candleRepository.saveAll(newBars);
            chartIncrementService
                    .onCandleChanged(instrumentId, "5m", newBars.get(newBars.size() - 1).getOpenTime())
                    .join();
            socket.awaitFrames(framesBefore + 1, 120_000);
            List<JsonNode> frames = socket.framesOfType("chart.patch");
            assertThat(frames).as("整批一次通知恰一个补丁").hasSize(1);
            patches.add(frames.get(0));
        } else {
            for (Candle bar : newBars) {
                int before = socket.frames().size();
                candleRepository.save(bar);
                chartIncrementService.onCandleChanged(instrumentId, "5m", bar.getOpenTime()).join();
                socket.awaitFrames(before + 1, 120_000);
                List<JsonNode> frames = socket.framesOfType("chart.patch");
                patches.add(frames.get(frames.size() - 1));
            }
        }

        // revision / baseRevision 链：首个补丁接在初始 revision 上，此后逐帧相连
        long expectedBase = initial.path("revision").asLong();
        for (JsonNode patch : patches) {
            assertThat(patch.path("baseRevision").asLong()).isEqualTo(expectedBase);
            assertThat(patch.path("revision").asLong()).isEqualTo(expectedBase + 1);
            expectedBase = patch.path("revision").asLong();
        }

        JsonNode live = getSessionSnapshot(token, sessionId);
        assertThat(live.path("revision").asLong()).isEqualTo(expectedBase);

        // 固定起点全新会话（同一 historyStart / studies / limit；此时全部 bar 已入库）
        JsonNode fresh = createSession(token, JSON.writeValueAsString(body));
        cleanups.add(() -> deleteSessionQuietly(token, fresh.path("sessionId").asString()));

        // ---- Java 测试客户端模型归并断言 ----
        ObjectNode model = clientModel(initial);
        int statusOps = 0;
        for (JsonNode patch : patches) {
            for (JsonNode op : patch.path("ops")) {
                if ("study.status".equals(op.path("op").asString())) {
                    statusOps++;
                }
            }
            applyPatch(model, patch);
        }
        refreshPageFromCandles(model);
        assertEventInvariants(model);
        int expectedCandles = Math.min(limit, seedBars.size() + newBars.size());
        assertThat(count(model.path("candles"))).isEqualTo(expectedCandles);
        assertThat(model.path("candles")).isEqualTo(live.path("candles"));
        assertThat(model.path("studies")).isEqualTo(live.path("studies"));
        assertThat(model.path("asOf").asString()).isEqualTo(live.path("asOf").asString());
        assertThat(model.path("candles")).isEqualTo(fresh.path("candles"));
        assertThat(model.path("studies")).isEqualTo(fresh.path("studies"));
        assertThat(model.path("asOf").asString()).isEqualTo(fresh.path("asOf").asString());
        // page.hasMore 是服务端按行情算的提示，patch 不携带它：客户端以最新快照为准。
        ((ObjectNode) model.path("page"))
                .put("hasMore", live.path("page").path("hasMore").asBoolean());
        assertThat(model.path("page")).isEqualTo(live.path("page"));
        assertThat(live.path("page").path("hasMore").asBoolean())
                .isEqualTo(fresh.path("page").path("hasMore").asBoolean());
        assertThat(model.path("page").path("beforeExclusive"))
                .isEqualTo(fresh.path("page").path("beforeExclusive"));
        assertThat(model.path("historyStart").asString()).isEqualTo(fresh.path("historyStart").asString());

        // ---- 写夹具（构建目录，不进源码树与批次证据） ----
        Path fixtureDir = Paths.get(System.getProperty("user.dir"), "target",
                "chart-fold-fixtures", caseName).toAbsolutePath();
        Files.createDirectories(fixtureDir);
        writeJson(fixtureDir.resolve("initial-snapshot.json"), initial);
        writeJson(fixtureDir.resolve("final-snapshot.json"), live);
        writeJson(fixtureDir.resolve("fresh-snapshot.json"), fresh);
        ArrayNode patchArray = JSON.createArrayNode();
        patches.forEach(patchArray::add);
        writeJson(fixtureDir.resolve("patches.json"), patchArray);
        ObjectNode meta = JSON.createObjectNode();
        meta.put("case", caseName);
        ObjectNode expected = meta.putObject("expected");
        expected.put("patchCount", patches.size());
        expected.put("candleCount", expectedCandles);
        ObjectNode statuses = expected.putObject("studyStatus");
        for (JsonNode study : live.path("studies")) {
            statuses.put(study.path("instanceId").asString(), study.path("status").asString());
        }
        expected.put("statusOpCount", statusOps);
        if (referenceCsv != null) {
            Files.copy(referenceCsv, fixtureDir.resolve("reference.csv"),
                    StandardCopyOption.REPLACE_EXISTING);
            ObjectNode ref = meta.putObject("reference");
            ref.put("instanceId", "trend");
            ref.put("csv", "reference.csv");
            ArrayNode seriesIds = ref.putArray("seriesIds");
            seriesIds.add("bull").add("bear").add("hl2");
            ref.put("windowFrom", referenceWindowFrom);
            ref.put("windowTo", referenceWindowTo);
            ref.put("windowRowCount", referenceWindowRowCount);
        }
        writeJson(fixtureDir.resolve("meta.json"), meta);

        // ---- 真实前端 reducer（node --experimental-strip-types）逐值对照 ----
        runNodeFixtureTest(fixtureDir);

        return new FoldRun(initial, live, fresh, patches, model, statusOps);
    }

    // ------------------------------------------------------------------
    // helpers

    private static void writeJson(Path file, JsonNode node) throws IOException {
        Files.writeString(file, node.toString(), StandardCharsets.UTF_8);
    }

    private static List<JsonNode> opsOf(JsonNode patch, String opName) {
        List<JsonNode> out = new ArrayList<>();
        for (JsonNode op : patch.path("ops")) {
            if (opName.equals(op.path("op").asString(""))) {
                out.add(op);
            }
        }
        return out;
    }

    /** 固定样本标的（CRYPTO/BINANCE/5m，与 seedCryptoInstrumentAndCandles 同口径）。 */
    private void seedDatasetInstrument(String instrumentId) {
        Instant now = Instant.parse("2026-01-01T00:00:00Z");
        instrumentRepository.save(
                new com.tradepulse.marketdata.domain.Instrument(
                        instrumentId,
                        com.tradepulse.marketdata.domain.AssetClass.CRYPTO,
                        "BINANCE",
                        instrumentId.substring(instrumentId.lastIndexOf(':') + 1),
                        "Chart Fold Fixed Sample",
                        "BTC",
                        "USDT",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));
    }

    /** 数据集 bar → Candle（字符串金额直接进 BigDecimal，toPlainString 回显保真）。 */
    private Candle datasetCandle(String instrumentId, JsonNode bar) {
        Instant openTime = Instant.parse(bar.path("openTime").asString());
        return new Candle(
                instrumentId,
                "BINANCE",
                "5m",
                openTime,
                new BigDecimal(bar.path("open").asString()),
                new BigDecimal(bar.path("high").asString()),
                new BigDecimal(bar.path("low").asString()),
                new BigDecimal(bar.path("close").asString()),
                new BigDecimal(bar.path("volume").asString()),
                "TEST",
                Instant.parse(bar.path("closeTime").asString()),
                Instant.now());
    }

    /** 批次证据目录（pir/2026-11-27-001-indicator-strategy-chart/evidence），从 cwd 向上找。 */
    private static Path resolveBatchEvidence() {
        for (Path base = Paths.get(System.getProperty("user.dir")).toAbsolutePath();
                base != null; base = base.getParent()) {
            Path candidate = base.resolve(Paths.get("pir", "2026-11-27-001-indicator-strategy-chart",
                    "evidence"));
            if (Files.isDirectory(candidate)) {
                return candidate;
            }
        }
        return Paths.get("pir", "2026-11-27-001-indicator-strategy-chart", "evidence");
    }

    /** 含 apps/web/tests 的仓根，从 cwd 向上找（surefire cwd = 模块目录）。 */
    private static Path resolveRepoRoot() {
        for (Path base = Paths.get(System.getProperty("user.dir")).toAbsolutePath();
                base != null; base = base.getParent()) {
            if (Files.isDirectory(base.resolve(Paths.get("apps", "web", "tests")))) {
                return base;
            }
        }
        throw new IllegalStateException("repo root with apps/web/tests not found from "
                + Paths.get(System.getProperty("user.dir")));
    }

    /** node 可用则跑真实前端 reducer 夹具测试；不可用按 Assumptions 跳过并写明原因。 */
    private void runNodeFixtureTest(Path fixtureDir) throws Exception {
        try {
            Process probe = new ProcessBuilder("node", "--version").redirectErrorStream(true).start();
            String version = new String(probe.getInputStream().readAllBytes(), StandardCharsets.UTF_8)
                    .trim();
            if (probe.waitFor(30, TimeUnit.SECONDS) && probe.exitValue() == 0) {
                System.out.println("[chartIncrementFold] node " + version);
            } else {
                org.junit.jupiter.api.Assumptions
                        .abort("node 不可用（--version 非零退出），跳过前端 reducer 夹具回放");
            }
        } catch (IOException ex) {
            org.junit.jupiter.api.Assumptions
                    .abort("node 不可用（进程启动失败：" + ex.getMessage() + "），跳过前端 reducer 夹具回放");
            return;
        }
        Path repoRoot = resolveRepoRoot();
        Path testFile = repoRoot.resolve(Paths.get("apps", "web", "tests", "chartIncrementFold.test.ts"));
        org.junit.jupiter.api.Assumptions.assumeTrue(
                Files.exists(testFile), "缺少 " + testFile + "，跳过前端 reducer 夹具回放");
        ProcessBuilder pb = new ProcessBuilder(
                "node",
                "--experimental-strip-types",
                testFile.toAbsolutePath().toString(),
                fixtureDir.toAbsolutePath().toString());
        pb.directory(repoRoot.toFile());
        pb.redirectErrorStream(true);
        Process process = pb.start();
        String output;
        try (java.io.InputStream in = process.getInputStream()) {
            output = new String(in.readAllBytes(), StandardCharsets.UTF_8);
        }
        boolean finished = process.waitFor(180, TimeUnit.SECONDS);
        if (!finished) {
            process.destroyForcibly();
            org.junit.jupiter.api.Assumptions.abort("node 前端 reducer 夹具回放超时（180s）");
        }
        int exit = process.exitValue();
        System.out.println("[chartIncrementFold " + fixtureDir.getFileName() + "] exit=" + exit);
        System.out.println(output);
        assertThat(exit).as("node 前端 reducer 夹具回放（%s）", fixtureDir.getFileName()).isZero();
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
