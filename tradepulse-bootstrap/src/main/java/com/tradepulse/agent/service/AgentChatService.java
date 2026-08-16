package com.tradepulse.agent.service;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;

import org.springframework.stereotype.Service;

import com.tradepulse.agent.dto.request.ChatCompletionRequest;
import com.tradepulse.agent.dto.request.ChatMessage;
import com.tradepulse.agent.dto.response.ChatChoice;
import com.tradepulse.agent.dto.response.ChatCompletionResponse;
import com.tradepulse.agent.service.AgentLlmClient.LlmCompletion;
import com.tradepulse.agent.service.AgentLlmClient.LlmEndpoint;
import com.tradepulse.agent.service.AgentLlmClient.LlmMessage;
import com.tradepulse.agent.service.AgentLlmClient.LlmToolCall;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.backtest.dto.response.BacktestJobListResponse;
import com.tradepulse.backtest.dto.response.BacktestJobResponse;
import com.tradepulse.book.dto.response.BookDetailResponse;
import com.tradepulse.book.dto.response.BookListResponse;
import com.tradepulse.exchange.dto.response.ConnectionListResponse;
import com.tradepulse.exchange.dto.response.ConnectionResponse;
import com.tradepulse.paper.dto.response.AccountListResponse;
import com.tradepulse.paper.dto.response.AccountSummaryResponse;
import com.tradepulse.paper.dto.response.OrderListResponse;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.strategy.dto.response.StrategyListResponse;
import com.tradepulse.strategy.dto.response.StrategySummaryResponse;
import com.tradepulse.web.ApiException;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Service
@RequiredArgsConstructor
public class AgentChatService {

    private static final String HELP =
            "可用指令：列出策略 / 策略组合 / 回测 / 交易所连接 / 模拟盘账户 / 订单（订单需指定 accountPublicId）。";

    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    private final AgentToolService agentToolService;
    private final AgentLlmClient agentLlmClient;
    private final AgentSettingsService agentSettingsService;

    public ChatCompletionResponse complete(
            AuthUserPrincipal principal, ChatCompletionRequest request) {
        String userText = lastUserContent(request);
        LlmEndpoint endpoint = agentSettingsService.resolveChatEndpoint(principal.getUserId()).orElse(null);
        if (endpoint != null) {
            return completeWithLlm(principal, userText, endpoint);
        }
        String tool = routeTool(userText);
        String reply;
        if (tool == null) {
            reply = HELP;
        } else if (AgentToolService.LIST_ORDERS.equals(tool)
                && isBlank(resolveAccountPublicId(request))) {
            reply = "查询订单需指定 accountPublicId。可在请求体传入 accountPublicId，或调用工具 list_orders。";
        } else {
            Map<String, Object> params = new HashMap<>();
            String accountPublicId = resolveAccountPublicId(request);
            if (accountPublicId != null) {
                params.put("accountPublicId", accountPublicId);
            }
            reply = formatResult(tool, agentToolService.invoke(principal, tool, params));
        }
        return completion(reply);
    }

    private ChatCompletionResponse completeWithLlm(
            AuthUserPrincipal principal, String userText, LlmEndpoint endpoint) {
        List<LlmMessage> messages =
                List.of(LlmMessage.system(AgentLlmClient.SYSTEM_PROMPT), LlmMessage.user(userText));
        LlmCompletion first =
                agentLlmClient.completeWithTools(endpoint, messages, agentToolService.openaiToolDefinitions());
        if (!first.hasToolCalls()) {
            return completion(first.content());
        }

        List<InvokedTool> invoked = new ArrayList<>();
        List<LlmMessage> followUp = new ArrayList<>(messages);
        followUp.add(LlmMessage.assistant(first.content(), first.toolCalls()));
        for (LlmToolCall call : first.toolCalls()) {
            InvokedTool result = invokeToolCall(principal, call);
            invoked.add(result);
            followUp.add(LlmMessage.tool(call.id(), result.json()));
        }

        LlmCompletion second = agentLlmClient.completeWithTools(endpoint, followUp, List.of());
        if (second.hasToolCalls() || second.content() == null || second.content().isBlank()) {
            return completion(fallbackFromTools(invoked));
        }
        return completion(second.content());
    }

    private InvokedTool invokeToolCall(AuthUserPrincipal principal, LlmToolCall call) {
        try {
            Object result = agentToolService.invoke(principal, call.name(), parseArgs(call.arguments()));
            return new InvokedTool(call.name(), writeJson(result), result, false);
        } catch (ApiException ex) {
            String message = ex.getMessage() == null || ex.getMessage().isBlank() ? "Unknown tool" : ex.getMessage();
            return new InvokedTool(call.name(), writeJson(Map.of("error", message)), null, true);
        } catch (RuntimeException ex) {
            return new InvokedTool(
                    call.name(), writeJson(Map.of("error", "tool invocation failed")), null, true);
        }
    }

    private static Map<String, Object> parseArgs(String arguments) {
        if (arguments == null || arguments.isBlank()) {
            return Map.of();
        }
        try {
            JsonNode node = MAPPER.readTree(arguments);
            if (!node.isObject()) {
                return Map.of();
            }
            Map<String, Object> params = new LinkedHashMap<>();
            node.properties().forEach(entry -> params.put(entry.getKey(), jsonValue(entry.getValue())));
            return params;
        } catch (RuntimeException ex) {
            return Map.of();
        }
    }

    private static Object jsonValue(JsonNode node) {
        if (node == null || node.isNull() || node.isMissingNode()) {
            return null;
        }
        if (node.isBoolean()) {
            return node.booleanValue();
        }
        if (node.isNumber()) {
            return node.numberValue();
        }
        if (node.isString()) {
            return node.asString();
        }
        return node.toString();
    }

    private static String writeJson(Object value) {
        try {
            return MAPPER.writeValueAsString(value);
        } catch (RuntimeException ex) {
            return "{\"error\":\"failed to serialize tool result\"}";
        }
    }

    private static String fallbackFromTools(List<InvokedTool> invoked) {
        if (invoked.isEmpty()) {
            return "工具已执行，但模型未返回文本。";
        }
        StringBuilder sb = new StringBuilder();
        for (InvokedTool item : invoked) {
            if (!item.error() && item.result() != null) {
                try {
                    sb.append(formatResult(item.name(), item.result())).append('\n');
                    continue;
                } catch (RuntimeException ignored) {
                    // fall through to JSON
                }
            }
            sb.append(item.json()).append('\n');
        }
        String text = sb.toString().trim();
        return text.isEmpty() ? "工具已执行，但模型未返回文本。" : text;
    }

    private record InvokedTool(String name, String json, Object result, boolean error) {}

    private static ChatCompletionResponse completion(String reply) {
        return new ChatCompletionResponse(
                UUID.randomUUID().toString(),
                "chat.completion",
                List.of(new ChatChoice(0, new ChatMessage("assistant", reply))));
    }

    static String routeTool(String text) {
        if (text == null || text.isBlank()) {
            return null;
        }
        String lower = text.toLowerCase(Locale.ROOT);
        if (containsAny(text, lower, "策略组合", "融合组合", "book")) {
            return AgentToolService.LIST_STRATEGY_BOOKS;
        }
        if (containsAny(text, lower, "策略", "strateg")) {
            return AgentToolService.LIST_STRATEGIES;
        }
        if (containsAny(text, lower, "回测", "backtest")) {
            return AgentToolService.LIST_BACKTESTS;
        }
        if (containsAny(text, lower, "连接", "exchange", "密钥")) {
            return AgentToolService.LIST_CONNECTIONS;
        }
        if (containsAny(text, lower, "账户", "account")) {
            return AgentToolService.LIST_PAPER_ACCOUNTS;
        }
        if (containsAny(text, lower, "订单", "order")) {
            return AgentToolService.LIST_ORDERS;
        }
        return null;
    }

    private static boolean containsAny(String original, String lower, String... keywords) {
        for (String keyword : keywords) {
            if (keyword.chars().anyMatch(c -> c > 127)) {
                if (original.contains(keyword)) {
                    return true;
                }
            } else if (lower.contains(keyword.toLowerCase(Locale.ROOT))) {
                return true;
            }
        }
        return false;
    }

    private static String lastUserContent(ChatCompletionRequest request) {
        if (request == null || request.messages() == null) {
            return "";
        }
        for (int i = request.messages().size() - 1; i >= 0; i--) {
            ChatMessage message = request.messages().get(i);
            if (message != null && "user".equalsIgnoreCase(message.role()) && message.content() != null) {
                return message.content();
            }
        }
        return "";
    }

    private static String resolveAccountPublicId(ChatCompletionRequest request) {
        if (request == null || isBlank(request.accountPublicId())) {
            return null;
        }
        return request.accountPublicId().trim();
    }

    private static boolean isBlank(String value) {
        return value == null || value.isBlank();
    }

    private static String formatResult(String tool, Object result) {
        return switch (tool) {
            case AgentToolService.LIST_STRATEGIES -> formatStrategies((StrategyListResponse) result);
            case AgentToolService.LIST_BACKTESTS -> formatBacktests((BacktestJobListResponse) result);
            case AgentToolService.LIST_CONNECTIONS -> formatConnections((ConnectionListResponse) result);
            case AgentToolService.LIST_PAPER_ACCOUNTS -> formatAccounts((AccountListResponse) result);
            case AgentToolService.LIST_ORDERS -> formatOrders((OrderListResponse) result);
            case AgentToolService.LIST_STRATEGY_BOOKS -> formatBooks((BookListResponse) result);
            default -> HELP;
        };
    }

    private static String formatBooks(BookListResponse response) {
        if (response.items().isEmpty()) {
            return "暂无策略组合。";
        }
        StringBuilder sb = new StringBuilder("共 ").append(response.items().size()).append(" 条策略组合：\n");
        for (BookDetailResponse item : response.items()) {
            sb.append("- ")
                    .append(item.name())
                    .append(" [")
                    .append(item.assetClass())
                    .append("] ")
                    .append(item.fusionPolicy())
                    .append(" members=")
                    .append(item.members() == null ? 0 : item.members().size())
                    .append('\n');
        }
        return sb.toString().trim();
    }

    private static String formatStrategies(StrategyListResponse response) {
        if (response.items().isEmpty()) {
            return "暂无策略。";
        }
        StringBuilder sb = new StringBuilder("共 ").append(response.items().size()).append(" 条策略：\n");
        for (StrategySummaryResponse item : response.items()) {
            sb.append("- ")
                    .append(item.name())
                    .append(" [")
                    .append(item.status())
                    .append("] ")
                    .append(item.instrumentId())
                    .append('\n');
        }
        return sb.toString().trim();
    }

    private static String formatBacktests(BacktestJobListResponse response) {
        if (response.items().isEmpty()) {
            return "暂无回测任务。";
        }
        StringBuilder sb = new StringBuilder("共 ").append(response.items().size()).append(" 条回测：\n");
        for (BacktestJobResponse item : response.items()) {
            sb.append("- ")
                    .append(item.publicId())
                    .append(" [")
                    .append(item.status())
                    .append("] ")
                    .append(item.instrumentId())
                    .append('\n');
        }
        return sb.toString().trim();
    }

    private static String formatConnections(ConnectionListResponse response) {
        if (response.items().isEmpty()) {
            return "暂无交易所连接。";
        }
        StringBuilder sb = new StringBuilder("共 ").append(response.items().size()).append(" 条连接：\n");
        for (ConnectionResponse item : response.items()) {
            sb.append("- ")
                    .append(item.venue())
                    .append(' ')
                    .append(item.network())
                    .append(" [")
                    .append(item.status())
                    .append(']');
            if (item.label() != null && !item.label().isBlank()) {
                sb.append(' ').append(item.label());
            }
            sb.append('\n');
        }
        return sb.toString().trim();
    }

    private static String formatAccounts(AccountListResponse response) {
        if (response.items().isEmpty()) {
            return "暂无模拟盘账户。";
        }
        StringBuilder sb = new StringBuilder("共 ").append(response.items().size()).append(" 个账户：\n");
        for (AccountSummaryResponse item : response.items()) {
            sb.append("- ")
                    .append(item.publicId())
                    .append(" [")
                    .append(item.assetClass())
                    .append("] cash=")
                    .append(item.cash())
                    .append('\n');
        }
        return sb.toString().trim();
    }

    private static String formatOrders(OrderListResponse response) {
        if (response.items().isEmpty()) {
            return "该账户暂无订单。";
        }
        StringBuilder sb = new StringBuilder("共 ").append(response.items().size()).append(" 条订单：\n");
        for (OrderResponse item : response.items()) {
            sb.append("- ")
                    .append(item.side())
                    .append(' ')
                    .append(item.quantity())
                    .append(' ')
                    .append(item.instrumentId())
                    .append(" [")
                    .append(item.status())
                    .append("]\n");
        }
        return sb.toString().trim();
    }
}
