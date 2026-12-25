package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.client.standard.StandardWebSocketClient;
import org.springframework.web.socket.handler.TextWebSocketHandler;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.support.CandleNotifyPublisher;

import tools.jackson.databind.JsonNode;

/**
 * 真实 WebSocket 契约测试（RANDOM_PORT + StandardWebSocketClient）：握手令牌校验、同一连接上
 * 旧 action 协议与 chart 协议共存、candle → chart.patch 顺序、断线重连补发、他人会话 NOT_FOUND。
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=true"})
@AutoConfigureMockMvc
class ChartStudiesWsSocketApiTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @LocalServerPort
    private int port;

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private CandleNotifyPublisher publisher;

    @Autowired
    private org.springframework.transaction.PlatformTransactionManager transactionManager;

    private final List<WebSocketSession> openSockets = new CopyOnWriteArrayList<>();
    private final List<Runnable> cleanups = new ArrayList<>();

    @AfterEach
    void cleanup() {
        for (WebSocketSession session : openSockets) {
            try {
                session.close();
            } catch (Exception ignored) {
                // 清理尽力而为
            }
        }
        openSockets.clear();
        for (int i = cleanups.size() - 1; i >= 0; i--) {
            try {
                cleanups.get(i).run();
            } catch (Exception ignored) {
                // 清理尽力而为
            }
        }
        cleanups.clear();
    }

    /** 收帧连接句柄。 */
    private record SocketHandle(WebSocketSession session, List<String> frames) {

        List<String> awaitFrames(int count, long timeoutMillis) throws InterruptedException {
            long deadline = System.currentTimeMillis() + timeoutMillis;
            while (System.currentTimeMillis() < deadline) {
                if (frames.size() >= count) {
                    return frames;
                }
                Thread.sleep(20);
            }
            throw new AssertionError("expected " + count + " frames, got " + frames.size() + ": " + frames);
        }

        List<String> framesOfType(String type) {
            List<String> out = new ArrayList<>();
            for (String frame : frames) {
                if (type.equals(JSON.readTree(frame).path("type").asString(""))) {
                    out.add(frame);
                }
            }
            return out;
        }
    }

    private SocketHandle connect(String token) throws Exception {
        StandardWebSocketClient client = new StandardWebSocketClient();
        List<String> frames = new CopyOnWriteArrayList<>();
        CompletableFuture<WebSocketSession> connected = new CompletableFuture<>();
        TextWebSocketHandler handler = new TextWebSocketHandler() {
            @Override
            public void afterConnectionEstablished(WebSocketSession session) {
                openSockets.add(session);
                connected.complete(session);
            }

            @Override
            protected void handleTextMessage(WebSocketSession session, TextMessage message) {
                frames.add(message.getPayload());
            }
        };
        String uri = "ws://localhost:" + port + "/ws/marketdata"
                + (token == null ? "" : "?access_token=" + token);
        WebSocketSession session = client.execute(handler, uri).get(15, TimeUnit.SECONDS);
        return new SocketHandle(session, frames);
    }

    private void send(WebSocketSession session, String json) throws Exception {
        session.sendMessage(new TextMessage(json));
    }

    @Test
    void handshake_tokenGuards_legacyAndChartProtocols_replayAndForeignUser() throws Exception {
        String instrumentId = "BINANCE:SPOT:CD" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 60);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));

        String ownerToken = login(SEED_EMAIL, SEED_PASSWORD);
        String artifactId = compileArtifact(ownerToken);
        String sessionId = createSession(ownerToken, instrumentId, artifactId, seeded.get(0).getOpenTime().toString());
        cleanups.add(() -> deleteSession(ownerToken, sessionId));
        String epoch = epochOf(ownerToken, sessionId);

        // 1) 无 token / 垃圾 token 拒绝握手
        org.assertj.core.api.Assertions.assertThatThrownBy(() -> connect(null))
                .isInstanceOf(Exception.class);
        org.assertj.core.api.Assertions.assertThatThrownBy(() -> connect("not-a-jwt"))
                .isInstanceOf(Exception.class);

        // 2) 有效 token：同一连接先旧协议订阅，再 chart.subscribe
        SocketHandle socket = connect(ownerToken);
        send(socket.session(),
                "{\"action\":\"subscribe\",\"instrumentId\":\"" + instrumentId + "\",\"interval\":\"5m\"}");
        send(socket.session(), "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                + "\",\"epoch\":\"" + epoch + "\",\"afterRevision\":1}");
        socket.awaitFrames(1, 15_000);
        assertThat(socket.framesOfType("chart.subscribed")).hasSize(1);

        // 3) 提交一根收盘 bar（publishAfterCommit）→ 同一连接 candle 然后 chart.patch
        Candle nextBar = makeCandle(instrumentId, 60);
        new org.springframework.transaction.support.TransactionTemplate(transactionManager)
                .executeWithoutResult(status -> {
                    candleRepository.save(nextBar);
                    publisher.publishAfterCommit(instrumentId, "5m", nextBar.getOpenTime());
                });
        socket.awaitFrames(3, 60_000);
        List<String> types = new ArrayList<>();
        for (String frame : socket.frames()) {
            types.add(JSON.readTree(frame).path("type").asString());
        }
        int candleIndex = types.indexOf("candle");
        int patchIndex = types.indexOf("chart.patch");
        assertThat(candleIndex).isGreaterThanOrEqualTo(0);
        assertThat(patchIndex).isGreaterThan(candleIndex);
        String patchPayload = socket.frames().get(patchIndex);
        JsonNode patch = JSON.readTree(patchPayload);
        assertThat(patch.path("sessionId").asString()).isEqualTo(sessionId);

        socket.session().close();

        // 4) 断线重连：带最后已应用 afterRevision=1 → subscribed + 补发同一帧（字节一致）
        SocketHandle reconnected = connect(ownerToken);
        send(reconnected.session(), "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                + "\",\"epoch\":\"" + epoch + "\",\"afterRevision\":1}");
        reconnected.awaitFrames(2, 30_000);
        assertThat(reconnected.framesOfType("chart.subscribed")).hasSize(1);
        List<String> replayed = reconnected.framesOfType("chart.patch");
        assertThat(replayed).hasSize(1);
        assertThat(replayed.get(0)).isEqualTo(patchPayload);

        // 5) 他人 token 订阅 → chart.error NOT_FOUND
        String email = "cd-" + UUID.randomUUID().toString().substring(0, 8) + "@test.local";
        register(email);
        String foreignToken = login(email, "secret123");
        SocketHandle foreign = connect(foreignToken);
        send(foreign.session(), "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                + "\",\"epoch\":\"" + epoch + "\",\"afterRevision\":1}");
        foreign.awaitFrames(1, 15_000);
        JsonNode error = JSON.readTree(foreign.framesOfType("chart.error").get(0));
        assertThat(error.path("code").asString()).isEqualTo("NOT_FOUND");
    }

    // ------------------------------------------------------------------
    // HTTP helpers（MockMvc；RANDOM_PORT 下 MockMvc 与真实服务器并存）

    private String epochOf(String token, String sessionId) throws Exception {
        MvcResult result = mockMvc.perform(get("/api/v1/chart-studies/sessions/" + sessionId + "/snapshot")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("epoch").asString();
    }

    private String createSession(String token, String instrumentId, String artifactId, String historyStart)
            throws Exception {
        Map<String, Object> body = baseSession(instrumentId, 100, historyStart, null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}"));
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(body)))
                .andExpect(status().isCreated())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("sessionId").asString();
    }

    private String compileArtifact(String token) throws Exception {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("studyKind", "strategy");
        body.put("language", "python");
        body.put("sourceText", REFERENCE_SOURCE);
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(body)))
                .andExpect(status().is2xxSuccessful())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("artifactId").asString();
    }

    private void deleteSession(String token, String sessionId) {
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

    private String login(String email, String password) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"" + password + "\"}"))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("accessToken").asString();
    }

    private void register(String email) throws Exception {
        mockMvc.perform(post("/api/v1/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"secret123\"}"))
                .andExpect(status().isCreated());
    }
}
