package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.alert.support.AlertTexts;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.CheckResult;
import com.tradepulse.position.domain.Decimals;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.PositionPlanMatcher;
import com.tradepulse.position.domain.RiskLevelEvaluator;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.domain.SizingInput;
import com.tradepulse.position.repo.PositionPlanRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.json.JsonMapper;

/**
 * 持仓中监控（需求 §3.3）：定时遍历有持仓的账户，与下单评估共用同一套水位与限额逻辑。
 *
 * <ul>
 *   <li>当前风险等级（与账户上限取严）与上次观察值比较，变化时发 {@code RISK_LEVEL_CHANGED}；</li>
 *   <li>日亏损 / 回撤 / 连亏三项限额走 {@link RiskBreachDetector}（日亏损 / 回撤统一发
 *   {@code DRAWDOWN_ALERT}，只在熔断首次触发时发送，不再另发 {@code RISK_LIMIT_BREACH}）；</li>
 *   <li>止损 / 止盈触发：与最近一次 EXECUTED 计划的 stop / target 比较，
 *   发 {@code SL_TP_TRIGGERED}——<b>只告警，不自动平仓</b>；</li>
 *   <li>距强平缓冲 ≥ 80%：仅 LIVE 账户且分仓杠杆 &gt; 1，发 {@code RISK_LIMIT_BREACH}（CRITICAL）；</li>
 *   <li>逼近强平：PAPER 持仓（杠杆 &gt; 1 或方向为 SHORT）不利变动达到强平变动的 80%，
 *   发 {@code MARGIN_WARNING}（WARN）——按设计文档的规划假设，仅加密货币账户会开空 / 用杠杆。</li>
 * </ul>
 *
 * <p>止损止盈与强平告警做事件级去重（进程内缓存，按结构化键 {@link DedupKey} 成组）：
 * 同一持仓份额同一类型在条件持续期间只报一次，条件消失或换计划、持仓清零后重新计数——
 * <ul>
 *   <li>止损止盈键绑定持仓行 id（份额身份）+ 最近一次 EXECUTED 计划 publicId（scope），
 *   换计划即重新计数，且只清理同一份额的键，不影响同账户同标的下其他持仓或其他计划；</li>
 *   <li>LIVE 强平键 scope 固定；PAPER 逼近强平键 scope 带持仓方向（多空并存各自独立）；</li>
 *   <li>每轮处理账户前，把「本账户已无持仓」的标的与已不在持仓列表中的持仓份额键删除；
 *   逼近强平键按「标的 + 方向」判断是否还有持仓（多头平掉、空头仍在时多头键也会删除）——
 *   持仓平掉、重挂仓可再次告警，缓存有界、不存在无限增长路径。</li>
 * </ul>
 *
 * <p>交易归属（V66 D3「仅本交易」）：止损止盈计划候选先在仓库查询层按持仓的 {@code trade_task_id}
 * 等值过滤（无归属持仓取 {@code trade_task_id IS NULL} 的计划），匹配器再做运行时归属防御；
 * 持久告警事件键 {@code sl-tp:<accountId>:<instrumentId>:<planPublicId>:<positionId>:<kind>}
 * 含计划 publicId 与持仓行 id，不同持仓即使共享同一计划也不会在 {@code AlertEventService}
 * 被合并为一条；同持仓同计划重复触发仍受进程内去重与静默窗口节流。持仓行没有 id（未持久化）时
 * 拒绝发布，避免落一把可能与同计划其他持仓相同的键。
 * 单个账户 / 单个持仓出错只记日志，不影响其它账户。
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class PositionRiskMonitor {

    public static final String TYPE_SL_TP = "SL_TP_TRIGGERED";
    public static final String TYPE_RISK_LEVEL_CHANGED = "RISK_LEVEL_CHANGED";
    public static final String TYPE_RISK_LIMIT_BREACH = "RISK_LIMIT_BREACH";
    public static final String TYPE_MARGIN_WARNING = "MARGIN_WARNING";

    /** 止损 / 止盈去重的类型段。 */
    static final String KEY_STOP_LOSS = "STOP_LOSS";
    static final String KEY_TAKE_PROFIT = "TAKE_PROFIT";
    /** 逼近强平去重的类型段；scope 为 {@code margin-warning:<方向>}。 */
    static final String KEY_MARGIN_WARNING = "MARGIN_WARNING";
    static final String MARGIN_WARNING_SCOPE_PREFIX = "margin-warning:";

    /** 距强平告警缓冲：不利变动达到强平变动的 80% 即告警。 */
    static final BigDecimal LIQUIDATION_BUFFER_RATIO = new BigDecimal("0.8");

    private static final DateTimeFormatter DAY_FORMAT =
            DateTimeFormatter.ofPattern("yyyyMMdd").withZone(ZoneOffset.UTC);

    private final AccountRepository accountRepository;
    private final PositionRepository positionRepository;
    private final PositionPlanRepository planRepository;
    private final AccountValuationService valuation;
    private final PositionAllocationService allocationService;
    private final RiskLimitService limitService;
    private final RiskStateService stateService;
    private final AccountRiskTracker riskTracker;
    private final RiskBreachDetector breachDetector;
    private final AlertEventService alertEventService;
    private final JsonMapper jsonMapper;

    /** 事件级去重缓存：键成组（账户 + 标的），条件激活期间持有，条件消失 / 换计划 / 清仓后移除。 */
    private final ConcurrentHashMap<DedupKey, Boolean> activeAlerts = new ConcurrentHashMap<>();

    /**
     * 事件级去重键（结构化）：标的 id 本身含冒号（如 {@code BINANCE:SPOT:BTCUSDT}），
     * 不能用拼接字符串再按位置拆分——record 的 equals / hashCode 即缓存键。
     * {@code positionId}：止损止盈绑定持仓行 id（份额身份），同账户同标的多个持仓互不干扰；
     * {@code scope}：止损止盈绑定的 EXECUTED 计划 publicId（换计划重新计数）、强平用固定值。
     */
    private record DedupKey(
            long accountId, String instrumentId, Long positionId, String scope, String kind) {
        static DedupKey stopTakeProfit(
                Long accountId, String instrumentId, Long positionId, UUID planPublicId, String kind) {
            return new DedupKey(accountId, instrumentId, positionId, "plan:" + planPublicId, kind);
        }

        static DedupKey liquidation(Long accountId, String instrumentId) {
            return new DedupKey(accountId, instrumentId, null, "liquidation", "BUFFER");
        }

        /** 逼近强平：scope 带方向，同一标的多空并存时各自独立。 */
        static DedupKey marginWarning(Long accountId, String instrumentId, String direction) {
            return new DedupKey(accountId, instrumentId, null,
                    MARGIN_WARNING_SCOPE_PREFIX + direction, KEY_MARGIN_WARNING);
        }
    }

    @Scheduled(fixedDelayString = "${tradepulse.position.monitor-millis:30000}")
    public void monitor() {
        for (Long accountId : positionRepository.findAccountIdsWithOpenPosition()) {
            try {
                Optional<Account> account = accountRepository.findById(accountId);
                if (account.isPresent()) {
                    monitorAccount(account.get());
                }
            } catch (RuntimeException ex) {
                log.warn("账户 {} 持仓监控失败：{}", accountId, ex.getMessage());
            }
        }
    }

    /** 单账户监控：等级 → 水位 → 三项限额 → 等级变化 → 止损止盈 → 强平缓冲。 */
    public void monitorAccount(Account account) {
        BigDecimal equity = valuation.equityOf(account);
        if (equity == null || equity.signum() <= 0) {
            return;
        }
        AllocationConfig config = allocationService.configFor(account);
        int leverage = config.leverage();
        Map<String, BigDecimal> usedByInstrument = valuation.usedByInstrument(account);
        BigDecimal usedTotal = usedByInstrument.values().stream()
                .reduce(BigDecimal.ZERO, BigDecimal::add);
        RiskLimits limits = limitService.effective(account.getUserId(), account.getId());
        RiskTier computed = RiskLevelEvaluator.evaluatePostTrade(
                null, usedTotal, BigDecimal.ZERO, equity, leverage, leverage);
        RiskTier tier = RiskTier.effective(computed, config.riskTier(), null);

        RiskState state = stateService.stateOf(account.getId());
        String previousTier = state.getLastRiskTier();
        AccountRiskTracker.Observation observation = riskTracker.observe(account, equity, tier);

        publishRiskLevelChange(account, previousTier, tier, equity, usedTotal, leverage);
        List<CheckResult> checks = breachDetector.detect(account, equity, tier, limits, observation, state);
        logBreaches(account, checks);

        List<Position> positions = positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId());
        // 已无持仓的标的整组删除去重状态：平仓后重挂仓可重新告警，缓存有界
        cleanupDedupState(account.getId(), positions);

        // 距强平缓冲只对 LIVE 且杠杆 > 1 的账户启用：强平变动 = 1/杠杆 − 维持保证金率
        BigDecimal liquidationMove = null;
        if ("LIVE".equalsIgnoreCase(account.getMode()) && leverage > 1) {
            liquidationMove = BigDecimal.ONE
                    .divide(BigDecimal.valueOf(leverage), Decimals.MC)
                    .subtract(SizingInput.DEFAULT_MAINTENANCE_MARGIN_RATE);
            if (liquidationMove.signum() <= 0) {
                liquidationMove = null;
            }
        }
        for (Position position : positions) {
            if (position.getQuantity() == null || position.getQuantity().signum() == 0) {
                continue;
            }
            String instrumentId = position.getInstrumentId();
            Optional<BigDecimal> mark;
            try {
                mark = valuation.markPrice(instrumentId);
            } catch (RuntimeException ex) {
                log.warn("账户 {} 持仓 {} 取标记价失败：{}", account.getId(), instrumentId, ex.getMessage());
                continue;
            }
            try {
                checkStopTakeProfit(account, position, mark);
            } catch (RuntimeException ex) {
                log.warn("账户 {} 持仓 {} 止损止盈检查失败：{}",
                        account.getId(), instrumentId, ex.getMessage());
            }
            try {
                checkLiquidationBuffer(account, position, mark, liquidationMove, leverage);
            } catch (RuntimeException ex) {
                log.warn("账户 {} 持仓 {} 强平缓冲检查失败：{}",
                        account.getId(), instrumentId, ex.getMessage());
            }
            try {
                checkMarginWarning(account, position);
            } catch (RuntimeException ex) {
                log.warn("账户 {} 持仓 {} 逼近强平检查失败：{}",
                        account.getId(), instrumentId, ex.getMessage());
            }
        }
    }

    private void logBreaches(Account account, List<CheckResult> checks) {
        for (CheckResult check : checks) {
            if (!check.pass()) {
                log.warn("账户 {} 监控发现限额违规：{}", account.getId(), check.detail());
            }
        }
    }

    /** 等级变化告警：升到 HIGH 用 CRITICAL，其余 WARN；首次观察（无上次值）不算变化。 */
    private void publishRiskLevelChange(
            Account account,
            String previousTier,
            RiskTier currentTier,
            BigDecimal equity,
            BigDecimal usedTotal,
            int leverage) {
        if (previousTier == null || previousTier.equals(currentTier.name())) {
            return;
        }
        try {
            String day = DAY_FORMAT.format(Instant.now());
            BigDecimal exposure = usedTotal.divide(equity, Decimals.MC);
            BigDecimal marginUsagePct = usedTotal
                    .divide(BigDecimal.valueOf(leverage), Decimals.MC)
                    .divide(equity, Decimals.MC)
                    .multiply(Decimals.HUNDRED);
            AlertLevel level = currentTier == RiskTier.HIGH ? AlertLevel.CRITICAL : AlertLevel.WARN;
            // 需求 §16.0：标题 / 正文说人话——等级用中文标签、倍数用「倍」；
            // eventKey 是去重 / 追溯用的结构化键，保留原码
            alertEventService.publish(
                    account.getUserId(),
                    TYPE_RISK_LEVEL_CHANGED,
                    level,
                    "风险等级变化：" + tierLabelZh(previousTier) + " → " + currentTier.labelZh(),
                    "账户风险等级由 " + tierLabelZh(previousTier) + " 变为 " + currentTier.labelZh()
                            + "；当前敞口 " + Decimals.multiple(exposure) + " 倍，保证金占用 "
                            + Decimals.pct(marginUsagePct) + "%",
                    "{\"accountId\":" + account.getId() + "}",
                    "risk-level:" + account.getId() + ":" + previousTier + ":"
                            + currentTier.name() + ":" + day);
        } catch (RuntimeException ex) {
            log.warn("账户 {} 风险等级变化告警发送失败：{}", account.getId(), ex.getMessage());
        }
    }

    /** 等级码 → 中文标签（state 里存的历史码均为 LOW/MEDIUM/HIGH；未知码原样返回）。 */
    private static String tierLabelZh(String tierCode) {
        if (tierCode == null || tierCode.isBlank()) {
            return String.valueOf(tierCode);
        }
        try {
            return RiskTier.valueOf(tierCode.trim().toUpperCase()).labelZh();
        } catch (IllegalArgumentException ex) {
            return tierCode;
        }
    }

    // —— 去重缓存管理 ——

    /** 把「本账户已无持仓」的标的与已不在持仓列表中的持仓份额键整组删除（按结构化键的字段比较，标的 id 含冒号也正确）。 */
    private void cleanupDedupState(Long accountId, List<Position> positions) {
        Set<String> openInstruments = positions.stream()
                .filter(position -> position.getQuantity() != null && position.getQuantity().signum() != 0)
                .map(Position::getInstrumentId)
                .collect(java.util.stream.Collectors.toSet());
        Set<Long> openPositionIds = positions.stream()
                .filter(position -> position.getQuantity() != null && position.getQuantity().signum() != 0)
                .map(Position::getId)
                .filter(Objects::nonNull)
                .collect(java.util.stream.Collectors.toSet());
        // 逼近强平键按「标的 + 方向」判断：多头平掉、同一标的空头仍在时，多头的键也要清掉
        Map<String, Set<String>> openDirections = positions.stream()
                .filter(position -> position.getQuantity() != null && position.getQuantity().signum() != 0)
                .collect(java.util.stream.Collectors.groupingBy(
                        Position::getInstrumentId,
                        java.util.stream.Collectors.mapping(
                                PositionRiskMonitor::directionOf, java.util.stream.Collectors.toSet())));
        activeAlerts.keySet().removeIf(key -> {
            if (key.accountId() != accountId) {
                return false;
            }
            if (KEY_MARGIN_WARNING.equals(key.kind())) {
                String direction = key.scope().startsWith(MARGIN_WARNING_SCOPE_PREFIX)
                        ? key.scope().substring(MARGIN_WARNING_SCOPE_PREFIX.length())
                        : "";
                return !openDirections.getOrDefault(key.instrumentId(), Set.of()).contains(direction);
            }
            if (key.scope().startsWith("plan:")) {
                // 止损止盈键绑定持仓行 id（无 id 的持仓不发布告警），按持仓份额判断
                return !openPositionIds.contains(key.positionId());
            }
            return !openInstruments.contains(key.instrumentId());
        });
    }

    /** 测试观察用：该账户当前持有的去重键数量。 */
    int activeAlertCount(Long accountId) {
        return (int) activeAlerts.keySet().stream().filter(key -> key.accountId() == accountId).count();
    }

    // —— 止损 / 止盈 ——

    private void checkStopTakeProfit(Account account, Position position, Optional<BigDecimal> mark) {
        if (mark.isEmpty()) {
            return;
        }
        String instrumentId = position.getInstrumentId();
        // 多空并存 / 同向多桶 / 同桶多交易：先按交易归属在仓库查询内过滤，再按方向与桶匹配
        List<PositionPlan> plans = PositionPlanRepository.findExecutedCandidatesFor(
                planRepository, account.getId(), instrumentId, position.getTradeTaskId());
        PositionPlan plan = PositionPlanMatcher.latestFor(plans, position).orElse(null);
        if (plan == null) {
            return;
        }
        Map<?, ?> input = jsonMapper.readValue(plan.getInput(), Map.class);
        BigDecimal price = mark.get();
        boolean isLong = isLong(position, input);
        BigDecimal stop = decimalOf(input.get("stop"));
        BigDecimal target = decimalOf(input.get("target"));

        // 去重键绑定本次持仓份额 + EXECUTED 计划：换计划重新计数；同一份额旧计划的键即刻清除（缓存有界）。
        // 只清同一持仓份额 plan: 范围的键——强平键 scope 固定，只由它自己的条件消失或清仓（cleanupDedupState）清除，
        // 同账户同标的下其他持仓 / 其他计划的键不受影响
        String planScope = "plan:" + plan.getPublicId();
        activeAlerts.keySet().removeIf(key -> key.accountId() == account.getId()
                && key.instrumentId().equals(instrumentId)
                && Objects.equals(key.positionId(), position.getId())
                && key.scope().startsWith("plan:")
                && !planScope.equals(key.scope()));

        // 多头：现价 ≤ 止损 → 触发止损，现价 ≥ 止盈 → 触发止盈；空头对称
        boolean stopHit = stop != null
                && (isLong ? price.compareTo(stop) <= 0 : price.compareTo(stop) >= 0);
        boolean targetHit = target != null
                && (isLong ? price.compareTo(target) >= 0 : price.compareTo(target) <= 0);
        if (stopHit) {
            publishStopTakeProfit(account, position, plan, price, stop,
                    DedupKey.stopTakeProfit(account.getId(), instrumentId, position.getId(),
                            plan.getPublicId(), KEY_STOP_LOSS),
                    isLong ? "多头" : "空头", "止损价", "跌破", KEY_STOP_LOSS);
        } else if (targetHit) {
            publishStopTakeProfit(account, position, plan, price, target,
                    DedupKey.stopTakeProfit(account.getId(), instrumentId, position.getId(),
                            plan.getPublicId(), KEY_TAKE_PROFIT),
                    isLong ? "多头" : "空头", "止盈价", "触及", KEY_TAKE_PROFIT);
        } else {
            // 条件消失：清除该持仓份额该计划的两类键，下次触发重新计数
            activeAlerts.keySet().removeIf(key -> key.accountId() == account.getId()
                    && key.instrumentId().equals(instrumentId)
                    && Objects.equals(key.positionId(), position.getId())
                    && planScope.equals(key.scope()));
        }
    }

    private void publishStopTakeProfit(
            Account account,
            Position position,
            PositionPlan plan,
            BigDecimal price,
            BigDecimal trigger,
            DedupKey dedupKey,
            String sideLabel,
            String triggerLabel,
            String verb,
            String kind) {
        if (position.getId() == null) {
            // 无持仓行 id 无法与同计划的其他持仓区分，拒绝发布而不是回退成不含持仓身份的旧键
            log.warn("账户 {} 持仓 {} 无持久化 id，跳过止损止盈告警以免与同计划的其他持仓合并",
                    account.getId(), position.getInstrumentId());
            return;
        }
        if (activeAlerts.putIfAbsent(dedupKey, Boolean.TRUE) != null) {
            return;
        }
        try {
            String instrumentId = position.getInstrumentId();
            String interval = intervalFor(plan);
            alertEventService.publish(
                    account.getUserId(),
                    TYPE_SL_TP,
                    AlertLevel.WARN,
                    ("止损价".equals(triggerLabel) ? "触发止损" : "触发止盈") + "：" + instrumentId,
                    "标的 " + instrumentId + "（" + sideLabel + "）当前价 " + Decimals.price(price)
                            + "，已" + verb + "计划 " + plan.getPublicId() + " 的" + triggerLabel + " "
                            + Decimals.price(trigger) + "；本系统不会自动平仓，请及时处理",
                    "{\"accountId\":" + account.getId()
                            + ",\"instrumentId\":\"" + instrumentId + "\""
                            + ",\"interval\":\"" + interval + "\""
                            + ",\"planPublicId\":\"" + plan.getPublicId() + "\""
                            + ",\"tradeTaskId\":" + (plan.getTradeTaskId() == null
                                    ? "null" : plan.getTradeTaskId())
                            + ",\"positionId\":" + position.getId()
                            + ",\"kind\":\"" + kind + "\"}",
                    stopTakeProfitEventKey(
                            account.getId(), instrumentId, plan.getPublicId(), position.getId(), kind));
        } catch (RuntimeException ex) {
            // 发送失败时移除去重键，下一轮可重试
            activeAlerts.remove(dedupKey);
            log.warn("账户 {} 止损止盈告警发送失败：{}", account.getId(), ex.getMessage());
        }
    }

    // —— 距强平缓冲 ——

    private void checkLiquidationBuffer(
            Account account,
            Position position,
            Optional<BigDecimal> mark,
            BigDecimal liquidationMove,
            int leverage) {
        if (liquidationMove == null || mark.isEmpty()) {
            return;
        }
        BigDecimal avgPrice = position.getAvgPrice();
        if (avgPrice == null || avgPrice.signum() <= 0) {
            return;
        }
        String instrumentId = position.getInstrumentId();
        DedupKey dedupKey = DedupKey.liquidation(account.getId(), instrumentId);
        BigDecimal price = mark.get();
        boolean isLong = position.getQuantity().signum() > 0;
        BigDecimal adverse = isLong
                ? avgPrice.subtract(price).divide(avgPrice, Decimals.MC)
                : price.subtract(avgPrice).divide(avgPrice, Decimals.MC);
        BigDecimal threshold = liquidationMove.multiply(LIQUIDATION_BUFFER_RATIO);
        if (adverse.signum() < 0 || adverse.compareTo(threshold) < 0) {
            activeAlerts.remove(dedupKey);
            return;
        }
        if (activeAlerts.putIfAbsent(dedupKey, Boolean.TRUE) != null) {
            return;
        }
        try {
            alertEventService.publish(
                    account.getUserId(),
                    TYPE_RISK_LIMIT_BREACH,
                    AlertLevel.CRITICAL,
                    "逼近强平缓冲：" + instrumentId,
                    "标的 " + instrumentId + " 当前价 " + Decimals.price(price)
                            + "，不利变动 " + Decimals.pct(adverse.multiply(Decimals.HUNDRED))
                            + "%，已达强平变动（杠杆 " + leverage + " 倍）的 80% 阈值 "
                            + Decimals.pct(threshold.multiply(Decimals.HUNDRED))
                            + "%；请减仓或追加保证金",
                    "{\"accountId\":" + account.getId()
                            + ",\"instrumentId\":\"" + instrumentId + "\""
                            + ",\"interval\":\"1h\"}",
                    "liq-buffer:" + account.getId() + ":" + instrumentId);
        } catch (RuntimeException ex) {
            activeAlerts.remove(dedupKey);
            log.warn("账户 {} 强平缓冲告警发送失败：{}", account.getId(), ex.getMessage());
        }
    }

    // —— 逼近强平（PAPER 杠杆 / 空头持仓） ——

    /**
     * 逼近强平提醒（需求 A12，按设计文档的规划假设：逐仓、仅加密货币账户可开空 / 用杠杆）：
     * 不利变动达到强平变动（1/L − 维持保证金率）的 80% 时发 {@code MARGIN_WARNING}。
     * 现价取展示口径 {@link AccountValuationService#latestClose}（与引擎强平 K 线最多差一根，已知限制）。
     */
    private void checkMarginWarning(Account account, Position position) {
        String direction = directionOf(position);
        String instrumentId = position.getInstrumentId();
        int leverage = position.getLeverage() == null ? 1 : position.getLeverage();
        boolean isLong = !"SHORT".equals(direction);
        boolean eligible = leverage > 1 || !isLong;
        DedupKey dedupKey = DedupKey.marginWarning(account.getId(), instrumentId, direction);
        // LIVE 账户不发 MARGIN_WARNING（仍走原有 RISK_LIMIT_BREACH 强平缓冲）
        if (!"PAPER".equalsIgnoreCase(account.getMode())
                || !eligible
                || position.getQuantity() == null
                || position.getQuantity().signum() <= 0) {
            activeAlerts.remove(dedupKey);
            return;
        }
        BigDecimal avgPrice = position.getAvgPrice();
        if (avgPrice == null || avgPrice.signum() <= 0) {
            return;
        }
        Optional<BigDecimal> mark = valuation.latestClose(instrumentId);
        if (mark.isEmpty()) {
            return;
        }
        BigDecimal liquidationMove = BigDecimal.ONE
                .divide(BigDecimal.valueOf(leverage), Decimals.MC)
                .subtract(SizingInput.DEFAULT_MAINTENANCE_MARGIN_RATE);
        if (liquidationMove.signum() <= 0) {
            activeAlerts.remove(dedupKey);
            return;
        }
        BigDecimal price = mark.get();
        BigDecimal adverse = isLong
                ? avgPrice.subtract(price).divide(avgPrice, Decimals.MC)
                : price.subtract(avgPrice).divide(avgPrice, Decimals.MC);
        BigDecimal threshold = liquidationMove.multiply(LIQUIDATION_BUFFER_RATIO);
        if (adverse.compareTo(threshold) < 0) {
            // 条件消失：清除去重状态，下次达到阈值重新告警
            activeAlerts.remove(dedupKey);
            return;
        }
        if (activeAlerts.putIfAbsent(dedupKey, Boolean.TRUE) != null) {
            return;
        }
        BigDecimal liquidationPrice = liquidationPriceOf(position, avgPrice, leverage, isLong);
        BigDecimal remainingBufferPct = BigDecimal.ONE
                .subtract(adverse.divide(liquidationMove, Decimals.MC))
                .multiply(Decimals.HUNDRED)
                .setScale(1, RoundingMode.HALF_UP);
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("accountId", account.getId());
        payload.put("instrumentId", instrumentId);
        payload.put("direction", direction);
        payload.put("leverage", leverage);
        payload.put("markPrice", price.toPlainString());
        payload.put("liquidationPrice", liquidationPrice == null ? null : liquidationPrice.toPlainString());
        payload.put("adversePct", percentValue(adverse));
        payload.put("thresholdPct", percentValue(threshold));
        try {
            alertEventService.publish(
                    account.getUserId(),
                    TYPE_MARGIN_WARNING,
                    AlertLevel.WARN,
                    "逼近强平：" + AlertTexts.shortSymbol(instrumentId),
                    "标的 " + AlertTexts.shortSymbol(instrumentId)
                            + "（" + AlertTexts.directionZh(direction) + "，杠杆 " + leverage + " 倍）现价 "
                            + AlertTexts.number(price) + "，强平价 "
                            + (liquidationPrice == null ? "—" : AlertTexts.number(liquidationPrice))
                            + "，剩余缓冲 " + remainingBufferPct.toPlainString()
                            + "%，请减仓或追加保证金",
                    jsonMapper.writeValueAsString(payload),
                    "margin-warning:" + account.getId() + ":" + instrumentId + ":" + direction);
        } catch (RuntimeException ex) {
            // 发送失败时移除去重键，下一轮可重试（与强平缓冲告警一致）
            activeAlerts.remove(dedupKey);
            log.warn("账户 {} 持仓 {} 逼近强平告警发送失败：{}",
                    account.getId(), instrumentId, ex.getMessage());
        }
    }

    /** 强平价：优先用持仓列，为空时按设计 §7.1 公式（多头 均价 × (1 − 1/L + m)，空头对称）计算。 */
    private static BigDecimal liquidationPriceOf(
            Position position, BigDecimal avgPrice, int leverage, boolean isLong) {
        if (position.getLiquidationPrice() != null) {
            return position.getLiquidationPrice();
        }
        BigDecimal inverseLeverage = BigDecimal.ONE.divide(BigDecimal.valueOf(leverage), Decimals.MC);
        if (isLong) {
            return avgPrice.multiply(BigDecimal.ONE.subtract(inverseLeverage)
                    .add(SizingInput.DEFAULT_MAINTENANCE_MARGIN_RATE));
        }
        return avgPrice.multiply(BigDecimal.ONE.add(inverseLeverage)
                .subtract(SizingInput.DEFAULT_MAINTENANCE_MARGIN_RATE));
    }

    /** 小数比率 → 百分数数值（payload 用，保留 4 位小数）。 */
    private static BigDecimal percentValue(BigDecimal ratio) {
        return ratio.multiply(Decimals.HUNDRED).setScale(4, RoundingMode.HALF_UP);
    }

    /** 持仓方向：direction 列为准（需求 A12），为空再按数量符号推断。 */
    private static String directionOf(Position position) {
        String direction = position.getDirection();
        if (direction != null && !direction.isBlank()) {
            return direction.trim().toUpperCase();
        }
        return position.getQuantity() != null && position.getQuantity().signum() < 0 ? "SHORT" : "LONG";
    }

    // —— 小工具 ——

    /** 持仓方向：优先用持仓的 direction 列（需求 A12），为空再退回计划 input.side，最后按数量符号。 */
    private static boolean isLong(Position position, Map<?, ?> input) {
        String direction = position.getDirection();
        if (direction != null && !direction.isBlank()) {
            return "LONG".equalsIgnoreCase(direction.trim());
        }
        Object side = input.get("side");
        if (side != null && !String.valueOf(side).isBlank()) {
            return "LONG".equalsIgnoreCase(String.valueOf(side));
        }
        return position.getQuantity().signum() > 0;
    }

    /**
     * 止损止盈持久事件键：含计划 publicId 与持仓行 id，不同持仓共享同一计划也不会在
     * {@code AlertEventService} 合并。最坏 159 字符（{@code sl-tp:} 6 + 账户 id 19 + 冒号
     * + 标的 64 + 冒号 + UUID 36 + 冒号 + 持仓 id 19 + 冒号 + {@code TAKE_PROFIT} 11），
     * 小于 {@code alert_events.event_key} 的 160。
     */
    static String stopTakeProfitEventKey(
            Long accountId, String instrumentId, UUID planPublicId, Long positionId, String kind) {
        return "sl-tp:" + accountId + ":" + instrumentId + ":" + planPublicId + ":" + positionId + ":" + kind;
    }

    /** 计划周期对应的 K 线周期：SCALP→5m、INTRADAY→1h、SWING→4h、POSITION→1d，其余 1h。 */
    static String intervalFor(PositionPlan plan) {
        String period = PositionTagReconciler.periodOf(plan);
        return switch (period == null ? "" : period.toUpperCase()) {
            case "SCALP" -> "5m";
            case "SWING" -> "4h";
            case "POSITION" -> "1d";
            default -> "1h";
        };
    }

    private static BigDecimal decimalOf(Object raw) {
        if (raw == null) {
            return null;
        }
        try {
            return new BigDecimal(String.valueOf(raw).trim());
        } catch (NumberFormatException ex) {
            return null;
        }
    }
}
