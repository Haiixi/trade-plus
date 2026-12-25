package com.tradepulse.chart.ws;

import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

import org.springframework.stereotype.Component;
import org.springframework.web.socket.WebSocketSession;

/**
 * 图表会话订阅登记：chart sessionId → 订阅的 WS 会话集合，及反向索引（WS 会话 id →
 * chart sessionId 集合）。连接关闭与订阅取消时双向清理；广播方（增量服务）在持有
 * chart 会话锁的情况下取快照发送。
 */
@Component
public class ChartWsSubscriptions {

    private final Map<String, Set<WebSocketSession>> byChartSession = new ConcurrentHashMap<>();
    private final Map<String, Set<String>> chartSessionsByWs = new ConcurrentHashMap<>();

    public void add(String chartSessionId, WebSocketSession ws) {
        byChartSession.computeIfAbsent(chartSessionId, ignored -> ConcurrentHashMap.newKeySet()).add(ws);
        chartSessionsByWs.computeIfAbsent(ws.getId(), ignored -> ConcurrentHashMap.newKeySet()).add(chartSessionId);
    }

    public void remove(String chartSessionId, WebSocketSession ws) {
        Set<WebSocketSession> sessions = byChartSession.get(chartSessionId);
        if (sessions != null) {
            sessions.remove(ws);
            if (sessions.isEmpty()) {
                byChartSession.remove(chartSessionId, sessions);
            }
        }
        Set<String> ids = chartSessionsByWs.get(ws.getId());
        if (ids != null) {
            ids.remove(chartSessionId);
        }
    }

    /** WS 连接关闭：摘除该连接的全部图表订阅。 */
    public void dropWsSession(WebSocketSession ws) {
        Set<String> ids = chartSessionsByWs.remove(ws.getId());
        if (ids == null) {
            return;
        }
        for (String chartSessionId : ids) {
            Set<WebSocketSession> sessions = byChartSession.get(chartSessionId);
            if (sessions != null) {
                sessions.remove(ws);
                if (sessions.isEmpty()) {
                    byChartSession.remove(chartSessionId, sessions);
                }
            }
        }
    }

    /** 图表会话被删除/回收：清空其订阅者与反向索引。 */
    public void dropChartSession(String chartSessionId) {
        Set<WebSocketSession> sessions = byChartSession.remove(chartSessionId);
        if (sessions == null) {
            return;
        }
        for (WebSocketSession ws : sessions) {
            Set<String> ids = chartSessionsByWs.get(ws.getId());
            if (ids != null) {
                ids.remove(chartSessionId);
            }
        }
    }

    /** 订阅者快照（调用方通常持有 chart 会话锁遍历发送）。 */
    public List<WebSocketSession> subscribersOf(String chartSessionId) {
        Set<WebSocketSession> sessions = byChartSession.get(chartSessionId);
        return sessions == null ? List.of() : List.copyOf(sessions);
    }
}
