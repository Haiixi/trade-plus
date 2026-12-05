package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.EnumMap;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.http.HttpStatus;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.support.OrderRiskEvaluation;
import com.tradepulse.paper.support.OrderRiskEvaluationRequest;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.GateEvaluator;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskSnapshot;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.domain.TieredLimit;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

/** 评估入口：减仓放行、共享检查、上下文透传与快照留痕（设计 §6）。 */
class PositionOrderRiskEvaluatorTest {

    private static final long USER_ID = 1L;
    private static final long ACCOUNT_ID = 2L;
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
    // 真实检测器（与评估器共享 orderRepository / stateService 打桩），连亏、日亏损用例才有意义
    private final RiskBreachDetector breachDetector =
            new RiskBreachDetector(orderRepository, stateService, alertEventService, 240);

    private final com.tradepulse.strategy.ladder.StrategyLadderCheckService ladderCheckService =
            mock(com.tradepulse.strategy.ladder.StrategyLadderCheckService.class);
    private final com.tradepulse.strategy.ladder.StrategyLadderStateService ladderStateService =
            mock(com.tradepulse.strategy.ladder.StrategyLadderStateService.class);

    private final OrderRiskEvaluator evaluator = new OrderRiskEvaluator(
            accountRepository,
            positionRepository,
            valuation,
            allocationService,
            limitService,
            stateService,
            orderRepository,
            gateService,
            snapshotWriter,
            riskTracker,
            breachDetector,
            // 既有用例均无 SIGNAL + LIVE 上下文，阶梯校验不触发
            ladderCheckService,
            ladderStateService);

    private Account stubAccount(
            String equity, Map<Layer, BigDecimal> usedByLayer, Map<String, BigDecimal> usedByInstrument) {
        Account account = mock(Account.class);
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(account.getUserId()).thenReturn(USER_ID);
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(Optional.of(account));
        when(valuation.equityOf(account)).thenReturn(new BigDecimal(equity));
        when(valuation.usedByLayer(account)).thenReturn(usedByLayer);
        when(valuation.usedByInstrument(account)).thenReturn(usedByInstrument);
        return account;
    }

    private void stubEnvironment(Account account, AllocationConfig config, RiskLimits limits) {
        when(allocationService.configFor(account)).thenReturn(config);
        when(limitService.effective(USER_ID, ACCOUNT_ID)).thenReturn(limits);
        when(stateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        when(orderRepository.countByAccountIdAndCreatedAtAfter(eq(ACCOUNT_ID), any(Instant.class)))
                .thenReturn(0L);
        // 默认无平仓历史；权益跟踪回传「基线 = 峰值 = 当前权益」（无亏损、无回撤）
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(eq(ACCOUNT_ID), any()))
                .thenReturn(List.of());
        when(riskTracker.observe(eq(account), any(BigDecimal.class), any()))
                .thenAnswer(invocation -> new AccountRiskTracker.Observation(
                        invocation.getArgument(1),
                        invocation.getArgument(1),
                        Instant.now()));
        when(gateService.evaluate(INSTRUMENT))
                .thenReturn(new GateEvaluator.Result(true, "未配置闸门，按放行处理"));
    }

    private static Map<Layer, BigDecimal> layers(String satelliteNotional) {
        Map<Layer, BigDecimal> map = new EnumMap<>(Layer.class);
        map.put(Layer.SATELLITE, new BigDecimal(satelliteNotional));
        return map;
    }

    private static Map<String, BigDecimal> instruments(String notional) {
        Map<String, BigDecimal> map = new HashMap<>();
        map.put(INSTRUMENT, new BigDecimal(notional));
        return map;
    }

    private OrderRiskEvaluation evaluate(
            String side, String qty, String price, String stop, Integer leverage, String period, String source) {
        return evaluator.evaluate(new OrderRiskEvaluationRequest(
                ACCOUNT_ID, INSTRUMENT, side, qty, price, stop, leverage, period, source));
    }

    private void givenHolding(String quantity) {
        when(positionRepository.findByAccountIdAndInstrumentId(ACCOUNT_ID, INSTRUMENT))
                .thenReturn(Optional.of(
                        new Position(ACCOUNT_ID, INSTRUMENT, new BigDecimal(quantity), new BigDecimal("50"), null)));
    }

    /** 开仓/减仓判定 ①：BUY 一律开仓，跑全部限额检查。 */
    @Test
    void buyIsOpeningAndRunsSharedChecks() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());

        OrderRiskEvaluation evaluation = evaluate("BUY", "1", "100", null, null, null, "SIGNAL");

        assertThat(evaluation.allowed()).isTrue();
        assertThat(evaluation.reducing()).isFalse();
        assertThat(evaluation.checks()).hasSize(12);
        verify(limitService).effective(USER_ID, ACCOUNT_ID);
        verify(stateService).stateOf(ACCOUNT_ID);
    }

    /** 开仓/减仓判定 ②：SELL ≤ 持有量视为减仓，直接放行，DIRECT 与 SIGNAL 都不查估值、不写快照。 */
    @Test
    void sellWithinHoldingIsReducingAndSkipsAllChecks() {
        stubAccount("10000", Map.of(), Map.of());
        givenHolding("100");

        for (String source : List.of(OrderRiskEvaluationRequest.SOURCE_DIRECT,
                OrderRiskEvaluationRequest.SOURCE_SIGNAL)) {
            OrderRiskEvaluation evaluation = evaluate("SELL", "60", "50", null, null, null, source);

            assertThat(evaluation.allowed()).isTrue();
            assertThat(evaluation.reducing()).isTrue();
            assertThat(evaluation.checks()).isEmpty();
            // 不查估值、不写快照（减仓无评估发生）
            assertThat(evaluation.equity()).isNull();
            assertThat(evaluation.riskTier()).isNull();
            assertThat(evaluation.notional()).isEqualTo("3000.0");
        }
        verifyNoInteractions(allocationService, limitService, stateService, orderRepository, gateService);
        verifyNoInteractions(valuation, snapshotWriter, riskTracker);
    }

    /** 权益为 0：开仓被 422 明确拒绝，不写快照（避免除零 500）。 */
    @Test
    void zeroEquityBlocksOpeningWithoutSnapshot() {
        Account account = stubAccount("0", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());

        assertThatThrownBy(() -> evaluate("BUY", "1", "100", null, null, null, "DIRECT"))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.RISK_LIMIT_BREACH);
                    assertThat(ex.getHttpStatus()).isEqualTo(HttpStatus.UNPROCESSABLE_ENTITY);
                    assertThat(ex.getMessage()).isEqualTo("账户权益不为正，禁止开仓");
                });
        verify(snapshotWriter, never()).write(any());
    }

    /** 权益为负（资不抵债）：占比为负会让限额检查失真放行，必须 422 明确拒绝。 */
    @Test
    void negativeEquityBlocksOpeningWithoutSnapshot() {
        Account account = stubAccount("-100", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());

        assertThatThrownBy(() -> evaluate("BUY", "1", "100", null, null, null, "SIGNAL"))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.RISK_LIMIT_BREACH);
                    assertThat(ex.getHttpStatus()).isEqualTo(HttpStatus.UNPROCESSABLE_ENTITY);
                    assertThat(ex.getMessage()).isEqualTo("账户权益不为正，禁止开仓");
                });
        verify(snapshotWriter, never()).write(any());
    }

    /** 开仓/减仓判定 ③：SELL > 持有量视为开仓，跑完整检查。 */
    @Test
    void sellExceedingHoldingIsOpeningAndRunsChecks() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());
        givenHolding("100");

        OrderRiskEvaluation evaluation = evaluate("SELL", "150", "50", null, null, null, "SIGNAL");

        assertThat(evaluation.reducing()).isFalse();
        assertThat(evaluation.checks()).hasSize(12);
        verify(limitService).effective(USER_ID, ACCOUNT_ID);
    }

    /** 无持仓时 SELL 一律开仓。 */
    @Test
    void sellWithoutHoldingIsOpening() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());
        when(positionRepository.findByAccountIdAndInstrumentId(ACCOUNT_ID, INSTRUMENT))
                .thenReturn(Optional.empty());

        OrderRiskEvaluation evaluation = evaluate("SELL", "10", "50", null, null, null, "SIGNAL");

        assertThat(evaluation.reducing()).isFalse();
        assertThat(evaluation.checks()).hasSize(12);
    }

    /** 计划上下文（stop / leverage）透传共享逻辑：保证金按给定杠杆、单笔风险按给定止损。 */
    @Test
    void stopAndLeverageContextIsHonored() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());

        OrderRiskEvaluation evaluation = evaluate("BUY", "1", "100", "90", 5, null, "SIGNAL");

        assertThat(evaluation.allowed()).isTrue();
        // margin = notional / 杠杆 = 100 / 5
        assertThat(evaluation.margin()).isEqualTo("20.0");
        // riskPct = qty × |stop − entry| / equity × 100 = 1 × 10 / 10000 × 100
        assertThat(evaluation.riskPct()).isEqualTo("0.1"); // text() 去尾零后保一位小数
    }

    /** period 上下文决定分仓层级：INTRADAY 走 SATELLITE（额度不足被拦），POSITION 走 CORE（放行）。 */
    @Test
    void periodContextDrivesAllocationLayer() {
        Account account = stubAccount("10000", layers("2300"), instruments("2300"));
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());

        OrderRiskEvaluation intraday = evaluate("BUY", "2", "100", null, 2, "INTRADAY", "SIGNAL");
        assertThat(intraday.allowed()).isFalse();
        OrderRiskEvaluation.Check cap = intraday.checks().stream()
                .filter(c -> c.code().equals("POSITION_CAP"))
                .findFirst()
                .orElseThrow();
        assertThat(cap.pass()).isFalse();
        assertThat(cap.detail()).contains("SATELLITE");

        OrderRiskEvaluation position = evaluate("BUY", "2", "100", null, 2, "POSITION", "SIGNAL");
        assertThat(position.allowed()).isTrue();
    }

    /** SIGNAL 不写快照（信号量大且会被节流重试）。 */
    @Test
    void signalSourceDoesNotWriteSnapshot() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());

        evaluate("BUY", "1", "100", null, null, null, "SIGNAL");

        verify(snapshotWriter, never()).write(any());
    }

    /** DIRECT / PLAN 照 precheck 的做法写快照，payload 带 source 字段。 */
    @Test
    void directAndPlanSourcesWriteSnapshotWithSourceField() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());

        evaluate("BUY", "1", "100", null, null, null, "DIRECT");
        evaluate("BUY", "1", "100", null, null, null, "PLAN");

        ArgumentCaptor<RiskSnapshot> captor = ArgumentCaptor.forClass(RiskSnapshot.class);
        verify(snapshotWriter, times(2)).write(captor.capture());
        List<RiskSnapshot> snapshots = captor.getAllValues();
        assertThat(snapshots.get(0).getPayload()).contains("\"source\":\"DIRECT\"");
        assertThat(snapshots.get(1).getPayload()).contains("\"source\":\"PLAN\"");
        assertThat(snapshots.get(0).getPayload()).contains("\"allowed\":true");
        assertThat(snapshots.get(0).getRiskTier()).isEqualTo("LOW");
        assertThat(snapshots.get(0).getEquity()).isEqualByComparingTo("10000");
    }

    /** 单独收紧 MAX_ORDER_NOTIONAL_MULTIPLE 时开仓被拒，blockedMessage 以「code detail; …」拼接。 */
    @Test
    void blockedOpeningProducesJoinedMessage() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        RiskLimits limits = RiskLimits.defaults().merge(new RiskLimits(Map.of(
                RiskLimits.MAX_ORDER_NOTIONAL_MULTIPLE,
                TieredLimit.of("0.05", "0.1", "0.2", "REJECT"))));
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), limits);

        OrderRiskEvaluation evaluation = evaluate("BUY", "10", "100", null, null, null, "DIRECT");

        assertThat(evaluation.allowed()).isFalse();
        assertThat(evaluation.blockedMessage()).startsWith("EXPOSURE_LIMIT ");
    }

    /** 连亏达到上限：自动调用 cooldown，CONSECUTIVE_LOSSES 拦截本单，不触发熔断。 */
    @Test
    void consecutiveLossesTriggersCooldownAndBlocksOpening() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());
        Instant now = Instant.now();
        // 两笔亏损的往返成交（FIFO）：各亏 5 / 10 → 连亏 2 笔达到 LOW 上限
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(eq(ACCOUNT_ID), eq("FILLED")))
                .thenReturn(List.of(
                        filledOrder(1, "BUY", "1", "100", now.minusSeconds(120)),
                        filledOrder(2, "SELL", "1", "95", now.minusSeconds(90)),
                        filledOrder(3, "BUY", "1", "100", now.minusSeconds(60)),
                        filledOrder(4, "SELL", "1", "90", now.minusSeconds(30))));

        OrderRiskEvaluation evaluation = evaluate("BUY", "1", "100", null, null, null, "DIRECT");

        OrderRiskEvaluation.Check streak = check(evaluation, "CONSECUTIVE_LOSSES");
        assertThat(streak.pass()).isFalse();
        assertThat(streak.detail()).contains("连亏 2 笔").contains("已触发冷静期至");
        assertThat(evaluation.allowed()).isFalse();
        ArgumentCaptor<Instant> until = ArgumentCaptor.forClass(Instant.class);
        verify(stateService).cooldown(eq(ACCOUNT_ID), until.capture(), any());
        assertThat(until.getValue()).isAfter(Instant.now());
        verify(stateService, never()).trigger(any(), any(), org.mockito.ArgumentMatchers.anyBoolean());
    }

    /** 日亏损超过上限：自动调用 trigger，DAILY_LOSS_LIMIT 拦截本单。 */
    @Test
    void dailyLossOverLimitTriggersKillSwitch() {
        Account account = stubAccount("9500", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());
        // 当日基线 10000、当前 9500 → 日亏损 5% > 低档 2%（小单计算等级 LOW，生效上限取 LOW 档）
        when(riskTracker.observe(eq(account), any(BigDecimal.class), any()))
                .thenAnswer(invocation -> new AccountRiskTracker.Observation(
                        new BigDecimal("10000"), new BigDecimal("10050"), Instant.now()));
        // mock trigger 首次触发（fresh），检测器据此发 DRAWDOWN_ALERT
        when(stateService.trigger(eq(ACCOUNT_ID), any(), eq(false)))
                .thenReturn(new RiskStateService.TriggerOutcome(RiskState.initial(ACCOUNT_ID), true));

        OrderRiskEvaluation evaluation = evaluate("BUY", "1", "100", null, null, null, "SIGNAL");

        OrderRiskEvaluation.Check daily = check(evaluation, "DAILY_LOSS_LIMIT");
        assertThat(daily.pass()).isFalse();
        assertThat(daily.detail()).contains("日亏损 5.0% 超过上限 2.0%").contains("已触发熔断");
        // 熔断动作照常触发但不再由 trigger 发事件；统一发 DRAWDOWN_ALERT
        verify(stateService).trigger(eq(ACCOUNT_ID), any(), eq(false));
        ArgumentCaptor<String> eventType = ArgumentCaptor.forClass(String.class);
        verify(alertEventService).publish(eq(USER_ID), eventType.capture(), any(), any(), any(), any(), any());
        assertThat(eventType.getValue()).isEqualTo("DRAWDOWN_ALERT");
        assertThat(evaluation.allowed()).isFalse();
    }

    private static OrderRiskEvaluation.Check check(OrderRiskEvaluation evaluation, String code) {
        return evaluation.checks().stream()
                .filter(c -> c.code().equals(code))
                .findFirst()
                .orElseThrow(() -> new AssertionError("缺少校验项 " + code));
    }

    private static Order filledOrder(long seq, String side, String qty, String price, Instant filledAt) {
        return new Order(
                UUID.randomUUID(),
                ACCOUNT_ID,
                INSTRUMENT,
                side,
                new BigDecimal(qty),
                new BigDecimal(price),
                "FILLED",
                "PAPER",
                "test-" + seq,
                filledAt.minusSeconds(10),
                filledAt);
    }
}
