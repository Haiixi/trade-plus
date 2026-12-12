package com.tradepulse.auth.security;

import java.io.IOException;
import java.time.Instant;

import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.filter.OncePerRequestFilter;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.web.ErrorCode;
import com.tradepulse.web.ErrorResponse;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import lombok.RequiredArgsConstructor;
import tools.jackson.databind.json.JsonMapper;

@RequiredArgsConstructor
public class JwtAuthenticationFilter extends OncePerRequestFilter {

    private final JwtService jwtService;
    private final UserRepository userRepository;
    private final JsonMapper jsonMapper;

    @Override
    protected void doFilterInternal(
            HttpServletRequest request,
            HttpServletResponse response,
            FilterChain filterChain) throws ServletException, IOException {
        String header = request.getHeader(HttpHeaders.AUTHORIZATION);
        if (header == null || !header.startsWith("Bearer ")) {
            filterChain.doFilter(request, response);
            return;
        }

        String token = header.substring(7).trim();
        if (token.isEmpty()) {
            filterChain.doFilter(request, response);
            return;
        }

        boolean permitAll = isPermitAllPath(request);

        try {
            ParsedAccessToken parsed = jwtService.parse(token);
            if (parsed.exp().isBefore(Instant.now())) {
                if (permitAll) {
                    filterChain.doFilter(request, response);
                    return;
                }
                writeUnauthorized(response, ErrorCode.UNAUTHORIZED, "Access token expired");
                return;
            }

            User user = userRepository.findByPublicId(parsed.subject()).orElse(null);
            if (user == null) {
                if (permitAll) {
                    filterChain.doFilter(request, response);
                    return;
                }
                writeUnauthorized(response, ErrorCode.UNAUTHORIZED, "Invalid access token");
                return;
            }

            if (user.getStatus() == UserStatus.DISABLED) {
                if (permitAll) {
                    filterChain.doFilter(request, response);
                    return;
                }
                writeUnauthorized(response, ErrorCode.USER_DISABLED, "User is disabled");
                return;
            }

            if (user.getTokenVersion() != parsed.ver()) {
                if (permitAll) {
                    filterChain.doFilter(request, response);
                    return;
                }
                writeUnauthorized(response, ErrorCode.TOKEN_VERSION_MISMATCH, "Token version mismatch");
                return;
            }

            AuthUserPrincipal principal = new AuthUserPrincipal(
                    user.getPublicId(),
                    user.getId(),
                    user.getRole(),
                    user.getTokenVersion());
            UsernamePasswordAuthenticationToken authentication =
                    new UsernamePasswordAuthenticationToken(principal, null, principal.getAuthorities());
            SecurityContextHolder.getContext().setAuthentication(authentication);
            filterChain.doFilter(request, response);
        } catch (IllegalArgumentException ex) {
            if (permitAll) {
                filterChain.doFilter(request, response);
                return;
            }
            writeUnauthorized(response, ErrorCode.UNAUTHORIZED, "Invalid access token");
        }
    }

    /**
     * Mirrors {@code SecurityConfig} permitAll rules so stale Bearer tokens do not block public routes.
     */
    private static boolean isPermitAllPath(HttpServletRequest request) {
        String path = request.getRequestURI();
        String method = request.getMethod();

        if ("POST".equals(method)
                && ("/api/v1/auth/register".equals(path)
                        || "/api/v1/auth/login".equals(path)
                        || "/api/v1/auth/refresh".equals(path))) {
            return true;
        }
        if ("GET".equals(method)
                && ("/actuator/health".equals(path) || "/actuator/info".equals(path))) {
            return true;
        }
        // 指标端点不是公开路径：带令牌就校验（无效 401），不带则交给安全配置返回 401
        if (path.startsWith("/actuator/metrics")) {
            return false;
        }
        return !path.startsWith("/api/v1/");
    }

    private void writeUnauthorized(HttpServletResponse response, ErrorCode code, String message)
            throws IOException {
        response.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
        response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        jsonMapper.writeValue(
                response.getOutputStream(),
                new ErrorResponse(code.name(), message));
    }
}
