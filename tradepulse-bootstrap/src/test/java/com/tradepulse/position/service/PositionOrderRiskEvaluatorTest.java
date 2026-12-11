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
            mock(com.tradepulse.position.repo.StrategyAllocationRepository.class),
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

    private OrderRiskEvaluation evaluate(
            String side,
            String qty,
            String price,
            String stop,
            Integer leverage,
            String period,
            String source,
            String positionEffect,
            String direction) {
        return evaluator.evaluate(new OrderRiskEvaluationRequest(
                ACCOUNT_ID, INSTRUMENT, side, qty, price, stop, leverage, period, source,
                null, null, null, positionEffect, direction));
    }

    private void givenHolding(String quantity) {
        when(positionRepository.findAllByAccountIdAndInstrumentId(ACCOUNT_ID, INSTRUMENT))
                .thenReturn(List.of(
                        new Position(ACCOUNT_ID, INSTRUMENT, new BigDecimal(quantity), new BigDecimal("50"), null)));
    }

    private void givenPosition(String quantity, String avgPrice, String direction) {
        Position position = new Position(ACCOUNT_ID, INSTRUMENT, new BigDecimal(quantity),
                new BigDecimal(avgPrice), null);
        position.setDirection(direction);
        when(positionRepository.findAllByAccountIdAndInstrumentId(ACCOUNT_ID, INSTRUMENT))
                .thenReturn(List.of(position));
    }

    /** 显式 CLOSE：买入平空也放行，不跑任何检查（需求 A12）。 */
    @Test
    void explicitCloseIsReducingEvenForBuyShort() {
        stubAccount("10000", Map.of(), Map.of());
        givenPosition("100", "50", "SHORT");

        OrderRiskEvaluation evaluation = evaluate(
                "BUY", "60", "50", null, null, null, "DIRECT", "CLOSE", "SHORT");

        assertThat(evaluation.allowed()).isTrue();
        assertThat(evaluation.reducing()).isTrue();
        assertThat(evaluation.checks()).isEmpty();
        verifyNoInteractions(allocationService, limitService, stateService, orderRepository, gateService);
        verifyNoInteractions(valuation, snapshotWriter, riskTracker);
    }

    /** 显式 OPEN 的卖出不因持有多头被当成减仓：空头开仓跑完整检查（需求 A12）。 */
    @Test
    void explicitOpenSellRunsChecksEvenWithLongHolding() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());
        givenPosition("100", "50", "LONG");

        OrderRiskEvaluation evaluation = evaluate(
                "SELL", "10", "50", null, null, null, "DIRECT", "OPEN", "SHORT");

        assertThat(evaluation.reducing()).isFalse();
        assertThat(evaluation.checks()).hasSize(12);
        verify(limitService).effective(USER_ID, ACCOUNT_ID);
    }

    /** 旧式请求（无开平标记）保持旧规则：卖出且数量 ≤ 多头持有量合计 → 减仓。 */
    @Test
    void legacySellStaysReducingAcrossBuckets() {
        stubAccount("10000", Map.of(), Map.of());
        // 两个桶各 100 多头：旧规则按合计 200 判断
        Position bucketA = new Position(ACCOUNT_ID, INSTRUMENT, new BigDecimal("100"), new BigDecimal("50"), null);
        Position bucketB = new Position(ACCOUNT_ID, INSTRUMENT, new BigDecimal("100"), new BigDecimal("50"), null);
        when(positionRepository.findAllByAccountIdAndInstrumentId(ACCOUNT_ID, INSTRUMENT))
                .thenReturn(List.of(bucketA, bucketB));

        OrderRiskEvaluation evaluation = evaluate("SELL", "150", "50", null, null, null, "DIRECT", null, null);

        assertThat(evaluation.reducing()).isTrue();
        assertThat(evaluation.checks()).isEmpty();
    }

    /** 旧式请求的空头持仓数量不计入多头合计：卖出超过多头数量时按开仓处理。 */
    @Test
    void legacySellIgnoresShortQuantityWhenSummingHeld() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());
        Position longRow = new Position(ACCOUNT_ID, INSTRUMENT, new BigDecimal("50"), new BigDecimal("50"), null);
        Position shortRow = new Position(ACCOUNT_ID, INSTRUMENT, new BigDecimal("500"), new BigDecimal("50"), null);
        shortRow.setDirection("SHORT");
        when(positionRepository.findAllByAccountIdAndInstrumentId(ACCOUNT_ID, INSTRUMENT))
                .thenReturn(List.of(longRow, shortRow));

        OrderRiskEvaluation evaluation = evaluate("SELL", "60", "50", null, null, null, "DIRECT", null, null);

        assertThat(evaluation.reducing()).isFalse();
        assertThat(evaluation.checks()).hasSize(12);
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
        when(positionRepository.findAllByAccountIdAndInstrumentId(ACCOUNT_ID, INSTRUMENT))
                .thenReturn(List.of());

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

    /** 单独收紧 MAX_ORDER_NOTIONAL_MULTIPLE 时开仓被拒，blockedMessage 以「中文名 detail; …」拼接。 */
    @Test
    void blockedOpeningProducesJoinedMessage() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        RiskLimits limits = RiskLimits.defaults().merge(new RiskLimits(Map.of(
                RiskLimits.MAX_ORDER_NOTIONAL_MULTIPLE,
                TieredLimit.of("0.05", "0.1", "0.2", "REJECT"))));
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), limits);

        OrderRiskEvaluation evaluation = evaluate("BUY", "10", "100", null, null, null, "DIRECT");

        assertThat(evaluation.allowed()).isFalse();
        // 需求 §16.0：被拒消息不出现英文检查码
        assertThat(evaluation.blockedMessage())
                .startsWith("单笔敞口 ")
                .doesNotContain("EXPOSURE_LIMIT")
                .doesNotContainPattern("\\b[A-Z]{2,}(_[A-Z]+)+\\b");
    }

    /**
     * blockedMessage：已知检查码映射中文名（detail 已以同名开头时不重复前缀）、
     * 未知码只输出 detail；不出现 ABC_DEF 形态的码。
     */
    @Test
    void blockedMessageMapsKnownCodesAndKeepsUnknownDetailOnly() {
        OrderRiskEvaluation evaluation = new OrderRiskEvaluation(
                false,
                false,
                "LOW",
                "10000", "6000", "3000", "30", "0.6", "1",
                List.of(
                        new OrderRiskEvaluation.Check("ORDERS_PER_DAY", false, true,
                                "今日已下单 7 笔，上限 5 笔（低风险）"),
                        new OrderRiskEvaluation.Check("EXPOSURE_LIMIT", false, true,
                                "单笔敞口 0.6 倍 > 上限 0.05 倍（低风险）"),
                        new OrderRiskEvaluation.Check("SOME_FUTURE_CODE", false, true, "未知检查的说明")),
                List.of());

        assertThat(evaluation.blockedMessage())
                .isEqualTo("每日下单次数 今日已下单 7 笔，上限 5 笔（低风险）; "
                        + "单笔敞口 0.6 倍 > 上限 0.05 倍（低风险）; 未知检查的说明")
                .doesNotContainPattern("\\b[A-Z]{2,}(_[A-Z]+)+\\b");
    }

    /** checkNameZh：覆盖主要检查码；未知码返回 null（调用方只输出 detail）。 */
    @Test
    void checkNameZhCoversProducedCodes() {
        assertThat(OrderRiskEvaluation.checkNameZh("KILL_SWITCH")).isEqualTo("熔断状态");
        assertThat(OrderRiskEvaluation.checkNameZh("COOLDOWN")).isEqualTo("冷静期");
        assertThat(OrderRiskEvaluation.checkNameZh("RISK_LIMIT_BREACH")).isEqualTo("单笔风险");
        assertThat(OrderRiskEvaluation.checkNameZh("EXPOSURE_LIMIT")).isEqualTo("单笔敞口");
        assertThat(OrderRiskEvaluation.checkNameZh("INSTRUMENT_EXPOSURE_LIMIT")).isEqualTo("标的敞口");
        assertThat(OrderRiskEvaluation.checkNameZh("TOTAL_EXPOSURE_LIMIT")).isEqualTo("总敞口");
        assertThat(OrderRiskEvaluation.checkNameZh("POSITION_CAP")).isEqualTo("分仓额度");
        assertThat(OrderRiskEvaluation.checkNameZh("ORDERS_PER_DAY")).isEqualTo("每日下单次数");
        assertThat(OrderRiskEvaluation.checkNameZh("DAILY_LOSS_LIMIT")).isEqualTo("日亏损上限");
        assertThat(OrderRiskEvaluation.checkNameZh("DRAWDOWN_LIMIT")).isEqualTo("最大回撤上限");
        assertThat(OrderRiskEvaluation.checkNameZh("CONSECUTIVE_LOSSES")).isEqualTo("连亏上限");
        assertThat(OrderRiskEvaluation.checkNameZh("LIQUIDITY_GATE")).isEqualTo("流动性闸门");
        assertThat(OrderRiskEvaluation.checkNameZh("LADDER_LIVE_GATE")).isEqualTo("策略额度闸门");
        assertThat(OrderRiskEvaluation.checkNameZh("LADDER_NOTIONAL")).isEqualTo("策略单笔名义限额");
        assertThat(OrderRiskEvaluation.checkNameZh("LADDER_ORDERS_PER_DAY")).isEqualTo("策略每日下单次数");
        assertThat(OrderRiskEvaluation.checkNameZh("LADDER_EXPOSURE")).isEqualTo("策略敞口限额");
        assertThat(OrderRiskEvaluation.checkNameZh("LADDER_DAILY_LOSS")).isEqualTo("策略日亏损限额");
        assertThat(OrderRiskEvaluation.checkNameZh("SOME_FUTURE_CODE")).isNull();
        assertThat(OrderRiskEvaluation.checkNameZh(null)).isNull();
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
