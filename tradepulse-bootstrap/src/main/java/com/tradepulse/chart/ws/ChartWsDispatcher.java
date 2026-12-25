package com.tradepulse.chart.ws;

import java.util.List;
import java.util.Map;

import org.springframework.stereotype.Component;
import org.springframework.web.socket.WebSocketSession;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.chart.service.ChartSession;
import com.tradepulse.chart.service.ChartSessionRegistry;
import com.tradepulse.marketdata.ws.MarketdataWsAttributes;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 图表 WS 协议分发器（/ws/marketdata 上 {@code type} 键帧的归属）。同一连接上旧行情协议
 * （{@code action} 键）仍由 MarketdataWsHandler 处理，本类只接 chart.* 帧。
 *
 * <p>订阅语义：校验形状 → 会话属主校验（NOT_FOUND / SESSION_EXPIRED）→ 历史会话拒绝
 * （HISTORICAL_SESSION）→ 持会话锁登记订阅 + 发送 chart.subscribed + 按 afterRevision 补发
 * 缓冲 patch；epoch 不一致、afterRevision 超前或缓冲不再覆盖补发区间时发 chart.reset
 * {REPLAY_EXPIRED, snapshot}。登记与补发在同一锁内完成，实时 patch 不会插队。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class ChartWsDispatcher {

    private final ChartSessionRegistry registry;
    private final ChartWsSubscriptions subscriptions;
    private final JsonMapper jsonMapper;

    /** type 键帧入口（MarketdataWsHandler 分流）。任何异常都不关闭连接。 */
    public void handle(WebSocketSession ws, JsonNode payload) {
        try {
            String type = payload.path("type").asString("");
            switch (type) {
                case "chart.subscribe" -> handleSubscribe(ws, payload);
                case "chart.unsubscribe" -> handleUnsubscribe(ws, payload);
                default ->
                        sendError(ws, textOrNull(payload, "sessionId"), "VALIDATION_ERROR",
                                "unknown chart frame type: " + type);
            }
        } catch (Exception ex) {
            log.debug("Rejected chart WS frame: {}", ex.getMessage());
            sendError(ws, textOrNull(payload, "sessionId"), "VALIDATION_ERROR", "malformed chart frame");
        }
    }

    /** 连接关闭：摘除该连接的全部图表订阅（由 MarketdataWsHandler.afterConnectionClosed 调用）。 */
    public void handleDisconnect(WebSocketSession ws) {
        subscriptions.dropWsSession(ws);
    }

    // ------------------------------------------------------------------
    // chart.subscribe

    private void handleSubscribe(WebSocketSession ws, JsonNode payload) {
        AuthUserPrincipal principal = principalOf(ws);
        String sessionId = textOrNull(payload, "sessionId");
        if (principal == null) {
            sendError(ws, sessionId, "VALIDATION_ERROR", "unauthenticated connection");
            return;
        }
        String epoch = textOrNull(payload, "epoch");
        JsonNode afterNode = payload.get("afterRevision");
        long afterRevision = afterNode != null && afterNode.isNumber() ? afterNode.asLong(-1) : -1;
        if (sessionId == null || sessionId.isBlank()) {
            sendError(ws, sessionId, "VALIDATION_ERROR", "sessionId is required");
            return;
        }
        if (epoch == null || epoch.isBlank()) {
            sendError(ws, sessionId, "VALIDATION_ERROR", "epoch is required");
            return;
        }
        if (afterRevision < 0) {
            sendError(ws, sessionId, "VALIDATION_ERROR", "afterRevision must be an integer >= 0");
            return;
        }
        ChartSession session = registry.findOwned(principal.getUserId(), sessionId);
        if (session == null) {
            if (registry.hasOwnerTombstone(principal.getUserId(), sessionId)) {
                sendError(ws, sessionId, "SESSION_EXPIRED", "chart session has expired");
            } else {
                sendError(ws, sessionId, "NOT_FOUND", "Chart session not found");
            }
            return;
        }
        if (session.historical()) {
            sendError(ws, sessionId, "HISTORICAL_SESSION",
                    "historical (asOf) sessions are read-only and not streamable");
            return;
        }
        synchronized (session.lock()) {
            long head = session.revision();
            String currentEpoch = session.epoch();
            List<ChartSession.ReplayPatch> replay = session.replayPatches().stream()
                    .filter(p -> p.revision() > afterRevision)
                    .toList();
            boolean covered = afterRevision == head
                    || (!replay.isEmpty() && replay.getFirst().revision() == afterRevision + 1);
            if (!currentEpoch.equals(epoch) || afterRevision > head || !covered) {
                WsSessionSend.send(ws, ChartWsFrames.reset(
                        jsonMapper, sessionId, currentEpoch, ChartWsFrames.RESET_REPLAY_EXPIRED,
                        ChartWsFrames.ACTION_SNAPSHOT));
                return;
            }
            subscriptions.add(sessionId, ws);
            WsSessionSend.send(ws, ChartWsFrames.subscribed(jsonMapper, sessionId, currentEpoch, afterRevision, head));
            for (ChartSession.ReplayPatch patch : replay) {
                WsSessionSend.send(ws, patch.json());
            }
        }
    }

    // ------------------------------------------------------------------
    // chart.unsubscribe

    private void handleUnsubscribe(WebSocketSession ws, JsonNode payload) {
        String sessionId = textOrNull(payload, "sessionId");
        if (sessionId == null || sessionId.isBlank()) {
            sendError(ws, sessionId, "VALIDATION_ERROR", "sessionId is required");
            return;
        }
        subscriptions.remove(sessionId, ws);
        WsSessionSend.send(ws, ChartWsFrames.unsubscribed(jsonMapper, sessionId));
    }

    // ------------------------------------------------------------------
    // helpers

    private static AuthUserPrincipal principalOf(WebSocketSession ws) {
        Map<String, Object> attributes = ws.getAttributes();
        if (attributes == null) {
            return null;
        }
        Object principal = attributes.get(MarketdataWsAttributes.PRINCIPAL);
        return principal instanceof AuthUserPrincipal authPrincipal ? authPrincipal : null;
    }

    private static String textOrNull(JsonNode payload, String field) {
        JsonNode node = payload.get(field);
        return node == null || node.isNull() ? null : node.asString(null);
    }

    private void sendError(WebSocketSession ws, String sessionId, String code, String message) {
        WsSessionSend.send(ws, ChartWsFrames.error(jsonMapper, sessionId, code, message));
    }
}
