package com.tradepulse.position.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.position.domain.Side;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.domain.ShadowSettlement;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;

import tools.jackson.databind.json.JsonMapper;

/**
 * 影子订单（需求 §15.3 Q7）：结算纯函数（止损 / 止盈 / 同根双触发保守按止损 / 到期）+
 * 查询接口的用户隔离与汇总口径。
 */
@SpringBootTest
@AutoConfigureMockMvc
class ShadowOrderTest {

    /** 本类全部数据走用例内独占注册的用户，不使用共享种子用户（测试卫生，T1）。 */

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ShadowOrderRepository shadowOrderRepository;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private SignalRepository signalRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    private final JsonMapper jsonMapper = JsonMapper.builder().build();

    // —— 结算纯函数 ——

    private static final ShadowSettlement.Bar BAR =
            new ShadowSettlement.Bar(new BigDecimal("105"), new BigDecimal("95"), new BigDecimal("101"));

    @Test
    void longStopLossClosesAtStopPrice() {
        ShadowSettlement.Outcome outcome = ShadowSettlement.applyBar(
                Side.LONG, new BigDecimal("100"), new BigDecimal("98"), new BigDecimal("120"),
                new BigDecimal("2"), 0, 200, BAR);

        assertThat(outcome).isNotNull();
        assertThat(outcome.closeReason()).isEqualTo("STOP");
        assertThat(outcome.closePrice().compareTo(new BigDecimal("98"))).isZero();
        assertThat(outcome.pnl().compareTo(new BigDecimal("-4"))).isZero();
        assertThat(outcome.returnPct().compareTo(new BigDecimal("-2.00000000"))).isZero();
        assertThat(outcome.barsHeld()).isEqualTo(1);
    }

    @Test
    void shortStopLossMirrors() {
        ShadowSettlement.Outcome outcome = ShadowSettlement.applyBar(
                Side.SHORT, new BigDecimal("100"), new BigDecimal("104"), new BigDecimal("80"),
                new BigDecimal("2"), 3, 200, BAR);

        assertThat(outcome.closeReason()).isEqualTo("STOP");
        assertThat(outcome.closePrice().compareTo(new BigDecimal("104"))).isZero();
        assertThat(outcome.pnl().compareTo(new BigDecimal("-8"))).isZero();
        assertThat(outcome.barsHeld()).isEqualTo(4);
    }

    @Test
    void targetHitClosesAtTargetPrice() {
        ShadowSettlement.Outcome outcome = ShadowSettlement.applyBar(
                Side.LONG, new BigDecimal("100"), new BigDecimal("90"), new BigDecimal("105"),
                new BigDecimal("1"), 5, 200, BAR);

        assertThat(outcome.closeReason()).isEqualTo("TARGET");
        assertThat(outcome.closePrice().compareTo(new BigDecimal("105"))).isZero();
        assertThat(outcome.pnl().compareTo(new BigDecimal("5"))).isZero();
    }

    @Test
    void shortTargetHitMirrors() {
        ShadowSettlement.Outcome outcome = ShadowSettlement.applyBar(
                Side.SHORT, new BigDecimal("100"), new BigDecimal("110"), new BigDecimal("95"),
                null, 0, 200, BAR);

        assertThat(outcome.closeReason()).isEqualTo("TARGET");
        assertThat(outcome.closePrice().compareTo(new BigDecimal("95"))).isZero();
        // 数量未知 → pnl 为空，收益率照算
        assertThat(outcome.pnl()).isNull();
        assertThat(outcome.returnPct().compareTo(new BigDecimal("5.00000000"))).isZero();
    }

    /** 同一根 K 线止损与止盈都触发：保守按止损。 */
    @Test
    void sameBarStopAndTargetConservativelyTakesStop() {
        // BAR：high 105 触及止盈 105、low 95 触及止损 95 → 按止损
        ShadowSettlement.Outcome outcome = ShadowSettlement.applyBar(
                Side.LONG, new BigDecimal("100"), new BigDecimal("95"), new BigDecimal("105"),
                new BigDecimal("2"), 0, 200, BAR);

        assertThat(outcome.closeReason()).isEqualTo("STOP");
        assertThat(outcome.closePrice().compareTo(new BigDecimal("95"))).isZero();
    }

    @Test
    void noTriggerKeepsHoldingUntilMaxBarsThenClosesAtBarClose() {
        // 未触发（止损 90 / 止盈 130 都在 BAR 范围外）→ 继续持有
        assertThat(ShadowSettlement.applyBar(
                Side.LONG, new BigDecimal("100"), new BigDecimal("90"), new BigDecimal("130"),
                new BigDecimal("1"), 0, 200, BAR)).isNull();

        // 无止损 / 止盈：持有到 maxBars 根 → 按当根收盘价结算
        ShadowSettlement.Outcome outcome = ShadowSettlement.applyBar(
                Side.LONG, new BigDecimal("100"), null, null,
                new BigDecimal("3"), 199, 200, BAR);

        assertThat(outcome).isNotNull();
        assertThat(outcome.closeReason()).isEqualTo("MAX_HOLDING");
        assertThat(outcome.closePrice().compareTo(BAR.close())).isZero();
        assertThat(outcome.pnl().compareTo(new BigDecimal("3"))).isZero();
        assertThat(outcome.barsHeld()).isEqualTo(200);
    }

    // —— 查询接口：用户隔离与汇总 ——

    @Test
    void listIsolatesUsersAndSummarizes() throws Exception {
        // 两个全新注册用户：汇总断言不受共享库里其他测试造的影子影响
        RegisteredUser userA = registerUser();
        RegisteredUser userB = registerUser();

        Strategy strategyA = newStrategy(userA.userId());
        Strategy strategyB = newStrategy(userB.userId());

        ShadowOrder open = shadowOrderRepository.save(shadow(
                userA.userId(), strategyA, "OPEN-IT", ShadowOrder.Reason.MANUAL, null));
        ShadowOrder loss = shadowOrderRepository.save(closed(
                shadow(userA.userId(), strategyA, "LOSS-IT", ShadowOrder.Reason.AUTO_REJECTED, "被拒"),
                new BigDecimal("-50"), new BigDecimal("-10")));
        ShadowOrder win = shadowOrderRepository.save(closed(
                shadow(userA.userId(), strategyA, "WIN-IT", ShadowOrder.Reason.LIVE_NOT_SUPPORTED, null),
                new BigDecimal("100"), new BigDecimal("20")));
        ShadowOrder other = shadowOrderRepository.save(shadow(
                userB.userId(), strategyB, "OTHER-IT", ShadowOrder.Reason.MANUAL, null));
        // A2：数量未知（pnl 恒空）的 CLOSED 影子按 returnPct=+5 计入胜负，不影响 totalPnl
        ShadowOrder retOnly = shadowOrderRepository.save(closedReturnOnly(
                shadow(userA.userId(), strategyA, "RET-IT", ShadowOrder.Reason.MANUAL, null),
                new BigDecimal("5")));

        // 用户 A：只见自己的 4 条；汇总 open=1 / closed=3 / 2 胜 1 负（按 returnPct 符号）/
        // 总盈亏仍 50（数量未知的行不加 pnl）/ 均收益率 (-10+20+5)/3 = 5%
        MvcResult resultA = mockMvc.perform(get("/api/v1/shadow-orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + userA.token()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(4))
                .andExpect(jsonPath("$.summary.open").value(1))
                .andExpect(jsonPath("$.summary.closed").value(3))
                .andExpect(jsonPath("$.summary.wins").value(2))
                .andExpect(jsonPath("$.summary.losses").value(1))
                .andExpect(jsonPath("$.summary.winRate").value("0.6667"))
                // Decimals.money 口径：保留至少一位小数
                .andExpect(jsonPath("$.summary.totalPnl").value("50.0"))
                .andExpect(jsonPath("$.summary.avgReturnPct").value("5.0"))
                .andReturn();
        String bodyA = resultA.getResponse().getContentAsString();
        assertThat(bodyA).contains(open.getPublicId().toString(), retOnly.getPublicId().toString());
        assertThat(bodyA).doesNotContain(other.getPublicId().toString());

        // 状态过滤：items 只含 CLOSED，汇总仍按全量口径
        mockMvc.perform(get("/api/v1/shadow-orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + userA.token())
                        .param("status", "CLOSED"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(3))
                .andExpect(jsonPath("$.summary.open").value(1))
                .andExpect(jsonPath("$.summary.closed").value(3));

        // 用户 B：只见自己的 1 条
        mockMvc.perform(get("/api/v1/shadow-orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + userB.token()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(1))
                .andExpect(jsonPath("$.summary.open").value(1))
                .andExpect(jsonPath("$.summary.closed").value(0));
    }

    // —— 辅助 ——

    private ShadowOrder shadow(Long userId, Strategy strategy, String instrumentId,
                               ShadowOrder.Reason reason, String detail) {
        return ShadowOrder.open(
                userId, null, strategy.getId(), null,
                newSignal(strategy, instrumentId), null,
                instrumentId, "1d", "SWING", Side.LONG,
                new BigDecimal("100"), new BigDecimal("90"), new BigDecimal("130"),
                null, null, reason, detail);
    }

    /** 信号 id 是 shadow_orders 的唯一键：每条影子挂独立信号（signals 约束 strategy XOR book）。 */
    private Long newSignal(Strategy strategy, String instrumentId) {
        return signalRepository.save(new com.tradepulse.strategy.domain.Signal(
                strategy.getId(), null, null, instrumentId, "1d", "BUY",
                BigDecimal.ONE, Instant.now().minusSeconds(120), java.util.Map.of(),
                "shadow-test", Instant.now())).getId();
    }

    private Strategy newStrategy(Long userId) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "shadow-it-" + UUID.randomUUID(), "CRYPTO",
                "BINANCE:SPOT:SHD" + UUID.randomUUID().toString().substring(0, 6).toUpperCase(),
                "1d", "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
        return strategyRepository.save(strategy);
    }

    /** 只带收益率（无数量 → 无 pnl）的 CLOSED 影子：胜负按 returnPct 符号计入（A2 口径）。 */
    private static ShadowOrder closedReturnOnly(ShadowOrder shadow, BigDecimal returnPct) {
        shadow.setStatus(ShadowOrder.Status.CLOSED.name());
        shadow.setCloseReason(ShadowOrder.CloseReason.MAX_HOLDING.name());
        shadow.setClosePrice(new BigDecimal("101"));
        shadow.setClosedAt(Instant.now());
        shadow.setPnl(null);
        shadow.setReturnPct(returnPct);
        return shadow;
    }

    private static ShadowOrder closed(ShadowOrder shadow, BigDecimal pnl, BigDecimal returnPct) {
        shadow.setStatus(ShadowOrder.Status.CLOSED.name());
        shadow.setCloseReason(ShadowOrder.CloseReason.MAX_HOLDING.name());
        shadow.setClosePrice(new BigDecimal("101"));
        shadow.setClosedAt(Instant.now());
        shadow.setPnl(pnl);
        shadow.setReturnPct(returnPct);
        return shadow;
    }

    private record RegisteredUser(String token, Long userId) {
    }

    private RegisteredUser registerUser() throws Exception {
        String email = "shadow-it-" + UUID.randomUUID() + "@tradepulse.test";
        mockMvc.perform(
                        org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post(
                                        "/api/v1/auth/register")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                .andExpect(status().isCreated());
        MvcResult result = mockMvc.perform(
                        org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post(
                                        "/api/v1/auth/login")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                .andExpect(status().isOk())
                .andReturn();
        String token = jsonField(result, "accessToken");
        return new RegisteredUser(token,
                userRepository.findByEmailIgnoreCase(email).orElseThrow().getId());
    }

    private static String jsonField(MvcResult result, String field) throws Exception {
        String json = result.getResponse().getContentAsString();
        String needle = "\"" + field + "\":\"";
        int start = json.indexOf(needle);
        if (start < 0) {
            throw new IllegalStateException("Field not found: " + field + " in " + json);
        }
        start += needle.length();
        int end = json.indexOf('"', start);
        return json.substring(start, end);
    }
}
