package com.tradepulse.marketdata.ws;

import java.time.Instant;
import java.util.Map;

import org.springframework.http.server.ServerHttpRequest;
import org.springframework.http.server.ServerHttpResponse;
import org.springframework.http.server.ServletServerHttpRequest;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.WebSocketHandler;
import org.springframework.web.socket.server.HandshakeInterceptor;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.auth.security.JwtService;
import com.tradepulse.auth.security.ParsedAccessToken;

import lombok.RequiredArgsConstructor;

@Component
@RequiredArgsConstructor
public class MarketdataWsHandshakeInterceptor implements HandshakeInterceptor {

    private final JwtService jwtService;
    private final UserRepository userRepository;

    @Override
    public boolean beforeHandshake(
            ServerHttpRequest request,
            ServerHttpResponse response,
            WebSocketHandler wsHandler,
            Map<String, Object> attributes) {
        if (!(request instanceof ServletServerHttpRequest servletRequest)) {
            return false;
        }

        String token = servletRequest.getServletRequest().getParameter("access_token");
        if (token == null || token.isBlank()) {
            return false;
        }

        try {
            ParsedAccessToken parsed = jwtService.parse(token.trim());
            if (parsed.exp().isBefore(Instant.now())) {
                return false;
            }

            User user = userRepository.findByPublicId(parsed.subject()).orElse(null);
            if (user == null || user.getStatus() == UserStatus.DISABLED) {
                return false;
            }
            if (user.getTokenVersion() != parsed.ver()) {
                return false;
            }

            attributes.put(
                    MarketdataWsAttributes.PRINCIPAL,
                    new AuthUserPrincipal(
                            user.getPublicId(),
                            user.getId(),
                            user.getRole(),
                            user.getTokenVersion()));
            return true;
        } catch (IllegalArgumentException ex) {
            return false;
        }
    }

    @Override
    public void afterHandshake(
            ServerHttpRequest request,
            ServerHttpResponse response,
            WebSocketHandler wsHandler,
            Exception exception) {}
}
