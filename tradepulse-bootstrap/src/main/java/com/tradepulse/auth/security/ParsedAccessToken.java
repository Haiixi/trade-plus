package com.tradepulse.auth.security;

import java.time.Instant;
import java.util.UUID;

public record ParsedAccessToken(
        UUID subject,
        String email,
        String role,
        int ver,
        Instant exp) {
}
