package com.tradepulse.chart.ws;

import java.io.IOException;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;

/**
 * 共享的按会话串行化发送助手：以 WS session 自身为锁，保证 candle 帧与 chart 帧对同一条
 * 连接的写入互斥（并发 sendMessage 会破坏帧边界）。连接已关闭时静默跳过，IOException
 * 只记 debug（推送失败不断链路）。
 */
public final class WsSessionSend {

    private static final Logger log = LoggerFactory.getLogger(WsSessionSend.class);

    private WsSessionSend() {}

    public static void send(WebSocketSession session, String json) {
        try {
            synchronized (session) {
                if (session.isOpen()) {
                    session.sendMessage(new TextMessage(json));
                }
            }
        } catch (IOException ex) {
            log.debug("Failed to send WS frame to session {}: {}", session.getId(), ex.getMessage());
        }
    }
}
