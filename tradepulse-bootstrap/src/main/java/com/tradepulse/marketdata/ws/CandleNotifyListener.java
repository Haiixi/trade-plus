package com.tradepulse.marketdata.ws;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.Statement;
import java.time.Instant;
import java.util.concurrent.atomic.AtomicBoolean;

import org.postgresql.PGConnection;
import org.postgresql.PGNotification;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.jdbc.autoconfigure.DataSourceProperties;
import org.springframework.context.SmartLifecycle;
import org.springframework.stereotype.Component;

import com.tradepulse.chart.service.ChartIncrementService;
import com.tradepulse.marketdata.dto.response.CandleResponse;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.support.CandleNotifyPublisher;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * Consumes {@code candle_updated} notifications emitted after commit by {@link
 * CandleNotifyPublisher} and forwards the latest bar to WS subscribers via {@link
 * CandlePushService}. Uses one dedicated JDBC connection outside the Hikari pool because a
 * LISTEN must hold the connection while idle.
 *
 * <p>After the candle push the notification is handed to the chart increment service
 * ({@code type} 协议的 chart.patch 流）；chart 侧失败绝不阻塞或破坏 K 线推送——增量服务
 * 立即返回并在自己的线程池上执行，任何异常只记日志。
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class CandleNotifyListener implements SmartLifecycle {

    private final DataSourceProperties dataSourceProperties;
    private final CandleRepository candleRepository;
    private final CandlePushService candlePushService;
    private final ChartIncrementService chartIncrementService;
    private final JsonMapper jsonMapper;

    @Value("${tradepulse.marketdata.candle-notify-listener.enabled:true}")
    private boolean enabled;

    private final AtomicBoolean running = new AtomicBoolean(false);
    private volatile boolean listening;
    private volatile Thread listenerThread;
    private volatile Connection connection;

    /** True once LISTEN is registered on the current connection (no PG-side backlog exists). */
    public boolean isListening() {
        return listening;
    }

    @Override
    public void start() {
        if (!enabled || !running.compareAndSet(false, true)) {
            return;
        }
        listenerThread = Thread.ofVirtual().name("candle-notify-listener").start(this::listenLoop);
    }

    @Override
    public void stop() {
        running.set(false);
        Connection conn = this.connection;
        if (conn != null) {
            try {
                conn.close();
            } catch (Exception ignored) {
                // best effort: closing unblocks the poll loop
            }
        }
        Thread thread = listenerThread;
        if (thread != null) {
            try {
                thread.join(3000);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }
    }

    @Override
    public boolean isRunning() {
        return running.get();
    }

    private void listenLoop() {
        long backoffMillis = 1000;
        while (running.get()) {
            try (Connection conn =
                    DriverManager.getConnection(
                            dataSourceProperties.determineUrl(),
                            dataSourceProperties.determineUsername(),
                            dataSourceProperties.determinePassword())) {
                this.connection = conn;
                backoffMillis = 1000;
                try (Statement stmt = conn.createStatement()) {
                    stmt.execute("LISTEN candle_updated");
                }
                listening = true;
                log.info("Listening on PG channel candle_updated");
                pollNotifications(conn);
            } catch (Exception ex) {
                if (running.get()) {
                    log.warn(
                            "candle_updated listener connection lost, retrying in {}ms: {}",
                            backoffMillis,
                            ex.getMessage());
                }
            } finally {
                listening = false;
                this.connection = null;
            }
            if (running.get()) {
                try {
                    Thread.sleep(backoffMillis);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    return;
                }
                backoffMillis = Math.min(backoffMillis * 2, 30_000);
            }
        }
    }

    private void pollNotifications(Connection conn) throws Exception {
        PGConnection pgConnection = conn.unwrap(PGConnection.class);
        while (running.get()) {
            PGNotification[] notifications = pgConnection.getNotifications(1000);
            if (notifications == null) {
                continue;
            }
            for (PGNotification notification : notifications) {
                handleNotification(notification.getParameter());
            }
        }
    }

    void handleNotification(String payload) {
        try {
            JsonNode node = jsonMapper.readTree(payload);
            String instrumentId = node.path("instrumentId").asString(null);
            String interval = node.path("interval").asString(null);
            if (instrumentId == null || interval == null) {
                log.debug("Ignoring malformed candle_updated payload: {}", payload);
                return;
            }
            candleRepository
                    .findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(instrumentId, interval)
                    .ifPresent(
                            candle ->
                                    candlePushService.publish(CandleResponse.from(candle)));
            // K 线推送之后把通知交给图表增量服务（异步、失败不影响 K 线推送）
            Instant openTime = parseOpenTime(node);
            if (openTime != null) {
                try {
                    chartIncrementService.onCandleChanged(instrumentId, interval, openTime);
                } catch (Exception ex) {
                    log.debug("Failed to hand candle_updated to chart increment: {}", ex.getMessage());
                }
            }
        } catch (Exception ex) {
            log.warn("Failed to forward candle_updated notification: {}", ex.getMessage());
        }
    }

    private static Instant parseOpenTime(JsonNode node) {
        JsonNode openTime = node.get("openTime");
        if (openTime == null || openTime.isNull()) {
            return null;
        }
        String raw = openTime.asString("");
        if (raw.isBlank()) {
            return null;
        }
        try {
            return Instant.parse(raw);
        } catch (Exception ex) {
            return null;
        }
    }
}
