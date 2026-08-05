package com.tradepulse.marketdata.ws;

import org.springframework.context.annotation.Configuration;
import org.springframework.web.socket.config.annotation.EnableWebSocket;
import org.springframework.web.socket.config.annotation.WebSocketConfigurer;
import org.springframework.web.socket.config.annotation.WebSocketHandlerRegistry;

import com.tradepulse.config.TradePulseProperties;

import lombok.RequiredArgsConstructor;

@Configuration
@EnableWebSocket
@RequiredArgsConstructor
public class MarketdataWsConfig implements WebSocketConfigurer {

    private final MarketdataWsHandler marketdataWsHandler;
    private final MarketdataWsHandshakeInterceptor handshakeInterceptor;
    private final TradePulseProperties properties;

    @Override
    public void registerWebSocketHandlers(WebSocketHandlerRegistry registry) {
        registry.addHandler(marketdataWsHandler, "/ws/marketdata")
                .addInterceptors(handshakeInterceptor)
                .setAllowedOrigins(properties.cors().allowedOrigins().toArray(String[]::new));
    }
}
