package com.tradepulse.agent.service;

import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.agent.dto.response.ToolDescriptor;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.backtest.dto.request.CreateBacktestRequest;
import com.tradepulse.backtest.dto.response.BacktestJobListResponse;
import com.tradepulse.backtest.service.BacktestService;
import com.tradepulse.book.dto.request.BookMemberRequest;
import com.tradepulse.book.dto.request.CreateBookRequest;
import com.tradepulse.book.dto.request.ReplaceMembersRequest;
import com.tradepulse.book.dto.request.UpdateBookRequest;
import com.tradepulse.book.dto.response.BookListResponse;
import com.tradepulse.book.service.StrategyBookService;
import com.tradepulse.exchange.service.ExchangeConnectionService;
import com.tradepulse.indicator.dto.request.CreateCustomIndicatorRequest;
import com.tradepulse.indicator.service.CustomIndicatorService;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.dto.response.CandleListResponse;
import com.tradepulse.marketdata.dto.response.CandleResponse;
import com.tradepulse.marketdata.dto.response.IndicatorPointResponse;
import com.tradepulse.marketdata.dto.response.IndicatorSeriesResponse;
import com.tradepulse.marketdata.dto.response.IndicatorsResponse;
import com.tradepulse.marketdata.indicator.IndicatorType;
import com.tradepulse.marketdata.service.CandleService;
import com.tradepulse.marketdata.service.CategoryService;
import com.tradepulse.marketdata.service.IndicatorService;
import com.tradepulse.marketdata.service.InstrumentService;
import com.tradepulse.paper.dto.request.CreateAccountRequest;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.dto.request.UpdateAccountRequest;
import com.tradepulse.paper.dto.response.AccountDetailResponse;
import com.tradepulse.paper.dto.response.AccountSummaryResponse;
import com.tradepulse.paper.dto.response.OrderListResponse;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.strategy.dto.request.CreateStrategyRequest;
import com.tradepulse.strategy.dto.request.CreateStrategyVersionRequest;
import com.tradepulse.strategy.dto.request.UpdateExecutionRequest;
import com.tradepulse.strategy.service.StrategyService;
import com.tradepulse.subscription.dto.request.CreateSubscriptionRequest;
import com.tradepulse.subscription.dto.request.PatchSubscriptionRequest;
import com.tradepulse.subscription.service.StrategySubscriptionService;
import com.tradepulse.watchlist.dto.request.AddWatchlistItemRequest;
import com.tradepulse.watchlist.dto.request.CreateWatchlistGroupRequest;
import com.tradepulse.watchlist.dto.response.WatchlistGroupResponse;
import com.tradepulse.watchlist.dto.response.WatchlistItemResponse;
import com.tradepulse.watchlist.service.WatchlistService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class AgentToolService {

    public static final String LIST_STRATEGIES = "list_strategies";
    public static final String GET_STRATEGY = "get_strategy";
    public static final String LIST_STRATEGY_SIGNALS = "list_strategy_signals";
    public static final String CREATE_STRATEGY = "create_strategy";
    public static final String CREATE_STRATEGY_VERSION = "create_strategy_version";
    public static final String PAUSE_STRATEGY = "pause_strategy";
    public static final String RESUME_STRATEGY = "resume_strategy";

    public static final String LIST_SUBSCRIPTIONS = "list_subscriptions";
    public static final String CREATE_SUBSCRIPTION = "create_subscription";
    public static final String PATCH_SUBSCRIPTION = "patch_subscription";
    public static final String DELETE_SUBSCRIPTION = "delete_subscription";
    public static final String UPDATE_SUBSCRIPTION_EXECUTION = "update_subscription_execution";

    public static final String LIST_BACKTESTS = "list_backtests";
    public static final String GET_BACKTEST = "get_backtest";
    public static final String GET_BACKTEST_RESULT = "get_backtest_result";
    public static final String LIST_BACKTEST_EQUITY = "list_backtest_equity";
    public static final String CREATE_BACKTEST = "create_backtest";
    public static final String CANCEL_BACKTEST = "cancel_backtest";

    public static final String LIST_CONNECTIONS = "list_connections";
    public static final String GET_CONNECTION = "get_connection";

    public static final String LIST_PAPER_ACCOUNTS = "list_paper_accounts";
    public static final String GET_PAPER_ACCOUNT = "get_paper_account";
    public static final String CREATE_PAPER_ACCOUNT = "create_paper_account";
    public static final String UPDATE_PAPER_ACCOUNT = "update_paper_account";
    public static final String DELETE_PAPER_ACCOUNT = "delete_paper_account";
    public static final String LIST_ORDERS = "list_orders";
    public static final String CREATE_PAPER_ORDER = "create_paper_order";
    public static final String CANCEL_ORDER = "cancel_order";

    public static final String LIST_STRATEGY_BOOKS = "list_strategy_books";
    public static final String GET_STRATEGY_BOOK = "get_strategy_book";
    public static final String CREATE_STRATEGY_BOOK = "create_strategy_book";
    public static final String UPDATE_STRATEGY_BOOK = "update_strategy_book";
    public static final String REPLACE_BOOK_MEMBERS = "replace_book_members";
    public static final String DELETE_STRATEGY_BOOK = "delete_strategy_book";

    public static final String LIST_INSTRUMENTS = "list_instruments";
    public static final String GET_INSTRUMENT = "get_instrument";
    public static final String LIST_CANDLES = "list_candles";
    public static final String GET_INDICATORS = "get_indicators";
    public static final String LIST_CUSTOM_INDICATORS = "list_custom_indicators";
    public static final String GET_CUSTOM_INDICATOR = "get_custom_indicator";
    public static final String CREATE_INDICATOR = "create_indicator";
    public static final String LIST_CATEGORIES = "list_categories";
    public static final String SUMMARIZE_TRADING_CONTEXT = "summarize_trading_context";
    public static final String GET_MARKET_SNAPSHOTS = "get_market_snapshots";

    public static final String LIST_WATCHLIST_GROUPS = "list_watchlist_groups";
    public static final String LIST_WATCHLIST_ITEMS = "list_watchlist_items";
    public static final String CREATE_WATCHLIST_GROUP = "create_watchlist_group";
    public static final String ADD_WATCHLIST_ITEM = "add_watchlist_item";
    public static final String REMOVE_WATCHLIST_ITEM = "remove_watchlist_item";
    public static final String DELETE_WATCHLIST_GROUP = "delete_watchlist_group";

    public static final String WEB_SEARCH = "web_search";
    public static final String WEB_FETCH = "web_fetch";

    private static final int MAX_ITEMS = 20;
    private static final String PROP_STRING = "string";
    private static final String PROP_INTEGER = "integer";
    private static final String PROP_BOOLEAN = "boolean";
    private static final String PROP_ARRAY = "array";
    private static final String PROP_OBJECT = "object";

    private final StrategyService strategyService;
    private final StrategySubscriptionService strategySubscriptionService;
    private final BacktestService backtestService;
    private final ExchangeConnectionService exchangeConnectionService;
    private final PaperService paperService;
    private final StrategyBookService strategyBookService;
    private final InstrumentService instrumentService;
    private final CandleService candleService;
    private final IndicatorService indicatorService;
    private final CustomIndicatorService customIndicatorService;
    private final CategoryService categoryService;
    private final WatchlistService watchlistService;
    private final AgentWebBrowseService agentWebBrowseService;

    public List<ToolDescriptor> listTools() {
        return List.copyOf(catalog().values());
    }

    public List<Map<String, Object>> openaiToolDefinitions() {
        return listTools().stream().map(AgentToolService::toOpenAiTool).toList();
    }

    public Object invoke(AuthUserPrincipal principal, String name, Map<String, Object> params) {
        Map<String, Object> body = params == null ? Map.of() : params;
        return switch (name) {
            case LIST_STRATEGIES -> strategyService.list(principal);
            case GET_STRATEGY -> strategyService.get(principal, requireString(body, "publicId"));
            case LIST_STRATEGY_SIGNALS ->
                    strategyService.listSignals(
                            principal, requireString(body, "publicId"), optInt(body, "limit"));
            case CREATE_STRATEGY ->
                    strategyService.create(
                            principal,
                            new CreateStrategyRequest(
                                    requireString(body, "name"),
                                    requireString(body, "assetClass"),
                                    requireString(body, "dialect"),
                                    requireString(body, "sourceText")));
            case CREATE_STRATEGY_VERSION ->
                    strategyService.addVersion(
                            principal,
                            requireString(body, "publicId"),
                            new CreateStrategyVersionRequest(requireString(body, "sourceText")));
            case PAUSE_STRATEGY -> strategyService.pause(principal, requireString(body, "publicId"));
            case RESUME_STRATEGY -> strategyService.resume(principal, requireString(body, "publicId"));

            case LIST_SUBSCRIPTIONS ->
                    strategySubscriptionService.list(principal, optString(body, "strategyPublicId"));
            case CREATE_SUBSCRIPTION ->
                    strategySubscriptionService.create(
                            principal,
                            new CreateSubscriptionRequest(
                                    requireString(body, "strategyPublicId"),
                                    requireString(body, "instrumentId"),
                                    requireString(body, "interval")));
            case PATCH_SUBSCRIPTION ->
                    strategySubscriptionService.patch(
                            principal,
                            requireString(body, "publicId"),
                            new PatchSubscriptionRequest(
                                    optString(body, "status"),
                                    optString(body, "mode"),
                                    optString(body, "accountPublicId"),
                                    optString(body, "qty"),
                                    optString(body, "connectionPublicId")));
            case DELETE_SUBSCRIPTION -> {
                strategySubscriptionService.delete(principal, requireString(body, "publicId"));
                yield Map.of("ok", true);
            }
            case UPDATE_SUBSCRIPTION_EXECUTION ->
                    strategySubscriptionService.updateExecution(
                            principal,
                            requireString(body, "publicId"),
                            new UpdateExecutionRequest(
                                    requireString(body, "mode"),
                                    optString(body, "accountPublicId"),
                                    optString(body, "qty"),
                                    optString(body, "connectionPublicId"),
                                    null));

            case LIST_BACKTESTS -> limitBacktests(backtestService.list(principal, optString(body, "status")));
            case GET_BACKTEST -> backtestService.get(principal, requireString(body, "publicId"));
            case GET_BACKTEST_RESULT ->
                    backtestService.getResult(principal, requireString(body, "publicId"));
            case LIST_BACKTEST_EQUITY ->
                    backtestService.listEquity(
                            principal,
                            requireString(body, "publicId"),
                            optInstant(body, "from"),
                            optInstant(body, "to"),
                            optInt(body, "limit"));
            case CREATE_BACKTEST ->
                    backtestService.create(
                            principal,
                            new CreateBacktestRequest(
                                    requireString(body, "strategyPublicId"),
                                    requireInstant(body, "startTime"),
                                    requireInstant(body, "endTime"),
                                    optString(body, "initialCash"),
                                    optBoolean(body, "allowGaps"),
                                    optBoolean(body, "followLive"),
                                    optString(body, "instrumentId"),
                                    optString(body, "interval"),
                                    optString(body, "subscriptionPublicId")));
            case CANCEL_BACKTEST ->
                    backtestService.cancel(principal, requireString(body, "publicId"));

            case LIST_CONNECTIONS -> exchangeConnectionService.list(principal);
            case GET_CONNECTION ->
                    exchangeConnectionService.get(principal, requireString(body, "publicId"));

            case LIST_PAPER_ACCOUNTS -> paperService.listAccounts(principal);
            case GET_PAPER_ACCOUNT ->
                    paperService.getAccount(principal, requireString(body, "publicId"));
            case CREATE_PAPER_ACCOUNT ->
                    paperService.createAccount(
                            principal,
                            new CreateAccountRequest(
                                    requireString(body, "assetClass"),
                                    requireString(body, "cash"),
                                    optString(body, "name")));
            case UPDATE_PAPER_ACCOUNT ->
                    paperService.updateAccount(
                            principal,
                            requireString(body, "publicId"),
                            new UpdateAccountRequest(requireString(body, "name")));
            case DELETE_PAPER_ACCOUNT -> {
                paperService.deleteAccount(principal, requireString(body, "publicId"));
                yield Map.of("ok", true);
            }
            case LIST_ORDERS -> listOrders(principal, body);
            case CREATE_PAPER_ORDER ->
                    paperService.createOrder(
                            principal,
                            new CreateOrderRequest(
                                    requireString(body, "accountPublicId"),
                                    requireString(body, "instrumentId"),
                                    requireString(body, "side"),
                                    requireString(body, "quantity"),
                                    optString(body, "price"),
                                    optString(body, "orderType"),
                                    optString(body, "limitPrice"),
                                    optString(body, "clientOrderId"),
                                    "PAPER",
                                    null));
            case CANCEL_ORDER -> paperService.cancelOrder(principal, requireString(body, "publicId"));

            case LIST_STRATEGY_BOOKS -> limitBooks(strategyBookService.list(principal));
            case GET_STRATEGY_BOOK ->
                    strategyBookService.get(principal, requireString(body, "publicId"));
            case CREATE_STRATEGY_BOOK ->
                    strategyBookService.create(
                            principal,
                            new CreateBookRequest(
                                    requireString(body, "name"),
                                    requireString(body, "assetClass"),
                                    requireString(body, "fusionPolicy"),
                                    parseMembers(body.get("members"))));
            case UPDATE_STRATEGY_BOOK ->
                    strategyBookService.update(
                            principal,
                            requireString(body, "publicId"),
                            new UpdateBookRequest(
                                    optString(body, "name"),
                                    optString(body, "fusionPolicy"),
                                    optBoolean(body, "executionEnabled"),
                                    optString(body, "accountPublicId"),
                                    optString(body, "executionMode"),
                                    optString(body, "connectionPublicId")));
            case REPLACE_BOOK_MEMBERS ->
                    strategyBookService.replaceMembers(
                            principal,
                            requireString(body, "publicId"),
                            new ReplaceMembersRequest(requireMembers(body.get("members"))));
            case DELETE_STRATEGY_BOOK -> {
                strategyBookService.delete(principal, requireString(body, "publicId"));
                yield Map.of("ok", true);
            }

            case LIST_INSTRUMENTS ->
                    instrumentService.list(
                            parseAssetClass(optString(body, "assetClass")),
                            optString(body, "q"),
                            optString(body, "categoryId"),
                            optInt(body, "page") == null ? 0 : optInt(body, "page"),
                            optInt(body, "size") == null ? 20 : optInt(body, "size"));
            case GET_INSTRUMENT -> instrumentService.get(requireString(body, "instrumentId"));
            case LIST_CANDLES ->
                    candleService.list(
                            requireString(body, "instrumentId"),
                            requireString(body, "interval"),
                            optInstant(body, "from"),
                            optInstant(body, "to"),
                            optInt(body, "limit"));
            case GET_INDICATORS ->
                    indicatorService.getOrCompute(
                            requireString(body, "instrumentId"),
                            requireString(body, "interval"),
                            parseIndicators(requireString(body, "indicators")),
                            optInstant(body, "from"),
                            optInstant(body, "to"),
                            optInt(body, "limit"));
            case LIST_CUSTOM_INDICATORS -> customIndicatorService.list(principal);
            case GET_CUSTOM_INDICATOR ->
                    customIndicatorService.get(principal, requireUuid(body, "publicId"));
            case CREATE_INDICATOR ->
                    customIndicatorService.create(
                            principal,
                            new CreateCustomIndicatorRequest(
                                    requireString(body, "name"),
                                    optString(body, "description"),
                                    requireString(body, "sourceText")));
            case LIST_CATEGORIES ->
                    categoryService.list(
                            principal, requireAssetClass(body, "assetClass"), null);
            case SUMMARIZE_TRADING_CONTEXT -> summarizeTradingContext(principal);
            case GET_MARKET_SNAPSHOTS -> getMarketSnapshots(body);

            case LIST_WATCHLIST_GROUPS -> watchlistService.listGroups(principal);
            case LIST_WATCHLIST_ITEMS ->
                    watchlistService.listItems(principal, requireString(body, "groupId"));
            case CREATE_WATCHLIST_GROUP ->
                    watchlistService.createGroup(
                            principal,
                            new CreateWatchlistGroupRequest(
                                    requireString(body, "name"), optInt(body, "sortOrder")));
            case ADD_WATCHLIST_ITEM ->
                    watchlistService.addItem(
                            principal,
                            requireString(body, "groupId"),
                            new AddWatchlistItemRequest(requireString(body, "instrumentId")));
            case REMOVE_WATCHLIST_ITEM -> {
                watchlistService.removeItem(
                        principal,
                        requireString(body, "groupId"),
                        requireString(body, "instrumentId"));
                yield Map.of("ok", true);
            }
            case DELETE_WATCHLIST_GROUP -> {
                watchlistService.deleteGroup(principal, requireString(body, "groupId"));
                yield Map.of("ok", true);
            }

            case WEB_SEARCH ->
                    agentWebBrowseService.search(requireString(body, "query"), optInt(body, "limit"));
            case WEB_FETCH ->
                    agentWebBrowseService.fetch(requireString(body, "url"), optInt(body, "maxChars"));

            default ->
                    throw new ApiException(
                            ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Unknown tool: " + name)
                            .withMessageZh("未知工具：" + name);
        };
    }

    private Map<String, ToolDescriptor> catalog() {
        Map<String, ToolDescriptor> tools = new LinkedHashMap<>();

        tools.put(LIST_STRATEGIES, tool(LIST_STRATEGIES, "当前用户策略摘要"));
        tools.put(
                GET_STRATEGY,
                tool(GET_STRATEGY, "策略详情", props(str("publicId")), List.of("publicId")));
        tools.put(
                LIST_STRATEGY_SIGNALS,
                tool(
                        LIST_STRATEGY_SIGNALS,
                        "策略最近信号",
                        props(str("publicId"), integer("limit")),
                        List.of("publicId")));
        tools.put(
                CREATE_STRATEGY,
                tool(
                        CREATE_STRATEGY,
                        "创建策略（含转译）",
                        props(str("name"), str("assetClass"), str("dialect"), str("sourceText")),
                        List.of("name", "assetClass", "dialect", "sourceText")));
        tools.put(
                CREATE_STRATEGY_VERSION,
                tool(
                        CREATE_STRATEGY_VERSION,
                        "追加策略版本",
                        props(str("publicId"), str("sourceText")),
                        List.of("publicId", "sourceText")));
        tools.put(
                PAUSE_STRATEGY,
                tool(PAUSE_STRATEGY, "暂停策略", props(str("publicId")), List.of("publicId")));
        tools.put(
                RESUME_STRATEGY,
                tool(RESUME_STRATEGY, "恢复策略", props(str("publicId")), List.of("publicId")));

        tools.put(
                LIST_SUBSCRIPTIONS,
                tool(LIST_SUBSCRIPTIONS, "策略订阅列表", props(str("strategyPublicId")), List.of()));
        tools.put(
                CREATE_SUBSCRIPTION,
                tool(
                        CREATE_SUBSCRIPTION,
                        "创建策略订阅",
                        props(str("strategyPublicId"), str("instrumentId"), str("interval")),
                        List.of("strategyPublicId", "instrumentId", "interval")));
        tools.put(
                PATCH_SUBSCRIPTION,
                tool(
                        PATCH_SUBSCRIPTION,
                        "更新订阅状态或执行配置",
                        props(
                                str("publicId"),
                                str("status"),
                                str("mode"),
                                str("accountPublicId"),
                                str("qty"),
                                str("connectionPublicId")),
                        List.of("publicId")));
        tools.put(
                DELETE_SUBSCRIPTION,
                tool(DELETE_SUBSCRIPTION, "删除订阅", props(str("publicId")), List.of("publicId")));
        tools.put(
                UPDATE_SUBSCRIPTION_EXECUTION,
                tool(
                        UPDATE_SUBSCRIPTION_EXECUTION,
                        "更新订阅执行配置",
                        props(
                                str("publicId"),
                                str("mode"),
                                str("accountPublicId"),
                                str("qty"),
                                str("connectionPublicId")),
                        List.of("publicId", "mode")));

        tools.put(
                LIST_BACKTESTS,
                tool(LIST_BACKTESTS, "最近回测任务（最多 20 条）", props(str("status")), List.of()));
        tools.put(
                GET_BACKTEST,
                tool(GET_BACKTEST, "回测任务详情", props(str("publicId")), List.of("publicId")));
        tools.put(
                GET_BACKTEST_RESULT,
                tool(GET_BACKTEST_RESULT, "回测结果", props(str("publicId")), List.of("publicId")));
        tools.put(
                LIST_BACKTEST_EQUITY,
                tool(
                        LIST_BACKTEST_EQUITY,
                        "回测权益曲线",
                        props(str("publicId"), str("from"), str("to"), integer("limit")),
                        List.of("publicId")));
        tools.put(
                CREATE_BACKTEST,
                tool(
                        CREATE_BACKTEST,
                        "创建回测任务",
                        props(
                                str("strategyPublicId"),
                                str("startTime"),
                                str("endTime"),
                                str("initialCash"),
                                bool("allowGaps"),
                                bool("followLive"),
                                str("instrumentId"),
                                str("interval"),
                                str("subscriptionPublicId")),
                        List.of("strategyPublicId", "startTime", "endTime")));
        tools.put(
                CANCEL_BACKTEST,
                tool(CANCEL_BACKTEST, "取消回测", props(str("publicId")), List.of("publicId")));

        tools.put(LIST_CONNECTIONS, tool(LIST_CONNECTIONS, "交易所连接（不含密钥）"));
        tools.put(
                GET_CONNECTION,
                tool(GET_CONNECTION, "连接详情（不含密钥）", props(str("publicId")), List.of("publicId")));

        tools.put(LIST_PAPER_ACCOUNTS, tool(LIST_PAPER_ACCOUNTS, "PAPER 账户摘要"));
        tools.put(
                GET_PAPER_ACCOUNT,
                tool(GET_PAPER_ACCOUNT, "模拟账户详情", props(str("publicId")), List.of("publicId")));
        tools.put(
                CREATE_PAPER_ACCOUNT,
                tool(
                        CREATE_PAPER_ACCOUNT,
                        "创建模拟账户",
                        props(str("assetClass"), str("cash"), str("name")),
                        List.of("assetClass", "cash")));
        tools.put(
                UPDATE_PAPER_ACCOUNT,
                tool(
                        UPDATE_PAPER_ACCOUNT,
                        "重命名模拟账户",
                        props(str("publicId"), str("name")),
                        List.of("publicId", "name")));
        tools.put(
                DELETE_PAPER_ACCOUNT,
                tool(DELETE_PAPER_ACCOUNT, "删除模拟账户", props(str("publicId")), List.of("publicId")));
        tools.put(
                LIST_ORDERS,
                tool(
                        LIST_ORDERS,
                        "指定账户最近订单（最多 20 条）",
                        props(str("accountPublicId")),
                        List.of("accountPublicId")));
        tools.put(
                CREATE_PAPER_ORDER,
                tool(
                        CREATE_PAPER_ORDER,
                        "模拟盘下单（强制 PAPER，禁止 LIVE）",
                        props(
                                str("accountPublicId"),
                                str("instrumentId"),
                                str("side"),
                                str("quantity"),
                                str("price"),
                                str("orderType"),
                                str("limitPrice"),
                                str("clientOrderId")),
                        List.of("accountPublicId", "instrumentId", "side", "quantity")));
        tools.put(
                CANCEL_ORDER,
                tool(CANCEL_ORDER, "撤销订单", props(str("publicId")), List.of("publicId")));

        tools.put(LIST_STRATEGY_BOOKS, tool(LIST_STRATEGY_BOOKS, "策略组合 Book 摘要（最多 20 条）"));
        tools.put(
                GET_STRATEGY_BOOK,
                tool(GET_STRATEGY_BOOK, "策略组合详情", props(str("publicId")), List.of("publicId")));
        tools.put(
                CREATE_STRATEGY_BOOK,
                tool(
                        CREATE_STRATEGY_BOOK,
                        "创建策略组合",
                        props(
                                str("name"),
                                str("assetClass"),
                                str("fusionPolicy"),
                                Map.entry(
                                        "members",
                                        Map.of(
                                                "type",
                                                PROP_ARRAY,
                                                "items",
                                                Map.of("type", PROP_OBJECT)))),
                        List.of("name", "assetClass", "fusionPolicy")));
        tools.put(
                UPDATE_STRATEGY_BOOK,
                tool(
                        UPDATE_STRATEGY_BOOK,
                        "更新策略组合",
                        props(
                                str("publicId"),
                                str("name"),
                                str("fusionPolicy"),
                                bool("executionEnabled"),
                                str("accountPublicId"),
                                str("executionMode"),
                                str("connectionPublicId")),
                        List.of("publicId")));
        tools.put(
                REPLACE_BOOK_MEMBERS,
                tool(
                        REPLACE_BOOK_MEMBERS,
                        "替换策略组成员",
                        props(
                                str("publicId"),
                                Map.entry(
                                        "members",
                                        Map.of(
                                                "type",
                                                PROP_ARRAY,
                                                "items",
                                                Map.of("type", PROP_OBJECT)))),
                        List.of("publicId", "members")));
        tools.put(
                DELETE_STRATEGY_BOOK,
                tool(DELETE_STRATEGY_BOOK, "删除策略组合", props(str("publicId")), List.of("publicId")));

        tools.put(
                LIST_INSTRUMENTS,
                tool(
                        LIST_INSTRUMENTS,
                        "搜索标的（用 q 按代码/简称模糊搜；assetClass 如 CN_STOCK）",
                        props(
                                str("assetClass"),
                                str("q"),
                                str("categoryId"),
                                integer("page"),
                                integer("size")),
                        List.of()));
        tools.put(
                GET_INSTRUMENT,
                tool(GET_INSTRUMENT, "标的详情", props(str("instrumentId")), List.of("instrumentId")));
        tools.put(
                LIST_CANDLES,
                tool(
                        LIST_CANDLES,
                        "K 线（interval 如 1d/1h；limit 建议 ≤120）",
                        props(
                                str("instrumentId"),
                                str("interval"),
                                str("from"),
                                str("to"),
                                integer("limit")),
                        List.of("instrumentId", "interval")));
        tools.put(
                GET_INDICATORS,
                tool(
                        GET_INDICATORS,
                        "指标序列。canonical: MA,BOLL,MACD,KDJ,RSI（逗号分隔）。"
                                + " 别名 SMA/EMA→MA，BB→BOLL。MA 含 ma5/ma10/ma20；RSI 为 Wilder(14)。",
                        props(
                                str("instrumentId"),
                                str("interval"),
                                str("indicators"),
                                str("from"),
                                str("to"),
                                integer("limit")),
                        List.of("instrumentId", "interval", "indicators")));
        tools.put(
                LIST_CUSTOM_INDICATORS,
                tool(
                        LIST_CUSTOM_INDICATORS,
                        "列出用户自定义指标（publicId/名称/状态/参数/序列）"));
        tools.put(
                GET_CUSTOM_INDICATOR,
                tool(
                        GET_CUSTOM_INDICATOR,
                        "查看单个自定义指标详情（含 Python 源码与最近错误）",
                        props(str("publicId")),
                        List.of("publicId")));
        tools.put(
                CREATE_INDICATOR,
                tool(
                        CREATE_INDICATOR,
                        "创建自定义指标。sourceText 为 Python：META 声明 {overlay,warmup,params,series} "
                                + "+ compute(ctx)（ctx 含 bars/params，返回 [{openTime, values}]）。"
                                + "Pine 源码会被拒绝——先用指标页的导入转译转成 Python。",
                        props(str("name"), str("description"), str("sourceText")),
                        List.of("name", "sourceText")));
        tools.put(
                LIST_CATEGORIES,
                tool(
                        LIST_CATEGORIES,
                        "标的分类",
                        props(str("assetClass")),
                        List.of("assetClass")));
        tools.put(
                SUMMARIZE_TRADING_CONTEXT,
                tool(
                        SUMMARIZE_TRADING_CONTEXT,
                        "一次拉取建议所需上下文：策略摘要、模拟账户资金/持仓、自选、近期回测+绩效。"
                                + " 回答「本金/风格/选策略选股」类问题时优先先调此工具。"));
        tools.put(
                GET_MARKET_SNAPSHOTS,
                tool(
                        GET_MARKET_SNAPSHOTS,
                        "批量最新行情快照：多标的最新 K 线 + 最新指标点（默认 MA,RSI）。"
                                + " instrumentIds 逗号分隔，最多 8 个。",
                        props(str("instrumentIds"), str("interval"), str("indicators")),
                        List.of("instrumentIds")));

        tools.put(LIST_WATCHLIST_GROUPS, tool(LIST_WATCHLIST_GROUPS, "自选分组"));
        tools.put(
                LIST_WATCHLIST_ITEMS,
                tool(
                        LIST_WATCHLIST_ITEMS,
                        "自选标的",
                        props(str("groupId")),
                        List.of("groupId")));
        tools.put(
                CREATE_WATCHLIST_GROUP,
                tool(
                        CREATE_WATCHLIST_GROUP,
                        "创建自选分组",
                        props(str("name"), integer("sortOrder")),
                        List.of("name")));
        tools.put(
                ADD_WATCHLIST_ITEM,
                tool(
                        ADD_WATCHLIST_ITEM,
                        "加入自选",
                        props(str("groupId"), str("instrumentId")),
                        List.of("groupId", "instrumentId")));
        tools.put(
                REMOVE_WATCHLIST_ITEM,
                tool(
                        REMOVE_WATCHLIST_ITEM,
                        "移出自选",
                        props(str("groupId"), str("instrumentId")),
                        List.of("groupId", "instrumentId")));
        tools.put(
                DELETE_WATCHLIST_GROUP,
                tool(
                        DELETE_WATCHLIST_GROUP,
                        "删除自选分组",
                        props(str("groupId")),
                        List.of("groupId")));

        tools.put(
                WEB_SEARCH,
                tool(
                        WEB_SEARCH,
                        "在线搜索（DuckDuckGo）；返回摘要与若干结果链接",
                        props(str("query"), integer("limit")),
                        List.of("query")));
        tools.put(
                WEB_FETCH,
                tool(
                        WEB_FETCH,
                        "抓取公开网页正文（HTML→纯文本，有长度上限；禁止内网地址）",
                        props(str("url"), integer("maxChars")),
                        List.of("url")));

        return tools;
    }

    private static Map<String, Object> toOpenAiTool(ToolDescriptor descriptor) {
        Map<String, Object> parameters = new LinkedHashMap<>();
        parameters.put("type", "object");
        parameters.put("properties", descriptor.properties());
        if (!descriptor.required().isEmpty()) {
            parameters.put("required", descriptor.required());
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

    private OrderListResponse listOrders(AuthUserPrincipal principal, Map<String, Object> body) {
        OrderListResponse full =
                paperService.listOrders(principal, requireString(body, "accountPublicId"));
        return new OrderListResponse(full.items().stream().limit(MAX_ITEMS).toList());
    }

    private static BacktestJobListResponse limitBacktests(BacktestJobListResponse full) {
        return new BacktestJobListResponse(full.items().stream().limit(MAX_ITEMS).toList());
    }

    private static BookListResponse limitBooks(BookListResponse full) {
        return new BookListResponse(full.items().stream().limit(MAX_ITEMS).toList());
    }

    private static ToolDescriptor tool(String name, String description) {
        return new ToolDescriptor(name, description);
    }

    private static ToolDescriptor tool(
            String name, String description, Map<String, Object> properties, List<String> required) {
        return new ToolDescriptor(name, description, properties, required);
    }

    @SafeVarargs
    private static Map<String, Object> props(Map.Entry<String, Object>... entries) {
        Map<String, Object> map = new LinkedHashMap<>();
        for (Map.Entry<String, Object> entry : entries) {
            map.put(entry.getKey(), entry.getValue());
        }
        return map;
    }

    private static Map.Entry<String, Object> str(String name) {
        return Map.entry(name, Map.of("type", PROP_STRING));
    }

    private static Map.Entry<String, Object> integer(String name) {
        return Map.entry(name, Map.of("type", PROP_INTEGER));
    }

    private static Map.Entry<String, Object> bool(String name) {
        return Map.entry(name, Map.of("type", PROP_BOOLEAN));
    }

    private static String requireString(Map<String, Object> body, String key) {
        String value = optString(body, key);
        if (value == null || value.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, key + " is required")
                    .withMessageZh(key + " 不能为空");
        }
        return value;
    }

    private static UUID requireUuid(Map<String, Object> body, String key) {
        String value = requireString(body, key);
        try {
            return UUID.fromString(value);
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    key + " must be a UUID: " + value)
                    .withMessageZh(key + " 必须是 UUID：" + value);
        }
    }

    private static String optString(Map<String, Object> body, String key) {
        Object raw = body.get(key);
        if (raw == null) {
            return null;
        }
        String value = raw.toString().trim();
        return value.isEmpty() ? null : value;
    }

    private static Integer optInt(Map<String, Object> body, String key) {
        Object raw = body.get(key);
        if (raw == null) {
            return null;
        }
        if (raw instanceof Number number) {
            return number.intValue();
        }
        try {
            return Integer.parseInt(raw.toString().trim());
        } catch (NumberFormatException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, key + " must be an integer")
                    .withMessageZh(key + " 必须是整数");
        }
    }

    private static Boolean optBoolean(Map<String, Object> body, String key) {
        Object raw = body.get(key);
        if (raw == null) {
            return null;
        }
        if (raw instanceof Boolean bool) {
            return bool;
        }
        String value = raw.toString().trim().toLowerCase(Locale.ROOT);
        if ("true".equals(value)) {
            return true;
        }
        if ("false".equals(value)) {
            return false;
        }
        throw new ApiException(
                ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, key + " must be a boolean")
                .withMessageZh(key + " 必须是布尔值（true / false）");
    }

    private static Instant requireInstant(Map<String, Object> body, String key) {
        Instant value = optInstant(body, key);
        if (value == null) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, key + " is required")
                    .withMessageZh(key + " 不能为空");
        }
        return value;
    }

    private static Instant optInstant(Map<String, Object> body, String key) {
        String raw = optString(body, key);
        if (raw == null) {
            return null;
        }
        try {
            return Instant.parse(raw);
        } catch (RuntimeException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    key + " must be ISO-8601 instant")
                    .withMessageZh(key + " 必须是 ISO-8601 时间格式");
        }
    }

    private static AssetClass requireAssetClass(Map<String, Object> body, String key) {
        AssetClass value = parseAssetClass(requireString(body, key));
        if (value == null) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, key + " is invalid")
                    .withMessageZh(key + " 取值非法");
        }
        return value;
    }

    private static AssetClass parseAssetClass(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return AssetClass.valueOf(raw.trim().toUpperCase(Locale.ROOT));
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "assetClass is invalid")
                    .withMessageZh("assetClass 取值非法");
        }
    }

    private static Set<IndicatorType> parseIndicators(String csv) {
        return IndicatorService.parseIndicators(csv);
    }

    /**
     * One-shot context pack for advice questions — cuts many LLM round-trips.
     */
    private Map<String, Object> summarizeTradingContext(AuthUserPrincipal principal) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("strategies", strategyService.list(principal));
        out.put("subscriptions", strategySubscriptionService.list(principal, null));
        out.put("books", limitBooks(strategyBookService.list(principal)));

        List<Map<String, Object>> paper = new ArrayList<>();
        for (AccountSummaryResponse summary : paperService.listAccounts(principal).items()) {
            AccountDetailResponse detail =
                    paperService.getAccount(principal, summary.publicId().toString());
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("publicId", detail.publicId());
            row.put("name", detail.name());
            row.put("assetClass", detail.assetClass());
            row.put("currency", detail.currency());
            row.put("cash", detail.cash());
            row.put(
                    "positions",
                    detail.positions() == null
                            ? List.of()
                            : detail.positions().stream().limit(12).toList());
            paper.add(row);
        }
        out.put("paperAccounts", paper);

        List<Map<String, Object>> watchlists = new ArrayList<>();
        for (WatchlistGroupResponse group : watchlistService.listGroups(principal).items()) {
            List<WatchlistItemResponse> items =
                    watchlistService.listItems(principal, group.groupId()).items();
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("groupId", group.groupId());
            row.put("name", group.name());
            row.put("items", items.stream().limit(30).toList());
            watchlists.add(row);
        }
        out.put("watchlists", watchlists);

        List<Map<String, Object>> backtests = new ArrayList<>();
        int n = 0;
        for (var job : limitBacktests(backtestService.list(principal, null)).items()) {
            if (n >= 12) {
                break;
            }
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("publicId", job.publicId());
            row.put("strategyPublicId", job.strategyPublicId());
            row.put("instrumentId", job.instrumentId());
            row.put("interval", job.interval());
            row.put("status", job.status());
            row.put("startTime", job.startTime());
            row.put("endTime", job.endTime());
            if ("SUCCEEDED".equalsIgnoreCase(job.status())) {
                try {
                    row.put(
                            "result",
                            backtestService.getResult(principal, job.publicId().toString()));
                } catch (ApiException ex) {
                    row.put("resultError", ex.getMessage());
                }
            } else if (job.errorMessage() != null && !job.errorMessage().isBlank()) {
                row.put("errorMessage", job.errorMessage());
            }
            backtests.add(row);
            n++;
        }
        out.put("recentBacktests", backtests);
        out.put(
                "hint",
                "Prefer this pack first for advice. Then call get_market_snapshots on candidates."
                        + " Indicators: MA,BOLL,MACD,KDJ,RSI (SMA/EMA→MA).");
        return out;
    }

    private Map<String, Object> getMarketSnapshots(Map<String, Object> body) {
        String idsRaw = requireString(body, "instrumentIds");
        String interval = optString(body, "interval");
        if (interval == null || interval.isBlank()) {
            interval = "1d";
        }
        String indicatorsCsv = optString(body, "indicators");
        if (indicatorsCsv == null || indicatorsCsv.isBlank()) {
            indicatorsCsv = "MA,RSI";
        }
        Set<IndicatorType> indicators = parseIndicators(indicatorsCsv);

        List<String> ids = new ArrayList<>();
        for (String part : idsRaw.split(",")) {
            String id = part.trim();
            if (!id.isEmpty()) {
                ids.add(id);
            }
            if (ids.size() >= 8) {
                break;
            }
        }
        if (ids.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "instrumentIds must not be empty")
                    .withMessageZh("instrumentIds 不能为空");
        }

        List<Map<String, Object>> items = new ArrayList<>();
        for (String instrumentId : ids) {
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("instrumentId", instrumentId);
            row.put("interval", interval);
            try {
                CandleListResponse candles =
                        candleService.list(instrumentId, interval, null, null, 2);
                CandleResponse last =
                        candles.items() == null || candles.items().isEmpty()
                                ? null
                                : candles.items().get(candles.items().size() - 1);
                row.put("lastBar", last);
                IndicatorsResponse ind =
                        indicatorService.getOrCompute(
                                instrumentId, interval, indicators, null, null, 5);
                Map<String, Object> latest = new LinkedHashMap<>();
                for (Map.Entry<String, IndicatorSeriesResponse> e : ind.series().entrySet()) {
                    List<IndicatorPointResponse> pts = e.getValue().points();
                    if (pts != null && !pts.isEmpty()) {
                        latest.put(e.getKey(), pts.get(pts.size() - 1));
                    }
                }
                row.put("latestIndicators", latest);
                row.put("asOf", ind.asOf());
            } catch (ApiException ex) {
                row.put("error", ex.getMessage());
            } catch (RuntimeException ex) {
                row.put("error", "snapshot failed");
            }
            items.add(row);
        }
        return Map.of("items", items);
    }

    @SuppressWarnings("unchecked")
    private static List<BookMemberRequest> parseMembers(Object raw) {
        if (raw == null) {
            return null;
        }
        return requireMembers(raw);
    }

    private static List<BookMemberRequest> requireMembers(Object raw) {
        if (!(raw instanceof List<?> list)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "members must be an array")
                    .withMessageZh("members 必须是数组");
        }
        List<BookMemberRequest> members = new ArrayList<>();
        for (Object item : list) {
            if (!(item instanceof Map<?, ?> map)) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "members items must be objects")
                        .withMessageZh("members 的每一项都必须是对象");
            }
            Object strategyPublicId = map.get("strategyPublicId");
            if (strategyPublicId == null || strategyPublicId.toString().isBlank()) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "members.strategyPublicId is required")
                        .withMessageZh("members.strategyPublicId 不能为空");
            }
            Integer sortOrder = null;
            Object sortRaw = map.get("sortOrder");
            if (sortRaw instanceof Number number) {
                sortOrder = number.intValue();
            } else if (sortRaw != null) {
                sortOrder = Integer.parseInt(sortRaw.toString());
            }
            Object weight = map.get("weight");
            members.add(
                    new BookMemberRequest(
                            strategyPublicId.toString(),
                            sortOrder,
                            weight == null ? null : weight.toString()));
        }
        return members;
    }
}
