package com.tradepulse.marketdata.ws;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.when;

import java.time.Duration;
import java.time.Instant;
import java.util.HashMap;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.server.ServerHttpRequest;
import org.springframework.http.server.ServletServerHttpRequest;
import org.springframework.http.server.ServletServerHttpResponse;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.JwtService;
import com.tradepulse.config.TradePulseProperties;

class MarketdataWsHandshakeInterceptorTest {

    private static final UUID USER_PUBLIC_ID = UUID.fromString("11111111-1111-1111-1111-111111111111");

    private JwtService jwtService;
    private UserRepository userRepository;
    private MarketdataWsHandshakeInterceptor interceptor;

    @BeforeEach
    void setUp() {
        var properties = new TradePulseProperties(
                "v1",
                new TradePulseProperties.PythonRuntime("http://localhost:8000"),
                new TradePulseProperties.Jwt(
                        "test-secret-at-least-32-chars-long!!",
                        Duration.ofMinutes(15),
                        Duration.ofDays(30)),
                new TradePulseProperties.Cors(List.of("http://localhost:5173")),
                new TradePulseProperties.Marketdata(null, null, null, null, null),
                null,
                null,
                null);
        jwtService = new JwtService(properties);
        userRepository = org.mockito.Mockito.mock(UserRepository.class);
        interceptor = new MarketdataWsHandshakeInterceptor(jwtService, userRepository);
    }

    @Test
    void missingAccessToken_rejectsHandshake() {
        var attributes = new HashMap<String, Object>();
        boolean accepted = interceptor.beforeHandshake(requestWithoutToken(), response(), null, attributes);

        assertThat(accepted).isFalse();
        assertThat(attributes).isEmpty();
    }

    @Test
    void invalidAccessToken_rejectsHandshake() {
        var attributes = new HashMap<String, Object>();
        boolean accepted =
                interceptor.beforeHandshake(requestWithToken("not-a-jwt"), response(), null, attributes);

        assertThat(accepted).isFalse();
        assertThat(attributes).isEmpty();
    }

    @Test
    void validAccessToken_acceptsHandshake() {
        String token = jwtService.createAccessToken(USER_PUBLIC_ID, "user@example.com", "USER", 1);
        User user = activeUser();
        when(userRepository.findByPublicId(USER_PUBLIC_ID)).thenReturn(Optional.of(user));

        var attributes = new HashMap<String, Object>();
        boolean accepted = interceptor.beforeHandshake(requestWithToken(token), response(), null, attributes);

        assertThat(accepted).isTrue();
        assertThat(attributes).containsKey(MarketdataWsAttributes.PRINCIPAL);
    }

    private static User activeUser() {
        User user = new User(
                USER_PUBLIC_ID,
                "user@example.com",
                "hash",
                UserRole.USER,
                UserStatus.ACTIVE,
                1,
                Instant.parse("2026-01-01T00:00:00Z"),
                Instant.parse("2026-01-01T00:00:00Z"));
        user.setId(42L);
        return user;
    }

    private static ServerHttpRequest requestWithoutToken() {
        return new ServletServerHttpRequest(new MockHttpServletRequest("GET", "/ws/marketdata"));
    }

    private static ServerHttpRequest requestWithToken(String token) {
        MockHttpServletRequest request = new MockHttpServletRequest("GET", "/ws/marketdata");
        request.addParameter("access_token", token);
        return new ServletServerHttpRequest(request);
    }

    private static ServletServerHttpResponse response() {
        return new ServletServerHttpResponse(new MockHttpServletResponse());
    }
}
