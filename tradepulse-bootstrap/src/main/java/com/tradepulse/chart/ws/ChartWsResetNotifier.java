package com.tradepulse.chart.ws;

import org.springframework.stereotype.Component;
import org.springframework.web.socket.WebSocketSession;

import com.tradepulse.chart.service.ChartSession;
import com.tradepulse.chart.service.ChartSessionRemovalListener;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.json.JsonMapper;

/**
 * 会话移除 → WS reset 桥：DELETE（SESSION_CLOSED）与回收（SESSION_EXPIRED）在会话移除前
 * 向订阅者发送 {@code chart.reset {action:"session"}}（客户端重建会话）并清空该会话订阅。
 * 仅依赖订阅登记与 JsonMapper，不反向依赖 dispatcher/registry，避免循环 Bean 依赖。
 */
@Component
@RequiredArgsConstructor
public class ChartWsResetNotifier implements ChartSessionRemovalListener {

    private final ChartWsSubscriptions subscriptions;
    private final JsonMapper jsonMapper;

    @Override
    public void onSessionRemoved(ChartSession session, String resetReason) {
        String frame = ChartWsFrames.reset(
                jsonMapper, session.sessionId(), session.epoch(), resetReason, ChartWsFrames.ACTION_SESSION);
        for (WebSocketSession ws : subscriptions.subscribersOf(session.sessionId())) {
            WsSessionSend.send(ws, frame);
        }
        subscriptions.dropChartSession(session.sessionId());
    }
}
