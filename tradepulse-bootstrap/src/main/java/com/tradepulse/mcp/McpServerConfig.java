package com.tradepulse.mcp;

import java.time.Duration;
import java.util.List;

import org.springframework.boot.web.servlet.ServletRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import io.modelcontextprotocol.json.McpJsonMapper;
import io.modelcontextprotocol.server.McpServer;
import io.modelcontextprotocol.server.McpServerFeatures;
import io.modelcontextprotocol.server.McpSyncServer;
import io.modelcontextprotocol.server.transport.HttpServletSseServerTransportProvider;
import io.modelcontextprotocol.server.transport.HttpServletStreamableServerTransportProvider;
import io.modelcontextprotocol.spec.McpSchema;
import jakarta.annotation.PreDestroy;
import lombok.RequiredArgsConstructor;
import tools.jackson.databind.json.JsonMapper;

@Configuration
@RequiredArgsConstructor
public class McpServerConfig {

    private McpSyncServer streamableServer;
    private McpSyncServer sseServer;
    private HttpServletStreamableServerTransportProvider streamableTransport;
    private HttpServletSseServerTransportProvider sseTransport;

    @Bean
    McpJsonMapper mcpJsonMapper(JsonMapper jsonMapper) {
        return new io.modelcontextprotocol.json.jackson3.JacksonMcpJsonMapper(jsonMapper);
    }

    @Bean
    HttpServletStreamableServerTransportProvider mcpStreamableTransport(McpJsonMapper mcpJsonMapper) {
        this.streamableTransport =
                HttpServletStreamableServerTransportProvider.builder()
                        .jsonMapper(mcpJsonMapper)
                        .mcpEndpoint("/mcp")
                        .contextExtractor(McpAuthSupport::extract)
                        .build();
        return this.streamableTransport;
    }

    @Bean
    ServletRegistrationBean<HttpServletStreamableServerTransportProvider> mcpStreamableServlet(
            HttpServletStreamableServerTransportProvider mcpStreamableTransport) {
        ServletRegistrationBean<HttpServletStreamableServerTransportProvider> bean =
                new ServletRegistrationBean<>(mcpStreamableTransport, "/mcp", "/mcp/*");
        bean.setName("tradepulseMcpStreamableServlet");
        bean.setLoadOnStartup(1);
        return bean;
    }

    @Bean
    HttpServletSseServerTransportProvider mcpSseTransport(McpJsonMapper mcpJsonMapper) {
        this.sseTransport =
                HttpServletSseServerTransportProvider.builder()
                        .jsonMapper(mcpJsonMapper)
                        .sseEndpoint("/sse")
                        .messageEndpoint("/message")
                        .contextExtractor(McpAuthSupport::extract)
                        .build();
        return this.sseTransport;
    }

    @Bean
    ServletRegistrationBean<HttpServletSseServerTransportProvider> mcpSseServlet(
            HttpServletSseServerTransportProvider mcpSseTransport) {
        ServletRegistrationBean<HttpServletSseServerTransportProvider> bean =
                new ServletRegistrationBean<>(mcpSseTransport, "/sse", "/sse/*", "/message", "/message/*");
        bean.setName("tradepulseMcpSseServlet");
        bean.setLoadOnStartup(1);
        return bean;
    }

    @Bean
    McpSyncServer mcpStreamableServer(
            HttpServletStreamableServerTransportProvider mcpStreamableTransport,
            McpToolBridge mcpToolBridge,
            McpJsonMapper mcpJsonMapper) {
        this.streamableServer =
                buildStreamable(mcpStreamableTransport, mcpToolBridge.toolSpecifications(), mcpJsonMapper);
        return this.streamableServer;
    }

    @Bean
    McpSyncServer mcpSseServer(
            HttpServletSseServerTransportProvider mcpSseTransport,
            McpToolBridge mcpToolBridge,
            McpJsonMapper mcpJsonMapper) {
        this.sseServer = buildSse(mcpSseTransport, mcpToolBridge.toolSpecifications(), mcpJsonMapper);
        return this.sseServer;
    }

    private static McpSyncServer buildStreamable(
            HttpServletStreamableServerTransportProvider transport,
            List<McpServerFeatures.SyncToolSpecification> tools,
            McpJsonMapper mcpJsonMapper) {
        return McpServer.sync(transport)
                .serverInfo("tradepulse", "0.1.0")
                .instructions(instructions())
                .capabilities(McpSchema.ServerCapabilities.builder().tools(false).build())
                .jsonMapper(mcpJsonMapper)
                .immediateExecution(true)
                .tools(tools)
                .build();
    }

    private static McpSyncServer buildSse(
            HttpServletSseServerTransportProvider transport,
            List<McpServerFeatures.SyncToolSpecification> tools,
            McpJsonMapper mcpJsonMapper) {
        return McpServer.sync(transport)
                .serverInfo("tradepulse", "0.1.0")
                .instructions(instructions())
                .capabilities(McpSchema.ServerCapabilities.builder().tools(false).build())
                .jsonMapper(mcpJsonMapper)
                .immediateExecution(true)
                .tools(tools)
                .build();
    }

    private static String instructions() {
        return "TradePulse product tools (read + safe writes; PAPER only; no exchange secrets). "
                + "Authenticate with Bearer JWT. "
                + "Streamable HTTP: POST /mcp. Legacy SSE: GET /sse + POST /message. "
                + "Tool results mirror /api/v1/agent/tools.";
    }

    @PreDestroy
    void closeMcpServers() {
        if (streamableServer != null) {
            streamableServer.close();
        }
        if (sseServer != null) {
            sseServer.close();
        }
        Duration timeout = Duration.ofSeconds(2);
        if (streamableTransport != null) {
            streamableTransport.closeGracefully().block(timeout);
        }
        if (sseTransport != null) {
            sseTransport.closeGracefully().block(timeout);
        }
    }
}
