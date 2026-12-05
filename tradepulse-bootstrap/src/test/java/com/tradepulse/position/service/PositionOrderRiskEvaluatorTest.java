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

import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.http.HttpStatus;

import com.tradepulse.paper.domain.Account;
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

    private final OrderRiskEvaluator evaluator = new OrderRiskEvaluator(
            accountRepository,
            positionRepository,
            valuation,
            allocationService,
            limitService,
            stateService,
            orderRepository,
            gateService,
            snapshotWriter);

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
        assertThat(evaluation.checks()).hasSize(9);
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
        verifyNoInteractions(valuation, snapshotWriter);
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
        assertThat(evaluation.checks()).hasSize(9);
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
        assertThat(evaluation.checks()).hasSize(9);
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
}
