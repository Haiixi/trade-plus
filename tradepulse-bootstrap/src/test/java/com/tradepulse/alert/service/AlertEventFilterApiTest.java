package com.tradepulse.alert.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;
import org.springframework.test.web.servlet.MvcResult;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.repo.AlertEventRepository;
import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;

/**
 * 提醒事件筛选、分面与理由详情端到端（需求 §16.7，API §14）：
 * 组合筛选 / total / unreadCount 语义 / 标准分面语义 / 参数非法 400 中文提示 /
 * 越权不可见 / detail 组装（信号、成交、拒单、风控、兜底）/ 落库补全标的与市场 /
 * V46 回填 SQL 的正确性与幂等性。
 */
@SpringBootTest
@AutoConfigureMockMvc
class AlertEventFilterApiTest {

    private static final String PASSWORD = "123456";
    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private AlertEventRepository eventRepository;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private SignalRepository signalRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    private record TestUser(String token, long userId) {
    }

    /** 一组筛选用例的主数据：当前用户 6 条（3 级别 / 6 类型 / 两市场 / 三标的 / 未读 4 条）。 */
    private record Fixture(
            TestUser user,
            TestUser other,
            String instrA,
            String instrB,
            String instrC,
            Instant t1,
            Instant t2,
            Instant t3,
            Instant t4,
            Instant t5,
            Instant t6,
            List<String> publicIds) {
    }

    /** 主数据：user A 6 条 + user B 2 条（不同标的，越权用例校验 A 看不到）。 */
    private Fixture fixture() throws Exception {
        TestUser user = newUser();
        TestUser other = newUser();
        Instant base = Instant.now().truncatedTo(ChronoUnit.SECONDS);
        Instant t1 = base.minus(5, ChronoUnit.DAYS);
        Instant t2 = base.minus(4, ChronoUnit.DAYS);
        Instant t3 = base.minus(3, ChronoUnit.DAYS);
        Instant t4 = base.minus(2, ChronoUnit.DAYS);
        Instant t5 = base.minus(1, ChronoUnit.DAYS);
        Instant t6 = base;

        String instrA = seedInstrument("CN:SPOT:TFA", AssetClass.CN_STOCK, "测试标的甲");
        String instrB = seedInstrument("CN:SPOT:TFB", AssetClass.CN_STOCK, "测试标的乙");
        String instrC = seedInstrument("BINANCE:SPOT:TFC", AssetClass.CRYPTO, "测试标的丙");

        List<String> publicIds = new ArrayList<>();
        // INFO ×3 / CN_STOCK ×4 / unread ×4；q 命中标题（alphasignal）与正文（insufficient、xxqwrr）
        publicIds.add(seedEvent(user.userId(), "SIGNAL_CREATED", "INFO",
                "AlphaSignal 买入测试信号", "正文一", null, instrA, "CN_STOCK", t1, null));
        publicIds.add(seedEvent(user.userId(), "ORDER_FILLED", "INFO",
                "已成交 BUY " + instrA, "数量 200 @ 6.17", null, instrA, "CN_STOCK", t2, null));
        publicIds.add(seedEvent(user.userId(), "RISK_LIMIT_BREACH", "CRITICAL",
                "逼近强平缓冲 " + instrC, "RiskBreach 特殊标记 xxQwRr", null, instrC, "CRYPTO", t3, null));
        publicIds.add(seedEvent(user.userId(), "DAILY_REPORT", "INFO",
                "日报测试", "正文四", null, instrC, "CRYPTO", t4, base.minus(1, ChronoUnit.HOURS)));
        publicIds.add(seedEvent(user.userId(), "SL_TP_TRIGGERED", "WARN",
                "触发止损 " + instrB, "正文五", null, instrB, "CN_STOCK", t5, null));
        publicIds.add(seedEvent(user.userId(), "ORDER_REJECTED", "WARN",
                "订单被拒 " + instrB, "原因：insufficient cash", null, instrB, "CN_STOCK", t6,
                base.minus(2, ChronoUnit.HOURS)));

        // 另一用户的事件：不得出现在 A 的 items 与任何分面里
        String otherInstr1 = seedInstrument("CN:SPOT:TFX", AssetClass.CN_STOCK, "别人的标的");
        String otherInstr2 = seedInstrument("BINANCE:SPOT:TFY", AssetClass.CRYPTO, "别人的币");
        seedEvent(other.userId(), "SIGNAL_CREATED", "INFO",
                "B用户信号-唯一后缀QqZz", "B正文", null, otherInstr1, "CN_STOCK", t2, null);
        seedEvent(other.userId(), "DAILY_REPORT", "INFO",
                "B用户日报-唯一后缀QqZz", "B正文", null, otherInstr2, "CRYPTO", t5,
                base.minus(3, ChronoUnit.HOURS));

        return new Fixture(user, other, instrA, instrB, instrC, t1, t2, t3, t4, t5, t6, publicIds);
    }

    // —— 1. 组合筛选 ——

    @Test
    void levelAndMarketFilter_totalMatchesItems() throws Exception {
        Fixture fx = fixture();

        JsonNode infoOnly = listEvents(fx.user(), "level", "INFO");
        assertThat(infoOnly.path("total").asLong()).isEqualTo(3);
        assertThat(items(infoOnly)).hasSize(3);
        assertThat(values(items(infoOnly), "level")).containsOnly("INFO");

        JsonNode infoCn = listEvents(fx.user(), "level", "INFO", "market", "CN_STOCK");
        assertThat(infoCn.path("total").asLong()).isEqualTo(2);
        assertThat(items(infoCn)).hasSize(2);
        assertThat(values(items(infoCn), "assetClass")).containsOnly("CN_STOCK");

        JsonNode warnCn = listEvents(fx.user(), "level", "WARN", "market", "CN_STOCK");
        assertThat(warnCn.path("total").asLong()).isEqualTo(2);
        assertThat(values(items(warnCn), "eventType")).containsOnly("SL_TP_TRIGGERED", "ORDER_REJECTED");

        JsonNode criticalOnly = listEvents(fx.user(), "level", "CRITICAL");
        assertThat(criticalOnly.path("total").asLong()).isEqualTo(1);
        assertThat(items(criticalOnly).get(0).path("eventType").asString())
                .isEqualTo("RISK_LIMIT_BREACH");
    }

    @Test
    void typeInstrumentAndTimeRangeFilters() throws Exception {
        Fixture fx = fixture();

        assertThat(listEvents(fx.user(), "eventType", "DAILY_REPORT").path("total").asLong()).isEqualTo(1);
        assertThat(listEvents(fx.user(), "instrumentId", fx.instrB()).path("total").asLong())
                .isEqualTo(2);

        // from 含、to 不含：[t2, t4) → 第 2、3 条
        JsonNode range = listEvents(fx.user(), "from", fx.t2().toString(), "to", fx.t4().toString());
        assertThat(range.path("total").asLong()).isEqualTo(2);
        assertThat(values(items(range), "eventType")).containsOnly("ORDER_FILLED", "RISK_LIMIT_BREACH");

        // 边界：from=to → 空
        assertThat(listEvents(fx.user(), "from", fx.t3().toString(), "to", fx.t3().toString()).path("total").asLong())
                .isZero();
        // 只有 to（不含自身）
        assertThat(listEvents(fx.user(), "to", fx.t1().toString()).path("total").asLong()).isZero();
        assertThat(listEvents(fx.user(), "to", fx.t1().plusMillis(1).toString()).path("total").asLong()).isEqualTo(1);
    }

    @Test
    void qSearchHitsTitleAndBody_caseInsensitive_blankMeansNoFilter() throws Exception {
        Fixture fx = fixture();

        JsonNode byTitle = listEvents(fx.user(), "q", "alphasignal");
        assertThat(byTitle.path("total").asLong()).isEqualTo(1);
        assertThat(items(byTitle).get(0).path("eventType").asString()).isEqualTo("SIGNAL_CREATED");

        JsonNode byBody = listEvents(fx.user(), "q", "INSUFFICIENT");
        assertThat(byBody.path("total").asLong()).isEqualTo(1);
        assertThat(items(byBody).get(0).path("eventType").asString()).isEqualTo("ORDER_REJECTED");

        JsonNode byBody2 = listEvents(fx.user(), "q", "xxqwrr");
        assertThat(byBody2.path("total").asLong()).isEqualTo(1);
        assertThat(items(byBody2).get(0).path("eventType").asString()).isEqualTo("RISK_LIMIT_BREACH");

        // 去首尾空白后为空 → 不过滤
        assertThat(listEvents(fx.user(), "q", "  ").path("total").asLong()).isEqualTo(6);
    }

    @Test
    void allFiltersCombined() throws Exception {
        Fixture fx = fixture();
        // 第 6 条：WARN + CN_STOCK + instrB + [t6, +∞) + 标题含「订单被拒」
        JsonNode all = listEvents(fx.user(), "level", "WARN", "market", "CN_STOCK",
                "eventType", "ORDER_REJECTED", "instrumentId", fx.instrB(),
                "from", fx.t6().toString(), "q", "订单被拒");
        assertThat(all.path("total").asLong()).isEqualTo(1);
        assertThat(items(all)).hasSize(1);
        assertThat(items(all).get(0).path("eventType").asString()).isEqualTo("ORDER_REJECTED");

        // 组合后不匹配的：q 换成别的词 → 0
        JsonNode none = listEvents(fx.user(), "level", "WARN", "market", "CN_STOCK",
                "eventType", "ORDER_REJECTED", "instrumentId", fx.instrB(), "q", "alphasignal");
        assertThat(none.path("total").asLong()).isZero();
        assertThat(none.path("items").isEmpty()).isTrue();
    }

    @Test
    void pagination_pageSizeTotal() throws Exception {
        Fixture fx = fixture();

        JsonNode page0 = listEvents(fx.user(), "size", "4", "page", "0");
        assertThat(page0.path("total").asLong()).isEqualTo(6);
        assertThat(items(page0)).hasSize(4);
        assertThat(page0.path("page").asInt()).isZero();
        assertThat(page0.path("size").asInt()).isEqualTo(4);

        JsonNode page1 = listEvents(fx.user(), "size", "4", "page", "1");
        assertThat(items(page1)).hasSize(2);

        // 两页的 publicId 不重叠、合起来等于全集
        List<String> page0Ids = values(items(page0), "publicId");
        List<String> page1Ids = values(items(page1), "publicId");
        assertThat(page0Ids).doesNotContainAnyElementsOf(page1Ids);
        assertThat(page0Ids.size() + page1Ids.size()).isEqualTo(6);

        // created_at 倒序
        List<String> allIds = values(items(listEvents(fx.user(), "size", "10")), "publicId");
        // 事件时间序：t6 > t5 > t4 > t3 > t2 > t1（第 6 条最新）
        assertThat(allIds.get(0)).isEqualTo(fx.publicIds().get(5));
        assertThat(allIds.get(5)).isEqualTo(fx.publicIds().get(0));
    }

    // —— 2. unreadCount 语义 ——

    @Test
    void unreadFilterAndUnreadCountSemantics() throws Exception {
        Fixture fx = fixture();

        // unread=true：items 只剩未读，total 与分页同口径 = 未读条数（B8：否则「下一页」会点出空页）
        JsonNode unreadOnly = listEvents(fx.user(), "unread", "true");
        assertThat(items(unreadOnly)).hasSize(4);
        assertThat(unreadOnly.path("total").asLong()).isEqualTo(4);
        assertThat(unreadOnly.path("unreadCount").asLong()).isEqualTo(4);
        // 与不带 unread 时的 unreadCount 相等
        assertThat(listEvents(fx.user()).path("unreadCount").asLong()).isEqualTo(4);
        // 不带 unread 时 total 仍是全部匹配（6）
        assertThat(listEvents(fx.user()).path("total").asLong()).isEqualTo(6);

        // unreadCount 不受 unread 参数影响、受其它筛选影响
        assertThat(listEvents(fx.user(), "level", "INFO").path("unreadCount").asLong()).isEqualTo(2);
        assertThat(listEvents(fx.user(), "level", "WARN").path("unreadCount").asLong()).isEqualTo(1);
        assertThat(listEvents(fx.user(), "market", "CRYPTO").path("unreadCount").asLong()).isEqualTo(1);
        assertThat(listEvents(fx.user(), "instrumentId", fx.instrB())
                .path("unreadCount").asLong()).isEqualTo(1);

        // unread + 其它筛选叠加：total / items / unreadCount 三者同口径（都是「未读 + 该筛选」）
        JsonNode unreadInfo = listEvents(fx.user(), "unread", "true", "level", "INFO");
        assertThat(items(unreadInfo)).hasSize(2);
        assertThat(unreadInfo.path("total").asLong()).isEqualTo(2);
        assertThat(unreadInfo.path("unreadCount").asLong()).isEqualTo(2);
    }

    // —— 3. 分面 ——

    @Test
    void facets_ignoreOwnDimension_instrumentsLabel() throws Exception {
        Fixture fx = fixture();

        JsonNode noFilter = listEvents(fx.user());
        JsonNode levels = noFilter.path("facets").path("levels");
        assertThat(facetCount(levels, "INFO")).isEqualTo(3);
        assertThat(facetCount(levels, "WARN")).isEqualTo(2);
        assertThat(facetCount(levels, "CRITICAL")).isEqualTo(1);
        assertThat(facetCount(noFilter.path("facets").path("markets"), "CN_STOCK")).isEqualTo(4);
        assertThat(facetCount(noFilter.path("facets").path("markets"), "CRYPTO")).isEqualTo(2);
        assertThat(facetCount(noFilter.path("facets").path("eventTypes"), "SIGNAL_CREATED")).isEqualTo(1);

        // instruments 分面带中文名
        JsonNode instruments = noFilter.path("facets").path("instruments");
        assertThat(instrumentFacetCount(instruments, fx.instrA())).isEqualTo(2);
        assertThat(instrumentFacetLabel(instruments, fx.instrA())).isEqualTo("测试标的甲");
        assertThat(instrumentFacetLabel(instruments, fx.instrC())).isEqualTo("测试标的丙");

        // 带 level=CRITICAL：levels 分面忽略自身维度（仍是全部三档），其余维度只剩 CRITICAL 的世界
        JsonNode critical = listEvents(fx.user(), "level", "CRITICAL");
        JsonNode criticalLevels = critical.path("facets").path("levels");
        assertThat(facetCount(criticalLevels, "INFO")).isEqualTo(3);
        assertThat(facetCount(criticalLevels, "WARN")).isEqualTo(2);
        assertThat(facetCount(criticalLevels, "CRITICAL")).isEqualTo(1);
        assertThat(facetValues(critical.path("facets").path("eventTypes")))
                .containsOnly("RISK_LIMIT_BREACH");
        assertThat(facetValues(critical.path("facets").path("markets"))).containsOnly("CRYPTO");
        assertThat(facetValues(critical.path("facets").path("instruments"))).containsOnly(fx.instrC());
        assertThat(instrumentFacetCount(critical.path("facets").path("instruments"), fx.instrC()))
                .isEqualTo(1);

        // market=CRYPTO 时：markets 分面仍给两个市场的计数，其余维度只剩 CRYPTO
        JsonNode crypto = listEvents(fx.user(), "market", "CRYPTO");
        assertThat(facetCount(crypto.path("facets").path("markets"), "CN_STOCK")).isEqualTo(4);
        assertThat(facetCount(crypto.path("facets").path("markets"), "CRYPTO")).isEqualTo(2);
        assertThat(facetValues(crypto.path("facets").path("levels"))).containsOnly("INFO", "CRITICAL");

        // 越权：分面里没有另一用户的标的
        assertThat(facetValues(instruments)).doesNotContain("CN:SPOT:TFX", "BINANCE:SPOT:TFY");
    }

    // —— 4. 参数非法 → 400 + 中文 messageZh ——

    @Test
    void invalidParams_badRequestWithChineseMessage() throws Exception {
        Fixture fx = fixture();

        assertBadRequest(fx.user(), "只支持 INFO / WARN / CRITICAL", "level", "FOO");
        assertBadRequest(fx.user(), "只支持 CN_STOCK / CRYPTO", "market", "US_STOCK");
        assertBadRequest(fx.user(), "ISO-8601", "from", "昨天");
        assertBadRequest(fx.user(), "ISO-8601", "to", "not-a-time");
        assertBadRequest(fx.user(), "页码不能为负数", "page", "-1");
        assertBadRequest(fx.user(), "每页条数不能为负数", "size", "-5");
    }

    // —— 5. 越权 ——

    @Test
    void cannotSeeOtherUsersEventsOrFacets() throws Exception {
        Fixture fx = fixture();

        JsonNode mine = listEvents(fx.user(), "size", "50");
        assertThat(mine.path("total").asLong()).isEqualTo(6);
        List<String> titles = values(items(mine), "title");
        assertThat(String.join("|", titles)).doesNotContain("B用户");

        // 另一用户的标的筛选 → 0
        assertThat(listEvents(fx.user(), "instrumentId", "CN:SPOT:TFX")
                .path("total").asLong()).isZero();

        // 另一用户看自己的视角
        JsonNode otherView = listEvents(fx.other(), "size", "50");
        assertThat(otherView.path("total").asLong()).isEqualTo(2);
        assertThat(String.join("|", values(items(otherView), "title"))).doesNotContain("AlphaSignal");
    }

    // —— 6. detail 组装 ——

    @Test
    void detail_signalCreated_resolvesStrategyNameAndSide() throws Exception {
        TestUser user = newUser();
        Instant now = Instant.now();
        String instr = seedInstrument("CN:SPOT:TFSG", AssetClass.CN_STOCK, "信号标的");
        Strategy strategy = new Strategy(
                UUID.randomUUID(), user.userId(), "双均线策略X", "CN_STOCK",
                instr, "1d", "ACTIVE", 0, null, now, now);
        strategy.setExecutionJson(Map.of("mode", "OFF"));
        strategy = strategyRepository.save(strategy);
        Signal signal = signalRepository.save(new Signal(
                strategy.getId(), null, null, instr, "1d", "BUY",
                null, now.minus(1, ChronoUnit.HOURS), null, null, now));
        AlertEvent event = eventRepository.save(seedRawEvent(user.userId(), "SIGNAL_CREATED", "INFO",
                "BUY · " + instr + " 1d", "策略在 K 线收盘后发出信号",
                "{\"signalId\":" + signal.getId() + ",\"instrumentId\":\"" + instr + "\""
                        + ",\"interval\":\"1d\"}",
                instr, "CN_STOCK", now, null));

        JsonNode detail = detailOf(user, event);
        assertThat(detail.path("trigger").asString()).isEqualTo("策略在 K 线收盘后给出交易信号");
        Map<String, String> facts = facts(detail);
        assertThat(facts.get("策略")).isEqualTo("双均线策略X");
        assertThat(facts.get("标的")).contains(instr).contains("信号标的");
        assertThat(facts.get("周期")).isEqualTo("1d");
        assertThat(facts.get("方向")).isEqualTo("买入");
        // 信号时间走 time 字段（ISO-8601，前端本地时区格式化），value 为 null
        JsonNode timeFact = factNode(detail, "信号时间");
        assertThat(timeFact).isNotNull();
        assertThat(timeFact.path("time").asString()).isNotBlank();
        assertThat(timeFact.hasNonNull("value")).isFalse();
        assertThat(detail.path("source").asString()).isEqualTo("策略「双均线策略X」");
        assertThat(detail.path("suggestedAction").asString()).contains("行情图").contains("策略仓位");
        JsonNode link = detail.path("links").get(0);
        assertThat(link.path("kind").asString()).isEqualTo("market");
        assertThat(link.path("instrumentId").asString()).isEqualTo(instr);
        assertThat(link.path("interval").asString()).isEqualTo("1d");
    }

    @Test
    void detail_orderFilled_formattedNumbersAndAccount() throws Exception {
        TestUser user = newUser();
        String instr = seedInstrument("CN:SPOT:TFFL", AssetClass.CN_STOCK, "成交标的");
        Account account = accountRepository.save(new Account(
                UUID.randomUUID(), user.userId(), "PAPER", "CN_STOCK", "CNY",
                new BigDecimal("100000"), "主账户", Instant.now()));
        Order order = orderRepository.save(new Order(
                UUID.randomUUID(), account.getId(), instr, "BUY",
                new BigDecimal("200.000000000000000000"), new BigDecimal("6.170000000000000000"),
                "FILLED", "PAPER", "fill-" + UUID.randomUUID(), Instant.now(), Instant.now()));
        AlertEvent event = eventRepository.save(seedRawEvent(user.userId(), "ORDER_FILLED", "INFO",
                "已成交 BUY " + instr, "数量 200.000000000000000000 @ 6.170000000000000000",
                "{\"orderId\":" + order.getId() + "}",
                instr, "CN_STOCK", Instant.now(), null));

        JsonNode detail = detailOf(user, event);
        assertThat(detail.path("trigger").asString()).isEqualTo("订单全部成交");
        Map<String, String> facts = facts(detail);
        assertThat(facts.get("账户")).isEqualTo("主账户");
        assertThat(facts.get("标的")).contains("成交标的");
        assertThat(facts.get("方向")).isEqualTo("买入");
        assertThat(facts.get("成交数量")).isEqualTo("200");
        assertThat(facts.get("成交价")).isEqualTo("6.17 CNY");
        assertThat(facts.get("金额")).isEqualTo("1234 CNY");
        assertThat(facts.get("是否自动执行")).isEqualTo("否");
        assertThat(detail.path("source").asString()).isEqualTo("账户「主账户」· A 股模拟");
        assertThat(detail.path("suggestedAction").asString()).isEqualTo("到模拟盘查看持仓");
        assertThat(detail.path("links").get(0).path("kind").asString()).isEqualTo("paper");
        assertThat(detail.path("links").get(0).path("accountPublicId").asString())
                .isEqualTo(account.getPublicId().toString());
    }

    @Test
    void detail_orderRejected_reasonMappedToChinese() throws Exception {
        TestUser user = newUser();
        String instr = seedInstrument("CN:SPOT:TFRJ", AssetClass.CN_STOCK, "拒单标的");
        Account account = accountRepository.save(new Account(
                UUID.randomUUID(), user.userId(), "PAPER", "CN_STOCK", "CNY",
                new BigDecimal("1000"), "现金不足户", Instant.now()));
        Order order = orderRepository.save(new Order(
                UUID.randomUUID(), account.getId(), instr, "BUY",
                new BigDecimal("100"), new BigDecimal("10"), "REJECTED", "PAPER",
                "rej-" + UUID.randomUUID(), Instant.now(), Instant.now()));
        order.setRejectReason("insufficient cash");
        order = orderRepository.save(order);
        AlertEvent event = eventRepository.save(seedRawEvent(user.userId(), "ORDER_REJECTED", "WARN",
                "订单被拒 BUY " + instr, "原因：insufficient cash",
                "{\"orderId\":" + order.getId() + "}",
                null, null, Instant.now(), null));

        JsonNode detail = detailOf(user, event);
        assertThat(detail.path("trigger").asString()).isEqualTo("订单被拒绝");
        Map<String, String> facts = facts(detail);
        assertThat(facts.get("拒绝原因")).isEqualTo("现金不足");
        assertThat(facts.get("委托数量")).isEqualTo("100");
        assertThat(facts.get("委托价")).isEqualTo("10 CNY");
        assertThat(detail.path("suggestedAction").asString()).contains("检查现金");
        assertThat(detail.path("source").asString()).contains("A 股模拟");
    }

    @Test
    void detail_positionLiquidated_showsDirectionLeverageAndReturnedMargin() throws Exception {
        TestUser user = newUser();
        String instr = seedInstrument("BINANCE:SPOT:TFPL", AssetClass.CRYPTO, "强平标的");
        Account account = accountRepository.save(new Account(
                UUID.randomUUID(), user.userId(), "PAPER", "CRYPTO", "USDT",
                new BigDecimal("1000"), "强平户", Instant.now()));
        String payload = "{\"orderId\":1,\"accountId\":" + account.getId()
                + ",\"instrumentId\":\"" + instr + "\""
                + ",\"direction\":\"SHORT\",\"leverage\":3"
                + ",\"liquidationPrice\":\"150.5\",\"fillPrice\":\"150.5\""
                + ",\"quantity\":\"2\",\"returnedMargin\":\"25.5\"}";
        AlertEvent event = eventRepository.save(seedRawEvent(user.userId(), "POSITION_LIQUIDATED", "CRITICAL",
                "已强平 " + instr, "做空，杠杆 3 倍，强平价 150.5，数量 2，退回保证金 25.5",
                payload, instr, "CRYPTO", Instant.now(), null));

        JsonNode detail = detailOf(user, event);
        assertThat(detail.path("trigger").asString()).isEqualTo("已强平 " + instr);
        Map<String, String> facts = facts(detail);
        assertThat(facts.get("账户")).isEqualTo("强平户");
        assertThat(facts.get("标的")).contains("TFPL").contains("强平标的");
        assertThat(facts.get("方向")).isEqualTo("做空");
        assertThat(facts.get("杠杆")).isEqualTo("3 倍");
        assertThat(facts.get("强平价")).isEqualTo("150.5");
        assertThat(facts.get("成交价")).isEqualTo("150.5");
        assertThat(facts.get("数量")).isEqualTo("2");
        assertThat(facts.get("退回保证金")).isEqualTo("25.5 USDT");
        assertThat(detail.path("suggestedAction").asString()).contains("强平").contains("模拟盘");
        assertThat(detail.path("links").get(0).path("kind").asString()).isEqualTo("position");
    }

    @Test
    void detail_marginWarning_showsBufferFactsAndSuggestsReduceOrAddMargin() throws Exception {
        TestUser user = newUser();
        String instr = seedInstrument("BINANCE:SPOT:TFMW", AssetClass.CRYPTO, "预警标的");
        Account account = accountRepository.save(new Account(
                UUID.randomUUID(), user.userId(), "PAPER", "CRYPTO", "USDT",
                new BigDecimal("1000"), "预警户", Instant.now()));
        String payload = "{\"accountId\":" + account.getId()
                + ",\"instrumentId\":\"" + instr + "\""
                + ",\"direction\":\"LONG\",\"leverage\":2"
                + ",\"markPrice\":\"60.4\",\"liquidationPrice\":\"50.5\""
                + ",\"adversePct\":39.6,\"thresholdPct\":39.6}";
        AlertEvent event = eventRepository.save(seedRawEvent(user.userId(), "MARGIN_WARNING", "WARN",
                "逼近强平：" + instr,
                "标的 " + instr + "（做多，杠杆 2 倍）现价 60.4，强平价 50.5，剩余缓冲 20.0%，请减仓或追加保证金",
                payload, instr, "CRYPTO", Instant.now(), null));

        JsonNode detail = detailOf(user, event);
        assertThat(detail.path("trigger").asString()).isEqualTo("逼近强平：" + instr);
        Map<String, String> facts = facts(detail);
        assertThat(facts.get("方向")).isEqualTo("做多");
        assertThat(facts.get("杠杆")).isEqualTo("2 倍");
        assertThat(facts.get("现价")).isEqualTo("60.4");
        assertThat(facts.get("强平价")).isEqualTo("50.5");
        assertThat(facts.get("不利变动")).isEqualTo("39.6%");
        assertThat(facts.get("告警阈值")).isEqualTo("39.6%");
        assertThat(detail.path("suggestedAction").asString()).contains("减仓").contains("追加保证金");
        assertThat(detail.path("links").get(0).path("kind").asString()).isEqualTo("position");
    }

    @Test
    void detail_riskType_knownKeysChinese_unknownKeysSkipped() throws Exception {
        TestUser user = newUser();
        Account account = accountRepository.save(new Account(
                UUID.randomUUID(), user.userId(), "PAPER", "CN_STOCK", "CNY",
                new BigDecimal("1000"), "风控户", Instant.now()));
        String payload = "{\"accountId\":" + account.getId()
                + ",\"instrumentId\":\"CN:SPOT:TFRK\""
                + ",\"consecutiveRejections\":3"
                + ",\"lastReason\":\"insufficient cash\""
                + ",\"totallyUnknownField\":\"should-not-leak\"}";
        AlertEvent event = eventRepository.save(seedRawEvent(user.userId(), "RISK_LEVEL_CHANGED", "WARN",
                "风险等级变化：MEDIUM → HIGH", "账户风险等级由 MEDIUM 变为 HIGH",
                payload, "CN:SPOT:TFRK", "CN_STOCK", Instant.now(), null));

        JsonNode detail = detailOf(user, event);
        // 触发条件与列表标题同一套读取时人话化（N4），落库标题不改
        assertThat(detail.path("trigger").asString()).isEqualTo("风险等级变化：中风险 → 高风险");
        Map<String, String> facts = facts(detail);
        assertThat(facts.get("账户")).isEqualTo("风控户");
        assertThat(facts.get("连续被拒次数")).isEqualTo("3");
        assertThat(facts.get("最近原因")).isEqualTo("现金不足");
        // 未知键不输出英文字段名
        assertThat(facts).doesNotContainKey("totallyUnknownField");
        assertThat(String.join("|", facts.keySet())).doesNotContain("totallyUnknownField");
        assertThat(detail.path("source").asString()).contains("风控户");
        assertThat(detail.path("links").get(0).path("kind").asString()).isEqualTo("position");
        assertThat(detail.path("links").get(0).path("accountPublicId").asString())
                .isEqualTo(account.getPublicId().toString());
    }

    @Test
    void detail_unknownType_fallbackWithTitleAndDictPayload() throws Exception {
        TestUser user = newUser();
        AlertEvent event = eventRepository.save(seedRawEvent(user.userId(), "TOTALLY_UNKNOWN", "INFO",
                "未知类型标题", "未知类型正文",
                "{\"foo\":\"bar\",\"instrumentId\":\"CN:SPOT:TFUN\"}",
                "CN:SPOT:TFUN", null, Instant.now(), null));

        JsonNode detail = detailOf(user, event);
        assertThat(detail.path("trigger").asString()).isEqualTo("未知类型标题");
        Map<String, String> facts = facts(detail);
        assertThat(facts.get("标的")).isEqualTo("CN:SPOT:TFUN");
        assertThat(facts).doesNotContainKey("foo");
        // B2：兜底来源不再输出事件码，未知类型显示「系统提醒」
        assertThat(detail.path("source").asString()).isEqualTo("系统提醒");
        assertThat(detail.path("suggestedAction").asString()).isEqualTo("查看相关页面了解详情");
        assertThat(detail.path("links").size()).isZero();
    }

    @Test
    void detail_signalDeleted_fallsBackToChineseSourceAndSkipsInternalIds() throws Exception {
        TestUser user = newUser();
        // B2/B7：signalId 指向不存在的信号、事件类型已知——来源用事件中文名；payload 键不泄露
        AlertEvent event = eventRepository.save(seedRawEvent(user.userId(), "SIGNAL_CREATED", "INFO",
                "SELL · CN:SPOT:TFSG2 4h", "历史信号正文",
                "{\"signalId\":987654321,\"instrumentId\":\"CN:SPOT:TFSG2\",\"interval\":\"4h\"}",
                "CN:SPOT:TFSG2", "CN_STOCK", Instant.now(), null));

        JsonNode detail = detailOf(user, event);
        assertThat(detail.path("trigger").asString()).isEqualTo("策略在 K 线收盘后给出交易信号");
        Map<String, String> facts = facts(detail);
        assertThat(facts.get("标的")).isEqualTo("CN:SPOT:TFSG2");
        assertThat(facts.get("周期")).isEqualTo("4h");
        assertThat(facts).doesNotContainKey("信号");
        assertThat(String.join("|", facts.keySet())).doesNotContain("signalId");
        assertThat(detail.path("source").asString()).isEqualTo("信号创建");
    }

    @Test
    void detail_riskChecksDetailHumanized() throws Exception {
        TestUser user = newUser();
        Account account = accountRepository.save(new Account(
                UUID.randomUUID(), user.userId(), "PAPER", "CN_STOCK", "CNY",
                new BigDecimal("1000"), "拦截户", Instant.now()));
        // B5：failedChecks 的 detail 句子残留原始记号（MEDIUM / INTRADAY / R:R / 1.5x）→ 人话化
        String payload = "{\"accountId\":" + account.getId()
                + ",\"instrumentId\":\"CN:SPOT:TFRB\""
                + ",\"failedChecks\":[{\"code\":\"RISK_MAX_ORDER_VALUE\","
                + "\"detail\":\"连亏 2 笔，达到上限 3%（MEDIUM）；R:R 1.2 < 2.0（INTRADAY），敞口 1.5x\"}]}";
        AlertEvent event = eventRepository.save(seedRawEvent(user.userId(), "RISK_LIMIT_BREACH", "WARN",
                "信号订单被风控拦截：CN:SPOT:TFRB BUY 100", "不会生成订单；调整限额或下单数量后下一轮自动重试",
                payload, "CN:SPOT:TFRB", "CN_STOCK", Instant.now(), null));

        JsonNode detail = detailOf(user, event);
        Map<String, String> facts = facts(detail);
        String ruleText = facts.get("触发规则");
        assertThat(ruleText).isNotNull();
        assertThat(ruleText).contains("单笔订单金额超限");
        assertThat(ruleText).contains("中风险");
        assertThat(ruleText).contains("盈亏比 1.2 < 2.0（短线）");
        assertThat(ruleText).contains("敞口 1.5 倍");
        assertThat(ruleText).doesNotContain("MEDIUM");
        assertThat(ruleText).doesNotContain("INTRADAY");
        assertThat(ruleText).doesNotContain("R:R");
        assertThat(ruleText).doesNotContain("1.5x");
    }

    // —— 7. 落库补全 ——

    @Test
    void publishEnrichesInstrumentAndAssetClass() throws Exception {
        Fixture fx = fixture();
        String cnInstrument = seedInstrument("CN:SPOT:TFE", AssetClass.CN_STOCK, "补全标的");

        // a) payload 带 instrumentId：直接取 + 按标的查 instruments
        JsonNode enriched = postPublish(fx.user(), "SIGNAL_CREATED", null,
                "{\"instrumentId\":\"" + cnInstrument + "\",\"interval\":\"1d\"}");
        assertThat(enriched.path("instrumentId").asString()).isEqualTo(cnInstrument);
        assertThat(enriched.path("assetClass").asString()).isEqualTo("CN_STOCK");

        // b) payload 只有 orderId（JSON 字符串）：查订单取标的，再按标的查市场
        Account cryptoAccount = accountRepository.save(new Account(
                UUID.randomUUID(), fx.user().userId(), "PAPER", "CRYPTO", "USDT",
                new BigDecimal("10"), "补全币户", Instant.now()));
        String cryptoInstrument = seedInstrument("BINANCE:SPOT:TFD", AssetClass.CRYPTO, "补全币");
        Order order = orderRepository.save(new Order(
                UUID.randomUUID(), cryptoAccount.getId(), cryptoInstrument, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "FILLED", "PAPER",
                "enrich-" + UUID.randomUUID(), Instant.now(), Instant.now()));
        JsonNode byOrder = postPublish(fx.user(), "ORDER_FILLED", null,
                "{\"orderId\":\"" + order.getId() + "\"}");
        assertThat(byOrder.path("instrumentId").asString()).isEqualTo(cryptoInstrument);
        assertThat(byOrder.path("assetClass").asString()).isEqualTo("CRYPTO");

        // c) payload 只有 accountId：标的为 null、市场经账户补
        JsonNode byAccount = postPublish(fx.user(), "RISK_LEVEL_CHANGED", null,
                "{\"accountId\":" + cryptoAccount.getId() + "}");
        assertThat(byAccount.path("instrumentId").isNull()).isTrue();
        assertThat(byAccount.path("assetClass").asString()).isEqualTo("CRYPTO");

        // d) payload 非法 JSON：不影响写入，两列为 null
        JsonNode broken = postPublish(fx.user(), "DAILY_REPORT", null, "broken{json");
        assertThat(broken.path("instrumentId").isNull()).isTrue();
        assertThat(broken.path("assetClass").isNull()).isTrue();
    }

    // —— 8. V46 回填 SQL ——

    @Test
    void backfillSql_correctAndIdempotent() throws Exception {
        Fixture fx = fixture();
        String backfillInstrument = seedInstrument("CN:SPOT:TFBF", AssetClass.CN_STOCK, "回填标的");

        Account backfillAccount = accountRepository.save(new Account(
                UUID.randomUUID(), fx.user().userId(), "PAPER", "CRYPTO", "USDT",
                new BigDecimal("5"), "回填账户", Instant.now()));
        // 订单标的没有 instruments 行 → 回填后 asset_class 应经 orders 侧拿不到（payload 无 accountId）
        String orderInstrumentNoRow = "BINANCE:SPOT:BFNOINSTR";
        Order backfillOrder = orderRepository.save(new Order(
                UUID.randomUUID(), backfillAccount.getId(), orderInstrumentNoRow, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "FILLED", "PAPER",
                "bf-" + UUID.randomUUID(), Instant.now(), Instant.now()));

        TestUser other = newUser();
        // 历史行（直插 alert_events，instrument_id / asset_class 为 NULL）
        UUID rowSignal = insertHistoricalEvent(fx.user().userId(), "SIGNAL_CREATED",
                "{\"signalId\":1,\"instrumentId\":\"" + backfillInstrument + "\",\"interval\":\"1d\"}");
        UUID rowOrder = insertHistoricalEvent(fx.user().userId(), "ORDER_FILLED",
                "{\"orderId\":\"" + backfillOrder.getId() + "\"}");
        UUID rowAccount = insertHistoricalEvent(fx.user().userId(), "RISK_LEVEL_CHANGED",
                "{\"accountId\":" + backfillAccount.getId() + "}");
        UUID rowBroken = insertHistoricalEvent(fx.user().userId(), "ORDER_FILLED",
                "not a json {{{");
        UUID rowOther = insertHistoricalEvent(other.userId(), "SIGNAL_CREATED",
                "{\"instrumentId\":\"" + backfillInstrument + "\"}");
        // B6：orderId / accountId 超过 18 位纯数字、非数字串——回填语句必须不报错且保持 NULL
        UUID rowBigOrder = insertHistoricalEvent(fx.user().userId(), "ORDER_FILLED",
                "{\"orderId\":\"12345678901234567890123\"}");
        UUID rowBadOrder = insertHistoricalEvent(fx.user().userId(), "ORDER_FILLED",
                "{\"orderId\":\"abc\"}");
        UUID rowBigAccount = insertHistoricalEvent(fx.user().userId(), "RISK_LEVEL_CHANGED",
                "{\"accountId\":\"98765432109876543210987\"}");
        UUID rowBadAccount = insertHistoricalEvent(fx.user().userId(), "RISK_LEVEL_CHANGED",
                "{\"accountId\":\"xyz\"}");

        runBackfillUpdates();

        assertThat(column(rowSignal, "instrument_id")).isEqualTo(backfillInstrument);
        assertThat(column(rowSignal, "asset_class")).isEqualTo("CN_STOCK");
        // 订单事件：payload 的 orderId 是字符串也能经 orders 关联
        assertThat(column(rowOrder, "instrument_id")).isEqualTo(orderInstrumentNoRow);
        // 该标的无 instruments 行、payload 无 accountId → asset_class 保持 null（契约如此）
        assertThat(column(rowOrder, "asset_class")).isNull();
        // accountId 事件：经账户补市场
        assertThat(column(rowAccount, "instrument_id")).isNull();
        assertThat(column(rowAccount, "asset_class")).isEqualTo("CRYPTO");
        // 非法 JSON：安全跳过
        assertThat(column(rowBroken, "instrument_id")).isNull();
        assertThat(column(rowBroken, "asset_class")).isNull();
        // 另一用户的历史行同样被回填（回填是全表的，但接口层按 user 隔离）
        assertThat(column(rowOther, "instrument_id")).isEqualTo(backfillInstrument);
        assertThat(column(rowOther, "asset_class")).isEqualTo("CN_STOCK");
        // B6：超 18 位纯数字 / 非数字串——无保护 ::bigint 会报错使部署失败，CASE 防护后安全跳过
        assertThat(column(rowBigOrder, "instrument_id")).isNull();
        assertThat(column(rowBigOrder, "asset_class")).isNull();
        assertThat(column(rowBadOrder, "instrument_id")).isNull();
        assertThat(column(rowBadOrder, "asset_class")).isNull();
        assertThat(column(rowBigAccount, "instrument_id")).isNull();
        assertThat(column(rowBigAccount, "asset_class")).isNull();
        assertThat(column(rowBadAccount, "instrument_id")).isNull();
        assertThat(column(rowBadAccount, "asset_class")).isNull();

        // 幂等：再执行一遍，结果不变、异常行仍不报错
        runBackfillUpdates();
        assertThat(column(rowSignal, "instrument_id")).isEqualTo(backfillInstrument);
        assertThat(column(rowSignal, "asset_class")).isEqualTo("CN_STOCK");
        assertThat(column(rowOrder, "instrument_id")).isEqualTo(orderInstrumentNoRow);
        assertThat(column(rowOrder, "asset_class")).isNull();
        assertThat(column(rowAccount, "asset_class")).isEqualTo("CRYPTO");
        assertThat(column(rowOther, "asset_class")).isEqualTo("CN_STOCK");
        assertThat(column(rowBigOrder, "instrument_id")).isNull();
        assertThat(column(rowBadOrder, "instrument_id")).isNull();
        assertThat(column(rowBigAccount, "asset_class")).isNull();
        assertThat(column(rowBadAccount, "asset_class")).isNull();
    }

    // —— 9. 历史标题读取时改写（B1；落库文本不改，只认两种已知格式） ——

    @Test
    void titleHumanizedForHistoricFormats_readTimeOnly() throws Exception {
        TestUser user = newUser();
        Instant now = Instant.now();
        // 两个生产样本格式：历史信号标题 / 历史订单标题（方向大小写混合）
        String idSignal = seedEvent(user.userId(), "SIGNAL_CREATED", "INFO",
                "BUY · CN:SPOT:TFH1 1d", "历史信号标题", null, null, null, now, null);
        String idOrder = seedEvent(user.userId(), "ORDER_REJECTED", "WARN",
                "订单被拒 SELL BINANCE:SWAP:TFH2", "历史订单标题", null, null, null, now, null);
        // 不匹配的历史标题原样返回（含新格式的中文标题）
        String idKept = seedEvent(user.userId(), "SL_TP_TRIGGERED", "WARN",
                "触发止损 CN:SPOT:TFH3", "不匹配标题", null, null, null, now, null);
        String idNew = seedEvent(user.userId(), "ORDER_FILLED", "INFO",
                "已成交 买入 TFH4", "新格式标题", null, null, null, now, null);

        JsonNode page = listEvents(user, "size", "10");
        assertThat(titleOf(page, idSignal)).isEqualTo("买入 · TFH1 1d");
        assertThat(titleOf(page, idOrder)).isEqualTo("订单被拒 卖出 TFH2");
        assertThat(titleOf(page, idKept)).isEqualTo("触发止损 CN:SPOT:TFH3");
        assertThat(titleOf(page, idNew)).isEqualTo("已成交 买入 TFH4");
    }

    /**
     * N2/N4（2026-12-08）：历史标题 / 正文里残留的原始码值（LOW/MEDIUM/HIGH、{@code 1.5x}、{@code R:R}）
     * 在读取视图层人话化——列表标题 / 正文与理由详情的「触发条件」同一口径；落库文本保持原样。
     */
    @Test
    void residualCodesInTitleAndBodyHumanized_readTimeOnly() throws Exception {
        TestUser user = newUser();
        Instant now = Instant.now();
        // payload 带 accountId：走风控类 riskDetail 分支（触发条件取标题的那条路径）
        AlertEvent event = eventRepository.save(seedRawEvent(user.userId(), "RISK_LIMIT_BREACH", "CRITICAL",
                "风险等级变化：MEDIUM → HIGH",
                "账户风险等级由 MEDIUM 变为 HIGH；当前敞口 1.5x，保证金占用 22.83%",
                "{\"accountId\":1}", null, null, now, null));
        String publicId = event.getPublicId().toString();

        JsonNode page = listEvents(user, "size", "10");
        JsonNode item = null;
        for (JsonNode candidate : items(page)) {
            if (candidate.path("publicId").asString().equals(publicId)) {
                item = candidate;
                break;
            }
        }
        assertThat(item).as("列表里找不到事件 " + publicId).isNotNull();
        assertThat(item.path("title").asString()).isEqualTo("风险等级变化：中风险 → 高风险");
        assertThat(item.path("body").asString())
                .contains("账户风险等级由 中风险 变为 高风险")
                .contains("当前敞口 1.5 倍")
                .doesNotContain("MEDIUM").doesNotContain("HIGH")
                .doesNotContain("1.5x");

        // N4：理由详情的「触发条件」不再显示落库原始标题（与列表标题同一口径）
        JsonNode detail = detailOf(user, event);
        assertThat(detail.path("trigger").asString()).isEqualTo("风险等级变化：中风险 → 高风险");
        assertThat(detail.path("trigger").asString())
                .doesNotContain("MEDIUM").doesNotContain("HIGH");

        // 只改读取视图：落库文本保持原样
        AlertEvent stored = eventRepository.findById(event.getId()).orElseThrow();
        assertThat(stored.getTitle()).isEqualTo("风险等级变化：MEDIUM → HIGH");
        assertThat(stored.getBody()).contains("MEDIUM").contains("1.5x");
    }

    // —— 复用工具 ——

    /** 列表查询：key/value 成对传参（用 param() 避免 MockMvc 不解码百分号编码的问题）。 */
    private JsonNode listEvents(TestUser user, String... params) throws Exception {
        MockHttpServletRequestBuilder builder = get("/api/v1/alert-events")
                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()));
        for (int i = 0; i + 1 < params.length; i += 2) {
            builder.param(params[i], params[i + 1]);
        }
        MvcResult result = mockMvc.perform(builder)
                .andExpect(status().isOk())
                .andReturn();
        return readJson(result);
    }

    private JsonNode detailOf(TestUser user, AlertEvent event) throws Exception {
        JsonNode page = listEvents(user, "size", "50");
        for (JsonNode item : page.path("items")) {
            if (item.path("publicId").asString().equals(event.getPublicId().toString())) {
                return item.path("detail");
            }
        }
        throw new IllegalStateException("列表里找不到事件 " + event.getPublicId());
    }

    /** 在列表里按 publicId 找条目并返回其 title；找不到返回 null。 */
    private static String titleOf(JsonNode page, String publicId) {
        for (JsonNode item : page.path("items")) {
            if (item.path("publicId").asString().equals(publicId)) {
                return item.path("title").asString();
            }
        }
        return null;
    }

    private JsonNode postPublish(TestUser user, String eventType, String level, String payload)
            throws Exception {
        StringBuilder body = new StringBuilder();
        body.append("{\"eventType\":\"").append(eventType).append("\"");
        if (level != null) {
            body.append(",\"level\":\"").append(level).append("\"");
        }
        if (payload != null) {
            body.append(",\"payload\":\"")
                    .append(payload.replace("\\", "\\\\").replace("\"", "\\\""))
                    .append("\"");
        }
        body.append("}");
        MvcResult result = mockMvc.perform(
                        post("/api/v1/alert-events/test-publish")
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body.toString()))
                .andExpect(status().isOk())
                .andReturn();
        return readJson(result);
    }

    private void assertBadRequest(TestUser user, String messageZhPart, String... params) throws Exception {
        MockHttpServletRequestBuilder builder = get("/api/v1/alert-events")
                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()));
        for (int i = 0; i + 1 < params.length; i += 2) {
            builder.param(params[i], params[i + 1]);
        }
        MvcResult result = mockMvc.perform(builder)
                .andExpect(status().isBadRequest())
                .andReturn();
        JsonNode body = readJson(result);
        assertThat(body.path("code").asString()).isEqualTo("VALIDATION_ERROR");
        assertThat(body.path("messageZh").asString()).contains(messageZhPart);
    }

    private AlertEvent seedRawEvent(
            long userId, String type, String level, String title, String body,
            String payload, String instrumentId, String assetClass, Instant createdAt, Instant readAt) {
        AlertEvent event = AlertEvent.of(userId, "", type, AlertLevel.parse(level), title, body, payload);
        event.setInstrumentId(instrumentId);
        event.setAssetClass(assetClass);
        event.setCreatedAt(createdAt);
        event.setReadAt(readAt);
        return event;
    }

    private String seedEvent(
            long userId, String type, String level, String title, String body,
            String payload, String instrumentId, String assetClass, Instant createdAt, Instant readAt) {
        return eventRepository
                .save(seedRawEvent(userId, type, level, title, body, payload,
                        instrumentId, assetClass, createdAt, readAt))
                .getPublicId()
                .toString();
    }

    /** 建标的行（幂等）；调用方必须用本测试唯一的代码，避免与其它用例的名称断言冲突。 */
    private String seedInstrument(String instrumentId, AssetClass assetClass, String name) {
        Instant now = Instant.now();
        if (instrumentRepository.findByInstrumentId(instrumentId).isEmpty()) {
            instrumentRepository.save(new Instrument(
                    instrumentId, assetClass, assetClass == AssetClass.CN_STOCK ? "CN" : "BINANCE",
                    instrumentId, name, null,
                    assetClass == AssetClass.CN_STOCK ? "CNY" : "USDT", "SPOT", "ACTIVE", now, now));
        }
        return instrumentId;
    }

    /** 直插一条历史事件行（绕过 Hibernate），instrument_id / asset_class 留 NULL。 */
    private UUID insertHistoricalEvent(long userId, String eventType, String payload) {
        UUID publicId = UUID.randomUUID();
        jdbcTemplate.update(
                "INSERT INTO alert_events (public_id, user_id, event_key, event_type, level, title,"
                        + " body, payload, status, attempts, aggregated_count, created_at)"
                        + " VALUES (?, ?, '', ?, ?, '回填测试', '回填测试正文', ?, 'INBOX_ONLY', 0, 1, NOW())",
                publicId, userId, eventType, "INFO", payload);
        return publicId;
    }

    /** 读取迁移文件文本并只执行其中的 UPDATE 语句（跳过 ALTER / CREATE INDEX / COMMENT）。 */
    private void runBackfillUpdates() throws Exception {
        String sql = new String(
                getClass().getResourceAsStream("/db/migration/V46__alert_events_filters.sql")
                        .readAllBytes(),
                StandardCharsets.UTF_8);
        for (String statement : sql.split(";")) {
            String trimmed = stripCommentLines(statement).trim();
            if (trimmed.regionMatches(true, 0, "UPDATE", 0, "UPDATE".length())) {
                jdbcTemplate.execute(trimmed);
            }
        }
    }

    private static String stripCommentLines(String fragment) {
        StringBuilder sb = new StringBuilder();
        for (String line : fragment.split("\n", -1)) {
            if (line.trim().startsWith("--")) {
                continue;
            }
            sb.append(line).append('\n');
        }
        return sb.toString();
    }

    private Map<String, Object> row(UUID publicId) {
        return jdbcTemplate.queryForMap(
                "SELECT instrument_id, asset_class FROM alert_events WHERE public_id = ?",
                publicId);
    }

    private String column(UUID publicId, String columnName) {
        Object value = row(publicId).get(columnName);
        return value == null ? null : String.valueOf(value);
    }

    private TestUser newUser() throws Exception {
        String email = "alertfilter-" + UUID.randomUUID() + "@tradepulse.local";
        MvcResult result = mockMvc.perform(
                        post("/api/v1/auth/register")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + email + "\",\"password\":\"" + PASSWORD + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        String token = readJson(result).path("accessToken").asString();
        User user = userRepository.findByEmailIgnoreCase(email).orElseThrow();
        return new TestUser(token, user.getId());
    }

    private static List<JsonNode> items(JsonNode listResponse) {
        List<JsonNode> result = new ArrayList<>();
        listResponse.path("items").forEach(result::add);
        return result;
    }

    private static List<String> values(List<JsonNode> nodes, String field) {
        return nodes.stream().map(node -> node.path(field).asString()).toList();
    }

    /** 分面数组的 value 列表。 */
    private static List<String> facetValues(JsonNode facetArray) {
        List<String> result = new ArrayList<>();
        facetArray.forEach(entry -> result.add(entry.path("value").asString()));
        return result;
    }

    private static long facetCount(JsonNode facetArray, String value) {
        for (JsonNode entry : facetArray) {
            if (entry.path("value").asString().equals(value)) {
                return entry.path("count").asLong();
            }
        }
        return -1;
    }

    private static long instrumentFacetCount(JsonNode instruments, String value) {
        for (JsonNode entry : instruments) {
            if (entry.path("value").asString().equals(value)) {
                return entry.path("count").asLong();
            }
        }
        return -1;
    }

    private static String instrumentFacetLabel(JsonNode instruments, String value) {
        for (JsonNode entry : instruments) {
            if (entry.path("value").asString().equals(value)) {
                return entry.path("label").asString();
            }
        }
        return null;
    }

    /** label → value（只收 value 非空的条目；time-only 条目不进这个 map）。 */
    private static Map<String, String> facts(JsonNode detail) {
        Map<String, String> result = new LinkedHashMap<>();
        detail.path("facts").forEach(fact -> {
            if (fact.hasNonNull("value")) {
                result.put(fact.path("label").asString(), fact.path("value").asString());
            }
        });
        return result;
    }

    /** 按标签找事实条目（含 time-only 条目）；找不到返回 null。 */
    private static JsonNode factNode(JsonNode detail, String label) {
        for (JsonNode fact : detail.path("facts")) {
            if (fact.path("label").asString().equals(label)) {
                return fact;
            }
        }
        return null;
    }

    private static String bearer(String token) {
        return "Bearer " + token;
    }

    private static JsonNode readJson(MvcResult result) throws java.io.UnsupportedEncodingException {
        return MAPPER.readTree(result.getResponse().getContentAsString(StandardCharsets.UTF_8));
    }
}
