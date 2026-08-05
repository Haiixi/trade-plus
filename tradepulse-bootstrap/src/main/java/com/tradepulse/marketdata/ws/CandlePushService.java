package com.tradepulse.marketdata.ws;

import java.io.IOException;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

import org.springframework.stereotype.Service;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;

import com.tradepulse.marketdata.dto.response.CandleResponse;
import com.tradepulse.marketdata.ws.dto.WsCandleMessage;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.json.JsonMapper;

@Service
@RequiredArgsConstructor
@Slf4j
public class CandlePushService {

    private final JsonMapper jsonMapper;
    private final ConcurrentHashMap<SubscriptionKey, Set<WebSocketSession>> subscriptions =
            new ConcurrentHashMap<>();
    private final ConcurrentHashMap<String, Set<SubscriptionKey>> sessionSubscriptions =
            new ConcurrentHashMap<>();

    public void subscribe(WebSocketSession session, SubscriptionKey key) {
        subscriptions.computeIfAbsent(key, ignored -> ConcurrentHashMap.newKeySet()).add(session);
        sessionSubscriptions.computeIfAbsent(session.getId(), ignored -> ConcurrentHashMap.newKeySet()).add(key);
    }

    public void unsubscribe(WebSocketSession session, SubscriptionKey key) {
        Set<WebSocketSession> sessions = subscriptions.get(key);
        if (sessions != null) {
            sessions.remove(session);
            if (sessions.isEmpty()) {
                subscriptions.remove(key, sessions);
            }
        }
        Set<SubscriptionKey> keys = sessionSubscriptions.get(session.getId());
        if (keys != null) {
            keys.remove(key);
        }
    }

    public void removeSession(WebSocketSession session) {
        Set<SubscriptionKey> keys = sessionSubscriptions.remove(session.getId());
        if (keys == null) {
            return;
        }
        for (SubscriptionKey key : keys) {
            Set<WebSocketSession> sessions = subscriptions.get(key);
            if (sessions != null) {
                sessions.remove(session);
                if (sessions.isEmpty()) {
                    subscriptions.remove(key, sessions);
                }
            }
        }
    }

    public void publish(CandleResponse candle) {
        SubscriptionKey key = new SubscriptionKey(candle.instrumentId(), candle.interval());
        Set<WebSocketSession> sessions = subscriptions.get(key);
        if (sessions == null || sessions.isEmpty()) {
            return;
        }

        String payload;
        try {
            payload = jsonMapper.writeValueAsString(WsCandleMessage.candle(candle));
        } catch (Exception e) {
            log.warn("Failed to serialize candle push for {}", key, e);
            return;
        }

        for (WebSocketSession session : sessions) {
            if (!session.isOpen()) {
                continue;
            }
            try {
                session.sendMessage(new TextMessage(payload));
            } catch (IOException e) {
                log.debug("Failed to send candle push to session {}", session.getId(), e);
            }
        }
    }
}
