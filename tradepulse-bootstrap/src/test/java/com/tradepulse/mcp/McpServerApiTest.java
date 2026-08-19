package com.tradepulse.mcp;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = "server.shutdown=immediate")
@AutoConfigureMockMvc
class McpServerApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final Pattern SSE_DATA = Pattern.compile("(?m)^data:\\s*(.+)$");

    @LocalServerPort
    private int port;

    @Autowired
    private MockMvc mockMvc;

    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build();

    @Test
    void mcp_withoutToken_returnsUnauthorized() throws Exception {
        HttpRequest request =
                HttpRequest.newBuilder(URI.create(baseUrl() + "/mcp"))
                        .timeout(Duration.ofSeconds(10))
                        .header(HttpHeaders.CONTENT_TYPE, MediaType.APPLICATION_JSON_VALUE)
                        .header(HttpHeaders.ACCEPT, "application/json, text/event-stream")
                        .POST(HttpRequest.BodyPublishers.ofString(initializeBody()))
                        .build();

        HttpResponse<String> response = http.send(request, HttpResponse.BodyHandlers.ofString());
        assertThat(response.statusCode()).isEqualTo(401);
    }

    @Test
    void sse_withoutToken_returnsUnauthorized() throws Exception {
        HttpRequest request =
                HttpRequest.newBuilder(URI.create(baseUrl() + "/sse"))
                        .timeout(Duration.ofSeconds(5))
                        .header(HttpHeaders.ACCEPT, "text/event-stream")
                        .GET()
                        .build();
        HttpResponse<String> response = http.send(request, HttpResponse.BodyHandlers.ofString());
        assertThat(response.statusCode()).isEqualTo(401);
    }

    @Test
    void sse_listTools_andCallListStrategies() throws Exception {
        String token = loginAccessToken();

        var transport =
                io.modelcontextprotocol.client.transport.HttpClientSseClientTransport.builder(baseUrl())
                        .sseEndpoint("/sse")
                        .customizeRequest(
                                builder -> builder.header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .build();

        try (var client =
                io.modelcontextprotocol.client.McpClient.sync(transport)
                        .clientInfo(new io.modelcontextprotocol.spec.McpSchema.Implementation(
                                "tradepulse-test", null, "0.1.0"))
                        .requestTimeout(Duration.ofSeconds(20))
                        .build()) {
            var init = client.initialize();
            assertThat(init.serverInfo().name()).isEqualTo("tradepulse");

            var tools = client.listTools();
            assertThat(tools.tools()).extracting(io.modelcontextprotocol.spec.McpSchema.Tool::name)
                    .contains(
                            "list_strategies",
                            "list_strategy_books",
                            "list_orders");

            var call =
                    client.callTool(
                            new io.modelcontextprotocol.spec.McpSchema.CallToolRequest(
                                    "list_strategies", java.util.Map.of()));
            assertThat(call.isError()).isNotEqualTo(Boolean.TRUE);
            assertThat(call.content().toString()).contains("items");
            client.closeGracefully();
        } finally {
            transport.closeGracefully().block(Duration.ofSeconds(2));
        }
    }

    @Test
    void mcp_initialize_listTools_andCallListStrategies() throws Exception {
        String token = loginAccessToken();

        HttpResponse<String> init = postMcp(token, null, initializeBody());
        assertThat(init.statusCode()).isEqualTo(200);
        String sessionId = headerIgnoreCase(init, "Mcp-Session-Id");
        assertThat(sessionId).isNotBlank();
        String initBody = extractJsonPayload(init.body());
        assertThat(initBody).contains("tradepulse");
        assertThat(initBody).contains("tools");

        HttpResponse<String> initialized =
                postMcp(
                        token,
                        sessionId,
                        """
                        {"jsonrpc":"2.0","method":"notifications/initialized"}
                        """);
        assertThat(initialized.statusCode()).isIn(200, 202, 204);

        HttpResponse<String> toolsList =
                postMcp(
                        token,
                        sessionId,
                        """
                        {"jsonrpc":"2.0","id":2,"method":"tools/list"}
                        """);
        assertThat(toolsList.statusCode()).isEqualTo(200);
        String toolsBody = extractJsonPayload(toolsList.body());
        assertThat(toolsBody).contains("list_strategies");
        assertThat(toolsBody).contains("list_strategy_books");
        assertThat(toolsBody).contains("list_orders");

        HttpResponse<String> call =
                postMcp(
                        token,
                        sessionId,
                        """
                        {"jsonrpc":"2.0","id":3,"method":"tools/call",
                         "params":{"name":"list_strategies","arguments":{}}}
                        """);
        assertThat(call.statusCode()).isEqualTo(200);
        String callBody = extractJsonPayload(call.body());
        assertThat(callBody).contains("items");
        assertThat(callBody).contains("publicId");
        assertThat(callBody).contains("\"isError\":false");
        assertThat(callBody).doesNotContain("apiSecret");
    }

    @Test
    void mcp_listConnections_omitsSecrets() throws Exception {
        String token = loginAccessToken();
        String apiKey = "tp-mcp-key-" + System.nanoTime();
        String apiSecret = "tp-mcp-secret-" + System.nanoTime();

        mockMvc.perform(
                        post("/api/v1/exchange/connections")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"venue":"BINANCE","network":"TESTNET","label":"mcp-readonly",
                                         "permissions":"SPOT_READ",
                                         "apiKey":"%s","apiSecret":"%s"}
                                        """
                                                .formatted(apiKey, apiSecret)))
                .andExpect(status().isCreated());

        HttpResponse<String> init = postMcp(token, null, initializeBody());
        String sessionId = headerIgnoreCase(init, "Mcp-Session-Id");
        postMcp(token, sessionId, "{\"jsonrpc\":\"2.0\",\"method\":\"notifications/initialized\"}");

        HttpResponse<String> call =
                postMcp(
                        token,
                        sessionId,
                        """
                        {"jsonrpc":"2.0","id":4,"method":"tools/call",
                         "params":{"name":"list_connections","arguments":{}}}
                        """);
        assertThat(call.statusCode()).isEqualTo(200);
        String body = extractJsonPayload(call.body());
        assertThat(body).doesNotContain("\"apiSecret\"");
        assertThat(body).doesNotContain("\"apiKey\"");
        assertThat(body).doesNotContain(apiKey, apiSecret);
    }

    private HttpResponse<String> postMcp(String token, String sessionId, String body) throws Exception {
        HttpRequest.Builder builder =
                HttpRequest.newBuilder(URI.create(baseUrl() + "/mcp"))
                        .timeout(Duration.ofSeconds(20))
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .header(HttpHeaders.CONTENT_TYPE, MediaType.APPLICATION_JSON_VALUE)
                        .header(HttpHeaders.ACCEPT, "application/json, text/event-stream");
        if (sessionId != null && !sessionId.isBlank()) {
            builder.header("Mcp-Session-Id", sessionId);
        }
        return http.send(builder.POST(HttpRequest.BodyPublishers.ofString(body)).build(), HttpResponse.BodyHandlers.ofString());
    }

    private String loginAccessToken() throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\""
                                                        + SEED_EMAIL
                                                        + "\",\"password\":\""
                                                        + SEED_PASSWORD
                                                        + "\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        String body = result.getResponse().getContentAsString();
        Matcher m = Pattern.compile("\"accessToken\"\\s*:\\s*\"([^\"]+)\"").matcher(body);
        assertThat(m.find()).isTrue();
        return m.group(1);
    }

    private String baseUrl() {
        return "http://127.0.0.1:" + port;
    }

    private static String initializeBody() {
        return """
                {"jsonrpc":"2.0","id":1,"method":"initialize","params":{
                  "protocolVersion":"2025-06-18",
                  "capabilities":{},
                  "clientInfo":{"name":"tradepulse-test","version":"0.1.0"}
                }}
                """;
    }

    private static String headerIgnoreCase(HttpResponse<?> response, String name) {
        return response.headers().firstValue(name)
                .or(() -> response.headers().map().entrySet().stream()
                        .filter(e -> e.getKey().equalsIgnoreCase(name))
                        .map(e -> e.getValue().isEmpty() ? null : e.getValue().getFirst())
                        .findFirst())
                .orElse(null);
    }

    private static String extractJsonPayload(String raw) {
        if (raw == null || raw.isBlank()) {
            return "";
        }
        String trimmed = raw.trim();
        if (trimmed.startsWith("{")) {
            return trimmed;
        }
        Matcher m = SSE_DATA.matcher(raw);
        String last = "";
        while (m.find()) {
            last = m.group(1).trim();
        }
        return last.isEmpty() ? raw : last;
    }
}
