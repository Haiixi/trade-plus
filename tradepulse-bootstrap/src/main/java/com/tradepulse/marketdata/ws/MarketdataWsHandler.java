package com.tradepulse.marketdata.ws;

import org.springframework.stereotype.Component;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.handler.TextWebSocketHandler;

import com.tradepulse.marketdata.ws.dto.WsClientMessage;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.json.JsonMapper;

@Slf4j
@Component
@RequiredArgsConstructor
public class MarketdataWsHandler extends TextWebSocketHandler {

    private final CandlePushService candlePushService;
    private final JsonMapper jsonMapper;

    @Override
    protected void handleTextMessage(WebSocketSession session, TextMessage message) throws Exception {
        try {
            dispatch(session, message);
        } catch (Exception ex) {
            // Malformed client frames must not tear down the session.
            log.debug("Ignoring malformed marketdata WS message: {}", ex.getMessage());
        }
    }

    private void dispatch(WebSocketSession session, TextMessage message) throws Exception {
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
    }
}
