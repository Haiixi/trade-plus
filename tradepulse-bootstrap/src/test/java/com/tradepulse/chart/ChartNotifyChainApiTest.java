package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.chart.service.ChartIncrementService;
import com.tradepulse.chart.service.ChartStudyService;
import com.tradepulse.chart.ws.ChartWsDispatcher;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.support.CandleNotifyPublisher;
import com.tradepulse.marketdata.ws.CandleNotifyListener;
import com.tradepulse.marketdata.ws.CandlePushService;
import com.tradepulse.marketdata.ws.SubscriptionKey;

import tools.jackson.databind.JsonNode;

/**
 * 通知链端到端：已提交的 K 线写入（publishAfterCommit）→ pg_notify → CandleNotifyListener →
 * 同一连接先收 type:"candle"（旧协议），随后收 type:"chart.patch"（图表增量）。
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=true"})
class ChartNotifyChainApiTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";

    @Autowired
    private CandleNotifyListener listener;

    @Autowired
    private CandlePushService candlePushService;

    @Autowired
    private CandleNotifyPublisher publisher;

    @Autowired
    private ChartIncrementService chartIncrementService;

    @Autowired
    private ChartWsDispatcher chartWsDispatcher;

    @Autowired
    private ChartStudyService chartStudyService;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private PlatformTransactionManager transactionManager;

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

    @Test
    void committedCandleWrite_reachesOneSocketAsCandleThenChartPatch() throws Exception {
        awaitListenerReady();
        String instrumentId = "BINANCE:SPOT:CN" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 60);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));

        var user = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        // 编译参考产物 + 创建会话（经 service，返回快照）
        String artifactBody = compileBody(REFERENCE_SOURCE);
        var compileResult = chartStudyService.compile(
                user.getId(),
                JSON.readValue(artifactBody, com.tradepulse.chart.dto.request.CompileChartStudyRequest.class));
        String artifactId = compileResult.body().get("artifactId").toString();

        ChartStudyService.CreationResult creation = chartStudyService.createSession(
                user.getId(),
                sessionJson(instrumentId, 100, seeded.get(0).getOpenTime().toString(), null,
                        artifactStudy("trend", artifactId, "{\"factor\":6.0}"))
                        .getBytes(java.nio.charset.StandardCharsets.UTF_8),
                null);
        String sessionId = creation.sessionId();
        String epoch = String.valueOf(creation.snapshot().get("epoch"));
        cleanups.add(() -> {
            try {
                chartStudyService.deleteSession(user.getId(), sessionId);
            } catch (Exception ignored) {
                // 清理尽力而为
            }
        });

        MockSocket socket = mockSocket(principalOf(user));
        candlePushService.subscribe(socket.session(), new SubscriptionKey(instrumentId, "5m"));
        chartWsDispatcher.handle(socket.session(), JSON.readTree(
                "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                        + "\",\"epoch\":\"" + epoch + "\",\"afterRevision\":1}"));
        socket.awaitFrames(1, 10_000);
        assertThat(socket.framesOfType("chart.subscribed")).hasSize(1);

        // 提交下一根收盘 bar（事务内 publishAfterCommit）
        Candle nextBar = makeCandle(instrumentId, 60);
        TransactionTemplate transactionTemplate = new TransactionTemplate(transactionManager);
        transactionTemplate.executeWithoutResult(
                status -> {
                    candleRepository.save(nextBar);
                    publisher.publishAfterCommit(instrumentId, "5m", nextBar.getOpenTime());
                });

        // 同一条 mock 连接：先 type:"candle"，后 type:"chart.patch"
        socket.awaitFrames(3, 60_000);
        List<String> types = new ArrayList<>();
        for (String frame : socket.frames()) {
            types.add(JSON.readTree(frame).path("type").asString());
        }
        int candleIndex = types.indexOf("candle");
        int patchIndex = types.indexOf("chart.patch");
        assertThat(candleIndex).isGreaterThanOrEqualTo(0);
        assertThat(patchIndex).isGreaterThan(candleIndex);
        JsonNode patch = JSON.readTree(socket.frames().get(patchIndex));
        assertThat(patch.path("sessionId").asString()).isEqualTo(sessionId);
        List<JsonNode> candleUpserts = new ArrayList<>();
        patch.path("ops").forEach(op -> {
            if ("candle.upsert".equals(op.path("op").asString())) {
                candleUpserts.add(op);
            }
        });
        assertThat(candleUpserts).hasSize(1);
        assertThat(candleUpserts.get(0).path("row").path("openTime").asString())
                .isEqualTo(nextBar.getOpenTime().toString());

        candlePushService.removeSession(socket.session());
    }

    private void awaitListenerReady() throws InterruptedException {
        for (int i = 0; i < 100 && !listener.isListening(); i++) {
            Thread.sleep(100L);
        }
        if (!listener.isListening()) {
            throw new IllegalStateException("candle_updated listener did not become ready");
        }
    }

    private String compileBody(String sourceText) {
        Map<String, Object> body = new java.util.LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("studyKind", "strategy");
        body.put("language", "python");
        body.put("sourceText", sourceText);
        return JSON.writeValueAsString(body);
    }
}
