package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.data.domain.PageRequest;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.AllocationConfig;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.repo.PositionPlanRepository;

import tools.jackson.databind.json.JsonMapper;

/** 持仓中监控：等级变化、止损止盈（多/空）、强平缓冲（LIVE 且杠杆 > 1）、逼近强平（PAPER）与事件级去重。 */
class PositionRiskMonitorTest {

    private static final long USER_ID = 9L;
    private static final long ACCOUNT_ID = 7L;
    private static final String INSTRUMENT = "ETH-USDT";
    /** LIVE 标准格式的标的 id：含冒号，验证去重键不依赖字符串位置拆分。 */
    private static final String COLON_INSTRUMENT = "BINANCE:SPOT:BTCUSDT";
    /** 普通持仓夹具默认的持久化持仓行 id。 */
    private static final long DEFAULT_POSITION_ID = 2001L;

    private final AccountRepository accountRepository = mock(AccountRepository.class);
    private final PositionRepository positionRepository = mock(PositionRepository.class);
    private final PositionPlanRepository planRepository = mock(PositionPlanRepository.class);
    private final AccountValuationService valuation = mock(AccountValuationService.class);
    private final PositionAllocationService allocationService = mock(PositionAllocationService.class);
    private final RiskLimitService limitService = mock(RiskLimitService.class);
    private final RiskStateService stateService = mock(RiskStateService.class);
    private final AccountRiskTracker riskTracker = mock(AccountRiskTracker.class);
    private final OrderRepository orderRepository = mock(OrderRepository.class);
    private final AlertEventService alertEventService = mock(AlertEventService.class);

    private final Account account = mock(Account.class);
    // 真实限额检测器：日亏损超限的 DRAWDOWN_ALERT 统一口径用例需要走同一条链路
    private final RiskBreachDetector detector =
            new RiskBreachDetector(orderRepository, stateService, alertEventService, 240);
    private final PositionRiskMonitor monitor = new PositionRiskMonitor(
            accountRepository,
            positionRepository,
            planRepository,
            valuation,
            allocationService,
            limitService,
            stateService,
            riskTracker,
            detector,
            alertEventService,
            JsonMapper.builder().build());

    @BeforeEach
    void setUp() {
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(account.getUserId()).thenReturn(USER_ID);
        when(account.getMode()).thenReturn("PAPER");
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(Optional.of(account));
        when(valuation.equityOf(account)).thenReturn(new BigDecimal("10000"));
        when(valuation.usedByInstrument(account)).thenReturn(Map.of());
        when(allocationService.configFor(account)).thenReturn(AllocationConfig.defaults(2, RiskTier.MEDIUM));
        when(limitService.effective(USER_ID, ACCOUNT_ID)).thenReturn(RiskLimits.defaults());
        when(stateService.stateOf(ACCOUNT_ID)).thenAnswer(inv -> RiskState.initial(ACCOUNT_ID));
        // 基线 = 当前权益：日亏损 / 回撤不触发，等级用例只命中 RISK_LEVEL_CHANGED 一条事件
        when(riskTracker.observe(eq(account), any(BigDecimal.class), any()))
                .thenAnswer(inv -> new AccountRiskTracker.Observation(
                        inv.getArgument(1, BigDecimal.class), inv.getArgument(1, BigDecimal.class), Instant.now()));
        when(positionRepository.findByAccountIdOrderByInstrumentIdAsc(ACCOUNT_ID)).thenReturn(List.of());
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(ACCOUNT_ID, "FILLED")).thenReturn(List.of());
    }

    private void givenPosition(String qty, String avgPrice) {
        givenPosition(INSTRUMENT, qty, avgPrice);
    }

    private void givenPosition(String instrument, String qty, String avgPrice) {
        // 需求 A12：方向以持仓 direction 列为准；负数数量的旧夹具按空头落库
        Position position = new Position(
                ACCOUNT_ID, instrument, new BigDecimal(qty), new BigDecimal(avgPrice), null);
        position.setId(DEFAULT_POSITION_ID);
        if (new BigDecimal(qty).signum() < 0) {
            position.setDirection("SHORT");
        }
        when(positionRepository.findByAccountIdOrderByInstrumentIdAsc(ACCOUNT_ID))
                .thenReturn(List.of(position));
    }

    /** 保证金持仓夹具：方向 / 杠杆 / 强平价按参数落库（需求 A12）。 */
    private Position leveragedPosition(
            String instrument, String qty, String avgPrice, int leverage, String direction,
            String liquidationPrice) {
        Position position = new Position(
                ACCOUNT_ID, instrument, new BigDecimal(qty), new BigDecimal(avgPrice), null);
        position.setDirection(direction);
        position.setLeverage(leverage);
        if (liquidationPrice != null) {
            position.setLiquidationPrice(new BigDecimal(liquidationPrice));
        }
        return position;
    }

    private void givenPositions(Position... positions) {
        when(positionRepository.findByAccountIdOrderByInstrumentIdAsc(ACCOUNT_ID))
                .thenReturn(List.of(positions));
    }

    private void givenLatestClose(String price) {
        givenLatestClose(INSTRUMENT, price);
    }

    private void givenLatestClose(String instrument, String price) {
        when(valuation.latestClose(instrument)).thenReturn(Optional.of(new BigDecimal(price)));
    }

    private PositionPlan givenExecutedPlan(String side, String stop, String target) {
        return givenExecutedPlan(INSTRUMENT, side, stop, target);
    }

    private PositionPlan givenExecutedPlan(String instrument, String side, String stop, String target) {
        PositionPlan plan = executedPlan(instrument, side, stop, target, null);
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(instrument), eq("EXECUTED"), eq(PageRequest.of(0, 50))))
                .thenReturn(List.of(plan));
        return plan;
    }

    /** 有交易归属持仓的候选计划：按 tradeTaskId 等值查询，SQL 内先过滤再 LIMIT 50。 */
    private PositionPlan givenOwnedExecutedPlan(
            String instrument, Long tradeTaskId, String side, String stop, String target) {
        PositionPlan plan = executedPlan(instrument, side, stop, target, null);
        plan.setTradeTaskId(tradeTaskId);
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(instrument), eq("EXECUTED"), eq(tradeTaskId),
                        eq(PageRequest.of(0, 50))))
                .thenReturn(List.of(plan));
        return plan;
    }

    /** 已执行计划夹具：资金桶可空（null = 默认桶），交给匹配器按方向 + 桶挑。 */
    private PositionPlan executedPlan(
            String instrument, String side, String stop, String target, Long allocationId) {
        String input = "{\"instrumentId\":\"" + instrument + "\",\"leverage\":2,\"side\":\"" + side
                + "\",\"stopMode\":\"PRICE\",\"entry\":\"100\",\"stop\":\"" + stop
                + "\",\"target\":" + (target == null ? "null" : "\"" + target + "\"")
                + ",\"period\":\"INTRADAY\",\"riskLevel\":null}";
        PositionPlan plan = PositionPlan.draft(
                USER_ID, ACCOUNT_ID, instrument, "PRICE", input, "{\"qty\":\"1\"}", "{\"allowed\":true}");
        plan.setAllocationId(allocationId);
        plan.moveTo(PositionPlan.Status.EXECUTED);
        return plan;
    }

    private void givenExecutedPlans(String instrument, PositionPlan... plans) {
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(instrument), eq("EXECUTED"), eq(PageRequest.of(0, 50))))
                .thenReturn(List.of(plans));
    }

    /** 有交易归属持仓的候选计划列表；plans 须已按 created_at 倒序（模拟 SQL DESC）。 */
    private void givenOwnedExecutedPlans(String instrument, Long tradeTaskId, PositionPlan... plans) {
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(instrument), eq("EXECUTED"), eq(tradeTaskId),
                        eq(PageRequest.of(0, 50))))
                .thenReturn(List.of(plans));
    }

    private void givenMark(String price) {
        givenMark(INSTRUMENT, price);
    }

    private void givenMark(String instrument, String price) {
        when(valuation.markPrice(instrument)).thenReturn(Optional.of(new BigDecimal(price)));
    }

    private Published publish(int index) {
        ArgumentCaptor<String> type = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<AlertLevel> level = ArgumentCaptor.forClass(AlertLevel.class);
        ArgumentCaptor<String> title = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> body = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> payload = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> eventKey = ArgumentCaptor.forClass(String.class);
        verify(alertEventService, times(index + 1)).publish(
                eq(USER_ID), type.capture(), level.capture(), title.capture(),
                body.capture(), payload.capture(), eventKey.capture());
        return new Published(
                type.getAllValues().get(index),
                level.getAllValues().get(index),
                title.getAllValues().get(index),
                body.getAllValues().get(index),
                payload.getAllValues().get(index),
                eventKey.getAllValues().get(index));
    }

    private record Published(
            String type, AlertLevel level, String title, String body, String payload, String eventKey) {
    }

    /** 捕获全部已发布事件（按调用顺序）。 */
    private List<Published> allPublished() {
        ArgumentCaptor<String> type = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<AlertLevel> level = ArgumentCaptor.forClass(AlertLevel.class);
        ArgumentCaptor<String> title = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> body = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> payload = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> eventKey = ArgumentCaptor.forClass(String.class);
        verify(alertEventService, org.mockito.Mockito.atLeastOnce()).publish(
                eq(USER_ID), type.capture(), level.capture(), title.capture(),
                body.capture(), payload.capture(), eventKey.capture());
        List<Published> items = new java.util.ArrayList<>();
        for (int i = 0; i < type.getAllValues().size(); i++) {
            items.add(new Published(
                    type.getAllValues().get(i),
                    level.getAllValues().get(i),
                    title.getAllValues().get(i),
                    body.getAllValues().get(i),
                    payload.getAllValues().get(i),
                    eventKey.getAllValues().get(i)));
        }
        return items;
    }

    // —— 风险等级变化 ——

    @Test
    void riskLevelChangeToHighPublishesCritical() {
        // 权益 1000、已用名义 5000 → 敞口 5x、占用 250% → 计算等级 HIGH（账户上限也取 HIGH 才能到高档）；
        // 上次 LOW → 升到 HIGH 用 CRITICAL
        when(valuation.equityOf(account)).thenReturn(new BigDecimal("1000"));
        when(valuation.usedByInstrument(account)).thenReturn(Map.of(INSTRUMENT, new BigDecimal("5000")));
        when(allocationService.configFor(account)).thenReturn(AllocationConfig.defaults(2, RiskTier.HIGH));
        RiskState state = RiskState.initial(ACCOUNT_ID);
        state.setLastRiskTier("LOW");
        when(stateService.stateOf(ACCOUNT_ID)).thenReturn(state);

        monitor.monitorAccount(account);

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("RISK_LEVEL_CHANGED");
        assertThat(published.level()).isEqualTo(AlertLevel.CRITICAL);
        assertThat(published.eventKey()).startsWith("risk-level:" + ACCOUNT_ID + ":LOW:HIGH:");
        // 标题 / 正文说人话：等级用中文标签（eventKey 是结构化键，保留原码）
        assertThat(published.title()).isEqualTo("风险等级变化：低风险 → 高风险");
        assertThat(published.body())
                .contains("低风险").contains("高风险").contains("保证金占用")
                .doesNotContain("LOW").doesNotContain("HIGH").doesNotContain("5x");
    }

    @Test
    void riskLevelDowngradePublishesWarn() {
        RiskState state = RiskState.initial(ACCOUNT_ID);
        state.setLastRiskTier("HIGH");
        when(stateService.stateOf(ACCOUNT_ID)).thenReturn(state);

        monitor.monitorAccount(account);

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("RISK_LEVEL_CHANGED");
        assertThat(published.level()).isEqualTo(AlertLevel.WARN);
        assertThat(published.eventKey()).startsWith("risk-level:" + ACCOUNT_ID + ":HIGH:LOW:");
    }

    @Test
    void firstObservationDoesNotCountAsChange() {
        // 首次观察（无上次等级）不算变化：不发 RISK_LEVEL_CHANGED
        monitor.monitorAccount(account);

        verifyNoInteractions(alertEventService);
    }

    @Test
    void unchangedTierPublishesNothing() {
        RiskState state = RiskState.initial(ACCOUNT_ID);
        state.setLastRiskTier("LOW");
        when(stateService.stateOf(ACCOUNT_ID)).thenReturn(state);

        monitor.monitorAccount(account);

        verifyNoInteractions(alertEventService);
    }

    // —— 止损 / 止盈（只告警，不自动平仓） ——

    @Test
    void longStopLossTriggersWhenMarkDropsBelowStop() {
        givenPosition("1", "100");
        PositionPlan plan = givenExecutedPlan("LONG", "90", "110");
        givenMark("85");

        monitor.monitorAccount(account);

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("SL_TP_TRIGGERED");
        assertThat(published.level()).isEqualTo(AlertLevel.WARN);
        assertThat(published.eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + plan.getPublicId()
                        + ":" + DEFAULT_POSITION_ID + ":STOP_LOSS");
        assertThat(published.title()).contains("止损").contains(INSTRUMENT);
        assertThat(published.body())
                .contains("当前价 85").contains("止损价 90").contains("不会自动平仓");
        assertThat(published.payload()).contains("\"instrumentId\":\"" + INSTRUMENT + "\"").contains("\"interval\":\"1h\"");
    }

    @Test
    void longTakeProfitTriggersWhenMarkRisesAboveTarget() {
        givenPosition("1", "100");
        PositionPlan plan = givenExecutedPlan("LONG", "90", "110");
        givenMark("115");

        monitor.monitorAccount(account);

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("SL_TP_TRIGGERED");
        assertThat(published.eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + plan.getPublicId()
                        + ":" + DEFAULT_POSITION_ID + ":TAKE_PROFIT");
        assertThat(published.body()).contains("止盈价 110").contains("不会自动平仓");
    }

    @Test
    void shortStopLossTriggersWhenMarkRisesAboveStop() {
        givenPosition("-1", "100");
        PositionPlan plan = givenExecutedPlan("SHORT", "110", "90");
        givenMark("115");

        monitor.monitorAccount(account);

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("SL_TP_TRIGGERED");
        assertThat(published.eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + plan.getPublicId()
                        + ":" + DEFAULT_POSITION_ID + ":STOP_LOSS");
        assertThat(published.body()).contains("空头").contains("止损价 110");
    }

    @Test
    void shortTakeProfitTriggersWhenMarkDropsBelowTarget() {
        givenPosition("-1", "100");
        PositionPlan plan = givenExecutedPlan("SHORT", "110", "90");
        givenMark("85");

        monitor.monitorAccount(account);

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("SL_TP_TRIGGERED");
        assertThat(published.eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + plan.getPublicId()
                        + ":" + DEFAULT_POSITION_ID + ":TAKE_PROFIT");
        assertThat(published.body()).contains("空头").contains("止盈价 90");
    }

    /** 多空并存：现价只穿过空头计划的止损，只针对空头计划告警，不套用多头计划。 */
    @Test
    void multiDirectionUsesPlanOfMatchingDirection() {
        Position longRow = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        longRow.setId(2101L);
        longRow.setDirection("LONG");
        longRow.setAllocationId(1L);
        Position shortRow = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        shortRow.setId(2102L);
        shortRow.setDirection("SHORT");
        shortRow.setAllocationId(1L);
        givenPositions(longRow, shortRow);
        PositionPlan shortPlan = executedPlan(INSTRUMENT, "SHORT", "110", "90", 1L);
        PositionPlan longPlan = executedPlan(INSTRUMENT, "LONG", "90", null, 1L);
        givenExecutedPlans(INSTRUMENT, shortPlan, longPlan);
        givenMark("115");

        monitor.monitorAccount(account);

        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);
        Published published = publish(0);
        assertThat(published.type()).isEqualTo("SL_TP_TRIGGERED");
        assertThat(published.eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + shortPlan.getPublicId()
                        + ":2102:STOP_LOSS");
        assertThat(published.body()).contains("空头").contains("止损价 110").doesNotContain("止损价 90");
        assertThat(published.payload()).contains("\"planPublicId\":\"" + shortPlan.getPublicId() + "\"")
                .contains("\"positionId\":2102");
    }

    /** 同向两桶：现价只穿过其中一桶计划的止损，告警指向那一桶的计划。 */
    @Test
    void sameDirectionDifferentBucketsUseOwnPlan() {
        Position firstBucketRow = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        firstBucketRow.setId(2201L);
        firstBucketRow.setDirection("LONG");
        firstBucketRow.setAllocationId(1L);
        Position secondBucketRow = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        secondBucketRow.setId(2202L);
        secondBucketRow.setDirection("LONG");
        secondBucketRow.setAllocationId(2L);
        givenPositions(firstBucketRow, secondBucketRow);
        PositionPlan firstBucketPlan = executedPlan(INSTRUMENT, "LONG", "90", null, 1L);
        PositionPlan secondBucketPlan = executedPlan(INSTRUMENT, "LONG", "95", null, 2L);
        givenExecutedPlans(INSTRUMENT, firstBucketPlan, secondBucketPlan);
        givenMark("93");

        monitor.monitorAccount(account);

        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);
        Published published = publish(0);
        assertThat(published.type()).isEqualTo("SL_TP_TRIGGERED");
        assertThat(published.body()).contains("止损价 95").doesNotContain("止损价 90");
        assertThat(published.payload()).contains("\"planPublicId\":\"" + secondBucketPlan.getPublicId() + "\"")
                .contains("\"positionId\":2202");
    }

    @Test
    void priceBetweenStopAndTargetPublishesNothing() {
        givenPosition("1", "100");
        givenExecutedPlan("LONG", "90", "110");
        givenMark("95");

        monitor.monitorAccount(account);

        verifyNoInteractions(alertEventService);
    }

    @Test
    void missingMarkPriceSkipsCheck() {
        givenPosition("1", "100");
        givenExecutedPlan("LONG", "90", "110");
        when(valuation.markPrice(INSTRUMENT)).thenReturn(Optional.empty());

        monitor.monitorAccount(account);

        verifyNoInteractions(alertEventService);
    }

    /** 事件级去重：条件持续期间只报一次；条件消失后再触发可重新报。 */
    @Test
    void slTpAlertIsDeduplicatedWhileConditionPersists() {
        givenPosition("1", "100");
        givenExecutedPlan("LONG", "90", null);

        givenMark("85");
        monitor.monitorAccount(account);
        givenMark("84");
        monitor.monitorAccount(account);

        // 条件持续：第二轮不再发布
        Published first = publish(0);
        assertThat(first.eventKey()).endsWith(":STOP_LOSS");
        verify(alertEventService, times(1)).publish(any(), any(), any(), any(), any(), any(), any());

        // 条件消失：清除去重键
        givenMark("95");
        monitor.monitorAccount(account);

        // 条件重新出现：重新告警
        givenMark("85");
        monitor.monitorAccount(account);

        verify(alertEventService, times(2)).publish(any(), any(), any(), any(), any(), any(), any());
    }

    /** 平仓（数量 0）清掉去重状态：重新建仓并执行新计划后再次跌破止损 → 再次告警。 */
    @Test
    void slTpAlertRepublishedAfterPositionClosedAndReopened() {
        givenExecutedPlan("LONG", "90", null);

        // 第一次触发
        givenPosition("1", "100");
        givenMark("85");
        monitor.monitorAccount(account);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);

        // 持仓清零：该标的去重状态整组删除
        givenPosition("0", "100");
        monitor.monitorAccount(account);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isZero();

        // 重新建仓 + 新计划（publicId 不同）+ 价格再次跌破止损：重新告警
        givenPosition("1", "100");
        givenExecutedPlan("LONG", "90", null);
        givenMark("85");
        monitor.monitorAccount(account);

        Published second = publish(1);
        assertThat(second.type()).isEqualTo("SL_TP_TRIGGERED");
        assertThat(second.eventKey()).endsWith(":STOP_LOSS");
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);
    }

    /** 价格仍低于旧止损，但最近一次 EXECUTED 计划换成另一条 → 去重绑定计划，重新告警。 */
    @Test
    void slTpAlertRepublishedWhenExecutedPlanChanges() {
        givenPosition("1", "100");
        givenExecutedPlan("LONG", "90", null);
        givenMark("85");
        monitor.monitorAccount(account);

        // 新计划执行（publicId 不同），价格仍低于止损 → 新计划的键未激活 → 再次告警
        givenExecutedPlan("LONG", "95", null);
        givenMark("85");
        monitor.monitorAccount(account);

        verify(alertEventService, times(2)).publish(any(), any(), any(), any(), any(), any(), any());
        Published second = publish(1);
        assertThat(second.eventKey()).endsWith(":STOP_LOSS");
        assertThat(second.body()).contains("止损价 95");
    }

    /** 强平缓冲：平仓后再建仓逼近强平 → 再次发出 RISK_LIMIT_BREACH（不可漏报）。 */
    @Test
    void liquidationBufferAlertsAgainAfterPositionClosedAndReopened() {
        when(account.getMode()).thenReturn("LIVE");
        when(allocationService.configFor(account)).thenReturn(AllocationConfig.defaults(3, RiskTier.MEDIUM));

        givenPosition("1", "100");
        givenMark("73");
        monitor.monitorAccount(account);

        // 持仓清零：强平去重键删除
        givenPosition("0", "100");
        monitor.monitorAccount(account);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isZero();

        // 重新建仓、不利变动再次达到阈值：再次告警
        givenPosition("1", "100");
        givenMark("73");
        monitor.monitorAccount(account);

        verify(alertEventService, times(2)).publish(
                eq(USER_ID), eq("RISK_LIMIT_BREACH"), eq(AlertLevel.CRITICAL),
                any(), any(), any(), eq("liq-buffer:" + ACCOUNT_ID + ":" + INSTRUMENT));
    }

    // —— 距强平缓冲：仅 LIVE 且杠杆 > 1 ——

    @Test
    void liquidationBufferSkippedForPaperAccount() {
        when(account.getMode()).thenReturn("PAPER");
        when(allocationService.configFor(account)).thenReturn(AllocationConfig.defaults(3, RiskTier.MEDIUM));
        givenPosition("1", "100");
        givenMark("70"); // 不利变动 30%，超过 3x 的 80% 缓冲阈值

        monitor.monitorAccount(account);

        verifyNoInteractions(alertEventService);
    }

    @Test
    void liquidationBufferSkippedForLeverageOne() {
        when(account.getMode()).thenReturn("LIVE");
        when(allocationService.configFor(account)).thenReturn(AllocationConfig.defaults(1, RiskTier.MEDIUM));
        givenPosition("1", "100");
        givenMark("70");

        monitor.monitorAccount(account);

        verifyNoInteractions(alertEventService);
    }

    @Test
    void liquidationBufferAlertsLiveAccountNearForcedLiquidation() {
        when(account.getMode()).thenReturn("LIVE");
        when(allocationService.configFor(account)).thenReturn(AllocationConfig.defaults(3, RiskTier.MEDIUM));
        givenPosition("1", "100");
        // 多头不利变动 = (100 − 73) / 100 = 27% ≥ 80% × (1/3 − 0.5%) = 26.27%
        givenMark("73");

        monitor.monitorAccount(account);

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("RISK_LIMIT_BREACH");
        assertThat(published.level()).isEqualTo(AlertLevel.CRITICAL);
        assertThat(published.eventKey()).isEqualTo("liq-buffer:" + ACCOUNT_ID + ":" + INSTRUMENT);
        assertThat(published.body()).contains("不利变动 27.0%").contains("80%");
    }

    @Test
    void liquidationBufferBelowThresholdPublishesNothing() {
        when(account.getMode()).thenReturn("LIVE");
        when(allocationService.configFor(account)).thenReturn(AllocationConfig.defaults(3, RiskTier.MEDIUM));
        givenPosition("1", "100");
        givenMark("75"); // 不利变动 25% < 26.27%

        monitor.monitorAccount(account);

        verifyNoInteractions(alertEventService);
    }

    // —— 逼近强平（PAPER 杠杆 / 空头持仓，需求 A12） ——

    /** 2 倍多头：强平变动 = 1/2 − 0.5% = 49.5%，80% 阈值 39.6%；均价 100 时现价 60.4 恰好达到。 */
    @Test
    void paperLongLeveragedPositionNearLiquidationPublishesMarginWarning() throws Exception {
        givenPositions(leveragedPosition(INSTRUMENT, "2", "100", 2, "LONG", "50.5"));
        givenLatestClose("60.4");

        monitor.monitorAccount(account);

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("MARGIN_WARNING");
        assertThat(published.level()).isEqualTo(AlertLevel.WARN);
        assertThat(published.title()).isEqualTo("逼近强平：ETH-USDT");
        assertThat(published.body())
                .contains("做多").contains("杠杆 2 倍").contains("现价 60.4")
                .contains("强平价 50.5").contains("剩余缓冲 20.0%").contains("请减仓或追加保证金");
        assertThat(published.eventKey())
                .isEqualTo("margin-warning:" + ACCOUNT_ID + ":" + INSTRUMENT + ":LONG");

        Map<String, Object> payload = JsonMapper.builder().build()
                .readValue(published.payload(), Map.class);
        assertThat(((Number) payload.get("accountId")).longValue()).isEqualTo(ACCOUNT_ID);
        assertThat(payload).containsEntry("instrumentId", INSTRUMENT)
                .containsEntry("direction", "LONG")
                .containsEntry("leverage", 2)
                .containsEntry("markPrice", "60.4")
                .containsEntry("liquidationPrice", "50.5");
        assertThat(new BigDecimal(String.valueOf(payload.get("adversePct"))))
                .isEqualByComparingTo("39.6");
        assertThat(new BigDecimal(String.valueOf(payload.get("thresholdPct"))))
                .isEqualByComparingTo("39.6");
    }

    @Test
    void paperLongBelowThresholdPublishesNothing() {
        givenPositions(leveragedPosition(INSTRUMENT, "2", "100", 2, "LONG", "50.5"));
        givenLatestClose("60.5"); // 不利变动 39.5% < 39.6%

        monitor.monitorAccount(account);

        verifyNoInteractions(alertEventService);
    }

    @Test
    void marginWarningDeduplicatedWhileConditionPersistsAndRepublishedAfterRecovery() {
        givenPositions(leveragedPosition(INSTRUMENT, "2", "100", 2, "LONG", "50.5"));

        givenLatestClose("60.4");
        monitor.monitorAccount(account);
        // 条件持续：第二轮不再发布
        givenLatestClose("60");
        monitor.monitorAccount(account);
        verify(alertEventService, times(1)).publish(any(), any(), any(), any(), any(), any(), any());

        // 条件消失：清除去重键
        givenLatestClose("61");
        monitor.monitorAccount(account);

        // 再次达到阈值：重新告警
        givenLatestClose("60.4");
        monitor.monitorAccount(account);
        verify(alertEventService, times(2)).publish(
                eq(USER_ID), eq("MARGIN_WARNING"), eq(AlertLevel.WARN), any(), any(), any(),
                eq("margin-warning:" + ACCOUNT_ID + ":" + INSTRUMENT + ":LONG"));
    }

    @Test
    void paperLeverageOneLongNeverPublishesMarginWarning() {
        givenPositions(leveragedPosition(INSTRUMENT, "1", "100", 1, "LONG", null));
        givenLatestClose("1"); // 不利变动 99% 也不告警（1 倍多头不参与强平）

        monitor.monitorAccount(account);

        verifyNoInteractions(alertEventService);
    }

    /** 1 倍空头会发：强平变动 = 1 − 0.5% = 99.5%，80% 阈值 79.6%；均价 100 时现价 180 达到。 */
    @Test
    void paperLeverageOneShortPublishesMarginWarning() {
        givenPositions(leveragedPosition(INSTRUMENT, "1", "100", 1, "SHORT", "199.5"));
        givenLatestClose("180");

        monitor.monitorAccount(account);

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("MARGIN_WARNING");
        assertThat(published.level()).isEqualTo(AlertLevel.WARN);
        assertThat(published.body()).contains("做空").contains("杠杆 1 倍").contains("强平价 199.5");
        assertThat(published.eventKey())
                .isEqualTo("margin-warning:" + ACCOUNT_ID + ":" + INSTRUMENT + ":SHORT");
    }

    @Test
    void paperShortTriggersWhenPriceRises() {
        givenPositions(leveragedPosition(INSTRUMENT, "2", "100", 2, "SHORT", "149.5"));
        givenLatestClose("140"); // 空头不利变动 40% ≥ 39.6%

        monitor.monitorAccount(account);

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("MARGIN_WARNING");
        assertThat(published.body()).contains("做空").contains("现价 140");
    }

    /** LIVE 账户不发 MARGIN_WARNING；原有 RISK_LIMIT_BREACH 强平缓冲行为不变。 */
    @Test
    void liveAccountNeverPublishesMarginWarningAndKeepsLiquidationBufferAlert() {
        when(account.getMode()).thenReturn("LIVE");
        when(allocationService.configFor(account)).thenReturn(AllocationConfig.defaults(3, RiskTier.MEDIUM));
        givenPositions(leveragedPosition(INSTRUMENT, "1", "100", 3, "LONG", "66.8"));
        givenMark("73"); // RISK_LIMIT_BREACH：不利变动 27% ≥ 80% × (1/3 − 0.5%)
        givenLatestClose("73");

        monitor.monitorAccount(account);

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("RISK_LIMIT_BREACH");
        assertThat(published.level()).isEqualTo(AlertLevel.CRITICAL);
        verify(alertEventService, times(1)).publish(
                any(), eq("RISK_LIMIT_BREACH"), any(), any(), any(), any(), any());
        verify(alertEventService, never()).publish(
                any(), eq("MARGIN_WARNING"), any(), any(), any(), any(), any());
    }

    /** 多头平掉、空头还在：多头的 margin-warning 去重键要被清除（按标的 + 方向判断）。 */
    @Test
    void closingLongWhileShortRemainsClearsLongMarginWarningDedup() {
        Position longPosition = leveragedPosition(INSTRUMENT, "2", "100", 2, "LONG", "50.5");
        Position shortPosition = leveragedPosition(INSTRUMENT, "2", "100", 2, "SHORT", "149.5");
        givenPositions(longPosition, shortPosition);
        givenLatestClose("60.4"); // 只触发多头告警
        monitor.monitorAccount(account);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);

        // 多头平掉、空头仍在：多头键清除（空头在此价格下不触发）
        givenPositions(shortPosition);
        monitor.monitorAccount(account);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isZero();

        // 多头重新建仓、价格再次达到阈值：重新告警
        givenPositions(longPosition, shortPosition);
        givenLatestClose("60.4");
        monitor.monitorAccount(account);
        verify(alertEventService, times(2)).publish(
                eq(USER_ID), eq("MARGIN_WARNING"), eq(AlertLevel.WARN), any(), any(), any(),
                eq("margin-warning:" + ACCOUNT_ID + ":" + INSTRUMENT + ":LONG"));
    }

    /** 强平价为空时按公式算：多头 100 × (1 − 1/2 + 0.005) = 50.5。 */
    @Test
    void missingLiquidationPriceIsComputedFromFormula() {
        givenPositions(leveragedPosition(INSTRUMENT, "2", "100", 2, "LONG", null));
        givenLatestClose("60.4");

        monitor.monitorAccount(account);

        Published published = publish(0);
        Map<String, Object> payload = JsonMapper.builder().build()
                .readValue(published.payload(), Map.class);
        assertThat(new BigDecimal(String.valueOf(payload.get("liquidationPrice"))))
                .isEqualByComparingTo("50.5");
        assertThat(published.body()).contains("强平价 50.5");
    }

    // —— 日亏损超限：统一 DRAWDOWN_ALERT，不再发 RISK_LIMIT_BREACH ——

    @Test
    void dailyLossOverLimitPublishesDrawdownAlertInsteadOfRiskLimitBreach() {
        when(valuation.equityOf(account)).thenReturn(new BigDecimal("9700"));
        when(riskTracker.observe(eq(account), any(BigDecimal.class), any()))
                .thenReturn(new AccountRiskTracker.Observation(
                        new BigDecimal("10000"), new BigDecimal("10050"), Instant.now()));
        // mock trigger 首次触发（fresh），检测器据此发 DRAWDOWN_ALERT
        when(stateService.trigger(eq(ACCOUNT_ID), any(), eq(false)))
                .thenReturn(new RiskStateService.TriggerOutcome(RiskState.initial(ACCOUNT_ID), true));

        monitor.monitorAccount(account);

        verify(stateService).trigger(eq(ACCOUNT_ID), any(), eq(false));
        Published published = publish(0);
        assertThat(published.type()).isEqualTo("DRAWDOWN_ALERT");
        assertThat(published.level()).isEqualTo(AlertLevel.CRITICAL);
        assertThat(published.eventKey()).startsWith("drawdown:" + ACCOUNT_ID + ":DAILY_LOSS_LIMIT:");
        verify(alertEventService, never()).publish(
                any(), eq("RISK_LIMIT_BREACH"), any(), any(), any(), any(), any());
    }

    /** 账户已熔断且超限持续：监控一轮不发任何告警（DRAWDOWN_ALERT 只在新触发时发）。 */
    @Test
    void killedAccountWithOngoingBreachPublishesNothing() {
        when(valuation.equityOf(account)).thenReturn(new BigDecimal("9700"));
        when(riskTracker.observe(eq(account), any(BigDecimal.class), any()))
                .thenReturn(new AccountRiskTracker.Observation(
                        new BigDecimal("10000"), new BigDecimal("10050"), Instant.now()));
        RiskState killed = RiskState.initial(ACCOUNT_ID);
        killed.setKillTriggeredAt(Instant.now());
        killed.setKillReason("日亏损超限");
        when(stateService.stateOf(ACCOUNT_ID)).thenReturn(killed);
        when(stateService.trigger(eq(ACCOUNT_ID), any(), eq(false)))
                .thenReturn(new RiskStateService.TriggerOutcome(killed, false));

        monitor.monitorAccount(account);

        verify(stateService).trigger(eq(ACCOUNT_ID), any(), eq(false));
        verifyNoInteractions(alertEventService);
    }

    // —— 标的 id 含冒号（BINANCE:SPOT:BTCUSDT）：去重键按结构化字段比较 ——

    /** 含冒号标的：止损条件持续两轮 → 只发布一次。 */
    @Test
    void colonInstrumentStopAlertDeduplicatedAcrossRounds() {
        givenPosition(COLON_INSTRUMENT, "1", "100");
        givenExecutedPlan(COLON_INSTRUMENT, "LONG", "90", null);
        givenMark(COLON_INSTRUMENT, "85");

        monitor.monitorAccount(account);
        // 条件持续：第二轮去重键仍在，不重发
        monitor.monitorAccount(account);

        verify(alertEventService, times(1)).publish(any(), any(), any(), any(), any(), any(), any());
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);
    }

    /** 含冒号标的：强平缓冲条件持续两轮 → 只发布一次。 */
    @Test
    void colonInstrumentLiquidationAlertDeduplicatedAcrossRounds() {
        when(account.getMode()).thenReturn("LIVE");
        when(allocationService.configFor(account)).thenReturn(AllocationConfig.defaults(3, RiskTier.MEDIUM));
        givenPosition(COLON_INSTRUMENT, "1", "100");
        givenMark(COLON_INSTRUMENT, "73");

        monitor.monitorAccount(account);
        monitor.monitorAccount(account);

        verify(alertEventService, times(1)).publish(
                eq(USER_ID), eq("RISK_LIMIT_BREACH"), eq(AlertLevel.CRITICAL),
                any(), any(), any(), eq("liq-buffer:" + ACCOUNT_ID + ":" + COLON_INSTRUMENT));
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);
    }

    /** 含冒号标的平仓后去重整组清除；重新建仓再次触发 → 再次告警。 */
    @Test
    void colonInstrumentClosedClearsDedupAndRealertsOnReopen() {
        givenExecutedPlan(COLON_INSTRUMENT, "LONG", "90", null);
        givenPosition(COLON_INSTRUMENT, "1", "100");
        givenMark(COLON_INSTRUMENT, "85");
        monitor.monitorAccount(account);

        // 平仓：该标的去重状态整组删除
        givenPosition(COLON_INSTRUMENT, "0", "100");
        monitor.monitorAccount(account);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isZero();

        // 重新建仓 + 新计划：再次触发
        givenPosition(COLON_INSTRUMENT, "1", "100");
        givenExecutedPlan(COLON_INSTRUMENT, "LONG", "90", null);
        givenMark(COLON_INSTRUMENT, "85");
        monitor.monitorAccount(account);

        verify(alertEventService, times(2)).publish(any(), any(), any(), any(), any(), any(), any());
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);
    }

    /**
     * 有 EXECUTED 计划（价格在止损与止盈之间、不触发止损止盈）且同时逼近强平：
     * 「换计划清理」不得误删强平去重键——条件持续两轮只发一次；阈值之下再达阈值再发一次。
     */
    @Test
    void liquidationAlertSurvivesPlanScopedCleanupWhenExecutedPlanPresent() {
        when(account.getMode()).thenReturn("LIVE");
        when(allocationService.configFor(account)).thenReturn(AllocationConfig.defaults(3, RiskTier.MEDIUM));
        givenPosition(COLON_INSTRUMENT, "1", "100");
        givenExecutedPlan(COLON_INSTRUMENT, "LONG", "70", null);

        // 73：高于止损 70（不触发止损止盈），不利变动 27% ≥ 3x 的 80% 阈值 26.27% → 强平告警
        givenMark(COLON_INSTRUMENT, "73");
        monitor.monitorAccount(account);
        // 条件持续：换计划清理只作用 plan: 键，强平键保留 → 不重发
        monitor.monitorAccount(account);
        verify(alertEventService, times(1)).publish(any(), any(), any(), any(), any(), any(), any());

        // 回升到阈值以下：强平键清除
        givenMark(COLON_INSTRUMENT, "75");
        monitor.monitorAccount(account);

        // 再次达到阈值：再次告警（累计恰好 2 次；修复前每轮重发会超过 2 次）
        givenMark(COLON_INSTRUMENT, "73");
        monitor.monitorAccount(account);
        verify(alertEventService, times(2)).publish(
                eq(USER_ID), eq("RISK_LIMIT_BREACH"), eq(AlertLevel.CRITICAL),
                any(), any(), any(), eq("liq-buffer:" + ACCOUNT_ID + ":" + COLON_INSTRUMENT));
    }

    // —— V66 D3：同账户、同标的、同桶、同方向多交易，止损止盈独立判定 / 独立去重 / 独立事件键 ——

    private static final long TRADE_A = 101L;
    private static final long TRADE_B = 202L;
    private static final long POSITION_A_ID = 1001L;
    private static final long POSITION_B_ID = 1002L;

    private Position ownedPosition(Long id, Long tradeTaskId, Long allocationId, String direction) {
        Position position = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        position.setId(id);
        position.setDirection(direction);
        position.setAllocationId(allocationId);
        position.setTradeTaskId(tradeTaskId);
        return position;
    }

    /** T1 较旧计划止损 90（按 T1 查），T2 较新计划同桶同方向但止损 50；现价 85 只跌破 T1 止损。 */
    @Test
    void twoTradesSameBucketTriggerIndependently() {
        Position rowA = ownedPosition(POSITION_A_ID, TRADE_A, 7L, "LONG");
        Position rowB = ownedPosition(POSITION_B_ID, TRADE_B, 7L, "LONG");
        givenPositions(rowA, rowB);
        PositionPlan planA = executedPlan(INSTRUMENT, "LONG", "90", "110", 7L);
        planA.setTradeTaskId(TRADE_A);
        PositionPlan planB = executedPlan(INSTRUMENT, "LONG", "50", "200", 7L);
        planB.setTradeTaskId(TRADE_B);
        givenOwnedExecutedPlans(INSTRUMENT, TRADE_A, planA);
        givenOwnedExecutedPlans(INSTRUMENT, TRADE_B, planB);
        givenMark("85");

        monitor.monitorAccount(account);

        // 只有 T1 触发告警；T2 的止损 50 与止盈 200 都未触及
        Published published = publish(0);
        assertThat(published.type()).isEqualTo("SL_TP_TRIGGERED");
        assertThat(published.eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + planA.getPublicId()
                        + ":" + POSITION_A_ID + ":STOP_LOSS");
        assertThat(published.body()).contains("止损价 90").contains(planA.getPublicId().toString())
                .doesNotContain(planB.getPublicId().toString());
        assertThat(published.payload()).contains("\"planPublicId\":\"" + planA.getPublicId() + "\"")
                .contains("\"tradeTaskId\":" + TRADE_A)
                .contains("\"positionId\":" + POSITION_A_ID);
        verify(alertEventService, times(1)).publish(any(), any(), any(), any(), any(), any(), any());
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);
    }

    /** 两笔交易同时触发（价格 45 分别跌破各自止损）：两条独立告警，正文与事件键各指向本交易计划。 */
    @Test
    void twoTradesSameBucketPublishSeparateAlerts() {
        Position rowA = ownedPosition(POSITION_A_ID, TRADE_A, 7L, "LONG");
        Position rowB = ownedPosition(POSITION_B_ID, TRADE_B, 7L, "LONG");
        givenPositions(rowA, rowB);
        PositionPlan planA = executedPlan(INSTRUMENT, "LONG", "90", "110", 7L);
        planA.setTradeTaskId(TRADE_A);
        PositionPlan planB = executedPlan(INSTRUMENT, "LONG", "50", "200", 7L);
        planB.setTradeTaskId(TRADE_B);
        givenOwnedExecutedPlans(INSTRUMENT, TRADE_A, planA);
        givenOwnedExecutedPlans(INSTRUMENT, TRADE_B, planB);
        givenMark("45");

        monitor.monitorAccount(account);

        List<Published> published = allPublished();
        assertThat(published).hasSize(2);
        Published first = published.get(0);
        Published second = published.get(1);
        assertThat(first.type()).isEqualTo("SL_TP_TRIGGERED");
        assertThat(second.type()).isEqualTo("SL_TP_TRIGGERED");
        assertThat(first.eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + planA.getPublicId()
                        + ":" + POSITION_A_ID + ":STOP_LOSS");
        assertThat(second.eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + planB.getPublicId()
                        + ":" + POSITION_B_ID + ":STOP_LOSS");
        assertThat(first.body()).contains("止损价 90").contains(planA.getPublicId().toString());
        assertThat(second.body()).contains("止损价 50").contains(planB.getPublicId().toString());
        assertThat(first.payload()).contains("\"tradeTaskId\":" + TRADE_A)
                .contains("\"positionId\":" + POSITION_A_ID);
        assertThat(second.payload()).contains("\"tradeTaskId\":" + TRADE_B)
                .contains("\"positionId\":" + POSITION_B_ID);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(2);
    }

    /** 同一计划重复轮询：条件持续期间不重复告警（进程内去重保留）。 */
    @Test
    void samePlanRepeatedPollingDoesNotDuplicateAlert() {
        Position rowA = ownedPosition(POSITION_A_ID, TRADE_A, 7L, "LONG");
        givenPositions(rowA);
        PositionPlan planA = executedPlan(INSTRUMENT, "LONG", "90", "110", 7L);
        planA.setTradeTaskId(TRADE_A);
        givenOwnedExecutedPlans(INSTRUMENT, TRADE_A, planA);
        givenMark("85");

        monitor.monitorAccount(account);
        givenMark("84");
        monitor.monitorAccount(account);

        verify(alertEventService, times(1)).publish(any(), any(), any(), any(), any(), any(), any());
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);
    }

    /** 一条条件消失 / 换计划时，另一条交易的活跃告警键不被清除。 */
    @Test
    void clearingOneTradePlanKeepsOtherTradeActiveAlert() {
        Position rowA = ownedPosition(POSITION_A_ID, TRADE_A, 7L, "LONG");
        Position rowB = ownedPosition(POSITION_B_ID, TRADE_B, 7L, "LONG");
        givenPositions(rowA, rowB);
        PositionPlan planA = executedPlan(INSTRUMENT, "LONG", "90", "110", 7L);
        planA.setTradeTaskId(TRADE_A);
        PositionPlan planB = executedPlan(INSTRUMENT, "LONG", "50", "200", 7L);
        planB.setTradeTaskId(TRADE_B);
        givenOwnedExecutedPlans(INSTRUMENT, TRADE_A, planA);
        givenOwnedExecutedPlans(INSTRUMENT, TRADE_B, planB);
        givenMark("45");
        monitor.monitorAccount(account);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(2);

        // T1 换成新计划：只清 T1 旧计划的键；T2 的止损条件仍成立，键应保留
        PositionPlan newPlanA = executedPlan(INSTRUMENT, "LONG", "40", "110", 7L);
        newPlanA.setTradeTaskId(TRADE_A);
        givenOwnedExecutedPlans(INSTRUMENT, TRADE_A, newPlanA);
        monitor.monitorAccount(account);
        // 45 <= 40 不成立，T1 新计划条件消失；T2 仍触发（50 止损未变）
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);

        // T2 条件持续：再轮询不重发；T1 若计划再次满足（止损 60，45 <= 60）重新计数
        PositionPlan planAConditionBack = executedPlan(INSTRUMENT, "LONG", "60", "110", 7L);
        planAConditionBack.setTradeTaskId(TRADE_A);
        givenOwnedExecutedPlans(INSTRUMENT, TRADE_A, planAConditionBack);
        monitor.monitorAccount(account);
        verify(alertEventService, times(3)).publish(any(), any(), any(), any(), any(), any(), any());
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(2);
    }

    /** 其中一条持仓平掉只清该份额的键；另一交易仍在持仓中的告警键保留。 */
    @Test
    void closingOnePositionShareKeepsOtherActiveAlert() {
        Position rowA = ownedPosition(POSITION_A_ID, TRADE_A, 7L, "LONG");
        Position rowB = ownedPosition(POSITION_B_ID, TRADE_B, 7L, "LONG");
        givenPositions(rowA, rowB);
        PositionPlan planA = executedPlan(INSTRUMENT, "LONG", "90", "110", 7L);
        planA.setTradeTaskId(TRADE_A);
        PositionPlan planB = executedPlan(INSTRUMENT, "LONG", "50", "200", 7L);
        planB.setTradeTaskId(TRADE_B);
        givenOwnedExecutedPlans(INSTRUMENT, TRADE_A, planA);
        givenOwnedExecutedPlans(INSTRUMENT, TRADE_B, planB);
        givenMark("45");
        monitor.monitorAccount(account);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(2);

        // T1 平仓：持仓列表只剩 T2 → 只清 T1 份额键，T2 键保留
        givenPositions(rowB);
        monitor.monitorAccount(account);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);
        verify(alertEventService, times(2)).publish(any(), any(), any(), any(), any(), any(), any());
    }

    /** 无归属旧持仓不得借用交易计划：无 NULL 归属计划时不告警，也不查询交易归属计划。 */
    @Test
    void unownedPositionDoesNotBorrowTradePlan() {
        Position unowned = ownedPosition(POSITION_A_ID, null, 7L, "LONG");
        givenPositions(unowned);
        PositionPlan tradePlan = executedPlan(INSTRUMENT, "LONG", "90", "110", 7L);
        tradePlan.setTradeTaskId(TRADE_A);
        givenOwnedExecutedPlans(INSTRUMENT, TRADE_A, tradePlan);
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), eq(PageRequest.of(0, 50))))
                .thenReturn(List.of());
        givenMark("85");

        monitor.monitorAccount(account);

        verifyNoInteractions(alertEventService);
        verify(planRepository, never())
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc(
                        any(), any(), any(), any(), any());
    }

    /** 无归属配对：无归属持仓只匹配同样无归属的计划（手工计划），仍可告警。 */
    @Test
    void unownedPositionMatchesUnownedPlan() {
        Position unowned = ownedPosition(POSITION_A_ID, null, 7L, "LONG");
        givenPositions(unowned);
        PositionPlan unownedPlan = executedPlan(INSTRUMENT, "LONG", "90", "110", 7L);
        when(planRepository
                .findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc(
                        eq(ACCOUNT_ID), eq(INSTRUMENT), eq("EXECUTED"), eq(PageRequest.of(0, 50))))
                .thenReturn(List.of(unownedPlan));
        givenMark("85");

        monitor.monitorAccount(account);

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("SL_TP_TRIGGERED");
        assertThat(published.eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + unownedPlan.getPublicId()
                        + ":" + POSITION_A_ID + ":STOP_LOSS");
        assertThat(published.payload()).contains("\"tradeTaskId\":null")
                .contains("\"positionId\":" + POSITION_A_ID);
    }

    // —— R19-2 / F-20：止损止盈持久事件键含持仓行 id ——

    /**
     * 两个无归属旧持仓（同账户 / 标的 / 方向，不同资金桶、不同 positionId）共享同一份
     * NULL 归属计划并同时触及止损：各发一条事件，键含各自持仓 id、互不相等。
     */
    @Test
    void unownedPositionsSharingPlanPublishSeparateAlertsByPositionId() {
        Position rowA = ownedPosition(POSITION_A_ID, null, 7L, "LONG");
        Position rowB = ownedPosition(POSITION_B_ID, null, 8L, "LONG");
        givenPositions(rowA, rowB);
        PositionPlan sharedPlan = executedPlan(INSTRUMENT, "LONG", "90", "110", null);
        givenExecutedPlans(INSTRUMENT, sharedPlan);
        givenMark("85");

        monitor.monitorAccount(account);

        List<Published> published = allPublished();
        assertThat(published).hasSize(2);
        assertThat(published).extracting(Published::eventKey).doesNotHaveDuplicates();
        assertThat(published.get(0).eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + sharedPlan.getPublicId()
                        + ":" + POSITION_A_ID + ":STOP_LOSS");
        assertThat(published.get(1).eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + sharedPlan.getPublicId()
                        + ":" + POSITION_B_ID + ":STOP_LOSS");
        assertThat(published.get(0).payload())
                .contains("\"planPublicId\":\"" + sharedPlan.getPublicId() + "\"")
                .contains("\"positionId\":" + POSITION_A_ID);
        assertThat(published.get(1).payload())
                .contains("\"planPublicId\":\"" + sharedPlan.getPublicId() + "\"")
                .contains("\"positionId\":" + POSITION_B_ID);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(2);
    }

    /** 同一持仓同一计划连续两轮轮询触及止损：进程内去重只发布一次。 */
    @Test
    void samePositionSamePlanRepeatedStopLossPollingPublishesOnce() {
        Position row = ownedPosition(POSITION_A_ID, null, 7L, "LONG");
        givenPositions(row);
        PositionPlan plan = executedPlan(INSTRUMENT, "LONG", "90", "110", null);
        givenExecutedPlans(INSTRUMENT, plan);
        givenMark("85");

        monitor.monitorAccount(account);
        givenMark("84");
        monitor.monitorAccount(account);

        verify(alertEventService, times(1)).publish(any(), any(), any(), any(), any(), any(), any());
        Published published = publish(0);
        assertThat(published.eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + plan.getPublicId()
                        + ":" + POSITION_A_ID + ":STOP_LOSS");
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);
    }

    /** 同一持仓同一计划连续两轮轮询触及止盈：进程内去重只发布一次。 */
    @Test
    void samePositionSamePlanRepeatedTakeProfitPollingPublishesOnce() {
        Position row = ownedPosition(POSITION_A_ID, null, 7L, "LONG");
        givenPositions(row);
        PositionPlan plan = executedPlan(INSTRUMENT, "LONG", "90", "110", null);
        givenExecutedPlans(INSTRUMENT, plan);
        givenMark("115");

        monitor.monitorAccount(account);
        givenMark("116");
        monitor.monitorAccount(account);

        verify(alertEventService, times(1)).publish(any(), any(), any(), any(), any(), any(), any());
        Published published = publish(0);
        assertThat(published.eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + plan.getPublicId()
                        + ":" + POSITION_A_ID + ":TAKE_PROFIT");
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);
    }

    /** 持仓行无 id（未持久化）：拒绝发布、不留去重键；下一轮有了 id 可正常发布。 */
    @Test
    void positionWithoutIdSkipsPublishUntilIdPresent() {
        Position position = new Position(
                ACCOUNT_ID, INSTRUMENT, new BigDecimal("1"), new BigDecimal("100"), null);
        position.setDirection("LONG");
        givenPositions(position);
        PositionPlan plan = givenExecutedPlan("LONG", "90", "110");
        givenMark("85");

        monitor.monitorAccount(account);

        verifyNoInteractions(alertEventService);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isZero();

        position.setId(POSITION_A_ID);
        monitor.monitorAccount(account);

        verify(alertEventService, times(1)).publish(any(), any(), any(), any(), any(), any(), any());
        Published published = publish(0);
        assertThat(published.eventKey())
                .isEqualTo("sl-tp:" + ACCOUNT_ID + ":" + INSTRUMENT + ":" + plan.getPublicId()
                        + ":" + POSITION_A_ID + ":STOP_LOSS");
        assertThat(published.payload()).contains("\"positionId\":" + POSITION_A_ID);
        assertThat(monitor.activeAlertCount(ACCOUNT_ID)).isEqualTo(1);
    }

    /** 最大合法输入：键长恰为 159，小于 alert_events.event_key 的列宽 160；不同持仓键不相等。 */
    @Test
    void stopTakeProfitEventKeyWorstCaseLengthFitsColumnAndKeepsPositionIdentity() {
        String instrument = "I".repeat(64);
        java.util.UUID planPublicId = java.util.UUID.randomUUID();
        String key = PositionRiskMonitor.stopTakeProfitEventKey(
                Long.MAX_VALUE, instrument, planPublicId, Long.MAX_VALUE,
                PositionRiskMonitor.KEY_TAKE_PROFIT);

        assertThat(key).hasSize(159);
        assertThat(key.length()).isLessThan(160);
        assertThat(key).isEqualTo("sl-tp:" + Long.MAX_VALUE + ":" + instrument + ":"
                + planPublicId + ":" + Long.MAX_VALUE + ":TAKE_PROFIT");

        String otherPositionKey = PositionRiskMonitor.stopTakeProfitEventKey(
                Long.MAX_VALUE, instrument, planPublicId, Long.MAX_VALUE - 1,
                PositionRiskMonitor.KEY_TAKE_PROFIT);
        assertThat(otherPositionKey).isNotEqualTo(key);
        assertThat(otherPositionKey.length()).isLessThanOrEqualTo(160);

        java.util.UUID otherPlan = java.util.UUID.randomUUID();
        assertThat(PositionRiskMonitor.stopTakeProfitEventKey(
                Long.MAX_VALUE, instrument, otherPlan, Long.MAX_VALUE,
                PositionRiskMonitor.KEY_TAKE_PROFIT)).isNotEqualTo(key);
    }
}
