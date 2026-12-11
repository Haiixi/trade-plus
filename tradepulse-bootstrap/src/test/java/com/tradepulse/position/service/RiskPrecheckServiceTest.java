package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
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
import org.springframework.http.HttpStatus;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.support.OrderRiskEvaluation;
import com.tradepulse.paper.support.OrderRiskEvaluationRequest;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.GateEvaluator;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.domain.TieredLimit;
import com.tradepulse.position.dto.request.PrecheckRequest;
import com.tradepulse.position.dto.response.PrecheckResponse;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

/** 预检风控：等级口径、限额执行点、分层额度与令牌签发（设计 §6）。 */
class RiskPrecheckServiceTest {

    private static final long USER_ID = 1L;
    private static final long ACCOUNT_ID = 2L;
    private static final String ACCOUNT_PUBLIC_ID = "11111111-1111-1111-1111-111111111111";
    private static final String INSTRUMENT = "ETH-USDT";

    private final AccountRepository accountRepository = mock(AccountRepository.class);
    private final AccountValuationService valuation = mock(AccountValuationService.class);
    private final PositionAllocationService allocationService = mock(PositionAllocationService.class);
    private final RiskLimitService limitService = mock(RiskLimitService.class);
    private final RiskStateService stateService = mock(RiskStateService.class);
    private final OrderRepository orderRepository = mock(OrderRepository.class);
    private final com.tradepulse.paper.repo.PositionRepository positionRepository =
            mock(com.tradepulse.paper.repo.PositionRepository.class);
    private final InstrumentGateService gateService = mock(InstrumentGateService.class);
    private final RiskSnapshotWriter snapshotWriter = mock(RiskSnapshotWriter.class);
    private final AccountRiskTracker riskTracker = mock(AccountRiskTracker.class);
    private final OrderTokenStore tokenStore = new OrderTokenStore();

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
            new RiskBreachDetector(orderRepository, stateService,
                    mock(com.tradepulse.alert.service.AlertEventService.class), 240),
            // precheck 无策略上下文：阶梯校验不触发，直接用 mock
            mock(com.tradepulse.strategy.ladder.StrategyLadderCheckService.class),
            mock(com.tradepulse.strategy.ladder.StrategyLadderStateService.class));

    private final RiskPrecheckService service =
            new RiskPrecheckService(accountRepository, tokenStore, evaluator, mock(com.tradepulse.position.repo.StrategyAllocationRepository.class));

    private static PrecheckRequest request(
            String qty, String entry, String stop, Integer leverage, String riskLevel, String period) {
        return new PrecheckRequest(
                ACCOUNT_PUBLIC_ID, INSTRUMENT, "LONG", qty, entry, stop, leverage, riskLevel, period);
    }

    private Account stubAccount(
            String equity, Map<Layer, BigDecimal> usedByLayer, Map<String, BigDecimal> usedByInstrument) {
        Account account = mock(Account.class);
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(account.getUserId()).thenReturn(USER_ID);
        when(accountRepository.findByPublicIdAndUserId(UUID.fromString(ACCOUNT_PUBLIC_ID), USER_ID))
                .thenReturn(Optional.of(account));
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
        // 默认无平仓历史；权益跟踪回传「基线 = 峰值 = 当前权益」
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

    private static PrecheckResponse.CheckView check(PrecheckResponse response, String code) {
        return response.checks().stream()
                .filter(c -> c.code().equals(code))
                .findFirst()
                .orElseThrow(() -> new AssertionError("缺少校验项 " + code));
    }

    @Test
    void requestWiderThanComputedTierIsRejected() {
        // 无持仓、小单：成交后敞口 0.01x、占用 0.5% → 计算等级 LOW，请求 HIGH 更宽 → 400
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());

        assertThatThrownBy(() -> service.precheck(USER_ID, request("1", "100", null, 2, "HIGH", null)))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.VALIDATION_ERROR);
                    assertThat(ex.getHttpStatus()).isEqualTo(HttpStatus.BAD_REQUEST);
                    assertThat(ex.getMessage()).contains("不得宽于系统计算的等级 LOW");
                });
    }

    @Test
    void accountCapTightensTierAndLowLimitsApply() {
        // 已用卫星 12,000 + 本单 8,000（0.8x），权益 10,000：成交后占用 140% → 计算 HIGH，
        // 账户上限 LOW → 生效 LOW → 单笔敞口 0.8x > 低档 0.5x 被 EXPOSURE_LIMIT 拦截
        Account account = stubAccount("10000", layers("12000"), instruments("12000"));
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.LOW), RiskLimits.defaults());

        PrecheckResponse response = service.precheck(
                USER_ID, request("8", "1000", null, 2, null, null));

        assertThat(response.riskTier()).isEqualTo("LOW");
        assertThat(response.allowed()).isFalse();
        assertThat(response.orderToken()).isNull();
        assertThat(check(response, "EXPOSURE_LIMIT").pass()).isFalse();
        assertThat(check(response, "EXPOSURE_LIMIT").detail()).contains("0.5");
    }

    @Test
    void instrumentExposureLimitBlocksWhenPostTradeExposureExceedsCap() {
        // 单独收紧 MAX_INSTRUMENT_EXPOSURE（低档 0.2）：本单后标的敞口 0.35x 超限，
        // 单笔敞口与总敞口仍在限内，仅该检查拦截
        RiskLimits limits = RiskLimits.defaults().merge(new RiskLimits(Map.of(
                RiskLimits.MAX_INSTRUMENT_EXPOSURE, TieredLimit.of("0.2", "0.3", "0.4", "REJECT"))));
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), limits);

        PrecheckResponse response = service.precheck(
                USER_ID, request("3.5", "1000", null, 2, null, null));

        assertThat(response.allowed()).isFalse();
        assertThat(response.orderToken()).isNull();
        assertThat(check(response, "INSTRUMENT_EXPOSURE_LIMIT").pass()).isFalse();
        assertThat(check(response, "INSTRUMENT_EXPOSURE_LIMIT").detail()).contains("0.2");
        assertThat(check(response, "EXPOSURE_LIMIT").pass()).isTrue();
        assertThat(check(response, "TOTAL_EXPOSURE_LIMIT").pass()).isTrue();
    }

    @Test
    void totalExposureLimitBlocksWhenPostTradeTotalExceedsCap() {
        // 单独收紧 MAX_TOTAL_EXPOSURE（低档 0.2）：成交后总敞口 0.35x 超限，
        // 单笔敞口与标的敞口仍在限内，仅该检查拦截
        RiskLimits limits = RiskLimits.defaults().merge(new RiskLimits(Map.of(
                RiskLimits.MAX_TOTAL_EXPOSURE, TieredLimit.of("0.1", "0.2", "0.3", "REJECT"))));
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), limits);

        PrecheckResponse response = service.precheck(
                USER_ID, request("3.5", "1000", null, 2, null, null));

        assertThat(response.allowed()).isFalse();
        assertThat(response.orderToken()).isNull();
        assertThat(check(response, "TOTAL_EXPOSURE_LIMIT").pass()).isFalse();
        assertThat(check(response, "TOTAL_EXPOSURE_LIMIT").detail()).contains("0.1");
        assertThat(check(response, "EXPOSURE_LIMIT").pass()).isTrue();
        assertThat(check(response, "INSTRUMENT_EXPOSURE_LIMIT").pass()).isTrue();
    }

    @Test
    void satelliteLayerCapMergesIntoPositionCapDetail() {
        // 卫星层已用 2,300 + 本单 200 > 卫星额度 2,400（中风险 2x：总额度 8,000 × 30%）
        Account account = stubAccount("10000", layers("2300"), instruments("2300"));
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());

        PrecheckResponse response = service.precheck(
                USER_ID, request("2", "100", null, 2, null, "INTRADAY"));

        assertThat(response.allowed()).isFalse();
        assertThat(response.orderToken()).isNull();
        PrecheckResponse.CheckView cap = check(response, "POSITION_CAP");
        assertThat(cap.pass()).isFalse();
        assertThat(cap.detail()).contains("LAYER_CAP_EXCEEDED");
    }

    @Test
    void leverageOutOfRangeIsRejected() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());

        assertThatThrownBy(() -> service.precheck(USER_ID, request("1", "100", null, 0, null, null)))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.VALIDATION_ERROR);
                    assertThat(ex.getHttpStatus()).isEqualTo(HttpStatus.BAD_REQUEST);
                    assertThat(ex.getMessage()).contains("leverage 必须在 1–10 之间");
                });
        assertThatThrownBy(() -> service.precheck(USER_ID, request("1", "100", null, 11, null, null)))
                .isInstanceOf(ApiException.class)
                .hasMessageContaining("leverage 必须在 1–10 之间");
    }

    @Test
    void allowedPrecheckIssuesTokenBoundToRequestParams() {
        // 无持仓 + 小单 + 有止损：全部通过，签发令牌并绑定请求参数
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());

        PrecheckResponse response = service.precheck(
                USER_ID, request("1", "100", "90", 2, null, null));

        assertThat(response.allowed()).isTrue();
        assertThat(response.riskTier()).isEqualTo("LOW");
        assertThat(response.orderToken()).isNotNull();

        OrderTokenStore.Token token = tokenStore.consume(response.orderToken(), USER_ID);
        assertThat(token).isNotNull();
        assertThat(token.instrumentId()).isEqualTo(INSTRUMENT);
        assertThat(token.side()).isEqualTo("LONG");
        assertThat(token.qty()).isEqualByComparingTo("1");
        assertThat(token.entry()).isEqualByComparingTo("100");
        assertThat(token.accountId()).isEqualTo(ACCOUNT_ID);
    }

    /** 评估入口（直接下单 / 内部接口路径）复用同一检查序列，但从不签发 orderToken。 */
    @Test
    void evaluationEntryDoesNotIssueToken() {
        Account account = stubAccount("10000", Map.of(), Map.of());
        stubEnvironment(account, AllocationConfig.defaults(2, RiskTier.MEDIUM), RiskLimits.defaults());
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(Optional.of(account));
        when(positionRepository.findAllByAccountIdAndInstrumentId(ACCOUNT_ID, INSTRUMENT))
                .thenReturn(java.util.List.of());

        OrderRiskEvaluation evaluation = evaluator.evaluate(new OrderRiskEvaluationRequest(
                ACCOUNT_ID, INSTRUMENT, "BUY", "1", "100", null, null, null, "DIRECT"));

        assertThat(evaluation.allowed()).isTrue();
        assertThat(evaluation.reducing()).isFalse();
        assertThat(tokenStore.size()).isZero();
    }
}
