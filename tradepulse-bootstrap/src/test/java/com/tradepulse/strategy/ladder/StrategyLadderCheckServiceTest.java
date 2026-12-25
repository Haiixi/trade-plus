package com.tradepulse.strategy.ladder;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.support.OrderRiskEvaluation;
import com.tradepulse.paper.support.OrderRiskEvaluationRequest;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.GateEvaluator;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.service.AccountRiskTracker;
import com.tradepulse.position.service.AccountValuationService;
import com.tradepulse.position.service.InstrumentGateService;
import com.tradepulse.position.service.OrderRiskEvaluator;
import com.tradepulse.position.service.PositionAllocationService;
import com.tradepulse.position.service.RiskBreachDetector;
import com.tradepulse.position.service.RiskLimitService;
import com.tradepulse.position.service.RiskSnapshotWriter;
import com.tradepulse.position.service.RiskStateService;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;

/**
 * 实盘信号下单的阶梯校验（需求 §6.2）：真实检查服务接入 OrderRiskEvaluator，
 * 覆盖 L0 / HALTED / 组合信号闸门、L1–L3 各项限额边界与计数联动。
 */
class StrategyLadderCheckServiceTest {

    private static final long USER_ID = 1L;
    private static final long ACCOUNT_ID = 2L;
    private static final long STRATEGY_ID = 7L;
    private static final String INSTRUMENT = "ETH-USDT";

    private final AccountRepository accountRepository = mock(AccountRepository.class);
    private final PositionRepository positionRepository = mock(PositionRepository.class);
    private final AccountValuationService valuation = mock(AccountValuationService.class);
    private final PositionAllocationService allocationService = mock(PositionAllocationService.class);
    private final RiskLimitService limitService = mock(RiskLimitService.class);
    private final RiskStateService stateService = mock(RiskStateService.class);
    private final OrderRepository orderRepository = mock(OrderRepository.class);
    private final InstrumentGateService gateService = mock(InstrumentGateService.class);
    private final RiskSnapshotWriter snapshotWriter = mock(RiskSnapshotWriter.class);
    private final AccountRiskTracker riskTracker = mock(AccountRiskTracker.class);
    private final com.tradepulse.alert.service.AlertEventService alertEventService =
            mock(com.tradepulse.alert.service.AlertEventService.class);
    private final RiskBreachDetector breachDetector =
            new RiskBreachDetector(orderRepository, stateService, alertEventService, 240);

    private final StrategyRepository strategyRepository = mock(StrategyRepository.class);
    private final StrategyLadderStateService ladderStateService = mock(StrategyLadderStateService.class);

    private final StrategyLadderCheckService checkService = new StrategyLadderCheckService(
            strategyRepository, ladderStateService, orderRepository, valuation);

    private final OrderRiskEvaluator evaluator = new OrderRiskEvaluator(
            accountRepository,
            positionRepository,
            valuation,
            allocationService,
            limitService,
            stateService,
            mock(com.tradepulse.position.repo.StrategyAllocationRepository.class),
            orderRepository,
            gateService,
            snapshotWriter,
            riskTracker,
            breachDetector,
            checkService,
            ladderStateService);

    private Account stubAccount(String equity) {
        Account account = mock(Account.class);
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(account.getUserId()).thenReturn(USER_ID);
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(Optional.of(account));
        when(valuation.equityOf(account)).thenReturn(new BigDecimal(equity));
        when(valuation.usedByLayer(account)).thenReturn(Map.of());
        when(valuation.usedByInstrument(account)).thenReturn(Map.of());
        stubEnvironment(account);
        return account;
    }

    private void stubEnvironment(Account account) {
        when(allocationService.configFor(account))
                .thenReturn(AllocationConfig.defaults(2, RiskTier.MEDIUM));
        when(limitService.effective(USER_ID, ACCOUNT_ID)).thenReturn(RiskLimits.defaults());
        when(stateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        when(orderRepository.countByAccountIdAndCreatedAtAfter(eq(ACCOUNT_ID), any(Instant.class)))
                .thenReturn(0L);
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(eq(ACCOUNT_ID), any()))
                .thenReturn(List.of());
        when(riskTracker.observe(eq(account), any(BigDecimal.class), any()))
                .thenAnswer(invocation -> new AccountRiskTracker.Observation(
                        invocation.getArgument(1), invocation.getArgument(1), Instant.now()));
        when(gateService.evaluate(INSTRUMENT))
                .thenReturn(new GateEvaluator.Result(true, "未配置闸门，按放行处理"));
    }

    /** 阶梯状态：真实实体（惰性创建后处于给定等级）。 */
    private void givenLadderLevel(String level, String note) {
        StrategyLadderState state = StrategyLadderState.initial(STRATEGY_ID, Instant.now());
        state.setLevel(level);
        if (note != null) {
            state.setNote(note);
        }
        when(ladderStateService.stateOf(STRATEGY_ID)).thenReturn(state);
    }

    private void givenStrategy() {
        when(strategyRepository.findById(STRATEGY_ID)).thenReturn(Optional.of(strategy()));
    }

    private static Strategy strategy() {
        Instant now = Instant.now();
        return new Strategy(
                UUID.randomUUID(), USER_ID, "ladder-strat", "CRYPTO", INSTRUMENT, "1h",
                "ACTIVE", 0, null, now, now);
    }

    private OrderRiskEvaluation evaluateLive(String side, String qty, String price, Long strategyId, String mode) {
        return evaluator.evaluate(new OrderRiskEvaluationRequest(
                ACCOUNT_ID, INSTRUMENT, side, qty, price, null, null, null,
                OrderRiskEvaluationRequest.SOURCE_SIGNAL, strategyId, mode));
    }

    private static OrderRiskEvaluation.Check check(OrderRiskEvaluation evaluation, String code) {
        return evaluation.checks().stream()
                .filter(c -> c.code().equals(code))
                .findFirst()
                .orElseThrow(() -> new AssertionError("缺少校验项 " + code));
    }

    private static List<OrderRiskEvaluation.Check> ladderChecks(OrderRiskEvaluation evaluation) {
        return evaluation.checks().stream()
                .filter(c -> c.code().startsWith("LADDER_"))
                .toList();
    }

    /** 组合信号（无 strategyId）：默认开关关闭 → LADDER_LIVE_GATE 失败、无其它阶梯项、不记计数。 */
    @Test
    void bookSignalBlockedByDefault() {
        stubAccount("10000");

        OrderRiskEvaluation evaluation = evaluateLive("BUY", "1", "100", null, "LIVE");

        assertThat(evaluation.allowed()).isFalse();
        assertThat(ladderChecks(evaluation)).hasSize(1);
        OrderRiskEvaluation.Check gate = check(evaluation, "LADDER_LIVE_GATE");
        assertThat(gate.pass()).isFalse();
        assertThat(gate.detail()).contains("组合信号实盘下单未启用");
        verify(ladderStateService, never()).recordEvaluation(any(), anyBoolean());
    }

    /** 开关 tradepulse.ladder.allow-book-live=true：组合信号闸门放行、无后续限额项。 */
    @Test
    void bookSignalAllowedWhenSwitchOn() {
        stubAccount("10000");
        ReflectionTestUtils.setField(checkService, "allowBookLive", true);

        OrderRiskEvaluation evaluation = evaluateLive("BUY", "1", "100", null, "LIVE");

        assertThat(ladderChecks(evaluation)).hasSize(1);
        assertThat(check(evaluation, "LADDER_LIVE_GATE").pass()).isTrue();
        assertThat(evaluation.allowed()).isTrue();
        verify(ladderStateService, never()).recordEvaluation(any(), anyBoolean());
    }

    /** 策略不存在：闸门失败「策略不存在」。 */
    @Test
    void unknownStrategyFailsGate() {
        stubAccount("10000");
        when(strategyRepository.findById(STRATEGY_ID)).thenReturn(Optional.empty());

        OrderRiskEvaluation evaluation = evaluateLive("BUY", "1", "100", STRATEGY_ID, "LIVE");

        assertThat(check(evaluation, "LADDER_LIVE_GATE").pass()).isFalse();
        assertThat(check(evaluation, "LADDER_LIVE_GATE").detail()).contains("策略不存在");
    }

    /** L0（纸面）：闸门失败，提示确认风险进入 L1；不进限额检查、不记计数。 */
    @Test
    void l0BlocksLiveSignalOrders() {
        stubAccount("10000");
        givenStrategy();
        givenLadderLevel("L0", null);

        OrderRiskEvaluation evaluation = evaluateLive("BUY", "1", "100", STRATEGY_ID, "LIVE");

        assertThat(evaluation.allowed()).isFalse();
        assertThat(ladderChecks(evaluation)).hasSize(1);
        OrderRiskEvaluation.Check gate = check(evaluation, "LADDER_LIVE_GATE");
        assertThat(gate.pass()).isFalse();
        assertThat(gate.detail()).contains("L0").contains("确认风险后进入 L1");
        verify(ladderStateService, never()).recordEvaluation(any(), anyBoolean());
    }

    /** HALTED：闸门失败并透出暂停原因（note）。 */
    @Test
    void haltedBlocksLiveSignalOrdersWithNote() {
        stubAccount("10000");
        givenStrategy();
        givenLadderLevel("HALTED", "连续两次降级：连亏 4 笔");

        OrderRiskEvaluation evaluation = evaluateLive("BUY", "1", "100", STRATEGY_ID, "LIVE");

        OrderRiskEvaluation.Check gate = check(evaluation, "LADDER_LIVE_GATE");
        assertThat(gate.pass()).isFalse();
        assertThat(gate.detail()).contains("HALTED").contains("连续两次降级：连亏 4 笔");
    }

    /** L1 限额内（单笔 1% 权益）：阶梯项全部通过，计数 attempts+1、不被记为拦截。 */
    @Test
    void l1WithinLimitsPassesAndRecordsEvaluation() {
        stubAccount("10000");
        givenStrategy();
        givenLadderLevel("L1", null);

        OrderRiskEvaluation evaluation = evaluateLive("BUY", "1", "100", STRATEGY_ID, "LIVE");

        assertThat(evaluation.allowed()).isTrue();
        assertThat(ladderChecks(evaluation)).hasSize(5);
        assertThat(check(evaluation, "LADDER_LIVE_GATE").detail()).contains("L1");
        assertThat(check(evaluation, "LADDER_NOTIONAL").pass()).isTrue();
        assertThat(check(evaluation, "LADDER_ORDERS_PER_DAY").pass()).isTrue();
        assertThat(check(evaluation, "LADDER_EXPOSURE").pass()).isTrue();
        assertThat(check(evaluation, "LADDER_DAILY_LOSS").pass()).isTrue();
        verify(ladderStateService).recordEvaluation(STRATEGY_ID, false);
    }

    /** L1 超单笔名义（2% > 1%）：LADDER_NOTIONAL 失败 → 整单被拒并记为拦截。 */
    @Test
    void l1NotionalOverLimitBlocks() {
        stubAccount("10000");
        givenStrategy();
        givenLadderLevel("L1", null);

        OrderRiskEvaluation evaluation = evaluateLive("BUY", "2", "100", STRATEGY_ID, "LIVE");

        OrderRiskEvaluation.Check notional = check(evaluation, "LADDER_NOTIONAL");
        assertThat(notional.pass()).isFalse();
        assertThat(notional.detail()).contains("2.0%").contains("1.0%");
        assertThat(evaluation.allowed()).isFalse();
        verify(ladderStateService).recordEvaluation(STRATEGY_ID, true);
    }

    /** L1 敞口超限：本账户策略 LIVE 净持仓 100 股 × 标记价 10 = 10% 权益 > 1%。 */
    @Test
    void l1ExposureOverLimitBlocks() {
        stubAccount("10000");
        givenStrategy();
        givenLadderLevel("L1", null);
        when(valuation.markPrice(INSTRUMENT)).thenReturn(Optional.of(new BigDecimal("10")));
        when(orderRepository.findByAccountIdAndStrategyIdAndModeAndStatusOrderByIdAsc(
                ACCOUNT_ID, STRATEGY_ID, "LIVE", "FILLED"))
                .thenReturn(List.of(strategyOrder(1, "BUY", "100", "10")));

        OrderRiskEvaluation evaluation = evaluateLive("BUY", "1", "100", STRATEGY_ID, "LIVE");

        OrderRiskEvaluation.Check exposure = check(evaluation, "LADDER_EXPOSURE");
        assertThat(exposure.pass()).isFalse();
        assertThat(exposure.detail()).contains("10.0%").contains("1.0%");
        verify(ladderStateService).recordEvaluation(STRATEGY_ID, true);
    }

    /** L1 敞口平掉（ΣBUY = ΣSELL）：净敞口为 0，通过。 */
    @Test
    void l1FlatExposurePasses() {
        stubAccount("10000");
        givenStrategy();
        givenLadderLevel("L1", null);
        when(orderRepository.findByAccountIdAndStrategyIdAndModeAndStatusOrderByIdAsc(
                ACCOUNT_ID, STRATEGY_ID, "LIVE", "FILLED"))
                .thenReturn(List.of(
                        strategyOrder(1, "BUY", "100", "10"),
                        strategyOrder(2, "SELL", "100", "11")));

        OrderRiskEvaluation evaluation = evaluateLive("BUY", "1", "100", STRATEGY_ID, "LIVE");

        assertThat(check(evaluation, "LADDER_EXPOSURE").pass()).isTrue();
    }

    /** L1 日亏损超限：今日平仓亏 150 USDT = 1.5% 权益 > 1% → LADDER_DAILY_LOSS 失败。 */
    @Test
    void l1DailyLossOverLimitBlocks() {
        stubAccount("10000");
        givenStrategy();
        givenLadderLevel("L1", null);
        Instant now = Instant.now();
        when(orderRepository.findByStrategyIdAndModeAndStatusOrderByIdAsc(STRATEGY_ID, "LIVE", "FILLED"))
                .thenReturn(List.of(
                        strategyOrder(1, "BUY", "1", "200", now),
                        strategyOrder(2, "SELL", "1", "50", now)));

        OrderRiskEvaluation evaluation = evaluateLive("BUY", "1", "100", STRATEGY_ID, "LIVE");

        OrderRiskEvaluation.Check dailyLoss = check(evaluation, "LADDER_DAILY_LOSS");
        assertThat(dailyLoss.pass()).isFalse();
        assertThat(dailyLoss.detail()).contains("-150.0").contains("1.5%");
        verify(ladderStateService).recordEvaluation(STRATEGY_ID, true);
    }

    /** L2 每日笔数：今日已 10 笔 = 上限 → 失败（要求 < 上限）；9 笔通过。 */
    @Test
    void l2OrdersPerDayBoundary() {
        stubAccount("10000");
        givenStrategy();
        givenLadderLevel("L2", null);
        when(orderRepository.countByStrategyIdAndModeAndStatusNotAndCreatedAtAfter(
                eq(STRATEGY_ID), eq("LIVE"), eq("REJECTED"), any(Instant.class)))
                .thenReturn(10L);

        OrderRiskEvaluation blocked = evaluateLive("BUY", "1", "100", STRATEGY_ID, "LIVE");
        assertThat(check(blocked, "LADDER_ORDERS_PER_DAY").pass()).isFalse();
        assertThat(check(blocked, "LADDER_ORDERS_PER_DAY").detail()).contains("10");

        when(orderRepository.countByStrategyIdAndModeAndStatusNotAndCreatedAtAfter(
                eq(STRATEGY_ID), eq("LIVE"), eq("REJECTED"), any(Instant.class)))
                .thenReturn(9L);
        OrderRiskEvaluation allowed = evaluateLive("BUY", "1", "100", STRATEGY_ID, "LIVE");
        assertThat(check(allowed, "LADDER_ORDERS_PER_DAY").pass()).isTrue();
    }

    /** L2 单笔名义边界：5% 权益（500 USDT）恰好等于上限 → 通过；5.1% → 失败。 */
    @Test
    void l2NotionalBoundary() {
        stubAccount("10000");
        givenStrategy();
        givenLadderLevel("L2", null);

        OrderRiskEvaluation atCap = evaluateLive("BUY", "5", "100", STRATEGY_ID, "LIVE");
        assertThat(check(atCap, "LADDER_NOTIONAL").pass()).isTrue();

        OrderRiskEvaluation over = evaluateLive("BUY", "5.1", "100", STRATEGY_ID, "LIVE");
        assertThat(check(over, "LADDER_NOTIONAL").pass()).isFalse();
    }

    /** L3 敞口直接通过（按账户风险等级限额），单笔 20% 边界通过。 */
    @Test
    void l3ExposurePassesDirectlyAndNotionalBoundary() {
        stubAccount("10000");
        givenStrategy();
        givenLadderLevel("L3", null);
        when(orderRepository.findByAccountIdAndStrategyIdAndModeAndStatusOrderByIdAsc(
                ACCOUNT_ID, STRATEGY_ID, "LIVE", "FILLED"))
                .thenReturn(List.of(strategyOrder(1, "BUY", "500", "10")));

        OrderRiskEvaluation evaluation = evaluateLive("BUY", "20", "100", STRATEGY_ID, "LIVE");

        OrderRiskEvaluation.Check exposure = check(evaluation, "LADDER_EXPOSURE");
        assertThat(exposure.pass()).isTrue();
        assertThat(exposure.detail()).contains("按账户风险等级");
        assertThat(check(evaluation, "LADDER_NOTIONAL").pass()).isTrue();

        OrderRiskEvaluation over = evaluateLive("BUY", "20.1", "100", STRATEGY_ID, "LIVE");
        assertThat(check(over, "LADDER_NOTIONAL").pass()).isFalse();
    }

    /** PAPER 信号：不做任何阶梯检查、不写阶梯状态。 */
    @Test
    void paperSignalSkipsLadderChecks() {
        stubAccount("10000");
        givenStrategy();
        givenLadderLevel("L1", null);

        OrderRiskEvaluation evaluation = evaluator.evaluate(new OrderRiskEvaluationRequest(
                ACCOUNT_ID, INSTRUMENT, "BUY", "1", "100", null, null, null,
                OrderRiskEvaluationRequest.SOURCE_SIGNAL, STRATEGY_ID, "PAPER"));

        assertThat(ladderChecks(evaluation)).isEmpty();
        assertThat(evaluation.allowed()).isTrue();
        verify(ladderStateService, never()).recordEvaluation(any(), anyBoolean());
    }

    /** 非 SIGNAL 来源（直接下单 / 计划单，即使 mode=LIVE）：不做阶梯检查。 */
    @Test
    void directLiveOrderSkipsLadderChecks() {
        stubAccount("10000");
        givenStrategy();
        givenLadderLevel("L1", null);

        OrderRiskEvaluation evaluation = evaluator.evaluate(new OrderRiskEvaluationRequest(
                ACCOUNT_ID, INSTRUMENT, "BUY", "1", "100", null, null, null,
                OrderRiskEvaluationRequest.SOURCE_DIRECT, STRATEGY_ID, "LIVE"));

        assertThat(ladderChecks(evaluation)).isEmpty();
        assertThat(evaluation.allowed()).isTrue();
        verify(ladderStateService, never()).recordEvaluation(any(), anyBoolean());
    }

    /** 计数联动被拦截失败时的具体口径由 StrategyLadderStateServiceTest 覆盖；此处验证闸门失败不计数。 */
    @Test
    void sizeOfAccountChecksUnchangedForSignalWithoutLadder() {
        stubAccount("10000");

        // SIGNAL 但未带 mode（历史调用形态）：12 项账户检查，无 LADDER_*
        OrderRiskEvaluation evaluation = evaluator.evaluate(new OrderRiskEvaluationRequest(
                ACCOUNT_ID, INSTRUMENT, "BUY", "1", "100", null, null, null,
                OrderRiskEvaluationRequest.SOURCE_SIGNAL));
        assertThat(evaluation.checks()).hasSize(12);
        assertThat(ladderChecks(evaluation)).isEmpty();
    }

    /** 该策略在本账户的 LIVE FILLED 订单（strategyId 写回）。 */
    private static Order strategyOrder(long id, String side, String qty, String price) {
        return strategyOrder(id, side, qty, price, Instant.now());
    }

    private static Order strategyOrder(long id, String side, String qty, String price, Instant filledAt) {
        Order order = new Order(
                UUID.randomUUID(),
                ACCOUNT_ID,
                INSTRUMENT,
                side,
                new BigDecimal(qty),
                new BigDecimal(price),
                "FILLED",
                "LIVE",
                "ladder-" + id,
                filledAt.minusSeconds(10),
                filledAt);
        order.setId(id);
        order.setStrategyId(STRATEGY_ID);
        return order;
    }
}
