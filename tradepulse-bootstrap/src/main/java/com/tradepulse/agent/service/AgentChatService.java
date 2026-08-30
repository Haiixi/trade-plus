package com.tradepulse.agent.service;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.springframework.http.HttpStatus;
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
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Service
@RequiredArgsConstructor
public class AgentChatService {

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
        if (endpoint == null) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "未配置 Agent LLM：请在账户页启用并填写 baseUrl / API Key / model");
        }
        ChatCompletionResponse response = completeWithLlm(principal, userText, endpoint);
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

    /** Max tool rounds per chat turn (each round = LLM call that returns tool_calls). */
    static final int MAX_TOOL_ROUNDS = 5;

    private ChatCompletionResponse completeWithLlm(
            AuthUserPrincipal principal, String userText, LlmEndpoint endpoint) {
        List<Map<String, Object>> tools = agentToolService.openaiToolDefinitions();
        List<LlmMessage> messages = new ArrayList<>();
        messages.add(LlmMessage.system(AgentLlmClient.SYSTEM_PROMPT));
        messages.add(LlmMessage.user(userText));

        List<InvokedTool> invoked = new ArrayList<>();
        LlmCompletion last = null;

        for (int round = 0; round < MAX_TOOL_ROUNDS; round++) {
            LlmCompletion completion = agentLlmClient.completeWithTools(endpoint, messages, tools);
            last = completion;
            List<LlmToolCall> toolCalls = resolveToolCalls(completion);
            if (toolCalls.isEmpty()) {
                return completion(
                        withProcess(summarizeProcess(invoked), userVisibleAnswer(completion.content(), invoked)));
            }

            String assistantVisible = cleanAssistantText(completion.content());
            messages.add(LlmMessage.assistant(assistantVisible, toolCalls));
            for (LlmToolCall call : toolCalls) {
                InvokedTool result = invokeToolCall(principal, call);
                invoked.add(result);
                messages.add(LlmMessage.tool(call.id(), result.json()));
            }
        }

        // Force a final text-only pass after hitting the tool-round cap.
        LlmCompletion finale = agentLlmClient.completeWithTools(endpoint, messages, List.of());
        String process = summarizeProcess(invoked);
        if (finale.content() != null
                && !finale.content().isBlank()
                && !DeepseekDsmlSupport.looksLikeToolMarkup(cleanAssistantText(finale.content()))) {
            return completion(withProcess(process, userVisibleAnswer(finale.content(), invoked)));
        }
        if (last != null
                && last.content() != null
                && !last.content().isBlank()
                && !DeepseekDsmlSupport.looksLikeToolMarkup(cleanAssistantText(last.content()))) {
            return completion(withProcess(process, userVisibleAnswer(last.content(), invoked)));
        }
        return completion(withProcess(process, fallbackFromTools(invoked)));
    }

    private static List<LlmToolCall> resolveToolCalls(LlmCompletion completion) {
        List<LlmToolCall> toolCalls =
                completion.toolCalls() == null ? List.of() : completion.toolCalls();
        if (!toolCalls.isEmpty()) {
            return toolCalls;
        }
        var dsml = DeepseekDsmlSupport.parse(completion.content());
        return dsml.hasToolCalls() ? dsml.toolCalls() : List.of();
    }

    private static String userVisibleAnswer(String raw, List<InvokedTool> invoked) {
        String cleaned = cleanAssistantText(raw);
        if (DeepseekDsmlSupport.looksLikeToolMarkup(cleaned) || cleaned == null || cleaned.isBlank()) {
            if (invoked != null && !invoked.isEmpty()) {
                return fallbackFromTools(invoked);
            }
            return cleaned == null || cleaned.isBlank() ? "（模型未返回可读答复）" : cleaned;
        }
        return cleaned;
    }

    private static String cleanAssistantText(String content) {
        if (content == null || content.isBlank()) {
            return content;
        }
        return DeepseekDsmlSupport.stripMarkup(content).trim();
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
