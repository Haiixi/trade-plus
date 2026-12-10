package com.tradepulse.auth.security;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.config.TradePulseProperties;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletRequest;
import jakarta.servlet.ServletResponse;
import tools.jackson.databind.json.JsonMapper;

class JwtAuthenticationFilterTest {

    private JwtAuthenticationFilter filter;
    private AtomicBoolean chainContinued;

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
                new TradePulseProperties.CnPostMarket(false, null),
                null,
                null);
        JwtService jwtService = new JwtService(properties);
        UserRepository userRepository = null; // not reached when JWT parse fails
        filter = new JwtAuthenticationFilter(jwtService, userRepository, JsonMapper.builder().build());
        chainContinued = new AtomicBoolean(false);
    }

    @Test
    void invalidBearerOnPublicLoginPath_continuesFilterChain() throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest("POST", "/api/v1/auth/login");
        request.addHeader("Authorization", "Bearer not-a-jwt");
        MockHttpServletResponse response = new MockHttpServletResponse();

        filter.doFilter(request, response, recordingChain());

        assertThat(chainContinued).isTrue();
        assertThat(response.getStatus()).isEqualTo(200);
    }

    @Test
    void invalidBearerOnProtectedPath_returnsUnauthorized() throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest("GET", "/api/v1/auth/me");
        request.addHeader("Authorization", "Bearer not-a-jwt");
        MockHttpServletResponse response = new MockHttpServletResponse();

        filter.doFilter(request, response, recordingChain());

        assertThat(chainContinued).isFalse();
        assertThat(response.getStatus()).isEqualTo(401);
        assertThat(response.getContentAsString()).contains("UNAUTHORIZED");
    }

    private FilterChain recordingChain() {
        return (ServletRequest request, ServletResponse response) -> chainContinued.set(true);
    }
}
