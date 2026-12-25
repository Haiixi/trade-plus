package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.execution.ExecutionBucketGate;
import com.tradepulse.execution.ExecutionBucketKeyResolver;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.service.PaperPositionService;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.dto.request.PrecheckRequest;
import com.tradepulse.position.dto.response.PlanViews;
import com.tradepulse.position.dto.response.PrecheckResponse;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.PositionTagRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import tools.jackson.databind.json.JsonMapper;

/** 计划生命周期风控：verdict 拦截、令牌参数绑定、熔断复核（设计 §6 / API §1）；A 股默认整手。 */
class PositionPlanServiceTest {

    private static final String INPUT_JSON = "{\"instrumentId\":\"ETH-USDT\",\"equity\":\"10000\","
            + "\"leverage\":2,\"side\":\"LONG\",\"stopMode\":\"ZONE\",\"entry\":\"100\",\"stop\":\"90\","
            + "\"target\":null,\"period\":\"INTRADAY\",\"riskLevel\":null}";
    private static final String COMPUTED_JSON = "{\"riskBudget\":\"100\",\"riskPct\":\"1.00\","
            + "\"stopDistance\":\"10.00000000\",\"stopPct\":\"10.00\",\"qty\":\"2.00000000\","
            + "\"notional\":\"200.00\",\"margin\":\"100.00\",\"marginUsagePct\":\"1.00\","
            + "\"exposureMultiple\":\"0.0200\",\"rr\":null,\"converged\":false}";

    private static final long USER_ID = 1L;
    private static final long ACCOUNT_ID = 2L;

    private final PositionPlanRepository planRepository = mock(PositionPlanRepository.class);
    private final AccountRepository accountRepository = mock(AccountRepository.class);
    private final PositionRepository positionRepository = mock(PositionRepository.class);
    private final PositionTagRepository positionTagRepository = mock(PositionTagRepository.class);
    private final PaperService paperService = mock(PaperService.class);
    private final PaperPositionService paperPositionService = mock(PaperPositionService.class);
    private final com.tradepulse.paper.repo.OrderRepository orderRepository =
            mock(com.tradepulse.paper.repo.OrderRepository.class);
    private final ExecutionModeService executionModeService = mock(ExecutionModeService.class);
    private final RiskPrecheckService riskPrecheckService = mock(RiskPrecheckService.class);
    private final RiskStateService riskStateService = mock(RiskStateService.class);

    private final OrderTokenStore tokenStore = new OrderTokenStore();
    private final PositionPlanReconciler planReconciler = mock(PositionPlanReconciler.class);
    private final AutoExecuteRejectionTracker rejectionTracker = new AutoExecuteRejectionTracker();
    private final ExecutionModeGuard executionModeGuard = mock(ExecutionModeGuard.class);
    private final com.tradepulse.auth.repo.UserRepository userRepository =
            mock(com.tradepulse.auth.repo.UserRepository.class);
    private final com.tradepulse.strategy.repo.SignalRepository signalRepository =
            mock(com.tradepulse.strategy.repo.SignalRepository.class);
    private final com.tradepulse.permission.service.PermissionStateService permissionStateService =
            mock(com.tradepulse.permission.service.PermissionStateService.class);
    private final com.tradepulse.permission.service.PermissionGate permissionGate =
            new com.tradepulse.permission.service.PermissionGate();
    private final com.tradepulse.marketdata.repo.InstrumentTradingFilterRepository tradingFilterRepository =
            mock(com.tradepulse.marketdata.repo.InstrumentTradingFilterRepository.class);
    private final TradePlanOpeningGuard openingGuard = mock(TradePlanOpeningGuard.class);
    private final ExecutionBucketGate bucketGate = mock(ExecutionBucketGate.class);
    private final ExecutionBucketKeyResolver bucketKeyResolver =
            mock(ExecutionBucketKeyResolver.class);
    private final PositionPlanService service = new PositionPlanService(
            planRepository,
            mock(com.tradepulse.position.repo.StrategyAllocationRepository.class),
            accountRepository,
            positionRepository,
            positionTagRepository,
            tokenStore,
            paperService,
            paperPositionService,
            orderRepository,
            JsonMapper.builder().build(),
            executionModeService,
            riskPrecheckService,
            riskStateService,
            planReconciler,
            rejectionTracker,
            executionModeGuard,
            userRepository,
            signalRepository,
            permissionStateService,
            permissionGate,
            tradingFilterRepository,
            openingGuard,
            bucketGate,
            bucketKeyResolver,
            mock(com.tradepulse.protection.service.PositionProtectionRegistrar.class));

    private static AuthUserPrincipal principal() {
        return new AuthUserPrincipal(UUID.randomUUID(), USER_ID, UserRole.USER, 0);
    }

    private static PositionPlan plan(String verdictJson) {
        return PositionPlan.draft(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "ZONE", INPUT_JSON, COMPUTED_JSON, verdictJson);
    }

    private static String verdict(boolean allowed) {
        return "{\"allowed\":" + allowed + ",\"checks\":[],\"suggestions\":[]}";
    }

    /** 与计划 JSON 参数一致的令牌。 */
    private String matchingToken() {
        return tokenStore.issue(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "LONG",
                new BigDecimal("2.00000000"), new BigDecimal("100"));
    }

    private void stubPlan(PositionPlan plan) {
        when(planRepository.findByPublicIdAndUserId(plan.getPublicId(), USER_ID))
                .thenReturn(java.util.Optional.of(plan));
    }

    /** 预置「默认桶无反向持仓」，避免 B22 反查命中其它用例的桩。 */
    private void stubNoOppositePosition() {
        when(positionRepository.findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(
                eq(ACCOUNT_ID), eq("ETH-USDT"), any())).thenReturn(List.of());
    }

    private static Account accountWithPublicId(String assetClass) {
        Account account = mock(Account.class);
        when(account.getPublicId()).thenReturn(UUID.randomUUID());
        when(account.getAssetClass()).thenReturn(assetClass);
        when(account.getId()).thenReturn(ACCOUNT_ID);
        return account;
    }

    private static com.tradepulse.paper.dto.response.OrderResponse stubbedOrderResponse() {
        return new com.tradepulse.paper.dto.response.OrderResponse(
                UUID.randomUUID(), null, null, null, null, null, null, null, null, null,
                false, null, null, null, null, null, null, null, null,
                null, null, null, null, null);
    }

    private static String reverseSideInput(String side, int leverage) {
        return INPUT_JSON.replace("\"side\":\"LONG\"", "\"side\":\"" + side + "\"")
                .replace("\"leverage\":2", "\"leverage\":" + leverage);
    }

    /** 需求 A12：空头计划开空 = SELL + SHORT + OPEN，杠杆取计划值。 */
    @Test
    void executeShortPlanCreatesSellShortOpenWithPlanLeverage() {
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "ZONE", reverseSideInput("SHORT", 3),
                COMPUTED_JSON, verdict(true));
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        stubNoOppositePosition();
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        Account account = accountWithPublicId("CRYPTO");
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(paperService.createOrder(
                        any(), any(), any(), any(), any(), any(), anyBoolean(), any(), any()))
                .thenReturn(stubbedOrderResponse());

        String token = tokenStore.issue(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "SHORT",
                new BigDecimal("2.00000000"), new BigDecimal("100"));
        service.execute(principal(), plan.getPublicId().toString(), token);

        ArgumentCaptor<com.tradepulse.paper.dto.request.CreateOrderRequest> request =
                ArgumentCaptor.forClass(com.tradepulse.paper.dto.request.CreateOrderRequest.class);
        verify(paperService).createOrder(
                any(), request.capture(), any(), any(), any(), any(), anyBoolean(), any(), any());
        assertThat(request.getValue().side()).isEqualTo("SELL");
        assertThat(request.getValue().direction()).isEqualTo("SHORT");
        assertThat(request.getValue().positionEffect()).isEqualTo("OPEN");
        assertThat(request.getValue().leverage()).isEqualTo(3);
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
    }

    /** 需求 A12：A 股账户强制 1 倍杠杆（计划输入是 2）。 */
    @Test
    void executeCnStockPlanForcesLeverageOne() {
        PositionPlan plan = plan(verdict(true));
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        stubNoOppositePosition();
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        Account account = accountWithPublicId("CN_STOCK");
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(paperService.createOrder(
                        any(), any(), any(), any(), any(), any(), anyBoolean(), any(), any()))
                .thenReturn(stubbedOrderResponse());

        service.execute(principal(), plan.getPublicId().toString(), matchingToken());

        ArgumentCaptor<com.tradepulse.paper.dto.request.CreateOrderRequest> request =
                ArgumentCaptor.forClass(com.tradepulse.paper.dto.request.CreateOrderRequest.class);
        verify(paperService).createOrder(
                any(), request.capture(), any(), any(), any(), any(), anyBoolean(), any(), any());
        assertThat(request.getValue().leverage()).isEqualTo(1);
        assertThat(request.getValue().direction()).isEqualTo("LONG");
        assertThat(request.getValue().positionEffect()).isEqualTo("OPEN");
    }

    /** B22：同桶已有反向持仓时只平不开——平仓数量取小、executionNote 文案、计划仍 EXECUTED。 */
    @Test
    void executeReverseSignalClosesOnlyAndStillExecutes() {
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "ZONE", reverseSideInput("SHORT", 2),
                COMPUTED_JSON, verdict(true));
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        // 默认桶已有 1 个多头（多头持仓数量 1 < 计划数量 2 → 平仓取 1）
        Position longRow = new Position(
                ACCOUNT_ID, "ETH-USDT", new BigDecimal("1"), new BigDecimal("100"), null);
        longRow.setDirection("LONG");
        longRow.setLeverage(4);
        when(positionRepository.findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(
                eq(ACCOUNT_ID), eq("ETH-USDT"), eq("LONG"))).thenReturn(List.of(longRow));
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        Account account = accountWithPublicId("CRYPTO");
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(paperPositionService.closePositionShare(any(), any(), any(), eq(new BigDecimal("1"))))
                .thenReturn(stubbedOrderResponse());

        String token = tokenStore.issue(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "SHORT",
                new BigDecimal("2.00000000"), new BigDecimal("100"));
        service.execute(principal(), plan.getPublicId().toString(), token);

        verify(paperPositionService).closePositionShare(
                any(), any(), eq(longRow), eq(new BigDecimal("1")));
        // 只平仓走平仓链路（不开新仓），计划仍置 EXECUTED 并写说明
        org.mockito.Mockito.verify(paperService, org.mockito.Mockito.never())
                .createOrder(any(), any(), any(), any(), any(), any(), anyBoolean(), any(), any());
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        assertThat(plan.getExecutionNote()).contains("反向信号").contains("仅平仓 1").contains("不开新仓");
    }

    /** B22：熔断状态下只平仓仍可执行（熔断只拦开仓）。 */
    @Test
    void executeReverseSignalStillWorksWhenKilled() {
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "ZONE", reverseSideInput("SHORT", 2),
                COMPUTED_JSON, verdict(true));
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        Position longRow = new Position(
                ACCOUNT_ID, "ETH-USDT", new BigDecimal("5"), new BigDecimal("100"), null);
        longRow.setDirection("LONG");
        when(positionRepository.findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(
                eq(ACCOUNT_ID), eq("ETH-USDT"), eq("LONG"))).thenReturn(List.of(longRow));
        RiskState killed = RiskState.initial(ACCOUNT_ID);
        killed.setKillTriggeredAt(Instant.now());
        killed.setKillReason("手动熔断");
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(killed);
        Account account = accountWithPublicId("CRYPTO");
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(paperPositionService.closePositionShare(any(), any(), any(), any()))
                .thenReturn(stubbedOrderResponse());

        String token = tokenStore.issue(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "SHORT",
                new BigDecimal("2.00000000"), new BigDecimal("100"));
        service.execute(principal(), plan.getPublicId().toString(), token);

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        verify(paperPositionService).closePositionShare(any(), any(), any(), any());
    }

    /** B22：已有同桶同方向待成交平仓单时复用，不再重复下单。 */
    @Test
    void executeReverseSignalReusesPendingCloseOrder() {
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "ZONE", reverseSideInput("SHORT", 2),
                COMPUTED_JSON, verdict(true));
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        Position longRow = new Position(
                ACCOUNT_ID, "ETH-USDT", new BigDecimal("5"), new BigDecimal("100"), null);
        longRow.setDirection("LONG");
        when(positionRepository.findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(
                eq(ACCOUNT_ID), eq("ETH-USDT"), eq("LONG"))).thenReturn(List.of(longRow));
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        Account account = accountWithPublicId("CRYPTO");
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));

        // 信号链路预平的待成交平仓单：同账户、同标的、方向 LONG、默认桶、开平 CLOSE
        com.tradepulse.paper.domain.Order pending = new com.tradepulse.paper.domain.Order(
                UUID.randomUUID(), ACCOUNT_ID, "ETH-USDT", "SELL",
                new BigDecimal("1"), new BigDecimal("100"), "NEW", "PAPER",
                "signal-close-1", Instant.now(), Instant.now());
        pending.setDirection("LONG");
        pending.setPositionEffect("CLOSE");
        pending.setLeverage(4);
        when(orderRepository.findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                ACCOUNT_ID, "ETH-USDT", "LONG", "NEW"))
                .thenReturn(List.of(pending));
        when(paperService.orderResponseOf(any(), any())).thenReturn(stubbedOrderResponse());

        String token = tokenStore.issue(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "SHORT",
                new BigDecimal("2.00000000"), new BigDecimal("100"));
        service.execute(principal(), plan.getPublicId().toString(), token);

        verify(paperService).orderResponseOf(any(), any());
        org.mockito.Mockito.verify(paperPositionService, org.mockito.Mockito.never())
                .closePositionShare(any(), any(), any(), any());
        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        assertThat(plan.getExecutionNote()).contains("反向信号").contains("仅平仓 2").contains("不开新仓");
        assertThat(plan.getOrderPublicId()).isNotNull();
    }

    /** 旧订单开平为空但 side = SELL 也算平仓单（复用口径）。 */
    @Test
    void executeReverseSignalTreatsLegacySellAsClosingOrder() {
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "ZONE", reverseSideInput("SHORT", 2),
                COMPUTED_JSON, verdict(true));
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        Position longRow = new Position(
                ACCOUNT_ID, "ETH-USDT", new BigDecimal("5"), new BigDecimal("100"), null);
        longRow.setDirection("LONG");
        when(positionRepository.findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(
                eq(ACCOUNT_ID), eq("ETH-USDT"), eq("LONG"))).thenReturn(List.of(longRow));
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        Account account = accountWithPublicId("CRYPTO");
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        com.tradepulse.paper.domain.Order legacy = new com.tradepulse.paper.domain.Order(
                UUID.randomUUID(), ACCOUNT_ID, "ETH-USDT", "SELL",
                new BigDecimal("1"), new BigDecimal("100"), "NEW", "PAPER",
                "legacy-close-1", Instant.now(), Instant.now());
        when(orderRepository.findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                ACCOUNT_ID, "ETH-USDT", "LONG", "NEW"))
                .thenReturn(List.of(legacy));
        when(paperService.orderResponseOf(any(), any())).thenReturn(stubbedOrderResponse());

        String token = tokenStore.issue(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "SHORT",
                new BigDecimal("2.00000000"), new BigDecimal("100"));
        service.execute(principal(), plan.getPublicId().toString(), token);

        verify(paperService).orderResponseOf(any(), any());
        org.mockito.Mockito.verify(paperPositionService, org.mockito.Mockito.never())
                .closePositionShare(any(), any(), any(), any());
    }

    /** 自动执行遇到反向持仓：不做预检、熔断下也直接走只平仓分支并记审计。 */
    @Test
    void autoExecuteReverseSignalSkipsPrecheckAndAuditsReverseClose() {
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "ZONE", reverseSideInput("SHORT", 2),
                COMPUTED_JSON, verdict(true));
        stubPlan(plan);
        ExecutionMode auto = ExecutionMode.of(ACCOUNT_ID, null, "ETH-USDT");
        auto.setMode("AUTO");
        when(executionModeService.resolve(ACCOUNT_ID, null, "ETH-USDT")).thenReturn(auto);
        Position longRow = new Position(
                ACCOUNT_ID, "ETH-USDT", new BigDecimal("1"), new BigDecimal("100"), null);
        longRow.setDirection("LONG");
        when(positionRepository.findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(
                eq(ACCOUNT_ID), eq("ETH-USDT"), eq("LONG"))).thenReturn(List.of(longRow));
        RiskState killed = RiskState.initial(ACCOUNT_ID);
        killed.setKillTriggeredAt(Instant.now());
        killed.setKillReason("手动熔断");
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(killed);
        Account account = accountWithPublicId("CRYPTO");
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(paperPositionService.closePositionShare(any(), any(), any(), any()))
                .thenReturn(stubbedOrderResponse());

        service.autoExecute(principal(), plan.getPublicId().toString());

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.EXECUTED.name());
        // 草稿先转已批准，再按只平仓分支执行
        assertThat(plan.getApprovedBy()).isEqualTo(USER_ID);
        org.mockito.Mockito.verify(riskPrecheckService, org.mockito.Mockito.never())
                .precheck(any(), any());
        verify(executionModeService).auditAutoExecute(
                eq(ACCOUNT_ID), any(), org.mockito.ArgumentMatchers.contains("reverseCloseOnly=true"));
    }

    /** 同方向已有持仓时正常加仓（反向持仓为空 → 走开仓路径）。 */
    @Test
    void executeSameDirectionHoldingOpensNormally() {
        PositionPlan plan = plan(verdict(true));
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        stubNoOppositePosition();
        // 同方向多头已持仓（反向为 SHORT，空）
        Position longRow = new Position(
                ACCOUNT_ID, "ETH-USDT", new BigDecimal("1"), new BigDecimal("100"), null);
        longRow.setDirection("LONG");
        when(positionRepository.findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(
                eq(ACCOUNT_ID), eq("ETH-USDT"), eq("SHORT"))).thenReturn(List.of());
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        Account account = accountWithPublicId("CRYPTO");
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(paperService.createOrder(
                        any(), any(), any(), any(), any(), any(), anyBoolean(), any(), any()))
                .thenReturn(stubbedOrderResponse());

        service.execute(principal(), plan.getPublicId().toString(), matchingToken());

        ArgumentCaptor<com.tradepulse.paper.dto.request.CreateOrderRequest> request =
                ArgumentCaptor.forClass(com.tradepulse.paper.dto.request.CreateOrderRequest.class);
        verify(paperService).createOrder(
                any(), request.capture(), any(), any(), any(), any(), anyBoolean(), any(), any());
        assertThat(request.getValue().direction()).isEqualTo("LONG");
        assertThat(request.getValue().positionEffect()).isEqualTo("OPEN");
        assertThat(request.getValue().side()).isEqualTo("BUY");
    }

    /** V66 D3：同桶 A 份额 2、B 份额 5，计划数量 10 → 只平 A 的 2，订单落库即带 A 的桶与交易归属。 */
    @Test
    void executeReverseSignalClosesOnlyOwnShareNotOtherTrade() {
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "ZONE", reverseSideInput("SHORT", 2),
                COMPUTED_JSON, verdict(true));
        plan.setTradeTaskId(11L);
        plan.setAllocationId(7L);
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        Position own = new Position(
                ACCOUNT_ID, "ETH-USDT", new BigDecimal("2"), new BigDecimal("100"), null);
        own.setId(101L);
        own.setDirection("LONG");
        own.setAllocationId(7L);
        own.setTradeTaskId(11L);
        Position other = new Position(
                ACCOUNT_ID, "ETH-USDT", new BigDecimal("5"), new BigDecimal("100"), null);
        other.setId(102L);
        other.setDirection("LONG");
        other.setAllocationId(7L);
        other.setTradeTaskId(12L);
        when(positionRepository.findAllByAccountIdAndInstrumentIdAndAllocationIdAndDirection(
                ACCOUNT_ID, "ETH-USDT", 7L, "LONG")).thenReturn(List.of(other, own));
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        Account account = accountWithPublicId("CRYPTO");
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(paperPositionService.closePositionShare(any(), any(), eq(own), eq(new BigDecimal("2"))))
                .thenReturn(stubbedOrderResponse());

        String token = tokenStore.issue(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "SHORT",
                new BigDecimal("2.00000000"), new BigDecimal("100"));
        service.execute(principal(), plan.getPublicId().toString(), token);

        verify(paperPositionService).closePositionShare(any(), any(), eq(own), eq(new BigDecimal("2")));
        org.mockito.Mockito.verify(paperPositionService, org.mockito.Mockito.never())
                .closePositionShare(any(), any(), eq(other), any());
        assertThat(plan.getExecutionNote()).contains("仅平仓 2");
    }

    /** V66 D3：本交易没有反向份额而别交易有 → 不走只平仓分支，按开仓路径下单并带交易归属。 */
    @Test
    void executeReverseSignalWithoutOwnShareOpensInsteadOfClosingOtherTrade() {
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "ZONE", reverseSideInput("SHORT", 2),
                COMPUTED_JSON, verdict(true));
        plan.setTradeTaskId(11L);
        plan.setAllocationId(7L);
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        Position other = new Position(
                ACCOUNT_ID, "ETH-USDT", new BigDecimal("5"), new BigDecimal("100"), null);
        other.setId(102L);
        other.setDirection("LONG");
        other.setAllocationId(7L);
        other.setTradeTaskId(12L);
        when(positionRepository.findAllByAccountIdAndInstrumentIdAndAllocationIdAndDirection(
                ACCOUNT_ID, "ETH-USDT", 7L, "LONG")).thenReturn(List.of(other));
        when(bucketKeyResolver.findAllocationOwner(7L)).thenReturn(java.util.Optional.of(
                new ExecutionBucketKeyResolver.AllocationOwner(7L, ACCOUNT_ID, 9L)));
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        Account account = accountWithPublicId("CRYPTO");
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(paperService.createOrder(
                        any(), any(), any(), any(), any(), any(), anyBoolean(), any(), any()))
                .thenReturn(stubbedOrderResponse());

        String token = tokenStore.issue(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "SHORT",
                new BigDecimal("2.00000000"), new BigDecimal("100"));
        service.execute(principal(), plan.getPublicId().toString(), token);

        verify(paperService).createOrder(
                any(),
                org.mockito.ArgumentMatchers.argThat(req ->
                        "OPEN".equals(req.positionEffect()) && "SELL".equals(req.side())),
                any(), any(), any(), any(), anyBoolean(), eq(7L), eq(11L));
        org.mockito.Mockito.verify(paperPositionService, org.mockito.Mockito.never())
                .closePositionShare(any(), any(), any(), any());
    }

    /** V66 D3：别交易的待成交平仓单不挡本交易只平仓；不重复下单。 */
    @Test
    void executeReverseSignalIgnoresOtherTradePendingCloseOrder() {
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "ZONE", reverseSideInput("SHORT", 2),
                COMPUTED_JSON, verdict(true));
        plan.setTradeTaskId(11L);
        plan.setAllocationId(7L);
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        Position own = new Position(
                ACCOUNT_ID, "ETH-USDT", new BigDecimal("5"), new BigDecimal("100"), null);
        own.setId(101L);
        own.setDirection("LONG");
        own.setAllocationId(7L);
        own.setTradeTaskId(11L);
        when(positionRepository.findAllByAccountIdAndInstrumentIdAndAllocationIdAndDirection(
                ACCOUNT_ID, "ETH-USDT", 7L, "LONG")).thenReturn(List.of(own));
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        Account account = accountWithPublicId("CRYPTO");
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(paperPositionService.closePositionShare(any(), any(), any(), any()))
                .thenReturn(stubbedOrderResponse());
        com.tradepulse.paper.domain.Order otherPending = new com.tradepulse.paper.domain.Order(
                UUID.randomUUID(), ACCOUNT_ID, "ETH-USDT", "SELL",
                new BigDecimal("5"), new BigDecimal("100"), "NEW", "PAPER",
                "other-trade-close-1", Instant.now(), Instant.now());
        otherPending.setDirection("LONG");
        otherPending.setPositionEffect("CLOSE");
        otherPending.setAllocationId(7L);
        otherPending.setTradeTaskId(12L);
        when(orderRepository.findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                ACCOUNT_ID, "ETH-USDT", "LONG", "NEW"))
                .thenReturn(List.of(otherPending));

        String token = tokenStore.issue(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "SHORT",
                new BigDecimal("2.00000000"), new BigDecimal("100"));
        service.execute(principal(), plan.getPublicId().toString(), token);

        verify(paperPositionService).closePositionShare(any(), any(), eq(own),
                org.mockito.ArgumentMatchers.argThat(q -> q != null && q.compareTo(new BigDecimal("2")) == 0));
        verify(paperService, org.mockito.Mockito.never()).orderResponseOf(any(), any());
    }

    /** V66 D3：本交易自己的同桶待成交平仓单仍复用，不重复下单。 */
    @Test
    void executeReverseSignalReusesOwnPendingCloseOrderWithTradeTask() {
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "ZONE", reverseSideInput("SHORT", 2),
                COMPUTED_JSON, verdict(true));
        plan.setTradeTaskId(11L);
        plan.setAllocationId(7L);
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        Position own = new Position(
                ACCOUNT_ID, "ETH-USDT", new BigDecimal("5"), new BigDecimal("100"), null);
        own.setId(101L);
        own.setDirection("LONG");
        own.setAllocationId(7L);
        own.setTradeTaskId(11L);
        when(positionRepository.findAllByAccountIdAndInstrumentIdAndAllocationIdAndDirection(
                ACCOUNT_ID, "ETH-USDT", 7L, "LONG")).thenReturn(List.of(own));
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        Account account = accountWithPublicId("CRYPTO");
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        com.tradepulse.paper.domain.Order ownPending = new com.tradepulse.paper.domain.Order(
                UUID.randomUUID(), ACCOUNT_ID, "ETH-USDT", "SELL",
                new BigDecimal("5"), new BigDecimal("100"), "NEW", "PAPER",
                "own-trade-close-1", Instant.now(), Instant.now());
        ownPending.setDirection("LONG");
        ownPending.setPositionEffect("CLOSE");
        ownPending.setAllocationId(7L);
        ownPending.setTradeTaskId(11L);
        when(orderRepository.findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                ACCOUNT_ID, "ETH-USDT", "LONG", "NEW"))
                .thenReturn(List.of(ownPending));
        when(paperService.orderResponseOf(any(), any())).thenReturn(stubbedOrderResponse());

        String token = tokenStore.issue(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "SHORT",
                new BigDecimal("2.00000000"), new BigDecimal("100"));
        service.execute(principal(), plan.getPublicId().toString(), token);

        verify(paperService).orderResponseOf(any(), any());
        verify(paperPositionService, org.mockito.Mockito.never())
                .closePositionShare(any(), any(), any(), any());
    }

    @Test
    void approveRejectsBlockedVerdict() {
        PositionPlan plan = plan(verdict(false));
        stubPlan(plan);

        assertThatThrownBy(() -> service.approve(USER_ID, plan.getPublicId().toString()))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.CONFLICT);
                    assertThat(ex.getMessage()).contains("计划存在拦截项，不能审批");
                });
    }

    /** approve 记录审批人与审批时间，并按默认 TTL（24 小时）写入过期时间。 */
    @Test
    void approveRecordsApproverAndExpiry() {
        PositionPlan plan = plan(verdict(true));
        stubPlan(plan);
        when(planRepository.save(any(PositionPlan.class))).thenAnswer(inv -> inv.getArgument(0));

        Instant before = Instant.now();
        PlanViews.Plan view = service.approve(USER_ID, plan.getPublicId().toString());
        Instant after = Instant.now();

        assertThat(plan.getStatus()).isEqualTo(PositionPlan.Status.APPROVED.name());
        assertThat(plan.getApprovedBy()).isEqualTo(USER_ID);
        assertThat(plan.getApprovedAt()).isBetween(before, after);
        assertThat(plan.getExpiresAt()).isBetween(before.plusSeconds(24 * 3600 - 5), after.plusSeconds(24 * 3600 + 5));
        assertThat(view.approvedBy()).isEqualTo(USER_ID);
        assertThat(view.expiresAt()).isNotNull();
    }

    @Test
    void executeRejectsTokenParamMismatch() {
        PositionPlan plan = plan(verdict(true));
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        // 用极小数量通过的预检令牌：数量与计划不一致必须拒绝
        String token = tokenStore.issue(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "LONG",
                new BigDecimal("0.0001"), new BigDecimal("100"));

        assertThatThrownBy(() -> service.execute(principal(), plan.getPublicId().toString(), token))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.ORDER_TOKEN_INVALID);
                    assertThat(ex.getMessage()).contains("令牌与计划订单参数不匹配");
                });
    }

    /** 审批有效期已过的计划不能执行：置为 EXPIRED（独立事务）并返回 409。 */
    @Test
    void executeRejectsExpiredPlanAndMarksExpired() {
        PositionPlan plan = plan(verdict(true));
        plan.moveTo(PositionPlan.Status.APPROVED);
        plan.setApprovedAt(Instant.now().minusSeconds(25 * 3600));
        plan.setExpiresAt(Instant.now().minusSeconds(3600));
        stubPlan(plan);

        assertThatThrownBy(
                () -> service.execute(principal(), plan.getPublicId().toString(), matchingToken()))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.CONFLICT);
                    assertThat(ex.getHttpStatus())
                            .isEqualTo(org.springframework.http.HttpStatus.CONFLICT);
                    assertThat(ex.getMessage()).contains("计划已过期").contains("24");
                });
        verify(planReconciler).expireImmediately(plan.getId());
    }

    @Test
    void executeRejectsWhenKilled() {
        PositionPlan plan = plan(verdict(true));
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        RiskState killed = RiskState.initial(ACCOUNT_ID);
        killed.setKillTriggeredAt(Instant.now());
        killed.setKillReason("手动熔断");
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(killed);

        assertThatThrownBy(
                () -> service.execute(principal(), plan.getPublicId().toString(), matchingToken()))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.RISK_LIMIT_BREACH);
                    assertThat(ex.getHttpStatus()).isEqualTo(org.springframework.http.HttpStatus.UNPROCESSABLE_ENTITY);
                    assertThat(ex.getMessage()).contains("熔断");
                });
    }

    @Test
    void executeRejectsBlockedVerdict() {
        PositionPlan plan = plan(verdict(false));
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));

        assertThatThrownBy(
                () -> service.execute(principal(), plan.getPublicId().toString(), matchingToken()))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.RISK_LIMIT_BREACH);
                    assertThat(ex.getMessage()).contains("计划存在拦截项，不能执行");
                });
    }

    @Test
    void executeAcceptsMatchingTokenNumbersWithDifferentScale() {
        PositionPlan plan = plan(verdict(true));
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        AuthUserPrincipal principal = principal();
        // 令牌里数量写 2（无小数位）、入场价 100.00，计划里是 2.00000000 / 100：按数值比较视为一致
        String token = tokenStore.issue(
                USER_ID, ACCOUNT_ID, "ETH-USDT", "LONG",
                new BigDecimal("2"), new BigDecimal("100.00"));
        Account account = mock(Account.class);
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(account.getPublicId()).thenReturn(UUID.randomUUID());
        // 下单处抛 IllegalStateException 标记「复核全部通过」边界；若被风控拒绝会是 ApiException
        when(paperService.createOrder(
                        eq(principal),
                        any(com.tradepulse.paper.dto.request.CreateOrderRequest.class),
                        any(),
                        any(),
                        any(),
                        any(), // planStrategyId（V43）：手动计划为 null
                        anyBoolean(), any(), any()))
                .thenThrow(new IllegalStateException("reached-order"));

        assertThatThrownBy(() -> service.execute(principal, plan.getPublicId().toString(), token))
                .isInstanceOf(IllegalStateException.class)
                .hasMessage("reached-order");
    }

    @Test
    void autoExecuteRejectsBlockedVerdict() {
        PositionPlan plan = plan(verdict(false));
        stubPlan(plan);

        assertThatThrownBy(() -> service.autoExecute(principal(), plan.getPublicId().toString()))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.RISK_LIMIT_BREACH);
                    assertThat(ex.getMessage()).contains("计划存在拦截项，不能执行");
                });
    }

    @Test
    void autoExecutePrecheckUsesPlanPeriodAndNoRiskLevel() {
        PositionPlan plan = plan(verdict(true));
        stubPlan(plan);
        ExecutionMode auto = ExecutionMode.of(ACCOUNT_ID, null, "ETH-USDT");
        auto.setMode("AUTO");
        when(executionModeService.resolve(ACCOUNT_ID, null, "ETH-USDT")).thenReturn(auto);
        Account account = mock(Account.class);
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(account.getPublicId()).thenReturn(UUID.randomUUID());
        when(riskPrecheckService.precheck(eq(USER_ID), any(PrecheckRequest.class)))
                .thenReturn(new PrecheckResponse(
                        false, null, "MEDIUM", "10000", "200", "100", "1", "0.02", null,
                        List.of(), List.of()));

        assertThatThrownBy(() -> service.autoExecute(principal(), plan.getPublicId().toString()))
                .isInstanceOf(ApiException.class);

        ArgumentCaptor<PrecheckRequest> captor = ArgumentCaptor.forClass(PrecheckRequest.class);
        verify(riskPrecheckService).precheck(eq(USER_ID), captor.capture());
        PrecheckRequest sent = captor.getValue();
        assertThat(sent.period()).isEqualTo("INTRADAY");
        assertThat(sent.riskLevel()).isNull();
        assertThat(sent.side()).isEqualTo("LONG");
        assertThat(sent.qty()).isEqualTo("2.00000000");
        assertThat(sent.entry()).isEqualTo("100");
        assertThat(sent.leverage()).isEqualTo(2);
    }

    /** execute 调 createOrder 时带上计划的 stop / leverage / period（source = PLAN，避免被缺省口径误拒）。 */
    @Test
    void executePassesPlanContextToCreateOrder() {
        PositionPlan plan = plan(verdict(true));
        plan.moveTo(PositionPlan.Status.APPROVED);
        stubPlan(plan);
        when(riskStateService.stateOf(ACCOUNT_ID)).thenReturn(RiskState.initial(ACCOUNT_ID));
        AuthUserPrincipal principal = principal();
        String token = matchingToken();
        Account account = mock(Account.class);
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(account.getPublicId()).thenReturn(UUID.randomUUID());
        when(paperService.createOrder(
                        eq(principal),
                        any(com.tradepulse.paper.dto.request.CreateOrderRequest.class),
                        any(),
                        any(),
                        any(),
                        any(), // planStrategyId（V43）
                        anyBoolean(), any(), any()))
                .thenReturn(new com.tradepulse.paper.dto.response.OrderResponse(
                        UUID.randomUUID(), null, null, null, null, null, null, null, null, null,
                        false, null, null, null, null, null, null, null, null,
                        null, null, null, null, null));

        service.execute(principal, plan.getPublicId().toString(), token);

        ArgumentCaptor<BigDecimal> stopCaptor = ArgumentCaptor.forClass(BigDecimal.class);
        ArgumentCaptor<Integer> leverageCaptor = ArgumentCaptor.forClass(Integer.class);
        ArgumentCaptor<String> periodCaptor = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<Long> strategyIdCaptor = ArgumentCaptor.forClass(Long.class);
        ArgumentCaptor<Boolean> autoExecutedCaptor = ArgumentCaptor.forClass(Boolean.class);
        verify(paperService).createOrder(
                eq(principal),
                any(com.tradepulse.paper.dto.request.CreateOrderRequest.class),
                stopCaptor.capture(),
                leverageCaptor.capture(),
                periodCaptor.capture(),
                strategyIdCaptor.capture(),
                autoExecutedCaptor.capture(),
                any(),
                any());
        assertThat(stopCaptor.getValue()).isEqualByComparingTo("90");
        assertThat(leverageCaptor.getValue()).isEqualTo(2);
        assertThat(periodCaptor.getValue()).isEqualTo("INTRADAY");
        // 手动计划的 strategyId 为 NULL：订单不带策略归因，与直下单口径一致
        assertThat(strategyIdCaptor.getValue()).isNull();
        // 人工确认执行不带自动执行标记（需求 §6.1 第 4 条）
        assertThat(autoExecutedCaptor.getValue()).isFalse();
    }

    /** 自动执行预检被拒：拒绝消息用检查中文名，不输出英文检查码（需求 §16.0）。 */
    @Test
    void autoExecutePrecheckRejectionUsesChineseCheckNames() {
        PositionPlan plan = plan(verdict(true));
        stubPlan(plan);
        ExecutionMode auto = ExecutionMode.of(ACCOUNT_ID, null, "ETH-USDT");
        auto.setMode("AUTO");
        when(executionModeService.resolve(ACCOUNT_ID, null, "ETH-USDT")).thenReturn(auto);
        Account account = mock(Account.class);
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(java.util.Optional.of(account));
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(account.getPublicId()).thenReturn(UUID.randomUUID());
        when(riskPrecheckService.precheck(eq(USER_ID), any(PrecheckRequest.class)))
                .thenReturn(new PrecheckResponse(
                        false, null, "MEDIUM", "10000", "200", "100", "1", "0.02", null,
                        List.of(new PrecheckResponse.CheckView("ORDERS_PER_DAY", false, true,
                                "今日已下单 7 笔，上限 5 笔（低风险）")),
                        List.of()));

        assertThatThrownBy(() -> service.autoExecute(principal(), plan.getPublicId().toString()))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.RISK_LIMIT_BREACH);
                    assertThat(ex.getMessage())
                            .contains("每日下单次数")
                            .doesNotContain("ORDERS_PER_DAY");
                });
    }

    // —— A 股默认整手与最小下单量（需求 §16.5） ——

    /** 计算请求：equity 10000 / INTRADAY（单笔风险预算 2% = 200）。 */
    private static com.tradepulse.position.dto.request.CalculatePositionPlanRequest calcRequest(
            String accountPublicId, String entry, String stop, String minQty, String qtyStep) {
        return new com.tradepulse.position.dto.request.CalculatePositionPlanRequest(
                accountPublicId, "CN:SPOT:000001.SZ", "10000", 2, "LONG", "PRICE",
                entry, stop, null, null, null, null, null, null, "INTRADAY", "MEDIUM",
                null, minQty, qtyStep, null, null, null);
    }

    private UUID stubAccount(String assetClass) {
        UUID accountPid = UUID.randomUUID();
        Account account = mock(Account.class);
        when(account.getAssetClass()).thenReturn(assetClass);
        when(accountRepository.findByPublicId(accountPid)).thenReturn(java.util.Optional.of(account));
        return accountPid;
    }

    /** A 股账户 + 风险预算算出 20 股（不足一手）→ 按 100 股整手向下取整为 0 → MIN_QTY 不通过。 */
    @Test
    void calculateAppliesCnStockLotDefaultsAndBlocksUnderLot() {        UUID accountPid = stubAccount("CN_STOCK");

        var response = service.calculate(calcRequest(accountPid.toString(), "100", "90", null, null));

        assertThat(response.verdict().allowed()).isFalse();
        assertThat(response.verdict().checks())
                .anyMatch(c -> "MIN_QTY".equals(c.code()) && !c.pass() && c.blocking());
        // 理论仓位 20 股不足一手：整手取整后为 0，由 MIN_QTY 拦下（与需求 §16.5 的 67.62 股例子同口径）
        assertThat(new BigDecimal(response.computed().theoreticalQty())).isEqualByComparingTo("20");
        assertThat(new BigDecimal(response.computed().qty())).isEqualByComparingTo("0");
        // 说明句解释 0 是怎么来的（需求 §16.3：每个数字可解释）；句子里的数量用 qtyText 显示
        assertThat(response.verdict().checks())
                .filteredOn(c -> "MIN_QTY".equals(c.code()))
                .first()
                .extracting(com.tradepulse.position.dto.response.PositionPlanCalculationResponse.CheckView::detail)
                .asString()
                .contains("算出来的数量 20").contains("取整后 0").contains("最小下单量 100");
    }

    /** A 股账户算出 166.67 股 → 按 100 股整手取整到 100，MIN_QTY 通过。 */
    @Test
    void calculateRoundsCnStockQtyDownToLot() {
        UUID accountPid = stubAccount("CN_STOCK");

        var response = service.calculate(calcRequest(accountPid.toString(), "10", "8.8", null, null));

        assertThat(new BigDecimal(response.computed().qty())).isEqualByComparingTo("100");
        assertThat(response.verdict().allowed()).isTrue();
    }

    /** 显式传 qtyStep=1：以请求为准，不被 A 股默认整手覆盖；minQty 未传 → 不检查最小下单量。 */
    @Test
    void calculateKeepsExplicitQtyStepOnCnStock() {
        UUID accountPid = stubAccount("CN_STOCK");

        var response = service.calculate(calcRequest(accountPid.toString(), "10", "8.8", null, "1"));

        assertThat(new BigDecimal(response.computed().qty())).isEqualByComparingTo("166");
        assertThat(response.verdict().checks()).noneMatch(c -> "MIN_QTY".equals(c.code()));
    }

    /** 非 A 股账户不套默认值：数量保持碎股，也不触发 MIN_QTY。 */
    @Test
    void calculateLeavesNonCnStockAccountUntouched() {
        UUID accountPid = stubAccount("CRYPTO");

        var response = service.calculate(calcRequest(accountPid.toString(), "10", "8.8", null, null));

        assertThat(new BigDecimal(response.computed().qty())).isEqualByComparingTo("166.66666666");
        assertThat(response.verdict().checks()).noneMatch(c -> "MIN_QTY".equals(c.code()));
    }

    /** 账户查不到（accountPublicId 非法 / 不存在）不抛异常、不套默认值，保持宽松行为。 */
    @Test
    void calculateSkipsLotDefaultsWhenAccountMissing() {
        when(accountRepository.findByPublicId(org.mockito.ArgumentMatchers.any(UUID.class)))
                .thenReturn(java.util.Optional.empty());

        var response = service.calculate(
                calcRequest(UUID.randomUUID().toString(), "10", "8.8", null, null));

        assertThat(new BigDecimal(response.computed().qty())).isEqualByComparingTo("166.66666666");
        assertThat(response.verdict().checks()).noneMatch(c -> "MIN_QTY".equals(c.code()));
    }

    // —— A02 账户手续费率 ——

    private UUID stubCryptoAccountWithFeeRate(String feeRate) {
        UUID accountPid = UUID.randomUUID();
        Account account = mock(Account.class);
        when(account.getAssetClass()).thenReturn("CRYPTO");
        when(account.getFeeRate()).thenReturn(feeRate == null ? null : new BigDecimal(feeRate));
        when(accountRepository.findByPublicId(accountPid)).thenReturn(java.util.Optional.of(account));
        return accountPid;
    }

    private com.tradepulse.position.dto.request.CalculatePositionPlanRequest calcRequestWithFeeRate(
            String accountPublicId, String feeRate) {
        return new com.tradepulse.position.dto.request.CalculatePositionPlanRequest(
                accountPublicId, "BINANCE:SPOT:BTCUSDT", "10000", 2, "LONG", "PRICE",
                "100", "90", null, null, null, null, null, null, "INTRADAY", "MEDIUM",
                feeRate, null, null, null, null, null);
    }

    /** 账户费率 0.001：fees = 名义 × 0.001 × 2（无 target 时双边），且 input 回显实际费率。 */
    @Test
    void calculateUsesAccountFeeRate() {
        UUID accountPid = stubCryptoAccountWithFeeRate("0.001");

        var response = service.calculate(calcRequestWithFeeRate(accountPid.toString(), null));

        // 风险预算 200 / 止损距离 10 → 数量 20；名义 20 × 100 = 2000；双边 2000 × 0.001 × 2 = 4
        assertThat(new BigDecimal(response.computed().fees())).isEqualByComparingTo("4.00");
        assertThat(response.input().feeRate()).isEqualTo("0.001");
    }

    /** 请求显式费率优先于账户费率。 */
    @Test
    void calculatePrefersExplicitFeeRateOverAccount() {
        UUID accountPid = stubCryptoAccountWithFeeRate("0.001");

        var response = service.calculate(calcRequestWithFeeRate(accountPid.toString(), "0.002"));

        assertThat(new BigDecimal(response.computed().fees())).isEqualByComparingTo("8.00");
        assertThat(response.input().feeRate()).isEqualTo("0.002");
    }

    /** 账户未设置费率：回退 DEFAULT_FEE_RATE 0.0005 并在 input 回显。 */
    @Test
    void calculateFallsBackToDefaultFeeRate() {
        UUID accountPid = stubCryptoAccountWithFeeRate(null);

        var response = service.calculate(calcRequestWithFeeRate(accountPid.toString(), null));

        assertThat(new BigDecimal(response.computed().fees())).isEqualByComparingTo("2.00");
        assertThat(response.input().feeRate()).isEqualTo("0.0005");
    }

    // —— A08 交易所规则补齐（最小下单量 / 步长 / 最小名义） ——

    private void stubTradingFilter(
            String instrumentId, String minQty, String qtyStep, String minNotional) {
        when(tradingFilterRepository.findByInstrumentId(instrumentId))
                .thenReturn(java.util.Optional.of(new com.tradepulse.marketdata.domain.InstrumentTradingFilter(
                        instrumentId,
                        new BigDecimal(minQty),
                        new BigDecimal(qtyStep),
                        minNotional == null ? null : new BigDecimal(minNotional),
                        "BINANCE_EXCHANGE_INFO",
                        java.time.Instant.now())));
    }

    private com.tradepulse.position.dto.request.CalculatePositionPlanRequest cryptoCalcRequest(
            String accountPublicId, String instrumentId, String entry, String stop,
            String minQty, String qtyStep, String minNotional) {
        return new com.tradepulse.position.dto.request.CalculatePositionPlanRequest(
                accountPublicId, instrumentId, "10000", 2, "LONG", "PRICE",
                entry, stop, null, null, null, null, null, null, "INTRADAY", "MEDIUM",
                null, minQty, qtyStep, minNotional, null, null);
    }

    /** 有规则行且请求未传参数：数量按步长向下取整，MIN_QTY / MIN_NOTIONAL 生效。 */
    @Test
    void calculateAppliesTradingFilterWhenRequestOmitsParams() {
        UUID accountPid = stubCryptoAccountWithFeeRate(null);
        String instrumentId = "BINANCE:SPOT:FILTER" + UUID.randomUUID().toString().substring(0, 6);
        stubTradingFilter(instrumentId, "1", "1", "1500");

        var response = service.calculate(
                cryptoCalcRequest(accountPid.toString(), instrumentId, "10", "8.8", null, null, null));

        // 风险预算 200 / 止损距离 1.2 = 166.66666666 → 步长 1 向下取整 166
        assertThat(new BigDecimal(response.computed().qty())).isEqualByComparingTo("166");
        // 名义 166 × 10 = 1660 ≥ 1500：两项检查都通过
        assertThat(response.verdict().checks())
                .filteredOn(c -> "MIN_QTY".equals(c.code()))
                .singleElement()
                .matches(c -> c.pass());
        assertThat(response.verdict().checks())
                .filteredOn(c -> "MIN_NOTIONAL".equals(c.code()))
                .singleElement()
                .matches(c -> c.pass());
    }

    /** 规则行存在但请求显式传参：请求优先。 */
    @Test
    void calculatePrefersExplicitParamsOverTradingFilter() {
        UUID accountPid = stubCryptoAccountWithFeeRate(null);
        String instrumentId = "BINANCE:SPOT:FILTER" + UUID.randomUUID().toString().substring(0, 6);
        stubTradingFilter(instrumentId, "100", "100", "999999");

        var response = service.calculate(
                cryptoCalcRequest(accountPid.toString(), instrumentId, "10", "8.8", "1", "1", "100"));

        // 请求步长 1 → 166；minNotional 请求值 100 覆盖规则行的 999999 → 通过
        assertThat(new BigDecimal(response.computed().qty())).isEqualByComparingTo("166");
        assertThat(response.verdict().checks())
                .filteredOn(c -> "MIN_NOTIONAL".equals(c.code()))
                .singleElement()
                .matches(c -> c.pass());
    }

    /** 没有规则行：行为与现状一致（数量不取整、无 MIN_QTY / MIN_NOTIONAL 检查）。 */
    @Test
    void calculateWithoutTradingFilterKeepsCurrentBehavior() {
        UUID accountPid = stubCryptoAccountWithFeeRate(null);
        String instrumentId = "BINANCE:SPOT:NORULE" + UUID.randomUUID().toString().substring(0, 6);
        when(tradingFilterRepository.findByInstrumentId(instrumentId)).thenReturn(java.util.Optional.empty());

        var response = service.calculate(
                cryptoCalcRequest(accountPid.toString(), instrumentId, "10", "8.8", null, null, null));

        assertThat(new BigDecimal(response.computed().qty())).isEqualByComparingTo("166.66666666");
        assertThat(response.verdict().checks()).noneMatch(c -> "MIN_QTY".equals(c.code()));
        assertThat(response.verdict().checks()).noneMatch(c -> "MIN_NOTIONAL".equals(c.code()));
    }
}
