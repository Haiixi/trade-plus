package com.tradepulse.marketdata.ws;

import org.springframework.stereotype.Component;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.handler.TextWebSocketHandler;

import com.tradepulse.chart.ws.ChartWsDispatcher;
import com.tradepulse.marketdata.ws.dto.WsClientMessage;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Slf4j
@Component
@RequiredArgsConstructor
public class MarketdataWsHandler extends TextWebSocketHandler {

    private final CandlePushService candlePushService;
    private final ChartWsDispatcher chartWsDispatcher;
    private final JsonMapper jsonMapper;

    /**
     * public（放宽继承的 protected）仅为测试直连；正常流量由 WebSocket 容器回调。
     */
    @Override
    public void handleTextMessage(WebSocketSession session, TextMessage message) throws Exception {
        try {
            dispatch(session, message);
        } catch (Exception ex) {
            // Malformed client frames must not tear down the session.
            log.debug("Ignoring malformed marketdata WS message: {}", ex.getMessage());
        }
    }

    private void dispatch(WebSocketSession session, TextMessage message) throws Exception {
        // 先按 type 键分流：图表协议帧（type 键）→ chart 分发器；其余走原有 action 协议
        JsonNode payload = jsonMapper.readTree(message.getPayload());
        JsonNode type = payload.get("type");
        if (type != null && !type.isNull()) {
            chartWsDispatcher.handle(session, payload);
            return;
        }
        WsClientMessage clientMessage = jsonMapper.readValue(message.getPayload(), WsClientMessage.class);
        if (clientMessage.action() == null
                || clientMessage.instrumentId() == null
                || clientMessage.instrumentId().isBlank()
                || clientMessage.interval() == null
                || clientMessage.interval().isBlank()) {
            return;
        }

        SubscriptionKey key = new SubscriptionKey(clientMessage.instrumentId(), clientMessage.interval());
        switch (clientMessage.action()) {
            case "subscribe" -> candlePushService.subscribe(session, key);
            case "unsubscribe" -> candlePushService.unsubscribe(session, key);
            default -> {
                // ignore unknown actions
            }
        }
    }

    @Override
    public void afterConnectionClosed(WebSocketSession session, CloseStatus status) {
        candlePushService.removeSession(session);
        chartWsDispatcher.handleDisconnect(session);
    }
}
