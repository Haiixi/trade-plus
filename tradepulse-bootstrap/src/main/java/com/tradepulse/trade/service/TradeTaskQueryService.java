package com.tradepulse.trade.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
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
        Account account = accountRepository.findById(task.getAccountId()).orElse(null);
        Strategy strategy = strategyRepository.findById(task.getStrategyId()).orElse(null);
        StrategySubscription subscription = subscriptionRepository.findById(task.getSubscriptionId()).orElse(null);
        StrategyAllocation allocation = task.getAllocationId() == null
                ? null
                : allocationRepository.findById(task.getAllocationId()).orElse(null);
        String authStatus = authStatusOf(account);
        String executionJsonMode = subscription == null || subscription.getExecutionJson() == null
                ? null
                : String.valueOf(subscription.getExecutionJson().getOrDefault("mode", "OFF"));
        String resolvedExecutionMode = account == null
                ? "MANUAL"
                : executionModeService
                        .resolve(account.getId(), task.getStrategyId(), task.getInstrumentId())
                        .getMode();
        TradeTaskStatusResolver.Resolved resolved = statusResolver.resolve(
                TradeTaskStatusResolver.StatusInput.of(
                        task, account, strategy, subscription, authStatus,
                        executionJsonMode, resolvedExecutionMode));

        Long allocationId = task.getAllocationId();
        BigDecimal usedAmount = allocationId == null
                ? ZERO
                : scale(positionRepository.usedNotionalByAllocationAndInstrument(
                        allocationId, task.getInstrumentId()));
        BigDecimal unrealized = unrealizedOf(allocationId, task.getInstrumentId());

        boolean shadow = TradeTaskStatusResolver.STATUS_SHADOW.equals(resolved.status());
        long ordersCount;
        Instant lastOrderAt;
        BigDecimal realized;
        BigDecimal fees;
        int closedTrades;
        int winCount;
        if (shadow) {
            // 影子运行：没有真实订单，统计来自影子订单（CLOSED 的 pnl 合计计入已实现盈亏）
            List<ShadowOrder> shadows = shadowOrderRepository.findByTradeTaskId(task.getId());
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
                }
            }
            fees = ZERO;
        } else {
            List<Order> filledAsc = orderRepository
                    .findByTradeTaskIdAndStatusOrderByCreatedAtAscIdAsc(
                            task.getId(), ORDER_STATUS_FILLED);
            List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(filledAsc);
            ordersCount = orderRepository.countByTradeTaskId(task.getId());
            lastOrderAt = orderRepository
                    .findFirstByTradeTaskIdOrderByCreatedAtDescIdDesc(task.getId())
                    .map(Order::getCreatedAt)
                    .orElse(null);
            realized = ZERO;
            for (ClosedTradeCalculator.ClosedTrade trade : trades) {
                realized = realized.add(trade.pnl());
            }
            closedTrades = trades.size();
            winCount = (int) trades.stream().filter(t -> t.pnl().signum() > 0).count();
            fees = feesOf(task.getId());
        }

        Instant lastSignalAt = signalRepository
                .findFirstBySubscriptionIdOrderByCreatedAtDesc(task.getSubscriptionId())
                .map(Signal::getCreatedAt)
                .orElse(null);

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
                scale(fees).stripTrailingZeros().toPlainString(),
                closedTrades,
                winCount,
                task.getNotes(),
                task.getCreatedAt(),
                task.getUpdatedAt());
    }

    // —— 列表 ——

    /**
     * 列表（需求 §5.7）：内存过滤 + 分页；summary 按过滤后的集合统计。
     * archived 缺省只看未归档；"true" 只看已归档；"all" 全部。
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
            int page,
            int size) {
        List<TradeTask> tasks = taskRepository.findByUserIdOrderByCreatedAtDesc(userId);
        Map<UUID, Long> taskIdByPublicId = tasks.stream()
                .collect(Collectors.toMap(TradeTask::getPublicId, TradeTask::getId));
        List<TradeTaskView> all = tasks.stream().map(this::viewOf).toList();

        String statusFilter = upper(status);
        String modeFilter = upper(mode);
        String originFilter = upper(origin);
        UUID accountId = parseUuidOrNull(accountPublicId);
        UUID strategyId = parseUuidOrNull(strategyPublicId);
        String keyword = q == null || q.isBlank() ? null : q.trim().toLowerCase(Locale.ROOT);
        boolean includeArchived = "all".equalsIgnoreCase(archived == null ? "" : archived.trim());
        boolean archivedOnly = archived != null && "true".equalsIgnoreCase(archived.trim());

        List<TradeTaskView> filtered = all.stream()
                .filter(v -> archivedOnly ? v.archived() : (includeArchived || !v.archived()))
                .filter(v -> statusFilter == null || statusFilter.equals(v.status()))
                .filter(v -> accountId == null || accountId.equals(v.accountPublicId()))
                .filter(v -> strategyId == null || strategyId.equals(v.strategyPublicId()))
                .filter(v -> interval == null || interval.isBlank() || interval.equals(v.interval()))
                .filter(v -> instrumentId == null || instrumentId.isBlank()
                        || instrumentId.equals(v.instrumentId()))
                .filter(v -> modeFilter == null || modeFilter.equals(v.accountMode()))
                .filter(v -> originFilter == null || originFilter.equals(v.origin()))
                .filter(v -> keyword == null
                        || (v.name() != null && v.name().toLowerCase(Locale.ROOT).contains(keyword)))
                .toList();

        long running = filtered.stream().filter(v -> TradeTaskStatusResolver.STATUS_RUNNING.equals(v.status())).count();
        long paused = filtered.stream().filter(v -> TradeTaskStatusResolver.STATUS_PAUSED.equals(v.status())).count();
        long shadow = filtered.stream().filter(v -> TradeTaskStatusResolver.STATUS_SHADOW.equals(v.status())).count();
        long off = filtered.stream().filter(v -> TradeTaskStatusResolver.STATUS_OFF.equals(v.status())).count();
        Instant todayStart = LocalDate.now(ZoneOffset.UTC).atStartOfDay().toInstant(ZoneOffset.UTC);
        List<Long> filteredTaskIds = filtered.stream()
                .map(v -> taskIdByPublicId.get(v.publicId()))
                .filter(Objects::nonNull)
                .toList();
        long todayOrders = filteredTaskIds.isEmpty()
                ? 0
                : orderRepository.countByTradeTaskIdInAndCreatedAtGreaterThanEqual(
                        filteredTaskIds, todayStart);

        int safePage = Math.max(page, 0);
        int safeSize = Math.min(Math.max(size, 1), 100);
        List<TradeTaskView> items = filtered.stream()
                .skip((long) safePage * safeSize)
                .limit(safeSize)
                .toList();
        return new TradeTaskListResponse(
                items,
                safePage,
                safeSize,
                filtered.size(),
                new TradeTaskListResponse.Summary(
                        filtered.size(), running, paused, shadow, off, todayOrders));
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
        List<OrderResponse> items = result.getContent().stream()
                .map(order -> paperService.orderResponseOf(order, accountPublicId))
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

    /** 持仓页签：只取本交易所在桶、本交易标的的持仓（沿用 PositionResponse 字段）。 */
    @Transactional(readOnly = true)
    public TradeTaskDetailPageResponse positions(Long userId, String publicId, int page, int size) {
        TradeTask task = requireOwned(userId, publicId);
        int[] paging = safePaging(page, size);
        Account account = accountRepository.findById(task.getAccountId()).orElse(null);
        List<PositionResponse> matched = account == null || task.getAllocationId() == null
                ? List.of()
                : positionViewService.enhancedPositions(account).stream()
                        .filter(p -> task.getInstrumentId().equals(p.instrumentId()))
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

    /** 实盘币圈账户的授权状态；其余账户 null。 */
    private String authStatusOf(Account account) {
        if (account == null || !AccountAuthStatus.isLiveCrypto(account)) {
            return null;
        }
        return connectionRepository.findByAccountId(account.getId())
                .map(Connection::getStatus)
                .orElse(AccountAuthStatus.UNCONFIGURED);
    }

    /** 桶 × 标的的浮动盈亏：Σ 数量 ×（最新收盘价 − 开仓均价），取不到现价回退均价。 */
    private BigDecimal unrealizedOf(Long allocationId, String instrumentId) {
        if (allocationId == null) {
            return ZERO;
        }
        BigDecimal total = ZERO;
        for (Position position : positionRepository.findByAllocationId(allocationId)) {
            if (!instrumentId.equals(position.getInstrumentId())) {
                continue;
            }
            BigDecimal qty = position.getQuantity();
            BigDecimal avg = position.getAvgPrice();
            if (qty == null || qty.signum() == 0) {
                continue;
            }
            BigDecimal mark = valuationService.latestClose(position.getInstrumentId()).orElse(avg);
            total = total.add(mark.subtract(avg).multiply(qty));
        }
        return scale(total);
    }

    /** 本交易 FILLED 订单的成交手续费合计（fills 表实际值，不做费率近似）。 */
    private BigDecimal feesOf(Long tradeTaskId) {
        List<Long> orderIds = orderRepository.findByTradeTaskId(tradeTaskId).stream()
                .map(Order::getId)
                .toList();
        if (orderIds.isEmpty()) {
            return ZERO;
        }
        BigDecimal total = ZERO;
        for (Fill fill : fillRepository.findByOrderIdIn(orderIds)) {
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

    private static String upper(String raw) {
        return raw == null || raw.isBlank() ? null : raw.trim().toUpperCase(Locale.ROOT);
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
