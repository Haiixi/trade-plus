package com.tradepulse.mcp;

import java.util.Map;

import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;

import com.tradepulse.auth.security.AuthUserPrincipal;

import io.modelcontextprotocol.common.McpTransportContext;
import io.modelcontextprotocol.server.McpSyncServerExchange;
import jakarta.servlet.http.HttpServletRequest;

final class McpAuthSupport {

    static final String PRINCIPAL_KEY = "authUserPrincipal";

    private McpAuthSupport() {}

    static McpTransportContext extract(HttpServletRequest request) {
        AuthUserPrincipal principal = currentPrincipal();
        if (principal == null) {
            return McpTransportContext.EMPTY;
        }
        return McpTransportContext.create(Map.of(PRINCIPAL_KEY, principal));
    }

    static AuthUserPrincipal requirePrincipal(McpSyncServerExchange exchange) {
        Object fromCtx = exchange.transportContext().get(PRINCIPAL_KEY);
        if (fromCtx instanceof AuthUserPrincipal principal) {
            return principal;
        }
        AuthUserPrincipal fromSecurity = currentPrincipal();
        if (fromSecurity != null) {
            return fromSecurity;
        }
        throw new IllegalStateException("Authentication required");
    }

    private static AuthUserPrincipal currentPrincipal() {
        Authentication authentication = SecurityContextHolder.getContext().getAuthentication();
        if (authentication != null && authentication.getPrincipal() instanceof AuthUserPrincipal principal) {
            return principal;
        }
        return null;
    }
}
