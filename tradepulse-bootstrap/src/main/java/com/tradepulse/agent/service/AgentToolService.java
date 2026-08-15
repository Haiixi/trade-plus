package com.tradepulse.agent.service;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.agent.dto.response.ToolDescriptor;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.backtest.dto.response.BacktestJobListResponse;
import com.tradepulse.backtest.service.BacktestService;
import com.tradepulse.book.dto.response.BookListResponse;
import com.tradepulse.book.service.StrategyBookService;
import com.tradepulse.exchange.service.ExchangeConnectionService;
import com.tradepulse.paper.dto.response.OrderListResponse;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.strategy.service.StrategyService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class AgentToolService {

    public static final String LIST_STRATEGIES = "list_strategies";
    public static final String LIST_BACKTESTS = "list_backtests";
    public static final String LIST_CONNECTIONS = "list_connections";
    public static final String LIST_PAPER_ACCOUNTS = "list_paper_accounts";
    public static final String LIST_ORDERS = "list_orders";
    public static final String LIST_STRATEGY_BOOKS = "list_strategy_books";

    private static final int MAX_ITEMS = 20;

    private final StrategyService strategyService;
    private final BacktestService backtestService;
    private final ExchangeConnectionService exchangeConnectionService;
    private final PaperService paperService;
    private final StrategyBookService strategyBookService;

    public List<ToolDescriptor> listTools() {
        return List.of(
                new ToolDescriptor(LIST_STRATEGIES, "当前用户策略摘要"),
                new ToolDescriptor(LIST_BACKTESTS, "最近回测任务（最多 20 条）"),
                new ToolDescriptor(LIST_CONNECTIONS, "交易所连接（不含密钥）"),
                new ToolDescriptor(LIST_PAPER_ACCOUNTS, "PAPER 账户摘要"),
                new ToolDescriptor(LIST_ORDERS, "指定账户最近订单（最多 20 条，需 accountPublicId）"),
                new ToolDescriptor(LIST_STRATEGY_BOOKS, "策略组合 Book 摘要（最多 20 条）"));
    }

    public List<Map<String, Object>> openaiToolDefinitions() {
        return listTools().stream().map(AgentToolService::toOpenAiTool).toList();
    }

    private static Map<String, Object> toOpenAiTool(ToolDescriptor descriptor) {
        Map<String, Object> parameters = new LinkedHashMap<>();
        parameters.put("type", "object");
        if (LIST_ORDERS.equals(descriptor.name())) {
            parameters.put("properties", Map.of("accountPublicId", Map.of("type", "string")));
            parameters.put("required", List.of("accountPublicId"));
        } else {
            parameters.put("properties", Map.of());
        }
        Map<String, Object> function = new LinkedHashMap<>();
        function.put("name", descriptor.name());
        function.put("description", descriptor.description());
        function.put("parameters", parameters);
        Map<String, Object> tool = new LinkedHashMap<>();
        tool.put("type", "function");
        tool.put("function", function);
        return tool;
    }

    public Object invoke(AuthUserPrincipal principal, String name, Map<String, Object> params) {
        Map<String, Object> body = params == null ? Map.of() : params;
        return switch (name) {
            case LIST_STRATEGIES -> strategyService.list(principal);
            case LIST_BACKTESTS -> limitBacktests(backtestService.list(principal, null));
            case LIST_CONNECTIONS -> exchangeConnectionService.list(principal);
            case LIST_PAPER_ACCOUNTS -> paperService.listAccounts(principal);
            case LIST_ORDERS -> listOrders(principal, body);
            case LIST_STRATEGY_BOOKS -> limitBooks(strategyBookService.list(principal));
            default ->
                    throw new ApiException(
                            ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Unknown tool: " + name);
        };
    }

    private OrderListResponse listOrders(AuthUserPrincipal principal, Map<String, Object> body) {
        Object raw = body.get("accountPublicId");
        String accountPublicId = raw == null ? null : raw.toString().trim();
        if (accountPublicId == null || accountPublicId.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "accountPublicId is required");
        }
        OrderListResponse full = paperService.listOrders(principal, accountPublicId);
        return new OrderListResponse(full.items().stream().limit(MAX_ITEMS).toList());
    }

    private static BacktestJobListResponse limitBacktests(BacktestJobListResponse full) {
        return new BacktestJobListResponse(full.items().stream().limit(MAX_ITEMS).toList());
    }

    private static BookListResponse limitBooks(BookListResponse full) {
        return new BookListResponse(full.items().stream().limit(MAX_ITEMS).toList());
    }
}
