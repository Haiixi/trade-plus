package com.tradepulse.trade.service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.function.Function;
import java.util.stream.Collectors;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.data.domain.Sort;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.account.support.AccountAuthStatus;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Fill;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.dto.response.PositionResponse;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.service.PaperPositionViewService;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.position.domain.ClosedTradeCalculator;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.AccountValuationService;
import com.tradepulse.position.service.ExecutionModeService;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.domain.TradeTaskLog;
import com.tradepulse.trade.dto.response.TradeTaskDetailPageResponse;
import com.tradepulse.trade.dto.response.TradeTaskFillItem;
import com.tradepulse.trade.dto.response.TradeTaskListResponse;
import com.tradepulse.trade.dto.response.TradeTaskLogItem;
import com.tradepulse.trade.dto.response.TradeTaskOptionsResponse;
import com.tradepulse.trade.dto.response.TradeTaskPlanItem;
import com.tradepulse.trade.dto.response.TradeTaskShadowItem;
import com.tradepulse.trade.dto.response.TradeTaskSignalItem;
import com.tradepulse.trade.dto.response.TradeTaskView;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.json.JsonMapper;

/**
 * 交易查询（需求 §5.7 列表 / §5.8 明细）：状态读取时推导、统计按交易归因。
 *
 * <p>性能取舍（已在任务说明确认）：交易数量小（每用户个位数到几十条），列表一次取出
 * 当前用户的全部交易并带出关联实体后在内存里推导状态、过滤、分页；统计口径（FIFO 平仓 /
 * 成交手续费 / 桶内持仓）逐条交易查询。交易规模上来后再考虑汇总表。
 */
@Service
@RequiredArgsConstructor
@Slf4j
public class TradeTaskQueryService {

    public static final int DEFAULT_MAX_AUTO_ORDERS_PER_DAY = 3;

    private static final BigDecimal ZERO = BigDecimal.ZERO;
    private static final String ORDER_STATUS_FILLED = "FILLED";
    /** 明细汇总的「拦截」口径：自动执行被风控拒绝 / 计划计算未通过（MANUAL、长线档不算）。 */
    private static final Set<String> BLOCKED_REASONS = Set.of(
            ShadowOrder.Reason.AUTO_REJECTED.name(),
            ShadowOrder.Reason.PLAN_REJECTED.name());

    private final TradeTaskRepository taskRepository;
    private final TradeTaskLogRepository logRepository;
    private final AccountRepository accountRepository;
    private final StrategyRepository strategyRepository;
    private final StrategySubscriptionRepository subscriptionRepository;
    private final StrategyAllocationRepository allocationRepository;
    private final ConnectionRepository connectionRepository;
    private final SignalRepository signalRepository;
    private final OrderRepository orderRepository;
    private final PositionPlanRepository planRepository;
    private final ShadowOrderRepository shadowOrderRepository;
    private final FillRepository fillRepository;
    private final PositionRepository positionRepository;
    private final ExecutionModeService executionModeService;
    private final AccountValuationService valuationService;
    private final TradeTaskStatusResolver statusResolver;
    private final PaperService paperService;
    private final PaperPositionViewService positionViewService;
    private final JsonMapper jsonMapper;

    /** 部署级真实提交武装开关（默认 false）；视图透出供前端展示「本轮未开启真实下单」。 */
    @org.springframework.beans.factory.annotation.Value("${tradepulse.deepcoin.real-submit-armed:false}")
    private boolean realSubmitArmed;

    // —— 表单选项 ——

    /** 新建交易表单选项：周期档固定九个、每日自动下单默认 3 笔、实盘自动交易未就绪（影子运行）。 */
    @Transactional(readOnly = true)
    public TradeTaskOptionsResponse options() {
        return new TradeTaskOptionsResponse(
                List.copyOf(com.tradepulse.strategy.support.ExecutionConfigFactory.SUPPORTED_INTERVALS
                        .stream()
                        .sorted(Comparator.comparingInt(TradeTaskQueryService::intervalOrder))
                        .toList()),
                DEFAULT_MAX_AUTO_ORDERS_PER_DAY,
                false);
    }

    private static int intervalOrder(String interval) {
        return switch (interval) {
            case "1m" -> 0;
            case "5m" -> 1;
            case "15m" -> 2;
            case "1h" -> 3;
            case "4h" -> 4;
            case "1d" -> 5;
            case "1w" -> 6;
            case "1M" -> 7;
            case "1y" -> 8;
            default -> 9;
        };
    }

    // —— 视图 ——

    /** 单个交易视图：状态推导 + 统计（口径见类注释）。 */
    @Transactional(readOnly = true)
    public TradeTaskView viewOf(TradeTask task) {
        return viewOf(task, new ViewCache());
    }

    /**
     * 视图构建的请求内缓存：列表页会为同一批交易逐条构建视图，账户、策略、订阅、资金桶、
     * 执行模式、连接状态、最近信号在同一请求内不会变，按 id 复用即可，避免 N 倍重复查询。
     */
    private static final class ViewCache {
        private final Map<Long, Optional<Account>> accounts = new HashMap<>();
        private final Map<Long, Optional<Strategy>> strategies = new HashMap<>();
        private final Map<Long, Optional<StrategySubscription>> subscriptions = new HashMap<>();
        private final Map<Long, Optional<StrategyAllocation>> allocations = new HashMap<>();
        private final Map<Long, Optional<Connection>> connections = new HashMap<>();
        private final Map<Long, Optional<Connection>> executionConnections = new HashMap<>();
        private final Map<String, String> executionModes = new HashMap<>();
        private final Map<String, BigDecimal> usedAmounts = new HashMap<>();
        private final Map<String, BigDecimal> unrealized = new HashMap<>();
        private final Map<String, List<Position>> taskPositions = new HashMap<>();
        private final Map<Long, Optional<Signal>> lastSignals = new HashMap<>();
        private final Map<Long, List<ShadowOrder>> shadowOrders = new HashMap<>();
        private final Map<Long, List<Order>> orders = new HashMap<>();
        private final Map<Long, List<Fill>> fillsByOrder = new HashMap<>();
        private boolean fillsPreloaded;
    }

    private TradeTaskView viewOf(TradeTask task, ViewCache cache) {
        Account account = accountOf(task.getAccountId(), cache);
        Strategy strategy = strategyOf(task.getStrategyId(), cache);
        StrategySubscription subscription = subscriptionOf(task.getSubscriptionId(), cache);
        StrategyAllocation allocation = allocationOf(task.getAllocationId(), cache);
        String authStatus = authStatusOf(account, cache);
        String executionJsonMode = subscription == null || subscription.getExecutionJson() == null
                ? null
                : String.valueOf(subscription.getExecutionJson().getOrDefault("mode", "OFF"));
        String resolvedExecutionMode = account == null
                ? "MANUAL"
                : executionModeOf(account, task, cache);
        TradeTaskStatusResolver.Resolved resolved = statusResolver.resolve(
                TradeTaskStatusResolver.StatusInput.of(
                        task, account, strategy, subscription, authStatus,
                        executionJsonMode, resolvedExecutionMode));

        Long allocationId = task.getAllocationId();
        // V66 D3：交易详情只计本交易份额的占用与浮动盈亏（同账户其他交易不出现、不计入）；
        // 资金桶自身的统计接口仍按整桶口径（StrategyAllocationService）不变。
        String scopeKey = task.getId() + ":" + allocationId + ":" + task.getInstrumentId();
        String positionKey = task.getId() + ":" + task.getInstrumentId();
        List<Position> ownPositions = cache.taskPositions.computeIfAbsent(
                positionKey,
                key -> positionRepository.findByAccountIdAndInstrumentIdAndTradeTaskIdOrderByIdAsc(
                        task.getAccountId(), task.getInstrumentId(), task.getId()));
        BigDecimal usedAmount = scale(cache.usedAmounts.computeIfAbsent(
                scopeKey, key -> usedNotionalOfTask(ownPositions)));
        BigDecimal unrealized = unrealizedOf(ownPositions, task.getId(), task.getInstrumentId(), cache);
        Instant todayStart = LocalDate.now(ZoneOffset.UTC).atStartOfDay().toInstant(ZoneOffset.UTC);
        BigDecimal todayRealized = ZERO;

        boolean shadow = TradeTaskStatusResolver.STATUS_SHADOW.equals(resolved.status());
        long ordersCount;
        Instant lastOrderAt;
        BigDecimal realized;
        BigDecimal fees;
        BigDecimal maxDrawdown;
        int closedTrades;
        int winCount;
        long blockedCount = shadowsOf(task.getId(), cache).stream()
                .filter(shadowOrder -> shadowOrder.getReason() != null
                        && BLOCKED_REASONS.contains(shadowOrder.getReason()))
                .count();
        List<BigDecimal> closedPnls;
        if (shadow) {
            // 影子运行：没有真实订单，统计来自影子订单（CLOSED 的 pnl 合计计入已实现盈亏）
            List<ShadowOrder> shadows = shadowsOf(task.getId(), cache);
            ordersCount = shadows.size();
            lastOrderAt = shadows.stream()
                    .map(ShadowOrder::getOpenedAt)
                    .filter(Objects::nonNull)
                    .max(Instant::compareTo)
                    .orElse(null);
            realized = ZERO;
            closedTrades = 0;
            winCount = 0;
            for (ShadowOrder shadowOrder : shadows) {
                if (!ShadowOrder.Status.CLOSED.name().equals(shadowOrder.getStatus())) {
                    continue;
                }
                closedTrades++;
                BigDecimal pnl = shadowOrder.getPnl();
                if (pnl != null) {
                    realized = realized.add(pnl);
                    if (pnl.signum() > 0) {
                        winCount++;
                    }
                    Instant closedAt = shadowOrder.getClosedAt();
                    if (closedAt != null && !closedAt.isBefore(todayStart)) {
                        todayRealized = todayRealized.add(pnl);
                    }
                }
            }
            maxDrawdown = maxDrawdownOf(shadows.stream()
                    .filter(s -> ShadowOrder.Status.CLOSED.name().equals(s.getStatus()))
                    .sorted(Comparator.comparing(
                                    ShadowOrder::getClosedAt,
                                    Comparator.nullsLast(Comparator.naturalOrder()))
                            .thenComparing(ShadowOrder::getId))
                    .map(s -> s.getPnl() == null ? ZERO : s.getPnl())
                    .toList());
            closedPnls = shadows.stream()
                    .filter(s -> ShadowOrder.Status.CLOSED.name().equals(s.getStatus()))
                    .sorted(Comparator.comparing(
                                    ShadowOrder::getClosedAt,
                                    Comparator.nullsLast(Comparator.naturalOrder()))
                            .thenComparing(ShadowOrder::getId))
                    .map(s -> s.getPnl() == null ? ZERO : s.getPnl())
                    .toList();
            fees = ZERO;
        } else {
            List<Order> allOrders = ordersOf(task.getId(), cache);
            List<Order> filledAsc = allOrders.stream()
                    .filter(order -> ORDER_STATUS_FILLED.equals(order.getStatus()))
                    .sorted(Comparator.comparing(Order::getCreatedAt,
                                    Comparator.nullsFirst(Comparator.naturalOrder()))
                            .thenComparing(Order::getId,
                                    Comparator.nullsFirst(Comparator.naturalOrder())))
                    .toList();
            List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(filledAsc);
            ordersCount = allOrders.size();
            lastOrderAt = allOrders.stream()
                    .map(Order::getCreatedAt)
                    .filter(Objects::nonNull)
                    .max(Instant::compareTo)
                    .orElse(null);
            realized = ZERO;
            for (ClosedTradeCalculator.ClosedTrade trade : trades) {
                realized = realized.add(trade.pnl());
                if (trade.closedAt() != null && !trade.closedAt().isBefore(todayStart)) {
                    todayRealized = todayRealized.add(trade.pnl());
                }
            }
            maxDrawdown = maxDrawdownOf(
                    trades.stream().map(ClosedTradeCalculator.ClosedTrade::pnl).toList());
            closedPnls = trades.stream().map(ClosedTradeCalculator.ClosedTrade::pnl).toList();
            closedTrades = trades.size();
            winCount = (int) trades.stream().filter(t -> t.pnl().signum() > 0).count();
            fees = feesOf(allOrders, cache);
        }

        Instant lastSignalAt = lastSignalOf(task.getSubscriptionId(), cache);
        String executionChannel = task.getExecutionChannel() == null
                ? TradeTask.EXECUTION_CHANNEL_SHADOW
                : task.getExecutionChannel();
        Connection executionConnection = connectionById(task.getExecutionConnectionId(), cache);
        TradeTaskView.ExecutionConnection executionConnectionView =
                executionConnection == null
                        ? null
                        : new TradeTaskView.ExecutionConnection(
                                executionConnection.getPublicId(),
                                executionConnection.getVenue(),
                                executionConnection.getNetwork(),
                                executionConnection.getLabel(),
                                executionConnection.getStatus(),
                                executionConnection.getStatusReason());

        return new TradeTaskView(
                task.getPublicId(),
                task.getName(),
                task.getOrigin(),
                task.isArchived(),
                account == null ? null : account.getPublicId(),
                account == null ? null : account.getName(),
                account == null ? null : account.getCategory(),
                account == null ? null : account.getMode(),
                account == null ? null : account.getStatus(),
                strategy == null ? null : strategy.getPublicId(),
                strategy == null ? null : strategy.getName(),
                strategy == null ? null : strategy.getStatus(),
                task.getInstrumentId(),
                task.getBarInterval(),
                task.getExecutionMode(),
                executionChannel,
                executionConnectionView,
                realSubmitArmed,
                scale(task.getAmount()).stripTrailingZeros().toPlainString(),
                scale(usedAmount).stripTrailingZeros().toPlainString(),
                allocation == null ? null : scale(allocation.getAllocatedAmount())
                        .stripTrailingZeros().toPlainString(),
                task.isSharedBucket(),
                allocation == null ? null : allocation.getPublicId(),
                task.getRiskPct() == null ? null : task.getRiskPct().stripTrailingZeros().toPlainString(),
                task.getMaxNotionalPerOrder() == null
                        ? null
                        : task.getMaxNotionalPerOrder().stripTrailingZeros().toPlainString(),
                task.getMaxAutoOrdersPerDay(),
                task.isEnabled(),
                resolved.status(),
                resolved.pauseReason(),
                authStatus,
                lastSignalAt,
                lastOrderAt,
                ordersCount,
                scale(realized).stripTrailingZeros().toPlainString(),
                scale(unrealized).stripTrailingZeros().toPlainString(),
                scale(todayRealized).stripTrailingZeros().toPlainString(),
                scale(fees).stripTrailingZeros().toPlainString(),
                closedTrades,
                winCount,
                scale(maxDrawdown).stripTrailingZeros().toPlainString(),
                blockedCount,
                profitFactorOf(closedPnls),
                expectancyOf(realized, closedTrades),
                task.getNotes(),
                task.getScheduledStartAt(),
                task.getExpiresAt(),
                task.getAutoStartAttemptedAt(),
                task.getCreatedAt(),
                task.getUpdatedAt());
    }

    // —— 列表 ——

    /**
     * 列表（需求 §5.7）：内存过滤 + 时间范围 + 排序 + 分页；summary 按过滤后的集合统计。
     * archived 缺省只看未归档；"true" 只看已归档；"all" 全部。
     *
     * <p>2026-12-11 补齐：from / to 按创建日期过滤（含首尾，格式 yyyy-MM-dd）；
     * sort 支持 createdAt（缺省）/ realizedPnl / unrealizedPnl / totalPnl / todayPnl /
     * winRate / name，dir 为 asc / desc（缺省 desc）。排序在内存完成，交易规模上来后再下推数据库。
     */
    @Transactional(readOnly = true)
    public TradeTaskListResponse list(
            Long userId,
            String status,
            String accountPublicId,
            String strategyPublicId,
            String interval,
            String instrumentId,
            String mode,
            String origin,
            String archived,
            String q,
            String from,
            String to,
            String sort,
            String dir,
            int page,
            int size) {
        List<TradeTask> tasks = taskRepository.findByUserIdOrderByCreatedAtDesc(userId);
        Map<UUID, Long> taskIdByPublicId = tasks.stream()
                .collect(Collectors.toMap(TradeTask::getPublicId, TradeTask::getId));

        String statusFilter = upper(status);
        String modeFilter = upper(mode);
        String originFilter = upper(origin);
        UUID accountId = parseUuidOrNull(accountPublicId);
        UUID strategyId = parseUuidOrNull(strategyPublicId);
        String keyword = q == null || q.isBlank() ? null : q.trim().toLowerCase(Locale.ROOT);
        boolean includeArchived = "all".equalsIgnoreCase(archived == null ? "" : archived.trim());
        boolean archivedOnly = archived != null && "true".equalsIgnoreCase(archived.trim());
        Instant fromInstant = parseDateStart(from);
        Instant toInstant = parseDateEndExclusive(to);

        // 先用交易实体字段做廉价过滤，再构建视图：按账户 / 策略 / 日期等筛选时不必为
        // 不相关的交易查询订单、持仓、信号。状态过滤依赖推导结果，放到视图之后。
        ViewCache cache = new ViewCache();
        List<TradeTask> candidates = tasks.stream()
                .filter(task -> archivedOnly ? task.isArchived() : (includeArchived || !task.isArchived()))
                .filter(task -> accountId == null || accountId.equals(accountPublicIdOf(task, cache)))
                .filter(task -> strategyId == null || strategyId.equals(strategyPublicIdOf(task, cache)))
                .filter(task -> interval == null || interval.isBlank()
                        || interval.equals(task.getBarInterval()))
                .filter(task -> instrumentId == null || instrumentId.isBlank()
                        || instrumentId.equals(task.getInstrumentId()))
                .filter(task -> modeFilter == null
                        || modeFilter.equals(accountModeOf(task, cache)))
                .filter(task -> originFilter == null || originFilter.equals(task.getOrigin()))
                .filter(task -> keyword == null
                        || (task.getName() != null
                                && task.getName().toLowerCase(Locale.ROOT).contains(keyword)))
                .filter(task -> fromInstant == null
                        || (task.getCreatedAt() != null && !task.getCreatedAt().isBefore(fromInstant)))
                .filter(task -> toInstant == null
                        || (task.getCreatedAt() != null && task.getCreatedAt().isBefore(toInstant)))
                .toList();
        preloadRelations(candidates, cache);
        List<TradeTaskView> all = candidates.stream().map(task -> viewOf(task, cache)).toList();

        List<TradeTaskView> filtered = all.stream()
                .filter(v -> statusFilter == null || statusFilter.equals(v.status()))
                .toList();

        List<TradeTaskView> sorted = sortTasks(filtered, sort, dir);

        long running = sorted.stream().filter(v -> TradeTaskStatusResolver.STATUS_RUNNING.equals(v.status())).count();
        long paused = sorted.stream().filter(v -> TradeTaskStatusResolver.STATUS_PAUSED.equals(v.status())).count();
        long shadow = sorted.stream().filter(v -> TradeTaskStatusResolver.STATUS_SHADOW.equals(v.status())).count();
        long off = sorted.stream().filter(v -> TradeTaskStatusResolver.STATUS_OFF.equals(v.status())).count();
        Instant todayStart = LocalDate.now(ZoneOffset.UTC).atStartOfDay().toInstant(ZoneOffset.UTC);
        List<Long> filteredTaskIds = sorted.stream()
                .map(v -> taskIdByPublicId.get(v.publicId()))
                .filter(Objects::nonNull)
                .toList();
        long todayOrders = filteredTaskIds.isEmpty()
                ? 0
                : orderRepository.countByTradeTaskIdInAndCreatedAtGreaterThanEqual(
                        filteredTaskIds, todayStart);

        BigDecimal realizedSum = sumPnl(sorted, TradeTaskView::realizedPnl);
        BigDecimal unrealizedSum = sumPnl(sorted, TradeTaskView::unrealizedPnl);
        BigDecimal todaySum = sumPnl(sorted, TradeTaskView::todayRealizedPnl);
        BigDecimal feesSum = sumPnl(sorted, TradeTaskView::fees);
        int closedTrades = sorted.stream().mapToInt(TradeTaskView::closedTrades).sum();
        int winCount = sorted.stream().mapToInt(TradeTaskView::winCount).sum();

        int safePage = Math.max(page, 0);
        int safeSize = Math.min(Math.max(size, 1), 100);
        List<TradeTaskView> items = sorted.stream()
                .skip((long) safePage * safeSize)
                .limit(safeSize)
                .toList();
        return new TradeTaskListResponse(
                items,
                safePage,
                safeSize,
                sorted.size(),
                new TradeTaskListResponse.Summary(
                        sorted.size(),
                        running,
                        paused,
                        shadow,
                        off,
                        todayOrders,
                        pnlText(realizedSum),
                        pnlText(unrealizedSum),
                        pnlText(realizedSum.add(unrealizedSum)),
                        pnlText(todaySum),
                        pnlText(feesSum),
                        closedTrades,
                        winCount,
                        winRateString(winCount, closedTrades)));
    }

    /** 详情头部（需求 §5.8）：五要素 + 状态 + 统计。 */
    @Transactional(readOnly = true)
    public TradeTaskView get(Long userId, String publicId) {
        return viewOf(requireOwned(userId, publicId));
    }

    /** 信号页签：按订阅归因，时间倒序。 */
    @Transactional(readOnly = true)
    public TradeTaskDetailPageResponse signals(Long userId, String publicId, int page, int size) {
        TradeTask task = requireOwned(userId, publicId);
        int[] paging = safePaging(page, size);
        Page<Signal> result = signalRepository.findBySubscriptionId(
                task.getSubscriptionId(),
                PageRequest.of(paging[0], paging[1], Sort.by(Sort.Direction.DESC, "createdAt", "id")));
        List<TradeTaskSignalItem> items = result.getContent().stream()
                .map(signal -> {
                    Map<String, Object> payload = signal.getPayload() == null ? Map.of() : signal.getPayload();
                    return new TradeTaskSignalItem(
                            signal.getId(),
                            signal.getInstrumentId(),
                            signal.getBarInterval(),
                            signal.getSide(),
                            signal.getStrength() == null
                                    ? null
                                    : signal.getStrength().stripTrailingZeros().toPlainString(),
                            signal.getBarTime(),
                            decimalText(payload.get("stop")),
                            decimalText(payload.get("target")),
                            text(payload.get("reason")),
                            signal.getCreatedAt());
                })
                .toList();
        return new TradeTaskDetailPageResponse(items, paging[0], paging[1], result.getTotalElements());
    }

    /** 计划页签：trade_task_id 归因，时间倒序；字段取自计划 input / computed JSON。 */
    @Transactional(readOnly = true)
    public TradeTaskDetailPageResponse plans(Long userId, String publicId, int page, int size) {
        TradeTask task = requireOwned(userId, publicId);
        int[] paging = safePaging(page, size);
        Page<com.tradepulse.position.domain.PositionPlan> result = planRepository.findByTradeTaskId(
                task.getId(),
                PageRequest.of(paging[0], paging[1], Sort.by(Sort.Direction.DESC, "createdAt", "id")));
        List<TradeTaskPlanItem> items = result.getContent().stream()
                .map(plan -> {
                    Map<?, ?> input = jsonMap(plan.getInput());
                    Map<?, ?> computed = jsonMap(plan.getComputed());
                    return new TradeTaskPlanItem(
                            plan.getPublicId(),
                            plan.getInstrumentId(),
                            text(input.get("side")),
                            plan.getStatus(),
                            plan.getOrigin(),
                            plan.getExecutionMode(),
                            decimalText(input.get("entry")),
                            decimalText(input.get("stop")),
                            decimalText(input.get("target")),
                            decimalText(computed.get("qty")),
                            plan.getExecutionNote(),
                            plan.getOrderPublicId(),
                            plan.getCreatedAt());
                })
                .toList();
        return new TradeTaskDetailPageResponse(items, paging[0], paging[1], result.getTotalElements());
    }

    /** 订单页签：沿用 OrderResponse 字段（PaperService 转换），trade_task_id 归因，时间倒序。 */
    @Transactional(readOnly = true)
    public TradeTaskDetailPageResponse orders(Long userId, String publicId, int page, int size) {
        TradeTask task = requireOwned(userId, publicId);
        int[] paging = safePaging(page, size);
        Page<Order> result = orderRepository.findByTradeTaskId(
                task.getId(),
                PageRequest.of(paging[0], paging[1], Sort.by(Sort.Direction.DESC, "createdAt", "id")));
        UUID accountPublicId = accountRepository.findById(task.getAccountId())
                .map(Account::getPublicId)
                .orElse(null);
        List<UUID> orderPublicIds = result.getContent().stream().map(Order::getPublicId).toList();
        Map<UUID, PositionPlan> planByOrderPublicId = orderPublicIds.isEmpty()
                ? Map.of()
                : planRepository.findByOrderPublicIdIn(orderPublicIds).stream()
                        .filter(plan -> plan.getOrderPublicId() != null)
                        .collect(Collectors.toMap(
                                PositionPlan::getOrderPublicId, Function.identity(), (a, b) -> a));
        List<Long> signalIds = planByOrderPublicId.values().stream()
                .map(PositionPlan::getSignalId)
                .filter(Objects::nonNull)
                .distinct()
                .toList();
        Map<Long, Signal> signalById = signalIds.isEmpty()
                ? Map.of()
                : signalRepository.findAllById(signalIds).stream()
                        .collect(Collectors.toMap(Signal::getId, Function.identity()));
        List<OrderResponse> items = result.getContent().stream()
                .map(order -> {
                    OrderResponse response = paperService.orderResponseOf(order, accountPublicId);
                    PositionPlan plan = planByOrderPublicId.get(order.getPublicId());
                    Signal signal = plan == null || plan.getSignalId() == null
                            ? null
                            : signalById.get(plan.getSignalId());
                    if (signal == null) {
                        return response;
                    }
                    return response.withSignal(new OrderResponse.SignalLink(
                            signal.getId(),
                            signal.getSide(),
                            signal.getStrength() == null
                                    ? null
                                    : signal.getStrength().stripTrailingZeros().toPlainString(),
                            signal.getBarTime(),
                            signal.getCreatedAt()));
                })
                .toList();
        return new TradeTaskDetailPageResponse(items, paging[0], paging[1], result.getTotalElements());
    }

    /** 成交页签：fills 经订单归到交易；交易订单量小，内存排序分页。 */
    @Transactional(readOnly = true)
    public TradeTaskDetailPageResponse fills(Long userId, String publicId, int page, int size) {
        TradeTask task = requireOwned(userId, publicId);
        int[] paging = safePaging(page, size);
        List<Long> orderIds = orderRepository.findByTradeTaskId(task.getId()).stream()
                .map(Order::getId)
                .toList();
        Map<Long, Order> ordersById = orderIds.isEmpty()
                ? Map.of()
                : orderRepository.findAllById(orderIds).stream()
                        .collect(Collectors.toMap(Order::getId, Function.identity()));
        List<TradeTaskFillItem> items = orderIds.isEmpty()
                ? List.of()
                : fillRepository.findByOrderIdIn(orderIds).stream()
                        .sorted(Comparator.comparing(Fill::getCreatedAt).reversed()
                                .thenComparing(Fill::getId, Comparator.reverseOrder()))
                        .map(fill -> new TradeTaskFillItem(
                                fill.getId(),
                                ordersById.get(fill.getOrderId()) == null
                                        ? null
                                        : ordersById.get(fill.getOrderId()).getPublicId(),
                                ordersById.get(fill.getOrderId()) == null
                                        ? null
                                        : ordersById.get(fill.getOrderId()).getInstrumentId(),
                                ordersById.get(fill.getOrderId()) == null
                                        ? null
                                        : ordersById.get(fill.getOrderId()).getSide(),
                                fill.getQuantity().stripTrailingZeros().toPlainString(),
                                fill.getPrice().stripTrailingZeros().toPlainString(),
                                (fill.getFee() == null ? ZERO : fill.getFee())
                                        .stripTrailingZeros().toPlainString(),
                                fill.getCreatedAt()))
                        .toList();
        long total = items.size();
        List<TradeTaskFillItem> pageItems = items.stream()
                .skip((long) paging[0] * paging[1])
                .limit(paging[1])
                .toList();
        return new TradeTaskDetailPageResponse(pageItems, paging[0], paging[1], total);
    }

    /**
     * 持仓页签（V66 D3）：只返回 trade_task_id == 本交易（且标的等于本交易标的）的份额行；
     * 同桶其他交易的份额与归属未定（trade_task_id 为 NULL）的存量行都不返回。
     */
    @Transactional(readOnly = true)
    public TradeTaskDetailPageResponse positions(Long userId, String publicId, int page, int size) {
        TradeTask task = requireOwned(userId, publicId);
        int[] paging = safePaging(page, size);
        Account account = accountRepository.findById(task.getAccountId()).orElse(null);
        List<PositionResponse> matched = account == null
                ? List.of()
                : positionViewService.enhancedPositions(account).stream()
                        .filter(p -> task.getInstrumentId().equals(p.instrumentId()))
                        .filter(p -> task.getPublicId().toString().equals(p.tradeTaskPublicId()))
                        .toList();
        long total = matched.size();
        List<PositionResponse> items = matched.stream()
                .skip((long) paging[0] * paging[1])
                .limit(paging[1])
                .toList();
        return new TradeTaskDetailPageResponse(items, paging[0], paging[1], total);
    }

    /** 影子订单页签：影子运行的实盘交易的假设订单，时间倒序。 */
    @Transactional(readOnly = true)
    public TradeTaskDetailPageResponse shadowOrders(Long userId, String publicId, int page, int size) {
        TradeTask task = requireOwned(userId, publicId);
        int[] paging = safePaging(page, size);
        Page<ShadowOrder> result = shadowOrderRepository.findByTradeTaskId(
                task.getId(),
                PageRequest.of(paging[0], paging[1], Sort.by(Sort.Direction.DESC, "openedAt", "id")));
        List<TradeTaskShadowItem> items = result.getContent().stream()
                .map(shadow -> new TradeTaskShadowItem(
                        shadow.getPublicId(),
                        shadow.getInstrumentId(),
                        shadow.getBarInterval(),
                        shadow.getSide(),
                        decimal(shadow.getEntryPrice()),
                        decimal(shadow.getStopPrice()),
                        decimal(shadow.getTargetPrice()),
                        decimal(shadow.getQuantity()),
                        decimal(shadow.getNotional()),
                        shadow.getReason(),
                        shadow.getReasonDetail(),
                        shadow.getStatus(),
                        shadow.getPnl(),
                        shadow.getReturnPct(),
                        shadow.getOpenedAt(),
                        shadow.getClosedAt(),
                        shadow.getCloseReason()))
                .toList();
        return new TradeTaskDetailPageResponse(items, paging[0], paging[1], result.getTotalElements());
    }

    /**
     * 运行日志（需求 §5.8 / §7 可解释）：生命周期日志 + 「为什么没下单」的影子记录，时间倒序合并。
     * 影子侧除 LIVE_NOT_SUPPORTED（那是影子运行的真实假设订单，在影子订单页签展示）以外的记录
     * 全部并入：event = reason、message = reasonDetail、level = WARN——涵盖 AUTO_REJECTED /
     * PLAN_REJECTED / MANUAL（交易未开启或已暂停、账户已冻结未自动执行）/ POSITION_PERIOD。
     */
    @Transactional(readOnly = true)
    public TradeTaskDetailPageResponse logs(Long userId, String publicId, int page, int size) {
        TradeTask task = requireOwned(userId, publicId);
        int[] paging = safePaging(page, size);
        List<TradeTaskLogItem> merged = new ArrayList<>();
        for (TradeTaskLog logRow : logRepository.findByTradeTaskIdOrderByCreatedAtDesc(task.getId())) {
            merged.add(new TradeTaskLogItem(
                    logRow.getId(),
                    logRow.getEvent(),
                    logRow.getLevel(),
                    logRow.getMessage(),
                    logRow.getRefType(),
                    logRow.getRefPublicId(),
                    logRow.getCreatedAt()));
        }
        for (ShadowOrder shadow : shadowOrderRepository.findByTradeTaskId(task.getId())) {
            if (ShadowOrder.Reason.LIVE_NOT_SUPPORTED.name().equals(shadow.getReason())) {
                continue;
            }
            merged.add(new TradeTaskLogItem(
                    shadow.getId(),
                    shadow.getReason(),
                    TradeTaskLog.LEVEL_WARN,
                    shadow.getReasonDetail(),
                    "SHADOW_ORDER",
                    shadow.getPublicId(),
                    shadow.getOpenedAt()));
        }
        merged.sort(Comparator.comparing(TradeTaskLogItem::createdAt).reversed());
        long total = merged.size();
        List<TradeTaskLogItem> items = merged.stream()
                .skip((long) paging[0] * paging[1])
                .limit(paging[1])
                .toList();
        return new TradeTaskDetailPageResponse(items, paging[0], paging[1], total);
    }

    // —— 查询守卫 ——

    /** 按 publicId 取当前用户的交易：不存在 404、非本人 404（不泄露存在性）。 */
    @Transactional(readOnly = true)
    public TradeTask requireOwned(Long userId, String publicIdRaw) {
        UUID publicId = parseUuidOrNull(publicIdRaw);
        TradeTask task = publicId == null
                ? null
                : taskRepository.findByPublicId(publicId).orElse(null);
        if (task == null || !task.getUserId().equals(userId)) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND, org.springframework.http.HttpStatus.NOT_FOUND,
                    "Trade task not found").withMessageZh("交易不存在");
        }
        return task;
    }

    // —— 内部 ——

    private UUID accountPublicIdOf(TradeTask task, ViewCache cache) {
        Account account = accountOf(task.getAccountId(), cache);
        return account == null ? null : account.getPublicId();
    }

    private UUID strategyPublicIdOf(TradeTask task, ViewCache cache) {
        Strategy strategy = strategyOf(task.getStrategyId(), cache);
        return strategy == null ? null : strategy.getPublicId();
    }

    private String accountModeOf(TradeTask task, ViewCache cache) {
        Account account = accountOf(task.getAccountId(), cache);
        return account == null ? null : account.getMode();
    }

    private Account accountOf(Long id, ViewCache cache) {
        return id == null ? null : cache.accounts
                .computeIfAbsent(id, key -> accountRepository.findById(key))
                .orElse(null);
    }

    private Strategy strategyOf(Long id, ViewCache cache) {
        return id == null ? null : cache.strategies
                .computeIfAbsent(id, key -> strategyRepository.findById(key))
                .orElse(null);
    }

    private StrategySubscription subscriptionOf(Long id, ViewCache cache) {
        return id == null ? null : cache.subscriptions
                .computeIfAbsent(id, key -> subscriptionRepository.findById(key))
                .orElse(null);
    }

    private StrategyAllocation allocationOf(Long id, ViewCache cache) {
        return id == null ? null : cache.allocations
                .computeIfAbsent(id, key -> allocationRepository.findById(key))
                .orElse(null);
    }

    private Connection connectionById(Long connectionId, ViewCache cache) {
        if (connectionId == null) {
            return null;
        }
        return cache.executionConnections
                .computeIfAbsent(connectionId, connectionRepository::findById)
                .orElse(null);
    }

    private String executionModeOf(Account account, TradeTask task, ViewCache cache) {
        String key = account.getId() + ":" + task.getStrategyId() + ":" + task.getInstrumentId();
        return cache.executionModes.computeIfAbsent(key, ignored -> executionModeService
                .resolve(account.getId(), task.getStrategyId(), task.getInstrumentId())
                .getMode());
    }

    private Instant lastSignalOf(Long subscriptionId, ViewCache cache) {
        if (subscriptionId == null) {
            return null;
        }
        return cache.lastSignals
                .computeIfAbsent(
                        subscriptionId,
                        key -> signalRepository.findFirstBySubscriptionIdOrderByCreatedAtDesc(key))
                .map(Signal::getCreatedAt)
                .orElse(null);
    }

    /** 实盘币圈账户的授权状态；其余账户 null。 */
    private String authStatusOf(Account account, ViewCache cache) {
        if (account == null || !AccountAuthStatus.isLiveCrypto(account)) {
            return null;
        }
        return cache.connections
                .computeIfAbsent(account.getId(), key -> connectionRepository.findByAccountId(key))
                .map(Connection::getStatus)
                .orElse(AccountAuthStatus.UNCONFIGURED);
    }

    /** 本交易持仓成本合计（V66 D3）：Σ 数量 × 均价，口径与桶占用原生查询一致。 */
    private BigDecimal usedNotionalOfTask(List<Position> ownPositions) {
        BigDecimal total = ZERO;
        for (Position position : ownPositions) {
            BigDecimal qty = position.getQuantity();
            BigDecimal avg = position.getAvgPrice();
            if (qty == null || avg == null) {
                continue;
            }
            total = total.add(qty.multiply(avg));
        }
        return total;
    }

    /**
     * 本交易的浮动盈亏（V66 D3）：多头 Σ 数量 ×（最新收盘价 − 开仓均价），空头取反；
     * 取不到现价回退均价。只计本交易份额行。
     */
    private BigDecimal unrealizedOf(
            List<Position> ownPositions, Long tradeTaskId, String instrumentId, ViewCache cache) {
        String key = tradeTaskId + ":" + instrumentId;
        return cache.unrealized.computeIfAbsent(key, ignored -> {
            BigDecimal total = ZERO;
            for (Position position : ownPositions) {
                BigDecimal qty = position.getQuantity();
                BigDecimal avg = position.getAvgPrice();
                if (qty == null || qty.signum() == 0) {
                    continue;
                }
                BigDecimal mark = valuationService.latestClose(position.getInstrumentId()).orElse(avg);
                boolean isShort = "SHORT".equalsIgnoreCase(position.getDirection());
                total = total.add(isShort
                        ? avg.subtract(mark).multiply(qty)
                        : mark.subtract(avg).multiply(qty));
            }
            return scale(total);
        });
    }

    /** 批量预取列表用到的订单 / 影子订单 / 成交，避免逐条交易查询。 */
    private void preloadRelations(List<TradeTask> tasks, ViewCache cache) {
        List<Long> taskIds = tasks.stream()
                .map(TradeTask::getId)
                .filter(Objects::nonNull)
                .toList();
        if (taskIds.isEmpty()) {
            cache.fillsPreloaded = true;
            return;
        }
        for (Long id : taskIds) {
            cache.shadowOrders.put(id, new ArrayList<>());
            cache.orders.put(id, new ArrayList<>());
        }
        for (ShadowOrder shadow : shadowOrderRepository.findByTradeTaskIdIn(taskIds)) {
            if (shadow.getTradeTaskId() != null) {
                cache.shadowOrders.computeIfAbsent(shadow.getTradeTaskId(), k -> new ArrayList<>())
                        .add(shadow);
            }
        }
        for (Order order : orderRepository.findByTradeTaskIdIn(taskIds)) {
            if (order.getTradeTaskId() != null) {
                cache.orders.computeIfAbsent(order.getTradeTaskId(), k -> new ArrayList<>())
                        .add(order);
            }
        }
        List<Long> orderIds = cache.orders.values().stream()
                .flatMap(List::stream)
                .map(Order::getId)
                .filter(Objects::nonNull)
                .toList();
        if (!orderIds.isEmpty()) {
            for (Fill fill : fillRepository.findByOrderIdIn(orderIds)) {
                cache.fillsByOrder.computeIfAbsent(fill.getOrderId(), k -> new ArrayList<>())
                        .add(fill);
            }
        }
        cache.fillsPreloaded = true;
    }

    private List<ShadowOrder> shadowsOf(Long taskId, ViewCache cache) {
        return cache.shadowOrders.computeIfAbsent(
                taskId, ignored -> shadowOrderRepository.findByTradeTaskId(taskId));
    }

    private List<Order> ordersOf(Long taskId, ViewCache cache) {
        return cache.orders.computeIfAbsent(
                taskId, ignored -> orderRepository.findByTradeTaskId(taskId));
    }

    /** 本交易订单的成交手续费合计（fills 表实际值，不做费率近似）。 */
    private BigDecimal feesOf(List<Order> orders, ViewCache cache) {
        List<Long> orderIds = orders.stream()
                .map(Order::getId)
                .filter(Objects::nonNull)
                .toList();
        if (orderIds.isEmpty()) {
            return ZERO;
        }
        List<Fill> fills;
        if (cache.fillsPreloaded) {
            fills = orderIds.stream()
                    .flatMap(id -> cache.fillsByOrder.getOrDefault(id, List.of()).stream())
                    .toList();
        } else {
            fills = fillRepository.findByOrderIdIn(orderIds);
        }
        BigDecimal total = ZERO;
        for (Fill fill : fills) {
            total = total.add(fill.getFee() == null ? ZERO : fill.getFee());
        }
        return total;
    }

    private Map<?, ?> jsonMap(String json) {
        try {
            return jsonMapper.readValue(json, Map.class);
        } catch (RuntimeException ex) {
            return Map.of();
        }
    }

    private static String decimalText(Object raw) {
        if (raw == null || String.valueOf(raw).isBlank()) {
            return null;
        }
        try {
            return new BigDecimal(String.valueOf(raw).trim()).stripTrailingZeros().toPlainString();
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    private static String text(Object raw) {
        return raw == null || String.valueOf(raw).isBlank() ? null : String.valueOf(raw).trim();
    }

    private static String decimal(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }

    private static BigDecimal scale(BigDecimal value) {
        return value == null ? ZERO : value.setScale(8, java.math.RoundingMode.HALF_UP);
    }

    /**
     * 最大回撤：按平仓顺序累计已实现盈亏，记录「峰值 − 当前值」的最大值；初始峰值按 0 计，
     * 因此第一笔就亏损也会计入回撤。返回非负金额。
     */
    private static BigDecimal maxDrawdownOf(List<BigDecimal> pnls) {
        BigDecimal cumulative = ZERO;
        BigDecimal peak = ZERO;
        BigDecimal max = ZERO;
        for (BigDecimal pnl : pnls) {
            cumulative = cumulative.add(pnl == null ? ZERO : pnl);
            if (cumulative.compareTo(peak) > 0) {
                peak = cumulative;
            }
            BigDecimal drawdown = peak.subtract(cumulative);
            if (drawdown.compareTo(max) > 0) {
                max = drawdown;
            }
        }
        return max;
    }

    /**
     * 盈亏比 = 盈利总额 ÷ 亏损总额（绝对值）。无平仓为 null；有盈利无亏损为 INF；
     * 全为 0 为 "0"。后端给字符串，前端负责显示 ∞。
     */
    private static String profitFactorOf(List<BigDecimal> pnls) {
        if (pnls.isEmpty()) {
            return null;
        }
        BigDecimal grossProfit = ZERO;
        BigDecimal grossLoss = ZERO;
        for (BigDecimal pnl : pnls) {
            if (pnl.signum() > 0) {
                grossProfit = grossProfit.add(pnl);
            } else if (pnl.signum() < 0) {
                grossLoss = grossLoss.add(pnl.abs());
            }
        }
        if (grossLoss.signum() == 0) {
            return grossProfit.signum() > 0 ? "INF" : "0";
        }
        return grossProfit.divide(grossLoss, 4, RoundingMode.HALF_UP)
                .stripTrailingZeros()
                .toPlainString();
    }

    /** 单笔期望 = 已实现盈亏 ÷ 平仓笔数；无平仓为 null。 */
    private static String expectancyOf(BigDecimal realized, int closedTrades) {
        if (closedTrades <= 0) {
            return null;
        }
        return realized.divide(BigDecimal.valueOf(closedTrades), 8, RoundingMode.HALF_UP)
                .stripTrailingZeros()
                .toPlainString();
    }

    private static String upper(String raw) {
        return raw == null || raw.isBlank() ? null : raw.trim().toUpperCase(Locale.ROOT);
    }

    // —— 列表排序 / 汇总（2026-12-11 补齐 §5.7） ——

    /** 按 sort 键排序；未知键保持仓储默认顺序（创建时间倒序）。 */
    private static List<TradeTaskView> sortTasks(List<TradeTaskView> views, String sort, String dir) {
        String key = sort == null ? "" : sort.trim();
        if (key.isEmpty()) {
            return views;
        }
        boolean asc = "asc".equalsIgnoreCase(dir);
        Comparator<TradeTaskView> primary = switch (key) {
            case "createdAt" -> Comparator.comparing(
                    TradeTaskView::createdAt,
                    Comparator.nullsLast(
                            asc
                                    ? Comparator.<Instant>naturalOrder()
                                    : Comparator.<Instant>reverseOrder()));
            case "realizedPnl" -> pnlComparator(asc, v -> decimalOf(v.realizedPnl()));
            case "unrealizedPnl" -> pnlComparator(asc, v -> decimalOf(v.unrealizedPnl()));
            case "todayPnl" -> pnlComparator(asc, v -> decimalOf(v.todayRealizedPnl()));
            case "totalPnl" -> pnlComparator(
                    asc, v -> decimalOf(v.realizedPnl()).add(decimalOf(v.unrealizedPnl())));
            case "winRate" -> {
                Comparator<TradeTaskView> rate = Comparator.comparingDouble(
                        (TradeTaskView v) -> winRateValue(v.winCount(), v.closedTrades()));
                if (!asc) {
                    rate = rate.reversed();
                }
                // 没有平仓记录的排最后，升序 / 降序都一样
                yield Comparator.comparingInt((TradeTaskView v) -> v.closedTrades() > 0 ? 0 : 1)
                        .thenComparing(rate);
            }
            case "name" -> {
                Comparator<TradeTaskView> byName = Comparator.comparing(
                        (TradeTaskView v) -> v.name() == null
                                ? ""
                                : v.name().toLowerCase(Locale.ROOT));
                yield asc ? byName : byName.reversed();
            }
            default -> null;
        };
        if (primary == null) {
            return views;
        }
        Comparator<TradeTaskView> tie = Comparator.comparing(
                TradeTaskView::createdAt,
                Comparator.nullsLast(Comparator.reverseOrder()));
        return views.stream().sorted(primary.thenComparing(tie)).toList();
    }

    /** 金额排序：缺项按 0 计，方向在比较器内处理。 */
    private static Comparator<TradeTaskView> pnlComparator(
            boolean asc, Function<TradeTaskView, BigDecimal> getter) {
        Comparator<TradeTaskView> comparator = Comparator.comparing(getter);
        return asc ? comparator : comparator.reversed();
    }

    private static BigDecimal sumPnl(List<TradeTaskView> views, Function<TradeTaskView, String> getter) {
        BigDecimal sum = ZERO;
        for (TradeTaskView view : views) {
            sum = sum.add(decimalOf(getter.apply(view)));
        }
        return sum;
    }

    private static BigDecimal decimalOf(String raw) {
        if (raw == null || raw.isBlank()) {
            return ZERO;
        }
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            return ZERO;
        }
    }

    /** 胜率排序值：没有平仓记 -1，升序时排最后、降序时也排最后。 */
    private static double winRateValue(int winCount, int closedTrades) {
        return closedTrades <= 0 ? -1.0 : (double) winCount / closedTrades;
    }

    private static String winRateString(int winCount, int closedTrades) {
        if (closedTrades <= 0) {
            return null;
        }
        return BigDecimal.valueOf(winCount)
                .divide(BigDecimal.valueOf(closedTrades), 4, RoundingMode.HALF_UP)
                .stripTrailingZeros()
                .toPlainString();
    }

    private static String pnlText(BigDecimal value) {
        return scale(value).stripTrailingZeros().toPlainString();
    }

    /** from / to 只接受 yyyy-MM-dd；非法值忽略，不影响其它筛选。 */
    private static Instant parseDateStart(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return LocalDate.parse(raw.trim()).atStartOfDay().toInstant(ZoneOffset.UTC);
        } catch (DateTimeParseException ex) {
            return null;
        }
    }

    private static Instant parseDateEndExclusive(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return LocalDate.parse(raw.trim()).plusDays(1).atStartOfDay().toInstant(ZoneOffset.UTC);
        } catch (DateTimeParseException ex) {
            return null;
        }
    }

    private static UUID parseUuidOrNull(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return UUID.fromString(raw.trim());
        } catch (IllegalArgumentException ex) {
            return null;
        }
    }

    /** 分页参数防御：page ≥ 0、size 1–100。 */
    static int[] safePaging(int page, int size) {
        return new int[] {Math.max(page, 0), Math.min(Math.max(size, 1), 100)};
    }
}
