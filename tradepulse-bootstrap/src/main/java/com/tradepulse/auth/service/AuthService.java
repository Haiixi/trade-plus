package com.tradepulse.auth.service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.time.Instant;
import java.util.Base64;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.dto.request.ChangePasswordRequest;
import com.tradepulse.auth.dto.request.LoginRequest;
import com.tradepulse.auth.dto.request.RefreshRequest;
import com.tradepulse.auth.dto.request.RegisterRequest;
import com.tradepulse.auth.dto.response.TokenResponse;
import com.tradepulse.auth.dto.response.UserResponse;
import com.tradepulse.auth.domain.RefreshSession;
import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.RefreshSessionRepository;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.auth.security.JwtService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;
import com.tradepulse.config.TradePulseProperties;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class AuthService {

    private final UserRepository userRepository;
    private final RefreshSessionRepository refreshSessionRepository;
    private final PasswordEncoder passwordEncoder;
    private final JwtService jwtService;
    private final TradePulseProperties properties;
    private final SecureRandom secureRandom = new SecureRandom();

    @Transactional
    public TokenResponse register(RegisterRequest request) {
        validateEmailFormat(request.email());
        String email = normalizeEmail(request.email());
        if (userRepository.findByEmailIgnoreCase(email).isPresent()) {
            throw new ApiException(ErrorCode.EMAIL_TAKEN, HttpStatus.CONFLICT, "Email already registered")
                    .withMessageZh("该邮箱已注册");
        }

        Instant now = Instant.now();
        User user = new User(
                UUID.randomUUID(),
                email,
                passwordEncoder.encode(request.password()),
                UserRole.USER,
                UserStatus.ACTIVE,
                0,
                now,
                now);
        userRepository.save(user);

        return issueTokenPair(user);
    }

    @Transactional
    public TokenResponse login(LoginRequest request) {
        String email = normalizeEmail(request.email());
        User user = userRepository.findByEmailIgnoreCase(email)
                .orElseThrow(this::unauthorizedCredentials);

        if (!passwordEncoder.matches(request.password(), user.getPasswordHash())) {
            throw unauthorizedCredentials();
        }
        ensureActive(user);

        return issueTokenPair(user);
    }

    @Transactional
    public TokenResponse refresh(RefreshRequest request) {
        RefreshSession session = resolveActiveRefreshSession(request.refreshToken());
        User user = session.getUser();
        ensureActive(user);

        Instant now = Instant.now();
        session.setRevokedAt(now);
        refreshSessionRepository.save(session);

        return issueTokenPair(user);
    }

    @Transactional
    public void logout(AuthUserPrincipal principal, String refreshToken) {
        if (refreshToken == null || refreshToken.isBlank()) {
            return;
        }
        String tokenHash = hashToken(refreshToken);
        refreshSessionRepository.findByTokenHashAndRevokedAtIsNull(tokenHash).ifPresent(session -> {
            if (!session.getUser().getId().equals(principal.getUserId())) {
                return;
            }
            session.setRevokedAt(Instant.now());
            refreshSessionRepository.save(session);
        });
    }

    @Transactional
    public void logoutAll(AuthUserPrincipal principal) {
        User user = requireUser(principal.getUserId());
        revokeAllAndBumpVersion(user);
    }

    @Transactional
    public void changePassword(AuthUserPrincipal principal, ChangePasswordRequest request) {
        User user = requireUser(principal.getUserId());
        if (!passwordEncoder.matches(request.oldPassword(), user.getPasswordHash())) {
            throw new ApiException(ErrorCode.UNAUTHORIZED, HttpStatus.UNAUTHORIZED, "Invalid credentials")
                    .withMessageZh("原密码不正确");
        }
        Instant now = Instant.now();
        user.setPasswordHash(passwordEncoder.encode(request.newPassword()));
        user.setUpdatedAt(now);
        revokeAllAndBumpVersion(user);
    }

    @Transactional(readOnly = true)
    public UserResponse me(AuthUserPrincipal principal) {
        return UserResponse.from(requireUser(principal.getUserId()));
    }

    private TokenResponse issueTokenPair(User user) {
        String accessToken = jwtService.createAccessToken(
                user.getPublicId(),
                user.getEmail(),
                user.getRole().name(),
                user.getTokenVersion());
        String refreshToken = createRefreshToken(user);
        long expiresIn = properties.jwt().accessTtl().toSeconds();
        return TokenResponse.of(accessToken, refreshToken, expiresIn, UserResponse.from(user));
    }

    private String createRefreshToken(User user) {
        byte[] bytes = new byte[32];
        secureRandom.nextBytes(bytes);
        String refreshToken = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);

        Instant now = Instant.now();
        RefreshSession session = new RefreshSession(
                user,
                hashToken(refreshToken),
                now.plus(properties.jwt().refreshTtl()),
                now);
        refreshSessionRepository.save(session);

        return refreshToken;
    }

    private RefreshSession resolveActiveRefreshSession(String refreshToken) {
        String tokenHash = hashToken(refreshToken);
        RefreshSession session = refreshSessionRepository.findByTokenHash(tokenHash)
                .orElseThrow(() -> new ApiException(
                        ErrorCode.REFRESH_REVOKED, HttpStatus.UNAUTHORIZED, "Refresh token revoked")
                        .withMessageZh("刷新令牌已被吊销"));

        if (session.getRevokedAt() != null) {
            throw new ApiException(ErrorCode.REFRESH_REVOKED, HttpStatus.UNAUTHORIZED, "Refresh token revoked")
                    .withMessageZh("刷新令牌已被吊销");
        }
        if (session.getExpiresAt().isBefore(Instant.now())) {
            throw new ApiException(ErrorCode.REFRESH_EXPIRED, HttpStatus.UNAUTHORIZED, "Refresh token expired")
                    .withMessageZh("刷新令牌已过期");
        }
        return session;
    }

    private void revokeAllAndBumpVersion(User user) {
        Instant now = Instant.now();
        List<RefreshSession> sessions = refreshSessionRepository.findByUserIdAndRevokedAtIsNull(user.getId());
        for (RefreshSession session : sessions) {
            session.setRevokedAt(now);
        }
        refreshSessionRepository.saveAll(sessions);
        user.setTokenVersion(user.getTokenVersion() + 1);
        user.setUpdatedAt(now);
        userRepository.save(user);
    }

    private User requireUser(Long userId) {
        return userRepository.findById(userId)
                .orElseThrow(() -> new ApiException(
                        ErrorCode.UNAUTHORIZED, HttpStatus.UNAUTHORIZED, "Authentication required")
                        .withMessageZh("需要登录"));
    }

    private void ensureActive(User user) {
        if (user.getStatus() != UserStatus.ACTIVE) {
            throw new ApiException(ErrorCode.USER_DISABLED, HttpStatus.UNAUTHORIZED, "User is disabled")
                    .withMessageZh("账号已被禁用");
        }
    }

    private void validateEmailFormat(String email) {
        if (email == null || !email.contains("@")) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "Invalid email")
                    .withMessageZh("邮箱格式不正确");
        }
    }

    private static String normalizeEmail(String email) {
        return email.trim().toLowerCase(Locale.ROOT);
    }

    private ApiException unauthorizedCredentials() {
        return new ApiException(ErrorCode.UNAUTHORIZED, HttpStatus.UNAUTHORIZED, "Invalid credentials")
                .withMessageZh("邮箱或密码不正确");
    }

    static String hashToken(String token) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(token.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(hash);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 not available", e);
        }
    }
}
