package com.tradepulse.auth.security;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Date;
import java.util.UUID;

import com.nimbusds.jose.JOSEException;
import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.JWSVerifier;
import com.nimbusds.jose.crypto.MACSigner;
import com.nimbusds.jose.crypto.MACVerifier;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import com.tradepulse.config.TradePulseProperties;

public class JwtService {

    private final byte[] secret;
    private final java.time.Duration accessTtl;

    public JwtService(TradePulseProperties properties) {
        this.secret = properties.jwt().secret().getBytes(StandardCharsets.UTF_8);
        this.accessTtl = properties.jwt().accessTtl();
    }

    public String createAccessToken(UUID subject, String email, String role, int tokenVersion) {
        Instant now = Instant.now();
        Instant exp = now.plus(accessTtl);

        JWTClaimsSet claims = new JWTClaimsSet.Builder()
                .subject(subject.toString())
                .claim("email", email)
                .claim("role", role)
                .claim("ver", tokenVersion)
                .issueTime(Date.from(now))
                .expirationTime(Date.from(exp))
                .build();

        try {
            SignedJWT jwt = new SignedJWT(new JWSHeader(JWSAlgorithm.HS256), claims);
            jwt.sign(new MACSigner(secret));
            return jwt.serialize();
        } catch (JOSEException e) {
            throw new IllegalStateException("Failed to sign JWT", e);
        }
    }

    public ParsedAccessToken parse(String token) {
        try {
            SignedJWT jwt = SignedJWT.parse(token);
            JWSVerifier verifier = new MACVerifier(secret);
            if (!jwt.verify(verifier)) {
                throw new IllegalArgumentException("Invalid JWT signature");
            }

            JWTClaimsSet claims = jwt.getJWTClaimsSet();
            return new ParsedAccessToken(
                    UUID.fromString(claims.getSubject()),
                    (String) claims.getClaim("email"),
                    (String) claims.getClaim("role"),
                    ((Number) claims.getClaim("ver")).intValue(),
                    claims.getExpirationTime().toInstant());
        } catch (Exception e) {
            throw new IllegalArgumentException("Invalid JWT", e);
        }
    }
}
