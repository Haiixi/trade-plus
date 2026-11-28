package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.clearInvocations;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.Statement;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.jdbc.autoconfigure.DataSourceProperties;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.web.socket.CloseStatus;

import com.tradepulse.auth.domain.User;
import com.tradepulse.backtest.support.BacktestNotifyPublisher;
import com.tradepulse.chart.service.ChartIncrementService;
import com.tradepulse.chart.ws.ChartWsDispatcher;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.ws.CandleNotifyListener;
import com.tradepulse.marketdata.ws.MarketdataWsHandler;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.support.PaperNotifyPublisher;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.StrategyNotifyPublisher;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;

import tools.jackson.databind.JsonNode;

/**
 * AC-02 零交易副作用（R4 Java 半边）：同一用户同时持有 OFF / PAPER / 模拟 LIVE 三个订阅时，
 * 完整图表生命周期（挂载 → 收盘增量 → 重复通知 → 重连补发 → 改参 → 历史回放 → 退出）对
 * 交易面（signals / orders / fills / positions、strategy_subscriptions、strategies 状态）
 * 的前后增量为零，三类通知渠道（signal_created / order_created / strategy_changed）无任何
 * 消息，通知发布器 spy 无任何调用。
 *
 * <p>阳性对照证明同一组探针能观察受控交易路径：LISTEN 探针能收到手工 pg_notify 的
 * signal_created；经真实 API 暂停/恢复策略能被 LISTEN 与 StrategyNotifyPublisher spy 记录；
 * 经真实 API 下模拟盘手工单 orders +1 且 PaperNotifyPublisher spy 记录 publishOrderCreated。
 * Python 半边的阳性对照见
 * {@code runtime/python/tests/test_chart_studies_no_trade_side_effects.py}
 * （PAPER handle_signal → insert_signal_order；runner insert_signals/notify_signal_created）。
 *
 * <p>执行边界（测试 JVM 内不存在真实成交路径）：
 * <ul>
 *   <li>{@code TRADEPULSE_LIVE_TRADING} 在测试 JVM 中断言未启用（见 guardNoLiveTradingFlag），
 *       Java 主代码中也没有任何执行 worker——真实执行引擎是独立 Python 进程（strategy_runner /
 *       execution_engine），测试不启动它；</li>
 *   <li>candle 通知监听在测试配置中默认关闭（src/test/resources/application.properties），
 *       收盘增量经 {@link ChartIncrementService#onCandleChanged} 的正常服务入口手工驱动并 join；</li>
 *   <li>模拟 LIVE 订阅指向的 Connection 行没有任何 Secret 凭据（dummy），即使代码错误地尝试
 *       连接交易所也不可能成功。</li>
 * </ul>
 */
@SpringBootTest(properties = "tradepulse.python-runtime.base-url=http://127.0.0.1:59999")
@AutoConfigureMockMvc
class ChartStudiesNoTradeSideEffectsApiTest extends ChartWsTestSupport {

    /** 1h 收盘种子根数（含参考策略 warmup=120 与充足形态事件）；另逐根追加 5 根。 */
    private static final int SEED_BARS = 240;
    private static final Instant CREATED_AT_FIX = Instant.parse("2026-11-20T00:00:00Z");
    /**
     * 1h bar 基准时刻：必须远离「现在」（历史回放的 asOf = 末段 bar 收盘时刻，
     * 服务端拒绝未来 asOf；基准取 2026-11-10，末根收盘 ≈ 2026-11-20，多年内保持过去时）。
     */
    private static final Instant BAR_BASE = Instant.parse("2026-11-10T00:00:00Z");
    private static final String TRIVIAL_PY_STRATEGY =
            "def on_bar(ctx):\n    return {'side': 'FLAT'}\n";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ChartIncrementService chartIncrementService;

    @Autowired
    private ChartWsDispatcher chartWsDispatcher;

    @Autowired
    private MarketdataWsHandler marketdataWsHandler;

    @Autowired
    private CandleNotifyListener candleNotifyListener;

    @Autowired
    private DataSourceProperties dataSourceProperties;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;

    @Autowired
    private ConnectionRepository connectionRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private SignalRepository signalRepository;

    @Autowired
    private com.tradepulse.chart.repo.ChartArtifactRepository chartArtifactRepository;

    @MockitoSpyBean
    private PaperNotifyPublisher paperNotifyPublisher;

    @MockitoSpyBean
    private StrategyNotifyPublisher strategyNotifyPublisher;

    /** 同类「写后通知」发布器（backtest 域）：图表阶段同样必须零调用。 */
    @MockitoSpyBean
    private BacktestNotifyPublisher backtestNotifyPublisher;

    private final List<Runnable> cleanups = new ArrayList<>();
    private final List<Candle> allSeededCandles = new ArrayList<>();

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
        allSeededCandles.clear();
    }

    // ------------------------------------------------------------------
    // 主场景

    @Test
    void chartLifecycle_withOffPaperAndSimulatedLive_producesZeroTradingSideEffects() throws Exception {
        guardNoLiveTradingFlag();
        assertThat(candleNotifyListener.isListening())
                .as("测试 JVM 的 candle 通知监听必须关闭：增量由服务入口手工驱动").isFalse();

        // ---------------- 安排：一个新用户，三个策略 + OFF/PAPER/模拟 LIVE 三订阅（同一标的 1h）
        String email = "ntse-" + UUID.randomUUID().toString().substring(0, 8) + "@test.local";
        String token = registerAndLogin(email);
        User owner = userRepository.findByEmailIgnoreCase(email).orElseThrow();
        Long userId = owner.getId();

        String instrumentId = "BINANCE:SPOT:NT" + UUID.randomUUID().toString().substring(0, 8);
        seedCrypto1hInstrumentAndCandles(instrumentId, SEED_BARS);
        cleanups.add(() -> cleanupInstrument(instrumentId, allSeededCandles));

        String offStrategyPublicId = createStrategy(token, "ntse-off");
        String paperStrategyPublicId = createStrategy(token, "ntse-paper");
        String liveStrategyPublicId = createStrategy(token, "ntse-live");
        // 清理顺序（LIFO 生效）：先订阅后策略（外键），故先注册策略清理、再注册订阅清理；
        // 只删本测试创建的行，绝不动其他用户的任何数据
        List<String> createdSubPublicIds = new ArrayList<>();
        cleanups.add(() -> {
            for (Strategy strategy : strategyRepository.findByUserIdOrderByUpdatedAtDesc(userId)) {
                strategyRepository.delete(strategy); // strategy_versions 由 DB ON DELETE CASCADE 处理
            }
        });
        cleanups.add(() -> {
            for (String id : createdSubPublicIds) {
                subscriptionRepository.findByPublicId(UUID.fromString(id))
                        .ifPresent(subscriptionRepository::delete);
            }
        });

        String accountPublicId = createPaperAccount(token);
        cleanups.add(() -> deleteAccountQuietly(token, accountPublicId));

        String offSubPublicId = createSubscription(token, offStrategyPublicId, instrumentId);
        createdSubPublicIds.add(offSubPublicId);
        putExecution(token, offSubPublicId,
                "{\"mode\":\"OFF\"}");
        String paperSubPublicId = createSubscription(token, paperStrategyPublicId, instrumentId);
        createdSubPublicIds.add(paperSubPublicId);
        putExecution(token, paperSubPublicId,
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId + "\",\"qty\":\"0.01\"}");

        // 模拟 LIVE：真实交易所验证需要真实 venue，这里经仓储播种 Connection（ACTIVE、无凭据）
        // 与订阅行 —— 订阅与三策略同标的同周期（1h），与图表会话共存。
        UUID liveConnectionPublicId = UUID.randomUUID();
        Connection liveConnection = new Connection(
                liveConnectionPublicId, userId, "BINANCE", "SPOT",
                "chart-side-effects-test (dummy, no credentials)", "read",
                "ACTIVE", Instant.now(), null, Instant.now());
        connectionRepository.save(liveConnection);
        cleanups.add(() -> connectionRepository.delete(liveConnection));

        Strategy liveStrategy = strategyRepository
                .findByPublicId(UUID.fromString(liveStrategyPublicId)).orElseThrow();
        Map<String, Object> liveExecutionJson = new LinkedHashMap<>();
        liveExecutionJson.put("mode", "LIVE");
        liveExecutionJson.put("accountPublicId", accountPublicId);
        liveExecutionJson.put("qty", "0.01");
        liveExecutionJson.put("connectionPublicId", liveConnectionPublicId.toString());
        Instant now = Instant.now();
        StrategySubscription liveSub = new StrategySubscription(
                UUID.randomUUID(), liveStrategy.getId(), userId, instrumentId, "1h",
                "ACTIVE", liveExecutionJson, now, now);
        subscriptionRepository.saveAndFlush(liveSub);
        createdSubPublicIds.add(liveSub.getPublicId().toString());

        // 安排自检：三种执行配置同时 ACTIVE 且落在同一 instrument/1h 上
        List<StrategySubscription> arranged =
                subscriptionRepository.findByUserIdOrderByUpdatedAtDesc(userId);
        assertThat(arranged).hasSize(3);
        assertThat(modesOf(arranged)).containsExactlyInAnyOrder("OFF", "PAPER", "LIVE");
        for (StrategySubscription sub : arranged) {
            assertThat(sub.getStatus()).isEqualTo("ACTIVE");
            assertThat(sub.getInstrumentId()).isEqualTo(instrumentId);
            assertThat(sub.getBarInterval()).isEqualTo("1h");
        }

        // ---------------- 探针基线：LISTEN 连接 + 计数/摘要
        List<String> strategyIds = List.of(offStrategyPublicId, paperStrategyPublicId, liveStrategyPublicId);
        try (PgListenProbe probe = new PgListenProbe()) {
            probe.drain("arrangement"); // 吸收安排阶段合法产生的 strategy_changed 通知
            ProbeSnapshot baseline = capture(probe, "baseline", userId, strategyIds);

            // 图表阶段开始前清空 spy 记录：此后任何调用都视为图表路径的泄漏
            clearInvocations(paperNotifyPublisher, strategyNotifyPublisher, backtestNotifyPublisher);

            // ---------------- 阶段 1：挂载（编译参考产物 + 建 v1 指标 + 建会话 + 订阅）
            String artifactId = compileReferenceArtifact(token);
            cleanups.add(() -> chartArtifactRepository
                    .findByUserIdOrderByCreatedAtDesc(userId)
                    .forEach(chartArtifactRepository::delete));
            String smaPublicId = createSmaIndicator(token);
            cleanups.add(() -> deleteIndicatorQuietly(token, smaPublicId));

            JsonNode sessionA = createSession(token, sessionBody(instrumentId, 300,
                    allSeededCandles.get(0).getOpenTime().toString(), null,
                    artifactStudy("trend", artifactId, "{\"factor\":6.0}"),
                    indicatorStudy("ma", smaPublicId, "{\"n\":5}")));
            String sessionIdA = sessionA.path("sessionId").asString();
            assertThat(sessionA.path("revision").asInt()).isEqualTo(1);
            assertThat(sessionA.path("studies").get(0).path("status").asString()).isEqualTo("ready");
            assertThat(sessionA.path("studies").get(0).path("events").size())
                    .as("挂载快照应带形态事件（图表计算确实在跑）").isGreaterThan(0);

            User ownerRef = owner;
            MockSocket socket1 = mockSocket(principalOf(ownerRef));
            subscribe(socket1, sessionIdA, sessionA.path("epoch").asString(), 1);
            assertThatPhaseClean(baseline, capture(probe, "after-mount", userId, strategyIds), "mount");

            // ---------------- 阶段 2：收盘更新（逐根 5 根）+ 重复通知
            List<String> patchPayloads = new ArrayList<>();
            for (int i = SEED_BARS; i < SEED_BARS + 5; i++) {
                Candle bar = make1hCandle(instrumentId, i);
                allSeededCandles.add(bar);
                candleRepository.save(bar);
                int framesBefore = socket1.frames().size();
                chartIncrementService.onCandleChanged(instrumentId, "1h", bar.getOpenTime()).join();
                socket1.awaitFrames(framesBefore + 1, 30_000);
                JsonNode patch = lastPatch(socket1);
                patchPayloads.add(patch.toString());
                assertThat(patch.path("revision").asInt()).isEqualTo(i - SEED_BARS + 2);
                List<JsonNode> candleUpserts = opsOf(patch.path("ops"), "candle.upsert");
                assertThat(candleUpserts).hasSize(1);
                assertThat(candleUpserts.get(0).path("row").path("openTime").asString())
                        .isEqualTo(bar.getOpenTime().toString());
                assertThat(candleUpserts.get(0).path("row").path("state").asString()).isEqualTo("confirmed");
                // supertrend 3 条 + sma 1 条：每条声明序列恰一个新点
                assertThat(opsOf(patch.path("ops"), "series.point.upsert")).hasSize(4);
            }
            // 同一 bar 重复通知：无新帧（revision 不变）
            int framesBeforeDup = socket1.frames().size();
            chartIncrementService
                    .onCandleChanged(instrumentId, "1h",
                            allSeededCandles.get(SEED_BARS + 4).getOpenTime())
                    .join();
            Thread.sleep(300);
            assertThat(socket1.frames().size()).isEqualTo(framesBeforeDup);
            assertThatPhaseClean(baseline, capture(probe, "after-updates", userId, strategyIds), "candle-updates");

            // ---------------- 阶段 3：重连补发（断开经 handler 钩子，新 socket 带 lastAppliedRevision=3）
            marketdataWsHandler.afterConnectionClosed(socket1.session(), CloseStatus.NORMAL);
            MockSocket socket2 = mockSocket(principalOf(ownerRef));
            chartWsDispatcher.handle(socket2.session(), JSON.readTree(
                    "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionIdA
                            + "\",\"epoch\":\"" + sessionA.path("epoch").asString()
                            + "\",\"afterRevision\":3}"));
            socket2.awaitFrames(4, 30_000);
            JsonNode subscribed = socket2.framesOfType("chart.subscribed").get(0);
            assertThat(subscribed.path("afterRevision").asInt()).isEqualTo(3);
            assertThat(subscribed.path("headRevision").asInt()).isEqualTo(6);
            List<JsonNode> replayed = socket2.framesOfType("chart.patch");
            assertThat(replayed).hasSize(3); // revision 4..6 三帧补发
            for (int i = 0; i < 3; i++) {
                assertThat(socket2.frames().get(i + 1)).isEqualTo(patchPayloads.get(i + 2));
            }
            assertThatPhaseClean(baseline, capture(probe, "after-reconnect", userId, strategyIds), "reconnect");

            // ---------------- 阶段 4：改参（factor 4.0 新会话）+ 释放旧会话
            JsonNode sessionB = createSession(token, sessionBody(instrumentId, 300,
                    allSeededCandles.get(0).getOpenTime().toString(), null,
                    artifactStudy("trend", artifactId, "{\"factor\":4.0}")));
            String sessionIdB = sessionB.path("sessionId").asString();
            assertThat(sessionB.path("studies").get(0).path("params").path("factor").asDouble()).isEqualTo(4.0);
            mockMvc.perform(delete("/api/v1/chart-studies/sessions/" + sessionIdA)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isNoContent());
            awaitFrameOfType(socket2, "chart.reset", 5_000);
            JsonNode closedReset = socket2.framesOfType("chart.reset").get(0);
            assertThat(closedReset.path("reason").asString()).isEqualTo("SESSION_CLOSED");
            // 新会话上重新订阅（改参后的正式实例）
            subscribe(socket2, sessionIdB, sessionB.path("epoch").asString(), 1);
            assertThatPhaseClean(baseline, capture(probe, "after-param-change", userId, strategyIds), "param-change");

            // ---------------- 阶段 5：历史回放（asOf 会话，不可订阅）
            Instant asOfBar = allSeededCandles.get(200).getOpenTime().plusSeconds(3600);
            JsonNode sessionC = createSession(token, sessionBody(instrumentId, 300,
                    allSeededCandles.get(0).getOpenTime().toString(), asOfBar.toString(),
                    artifactStudy("asof", artifactId, "{\"factor\":6.0}")));
            String sessionIdC = sessionC.path("sessionId").asString();
            assertThat(sessionC.path("streamable").asBoolean()).isFalse();
            assertThat(sessionC.path("asOf").asString()).isEqualTo(asOfBar.toString());
            assertThat(sessionC.path("candles").size()).isLessThanOrEqualTo(201);
            assertThatPhaseClean(baseline, capture(probe, "after-replay", userId, strategyIds), "historical-replay");

            // ---------------- 阶段 6：退出（退订 + 释放两个会话 → 204）
            chartWsDispatcher.handle(socket2.session(), JSON.readTree(
                    "{\"type\":\"chart.unsubscribe\",\"sessionId\":\"" + sessionIdB + "\"}"));
            awaitFrameOfType(socket2, "chart.unsubscribed", 5_000);
            assertThat(socket2.framesOfType("chart.unsubscribed").get(0)
                    .path("sessionId").asString()).isEqualTo(sessionIdB);
            mockMvc.perform(delete("/api/v1/chart-studies/sessions/" + sessionIdB)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isNoContent());
            mockMvc.perform(delete("/api/v1/chart-studies/sessions/" + sessionIdC)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isNoContent());
            ProbeSnapshot afterExit = capture(probe, "after-exit", userId, strategyIds);
            assertThatPhaseClean(baseline, afterExit, "exit");

            // ---------------- 三种模式逐一遍读：execution_json/status 与基线字节一致
            for (StrategySubscription sub : subscriptionRepository.findByUserIdOrderByUpdatedAtDesc(userId)) {
                Map<String, Object> exec = sub.getExecutionJson();
                switch (String.valueOf(exec.get("mode"))) {
                    case "OFF" -> {
                        assertThat(sub.getPublicId().toString()).isEqualTo(offSubPublicId);
                        assertThat(exec).containsOnlyKeys("mode");
                    }
                    case "PAPER" -> {
                        assertThat(sub.getPublicId().toString()).isEqualTo(paperSubPublicId);
                        assertThat(exec.get("accountPublicId")).isEqualTo(accountPublicId);
                        assertThat(exec.get("qty")).isEqualTo("0.01");
                    }
                    case "LIVE" -> {
                        assertThat(exec.get("accountPublicId")).isEqualTo(accountPublicId);
                        assertThat(exec.get("qty")).isEqualTo("0.01");
                        assertThat(exec.get("connectionPublicId"))
                                .isEqualTo(liveConnectionPublicId.toString());
                    }
                    default -> throw new AssertionError("unexpected execution mode: " + exec);
                }
                assertThat(sub.getStatus()).isEqualTo("ACTIVE");
            }

            // ================= 阳性对照（零增量断言全部通过之后进行，避免污染） =================

            // 对照 1：LISTEN 探针对 signal_created 渠道本身是活的（唯一写入方是 Python runner，
            // 已由 Python 阳性对照覆盖；这里用 pg_notify 证明探针能收到该渠道消息）
            try (java.sql.Connection conn = DriverManager.getConnection(
                    dataSourceProperties.determineUrl(),
                    dataSourceProperties.determineUsername(),
                    dataSourceProperties.determinePassword());
                 Statement stmt = conn.createStatement()) {
                stmt.execute("SELECT pg_notify('signal_created', '{\"probe\":\"chart-side-effects-test\"}')");
            }
            List<String> drainSignal = probe.drain("control-signal-channel");
            assertThat(drainSignal).anyMatch(n ->
                    n.startsWith("signal_created:") && n.contains("\"probe\":\"chart-side-effects-test\""));

            // 对照 2：真实 API 暂停/恢复策略 → strategy_changed 通知 + StrategyNotifyPublisher spy 记录
            mockMvc.perform(post("/api/v1/strategies/" + offStrategyPublicId + "/pause")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.status").value("PAUSED"));
            List<String> drainPause = probe.drain("control-pause");
            assertThat(drainPause).anyMatch(n -> n.startsWith("strategy_changed:")
                    && n.contains(offStrategyPublicId) && n.contains("PAUSED"));
            verify(strategyNotifyPublisher, times(1))
                    .publish(UUID.fromString(offStrategyPublicId), "PAUSED");

            mockMvc.perform(post("/api/v1/strategies/" + offStrategyPublicId + "/resume")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.status").value("ACTIVE"));
            List<String> drainResume = probe.drain("control-resume");
            assertThat(drainResume).anyMatch(n -> n.startsWith("strategy_changed:")
                    && n.contains(offStrategyPublicId) && n.contains("ACTIVE"));
            verify(strategyNotifyPublisher, times(1))
                    .publish(UUID.fromString(offStrategyPublicId), "ACTIVE");

            // 对照 3：真实 API 下模拟盘手工单 → orders +1、order_created 通知、PaperNotifyPublisher spy
            long ordersBefore = countOrders(userId);
            long fillsBefore = countFills(userId);
            long positionsBefore = countPositions(userId);
            String price = BigDecimal
                    .valueOf(allSeededCandles.get(SEED_BARS - 1).getClose().doubleValue())
                    .toPlainString();
            MvcResult orderResult = mockMvc.perform(post("/api/v1/paper/orders")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                            .contentType(MediaType.APPLICATION_JSON)
                            .content("{\"accountPublicId\":\"" + accountPublicId
                                    + "\",\"instrumentId\":\"" + instrumentId
                                    + "\",\"side\":\"BUY\",\"quantity\":\"0.01\",\"price\":\"" + price + "\"}"))
                    .andExpect(status().isCreated())
                    .andExpect(jsonPath("$.status").value("NEW"))
                    .andExpect(jsonPath("$.mode").value("PAPER"))
                    .andReturn();
            String orderPublicId = JSON.readTree(orderResult.getResponse().getContentAsString())
                    .path("publicId").asString();
            assertThat(countOrders(userId)).as("手工单后 orders +1").isEqualTo(ordersBefore + 1);
            assertThat(countFills(userId)).as("Java 手工单路径只写 orders（成交由撮合引擎另写）")
                    .isEqualTo(fillsBefore);
            assertThat(countPositions(userId)).isEqualTo(positionsBefore);
            List<String> drainOrder = probe.drain("control-paper-order");
            assertThat(drainOrder).anyMatch(n ->
                    n.startsWith("order_created:") && n.contains(orderPublicId));
            verify(paperNotifyPublisher, times(1)).publishOrderCreated(UUID.fromString(orderPublicId));
            cleanups.add(() -> cancelOrderQuietly(token, orderPublicId));
        }
    }

    // ------------------------------------------------------------------
    // 探针

    /** 一次探针快照：交易面计数/摘要 + 该阶段窗口内收到的交易通知。 */
    private record ProbeSnapshot(
            String label,
            long signals,
            long orders,
            List<String> orderDigest,
            long fills,
            long positions,
            List<String> positionDigest,
            List<String> subDigest,
            List<String> strategyDigest,
            List<String> notifications) {}

    private ProbeSnapshot capture(PgListenProbe probe, String label, Long userId, List<String> strategyIds) {
        long signals = 0;
        for (String publicId : strategyIds) {
            Strategy strategy = strategyRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
            signals += signalRepository
                    .findByStrategyIdOrderByBarTimeDesc(strategy.getId(),
                            org.springframework.data.domain.Pageable.unpaged())
                    .size();
        }

        List<String> orderDigest = new ArrayList<>();
        long orders = 0;
        for (var account : accountRepository.findByUserIdOrderByCreatedAtDesc(userId)) {
            for (var order : orderRepository.findByAccountIdOrderByCreatedAtDesc(account.getId())) {
                orders++;
                orderDigest.add("order|" + order.getPublicId() + "|" + order.getStatus()
                        + "|" + order.getSide() + "|" + order.getQuantity() + "|" + order.getMode());
            }
        }

        long fills = countFills(userId);

        List<String> positionDigest = new ArrayList<>();
        long positions = 0;
        for (var account : accountRepository.findByUserIdOrderByCreatedAtDesc(userId)) {
            for (var position : positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId())) {
                positions++;
                positionDigest.add("position|" + position.getInstrumentId() + "|" + position.getQuantity());
            }
        }

        List<String> subDigest = new ArrayList<>();
        for (StrategySubscription sub : subscriptionRepository.findByUserIdOrderByUpdatedAtDesc(userId)) {
            subDigest.add("sub|" + sub.getPublicId() + "|" + sub.getStatus()
                    + "|" + JSON.writeValueAsString(sub.getExecutionJson()));
        }

        List<String> strategyDigest = new ArrayList<>();
        for (Strategy strategy : strategyRepository.findByUserIdOrderByUpdatedAtDesc(userId)) {
            if (strategyIds.contains(strategy.getPublicId().toString())) {
                strategyDigest.add("strategy|" + strategy.getPublicId() + "|" + strategy.getStatus()
                        + "|" + strategy.getLastError() + "|" + strategy.getErrorCount()
                        + "|" + JSON.writeValueAsString(strategy.getExecutionJson()));
            }
        }

        return new ProbeSnapshot(label, signals, orders, sorted(orderDigest), fills, positions,
                sorted(positionDigest), sorted(subDigest), sorted(strategyDigest), probe.drain(label));
    }

    /** 每个图表阶段后：全部计数增量恰为 0、摘要字节一致、无交易通知、通知发布器 spy 零调用。 */
    private void assertThatPhaseClean(ProbeSnapshot before, ProbeSnapshot after, String phase) {
        String prefix = "[" + phase + "]";
        assertThat(after.signals).as(prefix + " signals 行数").isEqualTo(before.signals);
        assertThat(after.orders).as(prefix + " orders 行数").isEqualTo(before.orders);
        assertThat(after.orderDigest).as(prefix + " orders 摘要（字节一致）")
                .containsExactlyElementsOf(before.orderDigest);
        assertThat(after.fills).as(prefix + " fills 行数").isEqualTo(before.fills);
        assertThat(after.positions).as(prefix + " positions 行数").isEqualTo(before.positions);
        assertThat(after.positionDigest).as(prefix + " positions 摘要")
                .containsExactlyElementsOf(before.positionDigest);
        assertThat(after.subDigest).as(prefix + " 订阅 execution_json/status 摘要（字节一致）")
                .containsExactlyElementsOf(before.subDigest);
        assertThat(after.strategyDigest).as(prefix + " 策略 status/error 摘要（字节一致）")
                .containsExactlyElementsOf(before.strategyDigest);
        assertThat(after.notifications).as(prefix + " signal_created/order_created/strategy_changed 通知")
                .isEmpty();
        verifyNoInteractions(paperNotifyPublisher, strategyNotifyPublisher, backtestNotifyPublisher);
    }

    /** fills 无按账户的仓储查询方法（FillRepository 只有 orderIds 删除），用只读 JDBC 计数。 */
    private long countFills(Long userId) {
        try (java.sql.Connection conn = DriverManager.getConnection(
                dataSourceProperties.determineUrl(),
                dataSourceProperties.determineUsername(),
                dataSourceProperties.determinePassword());
             PreparedStatement ps = conn.prepareStatement(
                     "SELECT count(*) FROM fills f WHERE f.order_id IN ("
                             + "SELECT o.id FROM orders o JOIN accounts a ON o.account_id = a.id "
                             + "WHERE a.user_id = ?)")) {
            ps.setLong(1, userId);
            try (ResultSet rs = ps.executeQuery()) {
                rs.next();
                return rs.getLong(1);
            }
        } catch (Exception ex) {
            throw new IllegalStateException("fills probe failed", ex);
        }
    }

    private long countOrders(Long userId) {
        long count = 0;
        for (var account : accountRepository.findByUserIdOrderByCreatedAtDesc(userId)) {
            count += orderRepository.findByAccountIdOrderByCreatedAtDesc(account.getId()).size();
        }
        return count;
    }

    private long countPositions(Long userId) {
        long count = 0;
        for (var account : accountRepository.findByUserIdOrderByCreatedAtDesc(userId)) {
            count += positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId()).size();
        }
        return count;
    }

    /**
     * 专用 LISTEN 探针：独立 JDBC 连接（LISTEN 必须独占连接保持），与 CandleNotifyListener
     * 相同的 DataSourceProperties 用法；drain 阻塞轮询至安静，记录 channel:payload。
     */
    private final class PgListenProbe implements AutoCloseable {

        private final java.sql.Connection connection;
        private final org.postgresql.PGConnection pg;

        PgListenProbe() {
            try {
                this.connection = DriverManager.getConnection(
                        dataSourceProperties.determineUrl(),
                        dataSourceProperties.determineUsername(),
                        dataSourceProperties.determinePassword());
                try (Statement stmt = connection.createStatement()) {
                    stmt.execute("LISTEN signal_created");
                    stmt.execute("LISTEN order_created");
                    stmt.execute("LISTEN strategy_changed");
                }
                this.pg = connection.unwrap(org.postgresql.PGConnection.class);
            } catch (Exception ex) {
                throw new IllegalStateException("LISTEN probe failed to start", ex);
            }
        }

        /** 排空通知：先等一小段让提交后的 NOTIFY 到达，再轮询到连续为空。 */
        List<String> drain(String label) {
            List<String> out = new ArrayList<>();
            try {
                long deadline = System.currentTimeMillis() + 1_000;
                while (true) {
                    org.postgresql.PGNotification[] batch = pg.getNotifications(200);
                    if (batch != null) {
                        for (org.postgresql.PGNotification n : batch) {
                            out.add(n.getName() + ":" + n.getParameter());
                        }
                    }
                    if (System.currentTimeMillis() >= deadline && (batch == null || batch.length == 0)) {
                        break;
                    }
                }
            } catch (Exception ex) {
                throw new IllegalStateException("LISTEN probe drain failed", ex);
            }
            return out;
        }

        @Override
        public void close() {
            try {
                connection.close();
            } catch (Exception ignored) {
                // best effort
            }
        }
    }

    // ------------------------------------------------------------------
    // 执行边界守卫

    /** 文档化的守卫：测试 JVM 绝不能启用真实交易开关（值不读取不打印，只判启用语义）。 */
    private static void guardNoLiveTradingFlag() {
        String flag = System.getenv("TRADEPULSE_LIVE_TRADING");
        boolean safe = flag == null
                || flag.isBlank()
                || "false".equalsIgnoreCase(flag.trim())
                || "off".equalsIgnoreCase(flag.trim())
                || "0".equals(flag.trim());
        assertThat(safe)
                .as("TRADEPULSE_LIVE_TRADING 必须未设置或显式关闭（本测试不做任何真实交易；"
                        + "且 Java 主代码无执行 worker，执行引擎是独立 Python 进程）")
                .isTrue();
    }

    // ------------------------------------------------------------------
    // 种子数据（1h 周期）

    /** CRYPTO 标的 + 1h 确定性 K 线（与支撑类同款生成器，仅周期改为 3600s）。 */
    private void seedCrypto1hInstrumentAndCandles(String instrumentId, int count) {
        Instant now = CREATED_AT_FIX;
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CRYPTO,
                        "BINANCE",
                        instrumentId.substring(instrumentId.lastIndexOf(':') + 1),
                        "Chart No-Trade Side Effects Test",
                        "BTC",
                        "USDT",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));
        // 种子只入库前 count 根；尾 5 根（count..count+4）由收盘增量阶段逐根插入（生成器前缀稳定）
        for (int i = 0; i < count; i++) {
            Candle bar = make1hCandle(instrumentId, i);
            allSeededCandles.add(bar);
        }
        candleRepository.saveAll(allSeededCandles);
    }

    private Candle make1hCandle(String instrumentId, int index) {
        List<double[]> rows = generateOhlc(index + 1, GENERATOR_SEED);
        double[] row = rows.get(index);
        Instant openTime = BAR_BASE.plusSeconds(index * 3600L);
        return new Candle(
                instrumentId,
                "BINANCE",
                "1h",
                openTime,
                BigDecimal.valueOf(row[0]),
                BigDecimal.valueOf(row[1]),
                BigDecimal.valueOf(row[2]),
                BigDecimal.valueOf(row[3]),
                BigDecimal.valueOf(row[4]),
                "TEST",
                openTime.plusSeconds(3600),
                CREATED_AT_FIX);
    }

    // ------------------------------------------------------------------
    // 交易面装配（真实 API）

    private String registerAndLogin(String email) throws Exception {
        mockMvc.perform(post("/api/v1/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"secret123\"}"))
                .andExpect(status().isCreated());
        MvcResult result = mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"secret123\"}"))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString())
                .path("accessToken").asString();
    }

    /** PYTHON 方言 + 平凡合法 on_bar 源码 → ACTIVE / transpileStatus=OK（暂停后可恢复）。 */
    private String createStrategy(String token, String name) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/strategies")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"name\":\"" + name + "\",\"assetClass\":\"CRYPTO\","
                                + "\"dialect\":\"PYTHON\",\"sourceText\":"
                                + jsonString(TRIVIAL_PY_STRATEGY) + "}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.latestVersion.transpileStatus").value("OK"))
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("publicId").asString();
    }

    private String createPaperAccount(String token) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/paper/accounts")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"assetClass\":\"CRYPTO\",\"cash\":\"100000\","
                                + "\"name\":\"chart-side-effects-test\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("publicId").asString();
    }

    private String createSubscription(String token, String strategyPublicId, String instrumentId)
            throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/strategy-subscriptions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"strategyPublicId\":\"" + strategyPublicId
                                + "\",\"instrumentId\":\"" + instrumentId
                                + "\",\"interval\":\"1h\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.execution.mode").value("OFF"))
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("publicId").asString();
    }

    private void putExecution(String token, String subPublicId, String executionBody) throws Exception {
        mockMvc.perform(put("/api/v1/strategy-subscriptions/" + subPublicId + "/execution")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(executionBody))
                .andExpect(status().isOk());
    }

    // ------------------------------------------------------------------
    // 图表面装配（真实 API，与既有图表测试同风格）

    private String compileReferenceArtifact(String token) throws Exception {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("studyKind", "strategy");
        body.put("language", "python");
        body.put("sourceText", REFERENCE_SOURCE);
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(body)))
                .andExpect(status().isCreated()) // 新注册用户首编译必为 201（缓存按属主隔离）
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("artifactId").asString();
    }

    private String createSmaIndicator(String token) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/custom-indicators")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"name\":\"SMA\",\"sourceText\":"
                                + jsonString(String.format(SMA_SOURCE_TMPL, 10)) + "}"))
                .andExpect(status().isCreated())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("publicId").asString();
    }

    private JsonNode createSession(String token, Map<String, Object> body) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(body)))
                .andExpect(status().isCreated())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString());
    }

    /** 1h 周期的建会话请求体（支撑类 baseSession 固定 5m，这里按周期参数化）。 */
    private static Map<String, Object> sessionBody(
            String instrumentId, int limit, String historyStart, String asOf,
            Map<String, Object>... studies) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("instrumentId", instrumentId);
        body.put("interval", "1h");
        body.put("mode", "confirmed");
        body.put("limit", limit);
        body.put("rendererCapabilities",
                List.of("line", "segments", "fillBetween", "marker", "histogram"));
        if (historyStart != null) {
            body.put("historyStart", historyStart);
        }
        if (asOf != null) {
            body.put("asOf", asOf);
        }
        body.put("studies", List.of(studies));
        return body;
    }

    private void subscribe(MockSocket socket, String sessionId, String epoch, long afterRevision) {
        chartWsDispatcher.handle(socket.session(), JSON.readTree(
                "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                        + "\",\"epoch\":\"" + epoch + "\",\"afterRevision\":" + afterRevision + "}"));
        awaitFrameOfType(socket, "chart.subscribed", 5_000);
        JsonNode subscribed = socket.framesOfType("chart.subscribed")
                .get(socket.framesOfType("chart.subscribed").size() - 1);
        assertThat(subscribed.path("sessionId").asString()).isEqualTo(sessionId);
        assertThat(subscribed.path("headRevision").asLong()).isGreaterThanOrEqualTo(afterRevision);
    }

    // ------------------------------------------------------------------
    // 小工具

    private static JsonNode lastPatch(MockSocket socket) {
        List<JsonNode> patches = socket.framesOfType("chart.patch");
        assertThat(patches).isNotEmpty();
        return patches.get(patches.size() - 1);
    }

    /** 等待某类型帧出现（帧可能在触发调用返回前已同步送达，故按类型轮询而非按数量等待）。 */
    private static void awaitFrameOfType(MockSocket socket, String type, long timeoutMillis) {
        long deadline = System.currentTimeMillis() + timeoutMillis;
        while (System.currentTimeMillis() < deadline) {
            if (!socket.framesOfType(type).isEmpty()) {
                return;
            }
            try {
                Thread.sleep(20);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                break;
            }
        }
        throw new AssertionError("expected a " + type + " frame but got: " + socket.frames());
    }

    private static List<JsonNode> opsOf(JsonNode ops, String opName) {
        List<JsonNode> out = new ArrayList<>();
        ops.forEach(op -> {
            if (opName.equals(op.path("op").asString(""))) {
                out.add(op);
            }
        });
        return out;
    }

    private static List<String> modesOf(List<StrategySubscription> subs) {
        return subs.stream().map(sub -> String.valueOf(sub.getExecutionJson().get("mode")))
                .sorted()
                .toList();
    }

    private static List<String> sorted(List<String> rows) {
        List<String> out = new ArrayList<>(rows);
        java.util.Collections.sort(out);
        return out;
    }

    // ------------------------------------------------------------------
    // 清理（尽力而为；顺序由注册顺序 + LIFO 决定）

    private void deleteAccountQuietly(String token, String accountPublicId) {
        try {
            mockMvc.perform(delete("/api/v1/paper/accounts/" + accountPublicId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isNoContent());
        } catch (Exception ignored) {
            // 清理尽力而为
        }
    }

    private void cancelOrderQuietly(String token, String orderPublicId) {
        try {
            mockMvc.perform(post("/api/v1/paper/orders/" + orderPublicId + "/cancel")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().is2xxSuccessful());
        } catch (Exception ignored) {
            // 清理尽力而为
        }
    }

    private void deleteIndicatorQuietly(String token, String publicId) {
        try {
            mockMvc.perform(delete("/api/v1/custom-indicators/" + publicId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isNoContent());
        } catch (Exception ignored) {
            // 清理尽力而为
        }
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
