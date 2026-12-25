package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.support.OrderRiskEvaluation;
import com.tradepulse.paper.support.OrderRiskEvaluationRequest;
import com.tradepulse.paper.support.OrderRiskGate;
import com.tradepulse.position.domain.AllocationCalculator;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.AllocationSnapshot;
import com.tradepulse.position.domain.CheckResult;
import com.tradepulse.position.domain.Decimals;
import com.tradepulse.position.domain.GateEvaluator;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.OrderDirection;
import com.tradepulse.position.domain.Period;
import com.tradepulse.position.domain.RiskLevelEvaluator;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskSnapshot;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.strategy.ladder.StrategyLadderCheckService;
import com.tradepulse.strategy.ladder.StrategyLadderStateService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 下单风控评估的唯一实现（设计 §6）：熔断、冷静期与全部限额矩阵。
 *
 * <p>三条入口共用这里的检查序列，阈值与公式不复制第二份：
 * <ol>
 *   <li>{@code POST /api/v1/risk/precheck}（经 {@link RiskPrecheckService}，签发 orderToken）；</li>
 *   <li>直接下单（source = DIRECT，由 paper 包经 {@link OrderRiskGate} 端口调用）；</li>
 *   <li>内部评估接口 {@code POST /internal/v1/risk/evaluate}（source = SIGNAL，给 Python 执行引擎）。</li>
 * </ol>
 *
 * <p>减仓单（SELL ≤ 持有量，判定与熔断闸门共用 {@link OrderDirection}）直接放行，不跑任何检查。
 * 快照经 {@link RiskSnapshotWriter} 以独立事务落库：外层事务（如下单）因拒绝回滚时留痕仍在；
 * 只有跑了完整评估才写快照（减仓放行与 SIGNAL 都不写）。本入口从不签发 orderToken。
 */
@Service
@RequiredArgsConstructor
@Slf4j
public class OrderRiskEvaluator implements OrderRiskGate {

    private final AccountRepository accountRepository;
    private final PositionRepository positionRepository;
    private final AccountValuationService valuation;
    private final PositionAllocationService allocationService;
    private final RiskLimitService limitService;
    private final RiskStateService stateService;
    private final StrategyAllocationRepository allocationRepository;
    private final OrderRepository orderRepository;
    private final InstrumentGateService gateService;
    private final RiskSnapshotWriter snapshotWriter;
    private final AccountRiskTracker riskTracker;
    private final RiskBreachDetector breachDetector;
    private final StrategyLadderCheckService ladderCheckService;
    private final StrategyLadderStateService ladderStateService;

    /** 非计划订单入口：减仓放行；开仓跑完整检查；只有跑了评估才写快照（SIGNAL 不写）。 */
    @Override
    @Transactional
    public OrderRiskEvaluation evaluate(OrderRiskEvaluationRequest request) {
        Account account = accountRepository
                .findById(request.accountId())
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "账户不存在"));
        BigDecimal qty = dec(request.qty(), "qty");
        if (isReducing(
                account.getId(),
                request.instrumentId(),
                request.side(),
                request.positionEffect(),
                qty)) {
            return reducingEvaluation(qty, request.price());
        }
        return toEvaluation(evaluateCore(
                account,
                request.instrumentId(),
                request.qty(),
                request.price(),
                request.stop(),
                request.leverage(),
                request.period(),
                // 请求 riskLevel 视为不传：计算等级与账户上限取严
                null,
                request.source(),
                request.strategyId(),
                request.mode(),
                request.allocationId()));
    }

    /**
     * 共享检查序列（唯一事实来源）：precheck 与 evaluate 都从这里走。
     * KILL_SWITCH → COOLDOWN → RISK_LIMIT_BREACH → EXPOSURE_LIMIT → INSTRUMENT_EXPOSURE_LIMIT
     * → TOTAL_EXPOSURE_LIMIT → POSITION_CAP → ORDERS_PER_DAY → DAILY_LOSS_LIMIT / DRAWDOWN_LIMIT
     * / CONSECUTIVE_LOSSES（自动触发熔断 / 冷静期）→ LIQUIDITY_GATE
     * → LADDER_*（仅 SIGNAL + LIVE，需求 §6.2 策略额度阶梯）。
     *
     * <p>上下文缺省口径：stop 为空 → 跳过单笔风险；leverage 为空 → 账户分仓配置杠杆；
     * period 为空 → SATELLITE；snapshotSource 为 null 表示 precheck（payload 不带 source 字段）；
     * strategyId / mode 仅 SIGNAL + LIVE 时触发阶梯校验，precheck 与直接下单传 null。
     */
    public EvaluationResult evaluateCore(
            Account account,
            String instrumentId,
            String qtyRaw,
            String entryRaw,
            String stopRaw,
            Integer leverageInput,
            String periodRaw,
            String riskLevelRaw,
            String snapshotSource,
            Long strategyId,
            String mode,
            Long allocationId) {
        return evaluateCoreWithBasis(
                account, instrumentId, qtyRaw, entryRaw, stopRaw, leverageInput, periodRaw,
                riskLevelRaw, snapshotSource, strategyId, mode, allocationId, null);
    }

    /**
     * F-23：带外部风控基准的重载。{@code basis != null} 时（真实执行）权益、已用分层与
     * 标的暴露全部来自交易所只读快照，不再回退本地账户现金估值或静态资金桶金额；
     * {@code basis == null} 时与既有 precheck / DIRECT / SIGNAL 语义完全一致。
     */
    public EvaluationResult evaluateCoreWithBasis(
            Account account,
            String instrumentId,
            String qtyRaw,
            String entryRaw,
            String stopRaw,
            Integer leverageInput,
            String periodRaw,
            String riskLevelRaw,
            String snapshotSource,
            Long strategyId,
            String mode,
            Long allocationId,
            RiskBasis basis) {
        return evaluateCoreWithBasis(
                account, instrumentId, qtyRaw, entryRaw, stopRaw, leverageInput, periodRaw,
                riskLevelRaw, snapshotSource, strategyId, mode, allocationId, basis, null);
    }

    /**
     * F-29 纯模式输入：锁定事务内已按固定锁序读取的分仓配置、生效限额与风控状态。
     * 非空时评估器不再访问配置/限额/状态服务，也不执行任何写副作用（权益跟踪、
     * 违规自动触发、快照落库都在阶段 A 已执行）；其余纯读取检查照常执行。
     */
    public record RiskInputs(
            StrategyAllocation allocation,
            AllocationConfig config,
            RiskLimits limits,
            RiskState state) {
    }

    /**
     * F-29：带显式锁定输入的重载。{@code inputs == null} 时与旧签名完全等价；
     * 非空时运行在纯模式（跳过 {@code riskTracker.observe} / {@code breachDetector.detect} /
     * {@code writeSnapshot}，其余检查与公式不变）。
     */
    public EvaluationResult evaluateCoreWithBasis(
            Account account,
            String instrumentId,
            String qtyRaw,
            String entryRaw,
            String stopRaw,
            Integer leverageInput,
            String periodRaw,
            String riskLevelRaw,
            String snapshotSource,
            Long strategyId,
            String mode,
            Long allocationId,
            RiskBasis basis,
            RiskInputs inputs) {
        boolean pure = inputs != null;
        BigDecimal accountEquity;
        BigDecimal equity;
        StrategyAllocation allocation;
        if (pure) {
            allocation = inputs.allocation();
        } else {
            allocation = allocationId == null
                    ? null
                    : allocationRepository.findById(allocationId).orElse(null);
        }
        if (basis != null) {
            accountEquity = basis.equity();
            equity = basis.equity();
        } else {
            accountEquity = valuation.equityOf(account);
            equity = accountEquity;
            if (allocation != null) {
                equity = allocation.getAllocatedAmount();
            }
        }
        // 权益非正（0 或负，如初始现金为 0 / 资不抵债）时占比无意义：直接禁止开仓，
        // 避免除零 500 或负数占比让全部限额检查失真放行
        if (equity == null || equity.signum() <= 0) {
            throw new ApiException(
                    ErrorCode.RISK_LIMIT_BREACH,
                    HttpStatus.UNPROCESSABLE_ENTITY,
                    "账户权益不为正，禁止开仓");
        }
        AllocationConfig config = pure ? inputs.config() : allocationService.configFor(account);
        if (config == null) {
            config = AllocationConfig.defaults(2, RiskTier.MEDIUM);
        }
        int accountLeverage = config.leverage();
        int leverage = leverageInput == null ? accountLeverage : leverageInput;
        // leverage 直接决定成交后占用、计算等级与分仓上限，必须与 AllocationConfig / V30 ck_alloc_leverage 一致
        if (leverage < 1 || leverage > 10) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "leverage 必须在 1–10 之间");
        }
        AllocationConfig effectiveConfig = new AllocationConfig(
                config.corePct(), config.satellitePct(), config.reservePct(), leverage, config.riskTier());

        BigDecimal qty = dec(qtyRaw, "qty");
        BigDecimal entry = dec(entryRaw, "entry");
        BigDecimal stop = dec(stopRaw, "stop");
        BigDecimal notional = qty.multiply(entry);
        BigDecimal margin = notional.divide(BigDecimal.valueOf(leverage), Decimals.MC);
        BigDecimal usagePct = margin.divide(equity, Decimals.MC).multiply(Decimals.HUNDRED);
        BigDecimal exposure = notional.divide(equity, Decimals.MC);
        BigDecimal riskPct = stop == null
                ? null
                : qty.multiply(stop.subtract(entry).abs()).divide(equity, Decimals.MC)
                        .multiply(Decimals.HUNDRED);

        // 等级按「本单成交后」的账户状态计算，再与账户上限、请求等级取严（设计 §6）
        Map<Layer, BigDecimal> used;
        if (basis != null) {
            used = basis.usedByLayer() == null ? Map.of() : basis.usedByLayer();
        } else {
            used = valuation.usedByLayer(account);
            if (allocation != null) {
                java.util.Map<Layer, BigDecimal> scoped = new java.util.EnumMap<>(Layer.class);
                Period parsedPeriod = parsePeriod(periodRaw);
                Layer usedLayer = parsedPeriod == null ? Layer.SATELLITE : parsedPeriod.layer();
                BigDecimal bucketUsed = positionRepository.usedNotionalByAllocation(allocationId);
                scoped.put(usedLayer, bucketUsed == null ? BigDecimal.ZERO : bucketUsed);
                used = scoped;
            }
        }
        BigDecimal usedTotal = used.values().stream().reduce(BigDecimal.ZERO, BigDecimal::add);
        RiskTier computedTier = RiskLevelEvaluator.evaluatePostTrade(
                riskPct, usedTotal, notional, equity, accountLeverage, leverage);
        RiskTier requested = parseRequested(riskLevelRaw, computedTier);
        RiskTier tier = RiskTier.effective(computedTier, config.riskTier(), requested);

        RiskLimits limits = pure
                ? inputs.limits()
                : limitService.effective(account.getUserId(), account.getId());
        RiskState state;
        if (pure) {
            state = inputs.state() != null ? inputs.state() : RiskState.initial(account.getId());
        } else {
            state = stateService.stateOf(account.getId());
        }
        Map<String, BigDecimal> instrumentUsed;
        if (basis != null) {
            instrumentUsed = basis.usedByInstrument() == null ? Map.of() : basis.usedByInstrument();
        } else {
            instrumentUsed = valuation.usedByInstrument(account);
            if (allocation != null) {
                BigDecimal bucketInstrument = positionRepository
                        .usedNotionalByAllocationAndInstrument(allocationId, instrumentId);
                java.util.Map<String, BigDecimal> scopedI = new java.util.HashMap<>();
                scopedI.put(instrumentId, bucketInstrument == null ? BigDecimal.ZERO : bucketInstrument);
                instrumentUsed = scopedI;
            }
        }
        AllocationSnapshot snapshot = AllocationCalculator.snapshot(equity, effectiveConfig, used);

        List<CheckResult> checks = new ArrayList<>();
        List<String> suggestions = new ArrayList<>();

        checks.add(new CheckResult(
                "KILL_SWITCH",
                !state.killed(),
                true,
                state.killed()
                        ? "账户处于熔断状态：" + safe(state.getKillReason()) + "（只允许减仓）"
                        : "未熔断"));
        if (state.killed()) {
            suggestions.add("先平掉风险仓位，再由人工 RESET 熔断");
        }

        checks.add(new CheckResult(
                "COOLDOWN",
                !stateService.inCooldown(state),
                true,
                stateService.inCooldown(state)
                        ? "冷静期至 " + state.getCooldownUntil()
                        : "无冷静期"));

        BigDecimal maxRisk = limits.value(RiskLimits.MAX_RISK_PCT, tier);
        boolean riskOk = riskPct == null || riskPct.compareTo(maxRisk) <= 0;
        checks.add(new CheckResult(
                "RISK_LIMIT_BREACH",
                riskOk,
                true,
                riskPct == null
                        ? "未提供止损价，跳过单笔风险校验"
                        : "单笔风险 " + Decimals.pct(riskPct) + "% " + (riskOk ? "≤" : ">")
                                + " 上限 " + Decimals.pct(maxRisk) + "%（" + tier.labelZh() + "）"));

        BigDecimal maxOrderExposure = limits.value(RiskLimits.MAX_ORDER_NOTIONAL_MULTIPLE, tier);
        boolean orderExposureOk = exposure.compareTo(maxOrderExposure) <= 0;
        checks.add(new CheckResult(
                "EXPOSURE_LIMIT",
                orderExposureOk,
                true,
                "单笔敞口 " + Decimals.multiple(exposure) + " 倍 " + (orderExposureOk ? "≤" : ">")
                        + " 上限 " + Decimals.multiple(maxOrderExposure) + " 倍（" + tier.labelZh() + "）"));

        BigDecimal maxInstrumentExposure = limits.value(RiskLimits.MAX_INSTRUMENT_EXPOSURE, tier);
        BigDecimal instrumentExposure = postRatio(
                instrumentUsed.getOrDefault(instrumentId, BigDecimal.ZERO), notional, equity);
        boolean instrumentOk = instrumentExposure.compareTo(maxInstrumentExposure) <= 0;
        checks.add(new CheckResult(
                "INSTRUMENT_EXPOSURE_LIMIT",
                instrumentOk,
                true,
                "标的敞口 " + Decimals.multiple(instrumentExposure) + " 倍 " + (instrumentOk ? "≤" : ">")
                        + " 上限 " + Decimals.multiple(maxInstrumentExposure) + " 倍（" + tier.labelZh() + "）"));

        BigDecimal maxTotalExposure = limits.value(RiskLimits.MAX_TOTAL_EXPOSURE, tier);
        BigDecimal totalExposure = postRatio(usedTotal, notional, equity);
        boolean totalOk = totalExposure.compareTo(maxTotalExposure) <= 0;
        checks.add(new CheckResult(
                "TOTAL_EXPOSURE_LIMIT",
                totalOk,
                true,
                "总敞口 " + Decimals.multiple(totalExposure) + " 倍 " + (totalOk ? "≤" : ">")
                        + " 上限 " + Decimals.multiple(maxTotalExposure) + " 倍（" + tier.labelZh() + "）"));

        Period period = parsePeriod(periodRaw);
        Layer layer = period == null ? Layer.SATELLITE : period.layer();
        String capCode = AllocationCalculator.checkOpen(
                equity, effectiveConfig, used, layer, notional);
        checks.add(new CheckResult(
                "POSITION_CAP",
                capCode == null,
                true,
                positionCapDetail(capCode, layer, snapshot)));
        if (capCode != null) {
            suggestions.add("先减仓释放额度，或降低本单名义");
        }

        BigDecimal maxOrders = limits.value(RiskLimits.MAX_ORDERS_PER_DAY, tier);
        Instant dayStart = LocalDate.now(ZoneOffset.UTC).atStartOfDay().toInstant(ZoneOffset.UTC);
        long todayOrders = orderRepository.countByAccountIdAndCreatedAtAfter(account.getId(), dayStart);
        boolean ordersOk = BigDecimal.valueOf(todayOrders).compareTo(maxOrders) < 0;
        checks.add(new CheckResult(
                "ORDERS_PER_DAY",
                ordersOk,
                true,
                "今日已下单 " + todayOrders + " 笔，上限 " + maxOrders.intValue() + " 笔（" + tier.labelZh() + "）"));

        // 账户级三项限额（日亏损 / 最大回撤 / 连亏）：先更新权益跟踪水位（独立事务），
        // 再检测违规并自动触发熔断 / 冷静期（同样独立事务，评估被拒回滚也不影响风控动作）。
        // 纯模式（F-29 阶段 B 重评）跳过写副作用：这些动作已在阶段 A 执行过。
        if (!pure) {
            AccountRiskTracker.Observation observation = riskTracker.observe(account, equity, tier);
            // 日亏损/回撤是「账户级」口径：桶内下单也必须用账户总权益比较
            checks.addAll(breachDetector.detect(account, accountEquity, tier, limits, observation, state));
        }

        GateEvaluator.Result gate = gateService.evaluate(instrumentId);
        checks.add(new CheckResult(
                "LIQUIDITY_GATE",
                gate.open(),
                true,
                gate.reason()));
        if (!gate.open()) {
            suggestions.add("当前不在允许交易的时段或流动性不足，稍后重试");
        }

        // 策略额度阶梯（需求 §6.2）：仅实盘信号（SIGNAL + LIVE）评估；直接下单 / 计划单 /
        // precheck / PAPER 信号不做阶梯检查、不写阶梯状态。检查项全部 blocking。
        if (OrderRiskEvaluationRequest.SOURCE_SIGNAL.equals(snapshotSource)
                && OrderRiskEvaluationRequest.MODE_LIVE.equalsIgnoreCase(mode)) {
            appendLadderChecks(checks, suggestions, account, instrumentId, notional, equity, strategyId);
        }

        boolean allowed = checks.stream().noneMatch(c -> !c.pass() && c.blocking());
        if (!pure) {
            writeSnapshot(account, snapshotSource, equity, notional, margin, usagePct, exposure, riskPct, tier, allowed);
        }
        return new EvaluationResult(
                allowed, tier, equity, notional, margin, usagePct, exposure, riskPct, qty, entry,
                List.copyOf(checks), List.copyOf(suggestions));
    }

    /** 检查结论的结构化中间结果：precheck 据此签发令牌，evaluate 据此组装端口结果。 */
    public record EvaluationResult(
            boolean allowed,
            RiskTier tier,
            BigDecimal equity,
            BigDecimal notional,
            BigDecimal margin,
            BigDecimal usagePct,
            BigDecimal exposure,
            BigDecimal riskPct,
            BigDecimal qty,
            BigDecimal entry,
            List<CheckResult> checks,
            List<String> suggestions) {
    }

    /**
     * 追加阶梯检查（需求 §6.2）：LADDER_LIVE_GATE 闸门 + L1–L3 的四项限额，全部 blocking；
     * 闸门失败或组合信号放行时不做限额检查。对 L1–L3 记评估计数（REQUIRES_NEW，
     * 失败只记日志，不得影响评估结果）。
     */
    private void appendLadderChecks(
            List<CheckResult> checks,
            List<String> suggestions,
            Account account,
            String instrumentId,
            BigDecimal notional,
            BigDecimal equity,
            Long strategyId) {
        StrategyLadderCheckService.LadderCheckOutcome outcome =
                ladderCheckService.check(strategyId, account.getId(), instrumentId, notional, equity);
        for (StrategyLadderCheckService.LadderCheck check : outcome.checks()) {
            checks.add(new CheckResult(check.code(), check.pass(), true, check.detail()));
        }
        if (outcome.limitsFailed()) {
            String suggestion = outcome.suggestion();
            if (suggestion != null) {
                suggestions.add(suggestion);
            }
        }
        // 计数只对 L1–L3：闸门失败（L0 / HALTED / 组合信号）不进限额检查，也无从计 blocks
        if (outcome.level() != null) {
            try {
                ladderStateService.recordEvaluation(strategyId, outcome.limitsFailed());
            } catch (RuntimeException ex) {
                log.warn("阶梯评估计数写入失败（不影响评估结果）：strategyId={} {}",
                        strategyId, ex.getMessage());
            }
        }
    }

    /**
     * 减仓判定（需求 A12）：显式 positionEffect 优先；旧式请求取该账户该标的全部持仓行
     * 的多头数量合计（多桶 / 多空并存时不再按账户加标的取单条）。
     */
    private boolean isReducing(
            Long accountId, String instrumentId, String side, String positionEffect, BigDecimal qty) {
        BigDecimal held = positionEffect == null || positionEffect.isBlank()
                ? OrderDirection.heldLongQuantity(
                        positionRepository.findAllByAccountIdAndInstrumentId(accountId, instrumentId))
                : BigDecimal.ZERO;
        return OrderDirection.reducing(side, positionEffect, qty, held);
    }

    /** 减仓放行：不跑任何检查、不写快照、不取权益；只回口径可控的 notional。 */
    private static OrderRiskEvaluation reducingEvaluation(BigDecimal qty, String priceRaw) {
        BigDecimal price = dec(priceRaw, "price");
        BigDecimal notional = qty.multiply(price);
        return new OrderRiskEvaluation(
                true,
                true,
                null,
                null,
                Decimals.money(notional),
                null,
                null,
                null,
                null,
                List.of(),
                List.of());
    }

    private static OrderRiskEvaluation toEvaluation(EvaluationResult result) {
        return new OrderRiskEvaluation(
                result.allowed(),
                false,
                result.tier().name(),
                Decimals.money(result.equity()),
                Decimals.money(result.notional()),
                Decimals.money(result.margin()),
                Decimals.pct(result.usagePct()),
                Decimals.multiple(result.exposure()),
                result.riskPct() == null ? null : Decimals.pct(result.riskPct()),
                result.checks().stream()
                        .map(c -> new OrderRiskEvaluation.Check(c.code(), c.pass(), c.blocking(), c.detail()))
                        .toList(),
                result.suggestions());
    }

    /** 快照独立事务落库：SIGNAL 不写；precheck（source = null）payload 不带 source 字段。 */
    private void writeSnapshot(
            Account account,
            String source,
            BigDecimal equity,
            BigDecimal notional,
            BigDecimal margin,
            BigDecimal usagePct,
            BigDecimal exposure,
            BigDecimal riskPct,
            RiskTier tier,
            boolean allowed) {
        if (OrderRiskEvaluationRequest.SOURCE_SIGNAL.equals(source)) {
            return;
        }
        // payload 列是 jsonb：手工拼一个合法 JSON 对象（值均为十进制/枚举，无需转义）
        String payloadJson = "{\"notional\":\"" + notional.toPlainString()
                + "\",\"margin\":\"" + margin.toPlainString()
                + "\",\"usagePct\":\"" + usagePct.toPlainString()
                + "\",\"exposure\":\"" + exposure.toPlainString()
                + "\",\"riskPct\":" + (riskPct == null ? "null" : "\"" + riskPct.toPlainString() + "\"")
                + ",\"tier\":\"" + tier.name()
                + "\",\"allowed\":" + allowed
                + (source == null ? "" : ",\"source\":\"" + source + "\"") + "}";
        RiskSnapshot entity = RiskSnapshot.of(account.getId(), equity, payloadJson);
        entity.setMarginUsagePct(usagePct);
        entity.setExposureMultiple(exposure);
        entity.setRiskPct(riskPct);
        entity.setRiskTier(tier.name());
        snapshotWriter.write(entity);
    }

    /** 成交后占比：（既有 + 本单）/ 权益（权益已在入口保证为正，此处直接相除）。 */
    private static BigDecimal postRatio(BigDecimal existing, BigDecimal orderNotional, BigDecimal equity) {
        return existing.add(orderNotional).divide(equity, Decimals.MC);
    }

    private static String positionCapDetail(String capCode, Layer layer, AllocationSnapshot snapshot) {
        if (capCode == null) {
            return "分仓余量充足：剩余 " + Decimals.money(snapshot.totalRemainingNotional());
        }
        if ("LAYER_CAP_EXCEEDED".equals(capCode)) {
            return "分仓硬顶拦截：" + capCode + "（层级 " + layer.name() + " 额度不足）";
        }
        return "分仓硬顶拦截：" + capCode + "（已用 " + Decimals.money(snapshot.totalUsedNotional())
                + " / 上限 " + Decimals.money(snapshot.totalCapNotional()) + "）";
    }

    /** 请求里的等级：允许省略；给了必须不比计算等级更宽（IllegalArgumentException → 400）。 */
    private static RiskTier parseRequested(String raw, RiskTier computedTier) {
        try {
            return RiskTier.parseRequested(raw, computedTier);
        } catch (IllegalArgumentException ex) {
            // 底层消息本身是中文，中文透传
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, ex.getMessage())
                    .withMessageZh(ex.getMessage());
        }
    }

    private static Period parsePeriod(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return Period.valueOf(raw.trim().toUpperCase());
        } catch (IllegalArgumentException ex) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "period 取值非法");
        }
    }

    private static BigDecimal dec(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            if ("stop".equals(field)) {
                return null;
            }
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, field + " 不能为空");
        }
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, field + " 不是合法十进制数");
        }
    }

    private static String safe(String value) {
        return value == null ? "" : value;
    }
}
