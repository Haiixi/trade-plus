package com.tradepulse.agent.service;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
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
        ChatCompletionResponse response =
                completeWithLlm(principal, sessionPublicId, userText, endpoint, null);
        return persistAndEcho(principal, sessionPublicId, userText, response);
    }

    /**
     * Same loop as {@link #complete}, but emits SSE-friendly progress. Listener receives
     * session/process/answer_delta before persistence; caller should send {@code done} after return.
     */
    public ChatCompletionResponse completeStreaming(
            AuthUserPrincipal principal, ChatCompletionRequest request, ChatStreamListener listener) {
        String userText = lastUserContent(request);
        UUID sessionPublicId = resolveSessionForTurn(principal, request, userText);
        if (listener != null) {
            listener.onSession(sessionPublicId);
        }
        LlmEndpoint endpoint = agentSettingsService.resolveChatEndpoint(principal.getUserId()).orElse(null);
        if (endpoint == null) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "未配置 Agent LLM：请在账户页启用并填写 baseUrl / API Key / model");
        }
        ChatCompletionResponse response =
                completeWithLlm(principal, sessionPublicId, userText, endpoint, listener);
        return persistAndEcho(principal, sessionPublicId, userText, response);
    }

    /** Progress callbacks for chat SSE. */
    public interface ChatStreamListener {
        void onSession(UUID sessionPublicId);

        void onProcess(String text);

        void onAnswerDelta(String delta);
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

    /**
     * Absolute safety valve on LLM HTTP calls per user turn. The loop stops when the model
     * produces a finished answer (not when a tool-round quota is hit).
     */
    static final int MAX_LLM_CALLS = 24;

    static final String CONTINUE_NUDGE =
            "你还没有给出最终结论。请继续调用需要的工具；"
                    + "完成后必须用中文明确写出：1) 推荐策略（名称/publicId）及与短线/本金的匹配理由；"
                    + "2) 3–5 个目标股票（代码+简称）及理由。禁止只说「让我再查/接下来…」。";

    static final String FINAL_NUDGE =
            "请停止继续查工具。仅基于对话中已有工具结果，用中文给出最终答复，必须包含："
                    + "【策略】推荐哪一个（或明确说现有策略都不合适及原因）；"
                    + "【标的】3–5 个具体股票代码与简称及短线适配理由。"
                    + "不要再写计划或 DSML/工具标签。";

    /** Max prior messages (user+assistant) loaded into the LLM for multi-turn context. */
    static final int MAX_HISTORY_MESSAGES = 24;

    private ChatCompletionResponse completeWithLlm(
            AuthUserPrincipal principal,
            UUID sessionPublicId,
            String userText,
            LlmEndpoint endpoint,
            ChatStreamListener listener) {
        List<Map<String, Object>> tools = agentToolService.openaiToolDefinitions();
        List<LlmMessage> messages = new ArrayList<>();
        messages.add(LlmMessage.system(AgentLlmClient.SYSTEM_PROMPT));
        appendSessionHistory(messages, principal.getUserId(), sessionPublicId);
        messages.add(LlmMessage.user(userText));

        List<InvokedTool> invoked = new ArrayList<>();
        List<String> trace = new ArrayList<>();
        int llmCalls = 0;
        int incompleteStreak = 0;

        while (llmCalls < MAX_LLM_CALLS) {
            llmCalls++;
            // Keep tools available until we have a finished answer; only strip tools after
            // repeated incomplete text so the model is forced to conclude.
            boolean allowTools = incompleteStreak < 3;
            boolean streamAnswer = !allowTools;
            LlmCompletion completion =
                    callLlm(endpoint, messages, allowTools ? tools : List.of(), streamAnswer, listener);
            List<LlmToolCall> toolCalls = resolveToolCalls(completion);

            if (!toolCalls.isEmpty() && allowTools) {
                incompleteStreak = 0;
                String assistantVisible = cleanAssistantText(completion.content());
                appendThought(trace, llmCalls, assistantVisible);
                emitProcessThought(listener, llmCalls, assistantVisible);
                messages.add(LlmMessage.assistant(assistantVisible, toolCalls));
                for (LlmToolCall call : toolCalls) {
                    emitProcess(listener, "调用 " + call.name() + "…");
                    InvokedTool result = invokeToolCall(principal, call);
                    invoked.add(result);
                    appendToolStep(trace, result);
                    emitProcess(listener, (result.error() ? "失败 " : "完成 ") + result.name());
                    messages.add(LlmMessage.tool(call.id(), result.json()));
                }
                continue;
            }

            String visible = userVisibleAnswer(completion.content(), invoked);
            if (!looksIncompleteAnswer(visible)) {
                // Keep prior thoughts/tools in process; don't duplicate the final answer.
                if (!streamAnswer) {
                    emitAnswer(listener, visible);
                }
                return completion(withProcess(formatTrace(trace), visible));
            }

            incompleteStreak++;
            appendThought(trace, llmCalls, visible);
            emitProcessThought(listener, llmCalls, visible);
            emitProcess(listener, "（答复未完成，继续分析…）");
            trace.add("（答复未完成，继续分析…）");
            messages.add(LlmMessage.assistant(visible, List.of()));
            messages.add(LlmMessage.user(incompleteStreak >= 3 ? FINAL_NUDGE : CONTINUE_NUDGE));
            if (incompleteStreak > 3) {
                break;
            }
        }

        String process = formatTrace(trace);
        String fallback;
        if (!invoked.isEmpty()) {
            fallback = synthesizeAdviceFallback(userText, invoked);
        } else {
            fallback = "（未能在合理步数内得到完整结论，请换一种问法或指定策略 publicId 后再试。）";
        }
        emitAnswer(listener, fallback);
        return completion(withProcess(process, fallback));
    }

    private LlmCompletion callLlm(
            LlmEndpoint endpoint,
            List<LlmMessage> messages,
            List<Map<String, Object>> tools,
            boolean streamAnswer,
            ChatStreamListener listener) {
        if (streamAnswer && listener != null) {
            return agentLlmClient.completeWithToolsStreaming(
                    endpoint, messages, tools, delta -> emitAnswerDelta(listener, delta));
        }
        return agentLlmClient.completeWithTools(endpoint, messages, tools);
    }

    private static void emitProcess(ChatStreamListener listener, String text) {
        if (listener == null || text == null || text.isBlank()) {
            return;
        }
        listener.onProcess(text);
    }

    private static void emitProcessThought(ChatStreamListener listener, int round, String text) {
        if (listener == null || text == null) {
            return;
        }
        String t = text.trim();
        if (t.isBlank() || DeepseekDsmlSupport.looksLikeToolMarkup(t)) {
            return;
        }
        if (t.length() > 800) {
            t = t.substring(0, 800) + "…";
        }
        listener.onProcess("思考 #" + round + "\n" + t);
    }

    private static void emitAnswer(ChatStreamListener listener, String answer) {
        if (listener == null || answer == null || answer.isEmpty()) {
            return;
        }
        // Chunk so the UI can show progressive typing even when upstream was non-stream.
        final int chunk = 24;
        for (int i = 0; i < answer.length(); i += chunk) {
            int end = Math.min(answer.length(), i + chunk);
            listener.onAnswerDelta(answer.substring(i, end));
        }
    }

    private static void emitAnswerDelta(ChatStreamListener listener, String delta) {
        if (listener == null || delta == null || delta.isEmpty()) {
            return;
        }
        listener.onAnswerDelta(delta);
    }

    /** Load prior session turns into the LLM message list (before the current user text). */
    private void appendSessionHistory(
            List<LlmMessage> messages, Long userId, UUID sessionPublicId) {
        if (sessionPublicId == null || userId == null) {
            return;
        }
        List<com.tradepulse.agent.dto.response.AgentMessageResponse> history =
                agentSessionService.listMessages(userId, sessionPublicId).items();
        if (history == null || history.isEmpty()) {
            return;
        }
        int from = Math.max(0, history.size() - MAX_HISTORY_MESSAGES);
        for (int i = from; i < history.size(); i++) {
            var item = history.get(i);
            if (item == null || item.content() == null || item.content().isBlank()) {
                continue;
            }
            String role = item.role() == null ? "" : item.role().trim().toLowerCase(Locale.ROOT);
            if ("user".equals(role)) {
                messages.add(LlmMessage.user(item.content().trim()));
            } else if ("assistant".equals(role)) {
                messages.add(
                        LlmMessage.assistant(
                                historyAssistantContent(item.content()), List.of()));
            }
        }
    }

    /** Drop process footer / markup so history stays compact and user-facing. */
    static String historyAssistantContent(String raw) {
        if (raw == null || raw.isBlank()) {
            return "";
        }
        String text = raw.replaceAll("(?s)\\n*<!--tp-process\\n.*?\\n-->\\s*$", "").trim();
        return cleanAssistantText(text);
    }

    /** Mid-plan narration without a real recommendation is not a finished answer. */
    static boolean looksIncompleteAnswer(String text) {
        if (text == null || text.isBlank()) {
            return true;
        }
        String t = text.trim();
        boolean hasPlan =
                containsAny(
                        t,
                        "让我",
                        "接下来",
                        "我将",
                        "我先",
                        "稍等",
                        "正在获取",
                        "获取这些",
                        "确认它们",
                        "再查",
                        "继续调用",
                        "先看一下",
                        "我来查",
                        "我去获取");
        boolean hasConclusion =
                containsAny(t, "推荐", "建议", "结论", "适合", "不适合")
                        && (containsAny(t, "策略") || containsAny(t, "标的", "股票", "代码"));
        // Only stall on explicit "I'll go fetch…" talk without a conclusion.
        return hasPlan && !hasConclusion;
    }

    private static boolean containsAny(String text, String... parts) {
        for (String p : parts) {
            if (text.contains(p)) {
                return true;
            }
        }
        return false;
    }

    /** Last-resort structured summary when the model never concludes. */
    static String synthesizeAdviceFallback(String userText, List<InvokedTool> invoked) {
        StringBuilder sb = new StringBuilder();
        sb.append("（模型未给出完整结论，以下根据已调用工具结果整理）\n");
        boolean sawStrategy = false;
        boolean sawInstrument = false;
        for (InvokedTool item : invoked) {
            if (item.error() || item.result() == null) {
                continue;
            }
            try {
                if ("list_strategies".equals(item.name()) || "get_strategy".equals(item.name())) {
                    if (!sawStrategy) {
                        sb.append("\n【策略相关】\n");
                        sawStrategy = true;
                    }
                    sb.append(formatResult(item.name(), item.result())).append('\n');
                }
                if ("list_instruments".equals(item.name())
                        || "list_watchlist_items".equals(item.name())) {
                    if (!sawInstrument) {
                        sb.append("\n【标的相关】\n");
                        sawInstrument = true;
                    }
                    sb.append(formatResult(item.name(), item.result())).append('\n');
                }
            } catch (RuntimeException ignored) {
                sb.append(item.json()).append('\n');
            }
        }
        if (!sawStrategy && !sawInstrument) {
            return fallbackFromTools(invoked);
        }
        sb.append("\n请结合你的短线风格与本金，在账户页策略详情中继续筛选；需要我指定某一策略 publicId 可再问。");
        if (userText != null && !userText.isBlank()) {
            sb.append("\n（原问题：").append(userText.trim()).append("）");
        }
        return sb.toString().trim();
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

    private static void appendThought(List<String> trace, int round, String text) {
        if (trace == null || text == null) {
            return;
        }
        String t = text.trim();
        if (t.isBlank() || DeepseekDsmlSupport.looksLikeToolMarkup(t)) {
            return;
        }
        // Cap each thought so the footer stays readable.
        if (t.length() > 800) {
            t = t.substring(0, 800) + "…";
        }
        trace.add("思考 #" + round + "\n" + t);
    }

    private static void appendToolStep(List<String> trace, InvokedTool item) {
        if (trace == null || item == null) {
            return;
        }
        trace.add((item.error() ? "失败 " : "完成 ") + item.name());
    }

    /** Full thinking + tool trace for the UI process panel. */
    static String formatTrace(List<String> trace) {
        if (trace == null || trace.isEmpty()) {
            return null;
        }
        return String.join("\n", trace).trim();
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

    /** Embed process footer; UI shows thinking + tools by default. */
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
