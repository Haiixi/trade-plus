package com.tradepulse.trade.service;

import java.math.BigDecimal;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.RiskStateRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.dto.response.TradeTaskDiagnosisResponse;
import com.tradepulse.trade.dto.response.TradeTaskDiagnosisResponse.Check;
import com.tradepulse.trade.dto.response.TradeTaskDiagnosisResponse.RecentFlow;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.repo.PositionPlanRepository;

import lombok.RequiredArgsConstructor;

/**
 * 交易运行诊断（需求 §5.8 / T9）：把「为什么没下单」拆成可解释的检查项，事实源是交易配置、
 * 账户/策略状态、风控状态、K 线数据、最近信号与影子记录（拦截原因），不额外写表。
 *
 * <p>口径与开启校验（§5.5）、明细汇总（§5.8）一致：状态读取时推导；拦截原因来自
 * {@code shadow_orders.reason}；额度按资金桶「本交易之外的子额度」计算。
 */
@Service
@RequiredArgsConstructor
public class TradeTaskDiagnosisService {

    /** 只展示最近 7 天内的拦截/未执行原因，避免陈旧记录误导。 */
    private static final Duration RECENT_WINDOW = Duration.ofDays(7);

    private final TradeTaskQueryService queryService;
    private final TradeTaskRepository taskRepository;
    private final AccountRepository accountRepository;
    private final StrategyRepository strategyRepository;
    private final RiskStateRepository riskStateRepository;
    private final CandleRepository candleRepository;
    private final SignalRepository signalRepository;
    private final ShadowOrderRepository shadowOrderRepository;
    private final PositionPlanRepository planRepository;
    private final StrategyAllocationRepository allocationRepository;
    private final OrderRepository orderRepository;

    @Transactional(readOnly = true)
    public TradeTaskDiagnosisResponse diagnose(Long userId, String publicId) {
        TradeTask task = queryService.requireOwned(userId, publicId);
        Account account = accountRepository.findById(task.getAccountId()).orElse(null);
        Strategy strategy = strategyRepository.findById(task.getStrategyId()).orElse(null);
        List<Check> checks = new ArrayList<>();

        // 1) 开关与暂停
        if (task.isEnabled()) {
            checks.add(ok("ENABLED", "交易已开启", null));
        } else {
            checks.add(block("ENABLED", "交易未开启", "打开交易开关后才会自动下单"));
        }
        if (task.getSuspendedReason() != null) {
            checks.add(block(
                    "SUSPENDED",
                    "交易已暂停：" + pauseReasonZh(task.getSuspendedReason()),
                    "处理暂停原因后恢复交易"));
        }

        // 2) 账户
        if (account == null) {
            checks.add(block("ACCOUNT", "交易关联的账户不存在", "重新创建交易并选择有效账户"));
        } else if (Account.STATUS_FROZEN.equals(account.getStatus())) {
            checks.add(block("ACCOUNT", "账户已冻结", "先解冻账户，再恢复交易"));
        } else {
            checks.add(ok("ACCOUNT", "账户状态正常", null));
        }

        // 3) 风控：熔断 / 冷静期
        RiskState risk = riskStateRepository.findById(task.getAccountId()).orElse(null);
        Instant now = Instant.now();
        if (risk != null && risk.killed()) {
            String reason = risk.getKillReason() == null || risk.getKillReason().isBlank()
                    ? "未记录原因" : risk.getKillReason();
            checks.add(block(
                    "RISK_KILLED",
                    "账户已熔断：" + reason,
                    "在仓位风控页确认后复位熔断"));
        } else if (risk != null && risk.getCooldownUntil() != null
                && risk.getCooldownUntil().isAfter(now)) {
            checks.add(new Check(
                    "RISK_COOLDOWN",
                    TradeTaskDiagnosisResponse.LEVEL_BLOCK,
                    "账户处于冷静期，期间不会自动下单",
                    "冷静期结束后自动恢复；可在仓位风控页查看",
                    risk.getCooldownUntil()));
        } else {
            checks.add(ok("RISK", "风控状态正常", null));
        }

        // 4) 策略
        if (strategy == null) {            checks.add(block("STRATEGY", "交易关联的策略不存在", "重新创建交易并选择有效策略"));
        } else if (!"ACTIVE".equals(strategy.getStatus())) {
            checks.add(block(
                    "STRATEGY",
                    "策略状态为 " + strategy.getStatus() + "，不会产生新信号",
                    "到策略页处理报错或重新启用策略"));
        } else {
            checks.add(ok("STRATEGY", "策略运行中", null));
        }

        // 4.5) 定时开启 / 有效期
        if (task.getExpiresAt() != null && !task.getExpiresAt().isAfter(now)) {
            checks.add(warn(
                    "SCHEDULE",
                    "已过有效期，交易应已自动关闭",
                    "刷新查看状态；若仍在运行，请手动关闭"));
        } else if (task.getScheduledStartAt() != null && !task.isEnabled()) {
            if (task.getScheduledStartAt().isAfter(now)) {
                checks.add(new Check(
                        "SCHEDULE", TradeTaskDiagnosisResponse.LEVEL_INFO,
                        "已设置定时开启，到点后自动开启（仅模拟账户）",
                        "实盘账户需要手动开启", task.getScheduledStartAt()));
            } else if (task.getAutoStartAttemptedAt() != null) {
                checks.add(warn(
                        "SCHEDULE",
                        "定时开启未成功，交易仍未开启",
                        "查看运行日志中的定时开启原因，或手动开启"));
            } else {
                checks.add(warn(
                        "SCHEDULE",
                        "已到定时开启时间，等待调度执行",
                        "调度周期约 1 分钟；实盘需手动开启"));
            }
        }

        // 5) 行情数据
        boolean candleReady = candleRepository.existsByInstrumentIdAndBarInterval(
                task.getInstrumentId(), task.getBarInterval());
        if (candleReady) {
            checks.add(ok("CANDLE", "K 线数据已就绪", null));
        } else {
            checks.add(warn(
                    "CANDLE",
                    "该标的在 " + task.getBarInterval() + " 周期没有 K 线数据，无法产生信号",
                    "换标的或周期，或先补行情数据"));
        }

        // 6) 最近信号
        Signal latestSignal = signalRepository
                .findFirstBySubscriptionIdOrderByCreatedAtDesc(task.getSubscriptionId())
                .orElse(null);
        Instant lastSignalAt = latestSignal == null ? null : latestSignal.getCreatedAt();
        if (lastSignalAt == null) {
            checks.add(warn(
                    "SIGNAL",
                    "还没有产生信号，交易自然不会下单",
                    "策略只在 K 线收盘后判断；确认策略运行、周期内有新 K 线"));
        } else {
            checks.add(new Check(
                    "SIGNAL", TradeTaskDiagnosisResponse.LEVEL_INFO,
                    "最近一次信号已产生", null, lastSignalAt));
        }

        // 7) 最近一次「没执行」的原因（影子记录）
        List<ShadowOrder> shadows = shadowOrderRepository.findByTradeTaskId(task.getId());
        Check lastRejection = lastRejection(shadows, now, task, account);
        if (lastRejection != null) {
            checks.add(lastRejection);
        }

        // 8) 资金额度
        checks.add(bucketCheck(task));

        // 9) 今日订单与自动下单上限
        List<Order> orders = orderRepository.findByTradeTaskId(task.getId());
        long todayOrders = orders.stream()
                .map(Order::getCreatedAt)
                .filter(createdAt -> createdAt != null && !createdAt.isBefore(todayStart()))
                .count();
        Integer cap = task.getMaxAutoOrdersPerDay();
        if (cap != null && todayOrders >= cap) {
            checks.add(warn(
                    "TODAY_ORDERS",
                    "今日订单 " + todayOrders + " 笔，已达自动下单上限 " + cap + " 笔",
                    "明天再试，或调高每日自动下单上限"));
        } else {
            checks.add(new Check(
                    "TODAY_ORDERS", TradeTaskDiagnosisResponse.LEVEL_INFO,
                    cap == null
                            ? "今日订单 " + todayOrders + " 笔"
                            : "今日订单 " + todayOrders + " / 上限 " + cap + " 笔",
                    null,
                    null));
        }

        // 10) 实盘影子运行提示
        if ("LIVE".equals(account == null ? null : account.getMode())) {
            checks.add(new Check(
                    "LIVE_MODE", TradeTaskDiagnosisResponse.LEVEL_INFO,
                    "实盘自动下单尚未开放，当前按影子运行记录假设订单",
                    "影子订单可在明细的「影子订单」页签查看；不会动用真实资金",
                    null));
        }

        // 11) 最近一次执行链路：信号 → 计划 → 订单 → 最近拦截，供前端画时间线
        Order latestOrder = orders.stream()
                .filter(order -> order.getCreatedAt() != null)
                .max(Comparator.comparing(Order::getCreatedAt)
                        .thenComparing(Order::getId))
                .orElse(null);
        PositionPlan latestPlan = planRepository
                .findFirstByTradeTaskIdOrderByCreatedAtDescIdDesc(task.getId())
                .orElse(null);
        ShadowOrder latestShadow = shadows.stream()
                .filter(shadow -> shadow.getOpenedAt() != null)
                .max(Comparator.comparing(ShadowOrder::getOpenedAt)
                        .thenComparing(ShadowOrder::getId))
                .orElse(null);
        RecentFlow flow = recentFlow(latestSignal, latestPlan, latestOrder, latestShadow);

        return new TradeTaskDiagnosisResponse(
                overall(checks), now, List.copyOf(checks), flow);
    }

    private static RecentFlow recentFlow(
            Signal signal, PositionPlan plan, Order order, ShadowOrder shadow) {
        if (signal == null && plan == null && order == null && shadow == null) {
            return null;
        }
        return new RecentFlow(
                signal == null ? null : new TradeTaskDiagnosisResponse.SignalStep(
                        signal.getId(),
                        signal.getSide(),
                        signal.getBarTime(),
                        signal.getCreatedAt()),
                plan == null ? null : new TradeTaskDiagnosisResponse.PlanStep(
                        plan.getPublicId() == null ? null : plan.getPublicId().toString(),
                        plan.getStatus(),
                        plan.getOrigin(),
                        plan.getExecutionNote(),
                        plan.getOrderPublicId() == null ? null : plan.getOrderPublicId().toString(),
                        plan.getCreatedAt()),
                order == null ? null : new TradeTaskDiagnosisResponse.OrderStep(
                        order.getPublicId() == null ? null : order.getPublicId().toString(),
                        order.getStatus(),
                        order.getSide(),
                        order.getQuantity() == null
                                ? null : order.getQuantity().stripTrailingZeros().toPlainString(),
                        order.getPrice() == null
                                ? null : order.getPrice().stripTrailingZeros().toPlainString(),
                        order.getRejectReason(),
                        order.getCreatedAt()),
                shadow == null ? null : new TradeTaskDiagnosisResponse.ShadowStep(
                        shadow.getReason(),
                        shadow.getReasonDetail(),
                        shadow.getOpenedAt()));
    }

    /** 最近 7 天内最新一条影子记录的未执行原因。 */
    private Check lastRejection(
            List<ShadowOrder> shadows, Instant now, TradeTask task, Account account) {
        Instant since = now.minus(RECENT_WINDOW);
        ShadowOrder latest = shadows.stream()
                .filter(shadow -> shadow.getOpenedAt() != null && shadow.getOpenedAt().isAfter(since))
                .filter(shadow -> shadow.getReason() != null)
                .max(Comparator.comparing(ShadowOrder::getOpenedAt))
                .orElse(null);
        if (latest == null) {
            return null;
        }
        String detail = latest.getReasonDetail() == null || latest.getReasonDetail().isBlank()
                ? null : latest.getReasonDetail();
        String reason = latest.getReason();
        if (ShadowOrder.Reason.LIVE_NOT_SUPPORTED.name().equals(reason)) {
            return new Check(
                    "LAST_REJECTION", TradeTaskDiagnosisResponse.LEVEL_INFO,
                    "实盘自动下单未就绪，信号按影子订单记录", null, latest.getOpenedAt());
        }
        if (ShadowOrder.Reason.MANUAL.name().equals(reason)) {
            return manualShadowCheck(detail, latest.getOpenedAt(), task, account);
        }
        String prefix = switch (reason) {
            case "AUTO_REJECTED" -> "最近一次自动执行被拦截";
            case "PLAN_REJECTED" -> "最近一次计划计算未通过";
            case "POSITION_PERIOD" -> "长线档不自动执行，信号只生成计划";
            default -> "最近一次信号未执行";
        };
        String message = detail == null ? prefix : prefix + "：" + abbreviate(detail, 160);
        String hint = switch (reason) {
            case "AUTO_REJECTED" -> "按原因调整仓位 / 额度，或查看运行日志";
            case "PLAN_REJECTED" -> "检查信号止损止盈与风险参数是否合理";
            case "POSITION_PERIOD" -> "长线档需人工确认执行";
            default -> "查看「运行日志」页签了解详情";
        };
        return new Check(
                "LAST_REJECTION", TradeTaskDiagnosisResponse.LEVEL_WARN,
                message, hint, latest.getOpenedAt());
    }

    /**
     * MANUAL 影子的诊断：真实人工执行模式（无原因明细）保持原 INFO 文案；
     * 因账户冻结 / 交易未开启或暂停而未自动执行的，给出对应 WARN 文案与恢复提示（F-09）。
     */
    private Check manualShadowCheck(
            String detail, Instant at, TradeTask task, Account account) {
        if (detail != null && detail.contains("账户已冻结")) {
            boolean accountFrozen = account != null
                    && Account.STATUS_FROZEN.equals(account.getStatus());
            String hint;
            if (accountFrozen) {
                hint = "解冻账户后点「恢复」；冻结期间的信号不会补单";
            } else if (TradeTask.REASON_ACCOUNT_FROZEN.equals(task.getSuspendedReason())) {
                hint = "账户已解冻，点「恢复」后交易继续运行；冻结期间的信号不会补单";
            } else {
                hint = "查看「运行日志」页签了解详情";
            }
            return new Check(
                    "LAST_REJECTION", TradeTaskDiagnosisResponse.LEVEL_WARN,
                    "账户冻结，信号计划未自动执行：" + detail, hint, at);
        }
        if (detail != null && detail.contains("交易未开启或已暂停")) {
            return new Check(
                    "LAST_REJECTION", TradeTaskDiagnosisResponse.LEVEL_WARN,
                    "交易未开启或已暂停，信号计划未自动执行：" + detail,
                    "开启或恢复交易后只处理之后的信号；之前的计划不会补单", at);
        }
        return new Check(
                "LAST_REJECTION", TradeTaskDiagnosisResponse.LEVEL_INFO,
                "执行方式为人工确认，信号生成计划后等待人工执行", null, at);
    }

    /** 资金桶剩余额度：整桶型以桶金额为上限，子额度型扣掉同桶其它交易的金额。 */
    private Check bucketCheck(TradeTask task) {
        if (task.getAllocationId() == null) {
            return warn("BUCKET", "交易还没有关联资金桶", "开启交易时会自动建桶，或到账户详情分配资金");
        }
        StrategyAllocation allocation = allocationRepository.findById(task.getAllocationId()).orElse(null);
        if (allocation == null) {
            return warn("BUCKET", "交易关联的资金桶已不存在", "重新开启交易以创建资金桶");
        }
        if (StrategyAllocation.STATUS_CLOSED.equals(allocation.getStatus())) {
            return block("BUCKET", "交易关联的资金桶已关闭", "到账户详情的资金分配里恢复该策略额度");
        }
        BigDecimal allocated = allocation.getAllocatedAmount();
        if (task.isSharedBucket()) {
            return ok("BUCKET", "整桶型交易，额度上限为资金桶金额", null);
        }
        BigDecimal others = BigDecimal.ZERO;
        for (TradeTask other : taskRepository.findByAllocationIdAndArchivedFalse(allocation.getId())) {
            if (!other.getId().equals(task.getId()) && !other.isSharedBucket() && other.getAmount() != null) {
                others = others.add(other.getAmount());
            }
        }
        BigDecimal remaining = allocated.subtract(others).max(BigDecimal.ZERO);
        if (task.getAmount() != null && task.getAmount().compareTo(remaining) > 0) {
            return warn(
                    "BUCKET",
                    "金额 " + plain(task.getAmount()) + " 超过资金桶剩余额度 " + plain(remaining),
                    "调低交易金额，或到账户详情的资金分配里调高该策略额度");
        }
        return ok("BUCKET", "资金桶剩余额度充足（" + plain(remaining) + "）", null);
    }

    private static String overall(List<Check> checks) {
        if (checks.stream().anyMatch(c -> TradeTaskDiagnosisResponse.LEVEL_BLOCK.equals(c.level()))) {
            return TradeTaskDiagnosisResponse.STATUS_BLOCKED;
        }
        if (checks.stream().anyMatch(c -> TradeTaskDiagnosisResponse.LEVEL_WARN.equals(c.level()))) {
            return TradeTaskDiagnosisResponse.STATUS_WARNING;
        }
        return TradeTaskDiagnosisResponse.STATUS_HEALTHY;
    }

    private static Check ok(String code, String message, String hint) {
        return new Check(code, TradeTaskDiagnosisResponse.LEVEL_OK, message, hint, null);
    }

    private static Check warn(String code, String message, String hint) {
        return new Check(code, TradeTaskDiagnosisResponse.LEVEL_WARN, message, hint, null);
    }

    private static Check block(String code, String message, String hint) {
        return new Check(code, TradeTaskDiagnosisResponse.LEVEL_BLOCK, message, hint, null);
    }

    private static String pauseReasonZh(String reason) {
        return switch (reason) {
            case TradeTask.REASON_ACCOUNT_FROZEN -> "账户已冻结";
            case TradeTask.REASON_STRATEGY_PAUSED -> "策略已停用";
            case TradeTask.REASON_STRATEGY_ERROR -> "策略报错";
            case TradeTask.REASON_AUTH_INVALID -> "实盘授权失效";
            case TradeTask.REASON_EXECUTION_OFF -> "订阅已停用";
            case TradeTask.REASON_EXECUTION_MODE_OFF -> "执行模式为关闭";
            default -> reason;
        };
    }

    private static Instant todayStart() {
        return LocalDate.now(ZoneOffset.UTC).atStartOfDay().toInstant(ZoneOffset.UTC);
    }

    private static String plain(BigDecimal value) {
        return value == null ? "0" : value.stripTrailingZeros().toPlainString();
    }

    private static String abbreviate(String text, int max) {
        return text.length() <= max ? text : text.substring(0, max) + "…";
    }
}
