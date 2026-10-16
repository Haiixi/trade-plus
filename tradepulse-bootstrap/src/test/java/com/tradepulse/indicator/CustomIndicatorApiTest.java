package com.tradepulse.indicator;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.indicator.IndicatorParams;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.indicator.repo.CustomIndicatorRepository;

@SpringBootTest(properties = "tradepulse.python-runtime.base-url=http://127.0.0.1:59999")
@AutoConfigureMockMvc
class CustomIndicatorApiTest {

    // base-url 指向死端口：强制 IndicatorRuntimeClient 走子进程通道，测试行为确定
    // （HTTP 通道由 runtime/python 的 FastAPI TestClient 测试覆盖）。

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    private static final String VALID_SOURCE = """
            META = {
                "overlay": False,
                "warmup": 10,
                "params": [{"key": "n", "type": "int", "default": 5, "min": 2, "max": 50}],
                "series": [{"key": "sma", "type": "line", "color": "#f0b90b"}],
            }

            def compute(ctx):
                bars = ctx["bars"]
                n = int(ctx["params"]["n"])
                out = []
                for i in range(len(bars)):
                    if i + 1 < n:
                        continue
                    window = [float(b["close"]) for b in bars[i + 1 - n : i + 1]]
                    out.append({"openTime": bars[i]["openTime"], "values": {"sma": sum(window) / n}})
                return out
            """;

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private CustomIndicatorRepository customIndicatorRepository;

    @Autowired
    private com.tradepulse.indicator.support.CustomIndicatorSeriesCache seriesCache;

    @Test
    void create_validSource_persistsActiveWithMeta() throws Exception {
        String token = loginAccessToken();
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/custom-indicators")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"name\":\"我的SMA\",\"description\":\"测试\","
                                                        + "\"sourceText\":"
                                                        + jsonString(VALID_SOURCE) + "}"))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("ACTIVE"))
                        .andExpect(jsonPath("$.overlay").value(false))
                        .andExpect(jsonPath("$.warmup").value(10))
                        .andExpect(jsonPath("$.params[0].key").value("n"))
                        .andExpect(jsonPath("$.series[0].key").value("sma"))
                        .andExpect(jsonPath("$.lastError").value(org.hamcrest.Matchers.nullValue()))
                        .andReturn();
        String publicId = jsonField(result, "publicId");

        mockMvc.perform(
                        get("/api/v1/custom-indicators/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.name").value("我的SMA"));

        mockMvc.perform(
                        delete("/api/v1/custom-indicators/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
    }

    @Test
    void create_invalidSource_persistsErrorWithMessage() throws Exception {
        String token = loginAccessToken();
        String badSource = "META = {'series': [{'key': 'a'}]}";

        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/custom-indicators")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"name\":\"坏指标\",\"sourceText\":"
                                                        + jsonString(badSource) + "}"))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("ERROR"))
                        .andExpect(jsonPath("$.lastError").isNotEmpty())
                        .andReturn();
        String publicId = jsonField(result, "publicId");

        // ERROR 状态的指标计算序列 → 409
        mockMvc.perform(
                        get("/api/v1/custom-indicators/" + publicId + "/series")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", "CN:SPOT:600000.SH")
                                .param("interval", "1d"))
                .andExpect(status().isConflict());

        // 修复后 update → ACTIVE
        mockMvc.perform(
                        put("/api/v1/custom-indicators/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"sourceText\":" + jsonString(VALID_SOURCE) + "}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"));

        customIndicatorRepository.deleteById(
                customIndicatorRepository
                        .findAll()
                        .stream()
                        .filter(i -> i.getPublicId().toString().equals(publicId))
                        .findFirst()
                        .orElseThrow()
                        .getId());
    }

    @Test
    void series_computesPointsAlignedToSeededCandles() throws Exception {
        String instrumentId = "CN:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        seedInstrumentAndCandles(instrumentId, 40);
        String token = loginAccessToken();
        String publicId = createIndicator(token, "序列测试", VALID_SOURCE);

        mockMvc.perform(
                        get("/api/v1/custom-indicators/" + publicId + "/series")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("limit", "10")
                                .param("n", "5"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.indicator.name").value("序列测试"))
                .andExpect(jsonPath("$.series[0].key").value("sma"))
                .andExpect(jsonPath("$.points.length()").value(10))
                // closes are 10..49; last 5-bar mean = mean(45..49) = 47（Python float 除法 → "47.0"）
                .andExpect(jsonPath("$.points[9].values.sma").value("47.0"));

        // 参数越界 → 400
        mockMvc.perform(
                        get("/api/v1/custom-indicators/" + publicId + "/series")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("n", "99"))
                .andExpect(status().isBadRequest());

        // int 参数传小数 → 400（评审修复：不再静默截断）
        mockMvc.perform(
                        get("/api/v1/custom-indicators/" + publicId + "/series")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("n", "5.5"))
                .andExpect(status().isBadRequest());

        // NaN 绕过 min/max → 400（评审修复）
        mockMvc.perform(
                        get("/api/v1/custom-indicators/" + publicId + "/series")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("n", "NaN"))
                .andExpect(status().isBadRequest());

        // 跨用户 → 404（实体不可见）
        String otherToken = registerAndLogin();
        mockMvc.perform(
                        get("/api/v1/custom-indicators/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isNotFound());

        cleanupIndicator(token, publicId);
    }

    @Test
    void create_pineScriptMispaste_rejected400AndNotPersisted() throws Exception {
        String token = loginAccessToken();
        long before = customIndicatorRepository.count();
        // 用户真实踩坑形态： //@version 头 + © 版权注释
        String pine =
                "//@version=5\n// © some author\nindicator(\"My RSI\", overlay=false)\n"
                        + "plot(ta.rsi(close, 14))\n";

        mockMvc.perform(
                        post("/api/v1/custom-indicators")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"name\":\"误贴\",\"sourceText\":"
                                        + jsonString(pine) + "}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.message").value(org.hamcrest.Matchers.containsString("导入转译")));

        assertThat(customIndicatorRepository.count()).isEqualTo(before);

        // 无 //@version 头、仅 declaration 语句的 Pine 同样拦截
        String barePine = "study(\"Old Script\")\nplot(close)\n";
        mockMvc.perform(
                        post("/api/v1/custom-indicators")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"name\":\"误贴2\",\"sourceText\":"
                                        + jsonString(barePine) + "}"))
                .andExpect(status().isBadRequest());

        // 编辑器试跑（不落库路径）同受守卫保护
        mockMvc.perform(
                        post("/api/v1/custom-indicators/validate")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"sourceText\":" + jsonString(pine) + "}"))
                .andExpect(status().isBadRequest());

        assertThat(customIndicatorRepository.count()).isEqualTo(before);
    }

    @Test
    void update_pineScriptMispaste_rejected400KeepsOriginal() throws Exception {
        String token = loginAccessToken();
        String publicId = createIndicator(token, "守卫更新测试", VALID_SOURCE);

        String pine = "//@version=5\nstrategy(\"Bot\", overlay=true)\n";
        mockMvc.perform(
                        put("/api/v1/custom-indicators/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"sourceText\":" + jsonString(pine) + "}"))
                .andExpect(status().isBadRequest());

        // 原指标未被改坏
        mockMvc.perform(
                        get("/api/v1/custom-indicators/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.sourceText").value(VALID_SOURCE));

        cleanupIndicator(token, publicId);
    }

    @Test
    void create_pythonWithPineLookalikes_notBlocked() throws Exception {
        String token = loginAccessToken();
        // 近邻模式：Python 注释里提到 //@version、名为 strategy 的赋值、字符串含 © —— 均应放行
        String tricky =
                "# ported manually, original used //@version=5\n"
                        + "strategy = \"momentum\"\n"
                        + "CREDIT = \"© me\"\n"
                        + VALID_SOURCE;

        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/custom-indicators")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"name\":\"近邻模式\",\"sourceText\":"
                                                + jsonString(tricky) + "}"))
                        .andExpect(status().isCreated())
                        .andReturn();
        cleanupIndicator(token, jsonField(result, "publicId"));
    }

    @Test
    void series_secondCallHitsCache_andNewCandleInvalidates() throws Exception {
        String instrumentId = "CN:SPOT:CI" + UUID.randomUUID().toString().substring(0, 8);
        seedInstrumentAndCandles(instrumentId, 40);
        String token = loginAccessToken();
        String publicId = createIndicator(token, "缓存测试", VALID_SOURCE);
        long missesBefore = seriesCache.misses();
        long hitsBefore = seriesCache.hits();

        // 第一次：未命中（真实计算）
        mockMvc.perform(
                        get("/api/v1/custom-indicators/" + publicId + "/series")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("limit", "10"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.points.length()").value(10));
        assertThat(seriesCache.misses()).isEqualTo(missesBefore + 1);

        // 第二次同参：命中缓存，内容一致
        mockMvc.perform(
                        get("/api/v1/custom-indicators/" + publicId + "/series")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("limit", "10"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.points.length()").value(10))
                .andExpect(jsonPath("$.points[9].values.sma").value("47.0"));
        assertThat(seriesCache.hits()).isEqualTo(hitsBefore + 1);

        // 参数不同 → 键不同 → 未命中
        mockMvc.perform(
                        get("/api/v1/custom-indicators/" + publicId + "/series")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("limit", "10")
                                .param("n", "7"))
                .andExpect(status().isOk());
        assertThat(seriesCache.misses()).isEqualTo(missesBefore + 2);

        // 落一根新 K 线 → 锚点变化 → 重算，末点更新
        // 种子 40 根（closes 10..49，末根 2026-08-09）；追加 2026-08-10 close=50：
        // limit=10 的末 5 根 = 46,47,48,49,50 → SMA=48.0
        Instant now = Instant.now();
        candleRepository.save(
                new Candle(
                        instrumentId,
                        "CN",
                        "1d",
                        Instant.parse("2026-08-10T00:00:00Z"),
                        BigDecimal.valueOf(50),
                        BigDecimal.valueOf(50),
                        BigDecimal.valueOf(50),
                        BigDecimal.valueOf(50),
                        BigDecimal.valueOf(1),
                        "TEST",
                        now,
                        now));
        mockMvc.perform(
                        get("/api/v1/custom-indicators/" + publicId + "/series")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("limit", "10"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.points[9].values.sma").value("48.0"));
        assertThat(seriesCache.misses()).isEqualTo(missesBefore + 3);

        cleanupIndicator(token, publicId);
    }

    @Test
    void validate_endpoint_reportsStatusWithoutPersisting() throws Exception {
        String token = loginAccessToken();
        long before = customIndicatorRepository.count();

        mockMvc.perform(
                        post("/api/v1/custom-indicators/validate")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"sourceText\":" + jsonString(VALID_SOURCE) + "}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("OK"))
                .andExpect(jsonPath("$.meta.params[0].key").value("n"));

        assertThat(customIndicatorRepository.count()).isEqualTo(before);
    }

    @Test
    void builtins_returnsSixBasicIndicatorsWithTypeAndOverlay() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/custom-indicators/builtins")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.length()").value(6))
                .andExpect(jsonPath("$[0].key").value("MA"))
                .andExpect(jsonPath("$[0].type").value("BASIC"))
                .andExpect(jsonPath("$[0].overlay").value(true))
                // 参数文本与 IndicatorParams 常量派生一致（防目录与计算器漂移）
                .andExpect(jsonPath("$[0].params[0].value")
                        .value(IndicatorParams.MA_FAST + "/" + IndicatorParams.MA_MID + "/"
                                + IndicatorParams.MA_SLOW))
                .andExpect(jsonPath("$[3].key").value("MACD"))
                .andExpect(jsonPath("$[3].overlay").value(false))
                .andExpect(jsonPath("$[3].params[0].value")
                        .value(IndicatorParams.MACD_FAST + "/" + IndicatorParams.MACD_SLOW + "/"
                                + IndicatorParams.MACD_SIGNAL))
                .andExpect(jsonPath("$[3].series[2].type").value("histogram"))
                .andExpect(jsonPath("$[5].key").value("RSI"))
                .andExpect(jsonPath("$[5].series[0].key").value("rsi"));
    }

    @Test
    void builtins_withoutToken_returns401() throws Exception {
        mockMvc.perform(get("/api/v1/custom-indicators/builtins"))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void cloneTemplate_allSixBuiltins_renderAndCreateAsActive() throws Exception {
        String token = loginAccessToken();
        List<String> created = new java.util.ArrayList<>();
        for (String key : List.of("MA", "EMA", "BOLL", "MACD", "KDJ", "RSI")) {
            String source = fetchTemplateSource(token, key, Map.of());
            created.add(createIndicator(token, key + " 副本", source));
        }
        for (String publicId : created) {
            cleanupIndicator(token, publicId);
        }
        // 目录应带可编辑参数规格（复制表单用）
        mockMvc.perform(
                        get("/api/v1/custom-indicators/builtins")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[0].paramSpecs.length()").value(3))
                .andExpect(jsonPath("$[0].paramSpecs[0].key").value("fast"))
                .andExpect(jsonPath("$[5].paramSpecs.length()").value(1));
    }

    @Test
    void cloneTemplate_paramOverrides_andValidation() throws Exception {
        String token = loginAccessToken();

        // 参数覆盖渲染 + 创建成功 + defaults 反映覆盖值
        String source = fetchTemplateSource(token, "MACD", Map.of("fast", "5", "signal", "7"));
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/custom-indicators")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"name\":\"MACD副本\",\"sourceText\":"
                                                + jsonString(source) + "}"))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("ACTIVE"))
                        .andExpect(jsonPath("$.params.length()").value(3))
                        .andReturn();
        // fast=5、signal=7、slow 默认 26（字段序 key→type→default）
        String body = result.getResponse().getContentAsString();
        assertThat(body).contains("\"key\":\"fast\",\"type\":\"int\",\"default\":5");
        assertThat(body).contains("\"key\":\"slow\",\"type\":\"int\",\"default\":26");
        assertThat(body).contains("\"key\":\"signal\",\"type\":\"int\",\"default\":7");
        cleanupIndicator(token, jsonField(result, "publicId"));

        // 越界 → 400
        mockMvc.perform(
                        get("/api/v1/custom-indicators/builtins/RSI/template")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("period", "999"))
                .andExpect(status().isBadRequest());

        // int 传小数 → 400
        mockMvc.perform(
                        get("/api/v1/custom-indicators/builtins/RSI/template")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("period", "14.5"))
                .andExpect(status().isBadRequest());

        // 未知 key → 400
        mockMvc.perform(
                        get("/api/v1/custom-indicators/builtins/NOPE/template")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isBadRequest());
    }

    private String fetchTemplateSource(String token, String key, Map<String, String> params)
            throws Exception {
        StringBuilder url = new StringBuilder("/api/v1/custom-indicators/builtins/" + key + "/template");
        if (!params.isEmpty()) {
            url.append('?');
            url.append(params.entrySet().stream()
                    .map(e -> e.getKey() + "=" + e.getValue())
                    .collect(java.util.stream.Collectors.joining("&")));
        }
        MvcResult result =
                mockMvc.perform(
                                get(url.toString())
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .andExpect(status().isOk())
                        .andReturn();
        // sourceText 含大量转义引号，需正规 JSON 解析（朴素 indexOf 会截断）
        return tools.jackson.databind.json.JsonMapper.builder()
                .build()
                .readTree(result.getResponse().getContentAsString())
                .path("sourceText")
                .asString();
    }

    @Test
    void transpile_pineScript_returnsSourceAndCreatesActiveIndicator() throws Exception {
        String token = loginAccessToken();
        String pine = "//@version=5\nindicator(\"My RSI\", overlay=false)\n"
                + "len = input.int(14, minval=1)\n"
                + "plot(ta.rsi(close, len), \"RSI\")\n";

        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/custom-indicators/transpile")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"dialect\":\"AUTO\",\"sourceText\":"
                                                + jsonString(pine) + "}"))
                        .andExpect(status().isOk())
                        .andExpect(jsonPath("$.status").value("OK"))
                        .andReturn();
        String source = tools.jackson.databind.json.JsonMapper.builder()
                .build()
                .readTree(result.getResponse().getContentAsString())
                .path("sourceText")
                .asString();
        assertThat(source).contains("def compute(ctx)");

        // 产物直接保存 → ACTIVE
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/custom-indicators")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"name\":\"My RSI\",\"sourceText\":"
                                                + jsonString(source) + "}"))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("ACTIVE"))
                        .andReturn();
        cleanupIndicator(token, jsonField(created, "publicId"));
    }

    @Test
    void transpile_invalidDialectAndSource() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/custom-indicators/transpile")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"dialect\":\"TDX_LIKE\",\"sourceText\":\"x = 1\"}"))
                .andExpect(status().isBadRequest());

        mockMvc.perform(
                        post("/api/v1/custom-indicators/transpile")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"dialect\":\"AUTO\",\"sourceText\":\"\"}"))
                .andExpect(status().isBadRequest());

        // AUTO 无法识别 → 200 + FAILED 状态透传
        mockMvc.perform(
                        post("/api/v1/custom-indicators/transpile")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"dialect\":\"AUTO\",\"sourceText\":\"x = 1 + 2\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("FAILED"));

        mockMvc.perform(post("/api/v1/custom-indicators/transpile")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"dialect\":\"AUTO\",\"sourceText\":\"x\"}"))
                .andExpect(status().isUnauthorized());
    }

    // ------------------------------------------------------------------

    private void seedInstrumentAndCandles(String instrumentId, int count) {
        Instant now = Instant.parse("2026-08-01T07:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        instrumentId.substring(7),
                        "Custom Indicator Test",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));
        Instant base = Instant.parse("2026-07-01T00:00:00Z");
        for (int i = 0; i < count; i++) {
            BigDecimal close = BigDecimal.valueOf(10 + i);
            candleRepository.save(
                    new Candle(
                            instrumentId,
                            "CN",
                            "1d",
                            base.plusSeconds(i * 86400L),
                            close,
                            close,
                            close,
                            close,
                            BigDecimal.valueOf(1000),
                            "TEST",
                            now,
                            now));
        }
    }

    private String createIndicator(String token, String name, String source) throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/custom-indicators")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"name\":\"" + name + "\",\"sourceText\":"
                                                        + jsonString(source) + "}"))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("ACTIVE"))
                        .andReturn();
        return jsonField(result, "publicId");
    }

    private void cleanupIndicator(String token, String publicId) throws Exception {
        mockMvc.perform(
                        delete("/api/v1/custom-indicators/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
    }

    private String registerAndLogin() throws Exception {
        String email = "ci-" + UUID.randomUUID().toString().substring(0, 8) + "@test.local";
        mockMvc.perform(
                        post("/api/v1/auth/register")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"email\":\"" + email + "\",\"password\":\"secret123\"}"))
                .andExpect(status().isCreated());
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\"" + email
                                                        + "\",\"password\":\"secret123\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        return jsonField(result, "accessToken");
    }

    private String loginAccessToken() throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\"" + SEED_EMAIL + "\",\"password\":\""
                                                        + SEED_PASSWORD + "\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        return jsonField(result, "accessToken");
    }

    private static String jsonString(String raw) {
        StringBuilder sb = new StringBuilder("\"");
        for (char c : raw.toCharArray()) {
            switch (c) {
                case '"' -> sb.append("\\\"");
                case '\\' -> sb.append("\\\\");
                case '\n' -> sb.append("\\n");
                case '\r' -> sb.append("\\r");
                case '\t' -> sb.append("\\t");
                default -> {
                    if (c < 0x20) {
                        sb.append(String.format("\\u%04x", (int) c));
                    } else {
                        sb.append(c);
                    }
                }
            }
        }
        return sb.append('"').toString();
    }

    private static String jsonField(MvcResult result, String field) throws Exception {
        String json = result.getResponse().getContentAsString();
        String needle = "\"" + field + "\":\"";
        int start = json.indexOf(needle);
        assertThat(start).as("field %s in %s", field, json).isGreaterThanOrEqualTo(0);
        start += needle.length();
        int end = json.indexOf('"', start);
        return json.substring(start, end);
    }
}
