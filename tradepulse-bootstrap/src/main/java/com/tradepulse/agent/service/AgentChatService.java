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
import com.tradepulse.subscription.dto.response.SubscriptionListResponse;
import com.tradepulse.subscription.dto.response.SubscriptionResponse;
import com.tradepulse.web.ApiException;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Service
@RequiredArgsConstructor
public class AgentChatService {

    static final String HELP =
            "可用列表指令：策略 / 策略组合 / 订阅 / 回测 / 连接 / 账户 / 订单 / 自选 / 行情（标的）。"
                    + " 订单需 accountPublicId。写操作与带参查询请用 MCP tools/call 或配置 LLM tool-calling。"
                    + " 禁止 LIVE 下单与交易所密钥。";

    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    private final AgentToolService agentToolService;
    private final AgentLlmClient agentLlmClient;
    private final AgentSettingsService agentSettingsService;
    private final AgentSessionService agentSessionService;

    public ChatCompletionResponse complete(
            AuthUserPrincipal principal, ChatCompletionRequest request) {
        String userText = lastUserContent(request);
        UUID sessionPublicId = resolveSessionForTurn(principal, request, userText);
        LlmEndpoint endpoint = agentSettingsService.resolveChatEndpoint(principal.getUserId()).orElse(null);
        ChatCompletionResponse response;
        if (endpoint != null) {
            response = completeWithLlm(principal, userText, endpoint);
        } else {
            String tool = routeTool(userText);
            String reply;
            if (tool == null) {
                reply = HELP;
            } else if (AgentToolService.LIST_ORDERS.equals(tool)
                    && isBlank(resolveAccountPublicId(request))
                    && isBlank(extractAccountPublicId(userText))) {
                reply = "查询订单需指定 accountPublicId。可在请求体传入 accountPublicId，或调用工具 list_orders。";
            } else {
                Map<String, Object> params = new HashMap<>();
                String accountPublicId = resolveAccountPublicId(request);
                if (accountPublicId == null) {
                    accountPublicId = extractAccountPublicId(userText);
                }
                if (accountPublicId != null) {
                    params.put("accountPublicId", accountPublicId);
                }
                if (AgentToolService.LIST_CATEGORIES.equals(tool)
                        || AgentToolService.LIST_INSTRUMENTS.equals(tool)) {
                    String assetClass = extractAssetClass(userText);
                    if (assetClass != null) {
                        params.put("assetClass", assetClass);
                    } else if (AgentToolService.LIST_CATEGORIES.equals(tool)) {
                        params.put("assetClass", "CN_STOCK");
                    }
                }
                reply = formatResult(tool, agentToolService.invoke(principal, tool, params));
            }
            response = completion(reply);
        }
        return persistAndEcho(principal, sessionPublicId, userText, response);
    }

    private UUID resolveSessionForTurn(
            AuthUserPrincipal principal, ChatCompletionRequest request, String userText) {
        UUID requested = request == null ? null : request.sessionPublicId();
        return agentSessionService
                .resolveOrCreateSession(principal.getUserId(), requested, userText)
                .getPublicId();
    }

    private ChatCompletionResponse persistAndEcho(
            AuthUserPrincipal principal,
            UUID sessionPublicId,
            String userText,
            ChatCompletionResponse response) {
        String assistant = firstAssistantContent(response);
        agentSessionService.persistTurn(principal.getUserId(), sessionPublicId, userText, assistant);
        return new ChatCompletionResponse(
                response.id(), response.object(), response.choices(), sessionPublicId);
    }

    private static String firstAssistantContent(ChatCompletionResponse response) {
        if (response == null || response.choices() == null || response.choices().isEmpty()) {
            return "";
        }
        ChatMessage message = response.choices().get(0).message();
        return message == null || message.content() == null ? "" : message.content();
    }

    private ChatCompletionResponse completeWithLlm(
            AuthUserPrincipal principal, String userText, LlmEndpoint endpoint) {
        List<LlmMessage> messages =
                List.of(LlmMessage.system(AgentLlmClient.SYSTEM_PROMPT), LlmMessage.user(userText));
        LlmCompletion first =
                agentLlmClient.completeWithTools(endpoint, messages, agentToolService.openaiToolDefinitions());
        if (!first.hasToolCalls()) {
            return completion(cleanAssistantText(first.content()));
        }

        List<InvokedTool> invoked = new ArrayList<>();
        List<LlmMessage> followUp = new ArrayList<>(messages);
        String assistantVisible = cleanAssistantText(first.content());
        followUp.add(LlmMessage.assistant(assistantVisible, first.toolCalls()));
        for (LlmToolCall call : first.toolCalls()) {
            InvokedTool result = invokeToolCall(principal, call);
            invoked.add(result);
            followUp.add(LlmMessage.tool(call.id(), result.json()));
        }

        LlmCompletion second = agentLlmClient.completeWithTools(endpoint, followUp, List.of());
        String process = summarizeProcess(invoked);
        if (second.hasToolCalls() || second.content() == null || second.content().isBlank()) {
            return completion(withProcess(process, fallbackFromTools(invoked)));
        }
        return completion(withProcess(process, cleanAssistantText(second.content())));
    }

    private static String cleanAssistantText(String content) {
        if (content == null || content.isBlank()) {
            return content;
        }
        if (content.contains("DSML") || content.contains("<think>")) {
            return DeepseekDsmlSupport.stripMarkup(content).trim();
        }
        return content.trim();
    }

    private static String summarizeProcess(List<InvokedTool> invoked) {
        if (invoked == null || invoked.isEmpty()) {
            return null;
        }
        StringBuilder sb = new StringBuilder();
        for (InvokedTool item : invoked) {
            sb.append(item.error() ? "失败 " : "完成 ")
                    .append(item.name())
                    .append('\n');
        }
        return sb.toString().trim();
    }

    /** Embed a compact process footer the UI can collapse; main answer stays first. */
    private static String withProcess(String process, String answer) {
        String body = answer == null ? "" : answer.trim();
        if (process == null || process.isBlank()) {
            return body;
        }
        return body + "\n\n<!--tp-process\n" + process + "\n-->";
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
        if (node.isArray()) {
            List<Object> list = new ArrayList<>();
            node.forEach(child -> list.add(jsonValue(child)));
            return list;
        }
        if (node.isObject()) {
            Map<String, Object> map = new LinkedHashMap<>();
            node.properties().forEach(entry -> map.put(entry.getKey(), jsonValue(entry.getValue())));
            return map;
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
                List.of(new ChatChoice(0, new ChatMessage("assistant", reply))),
                null);
    }

    static String routeTool(String text) {
        if (text == null || text.isBlank()) {
            return null;
        }
        String lower = text.toLowerCase(Locale.ROOT);
        if (containsAny(text, lower, "策略组合", "融合组合", "book")) {
            return AgentToolService.LIST_STRATEGY_BOOKS;
        }
        if (containsAny(text, lower, "订阅", "subscription")) {
            return AgentToolService.LIST_SUBSCRIPTIONS;
        }
        if (containsAny(text, lower, "信号", "signal")) {
            return null;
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
        if (containsAny(text, lower, "订单", "order")) {
            return AgentToolService.LIST_ORDERS;
        }
        if (containsAny(text, lower, "账户", "account")) {
            return AgentToolService.LIST_PAPER_ACCOUNTS;
        }
        if (containsAny(text, lower, "自选", "watchlist")) {
            return AgentToolService.LIST_WATCHLIST_GROUPS;
        }
        if (containsAny(text, lower, "分类", "categor")) {
            return AgentToolService.LIST_CATEGORIES;
        }
        if (containsAny(text, lower, "行情", "标的", "instrument")) {
            return AgentToolService.LIST_INSTRUMENTS;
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

    private static String extractAccountPublicId(String text) {
        if (text == null) {
            return null;
        }
        java.util.regex.Matcher m =
                java.util.regex.Pattern.compile(
                                "accountPublicId\\s*[=:]\\s*([0-9a-fA-F-]{36})")
                        .matcher(text);
        return m.find() ? m.group(1) : null;
    }

    private static String extractAssetClass(String text) {
        if (text == null) {
            return null;
        }
        String upper = text.toUpperCase(Locale.ROOT);
        if (upper.contains("CRYPTO")) {
            return "CRYPTO";
        }
        if (upper.contains("CN_STOCK") || text.contains("A股") || text.contains("A 股")) {
            return "CN_STOCK";
        }
        return null;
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
            case AgentToolService.LIST_SUBSCRIPTIONS -> formatSubscriptions((SubscriptionListResponse) result);
            default -> writeJson(result);
        };
    }

    private static String formatSubscriptions(SubscriptionListResponse response) {
        if (response.items().isEmpty()) {
            return "暂无策略订阅。";
        }
        StringBuilder sb = new StringBuilder("共 ").append(response.items().size()).append(" 条订阅：\n");
        for (SubscriptionResponse item : response.items()) {
            sb.append("- ")
                    .append(item.publicId())
                    .append(' ')
                    .append(item.instrumentId())
                    .append(' ')
                    .append(item.interval())
                    .append(" [")
                    .append(item.status())
                    .append("]\n");
        }
        return sb.toString().trim();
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
                    .append(item.assetClass())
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
