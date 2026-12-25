package com.tradepulse.auth.security;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import com.tradepulse.config.TradePulseProperties;

class JwtServiceTest {

    private JwtService jwtService;
    private UUID userPublicId;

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
        jwtService = new JwtService(properties);
        userPublicId = UUID.fromString("550e8400-e29b-41d4-a716-446655440000");
    }

    @Test
    void createAndParse_roundTrip_includesVerClaim() {
        String token = jwtService.createAccessToken(userPublicId, "user@example.com", "USER", 3);

        ParsedAccessToken parsed = jwtService.parse(token);

        assertThat(parsed.subject()).isEqualTo(userPublicId);
        assertThat(parsed.email()).isEqualTo("user@example.com");
        assertThat(parsed.role()).isEqualTo("USER");
        assertThat(parsed.ver()).isEqualTo(3);
        assertThat(parsed.exp()).isAfter(Instant.now());
    }
}
