package com.tradepulse.mcp;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import org.springframework.stereotype.Component;

import com.tradepulse.agent.dto.response.ToolDescriptor;
import com.tradepulse.agent.service.AgentToolService;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.web.ApiException;

import io.modelcontextprotocol.json.McpJsonMapper;
import io.modelcontextprotocol.server.McpServerFeatures;
import io.modelcontextprotocol.server.McpSyncServerExchange;
import io.modelcontextprotocol.spec.McpSchema;
import lombok.RequiredArgsConstructor;

@Component
@RequiredArgsConstructor
public class McpToolBridge {

    private final AgentToolService agentToolService;
    private final McpJsonMapper mcpJsonMapper;

    public List<McpServerFeatures.SyncToolSpecification> toolSpecifications() {
        List<McpServerFeatures.SyncToolSpecification> specs = new ArrayList<>();
        for (ToolDescriptor descriptor : agentToolService.listTools()) {
            specs.add(
                    McpServerFeatures.SyncToolSpecification.builder()
                            .tool(toTool(descriptor))
                            .callHandler(this::handleCall)
                            .build());
        }
        return specs;
    }

    private McpSchema.Tool toTool(ToolDescriptor descriptor) {
        McpSchema.JsonSchema inputSchema =
                new McpSchema.JsonSchema(
                        "object",
                        descriptor.properties(),
                        descriptor.required(),
                        false,
                        null,
                        null);
        return McpSchema.Tool.builder()
                .name(descriptor.name())
                .description(descriptor.description())
                .inputSchema(inputSchema)
                .build();
    }

    private McpSchema.CallToolResult handleCall(
            McpSyncServerExchange exchange, McpSchema.CallToolRequest request) {
        try {
            AuthUserPrincipal principal = McpAuthSupport.requirePrincipal(exchange);
            Map<String, Object> args = request.arguments() == null ? Map.of() : request.arguments();
            Object result = agentToolService.invoke(principal, request.name(), args);
            String json = mcpJsonMapper.writeValueAsString(result);
            return McpSchema.CallToolResult.builder().addTextContent(json).build();
        } catch (ApiException ex) {
            return McpSchema.CallToolResult.builder()
                    .addTextContent(ex.getMessage())
                    .isError(true)
                    .build();
        } catch (IllegalStateException ex) {
            return McpSchema.CallToolResult.builder()
                    .addTextContent(ex.getMessage())
                    .isError(true)
                    .build();
        } catch (Exception ex) {
            return McpSchema.CallToolResult.builder()
                    .addTextContent("Tool execution failed")
                    .isError(true)
                    .build();
        }
    }
}
