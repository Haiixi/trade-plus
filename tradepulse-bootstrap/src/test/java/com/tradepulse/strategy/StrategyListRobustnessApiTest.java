package com.tradepulse.strategy;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Instant;
import java.util.UUID;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;

/**
 * 策略列表健壮性（T2）：用户名下存在没有任何版本行的策略（脏数据 / 手工修库 / 写入半途失败）
 * 时，GET /api/v1/strategies 仍 200 并返回其余正常策略——只跳过缺版本的那条，不整体 404。
 * 详情 / 保存路径的严格校验（requireLatestVersion）不在本用例范围。
 * 用独占注册用户，结束后清理，不给共享库留脏数据。
 */
@SpringBootTest
@AutoConfigureMockMvc
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class StrategyListRobustnessApiTest {

    private static final String CLASS_EMAIL = "strategy-list-robustness@test.local";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private TransactionTemplate transactionTemplate;

    @Autowired
    private jakarta.persistence.EntityManager entityManager;

    private Long userId;
    private String goodPublicId;
    private String barePublicId;

    @BeforeAll
    void setUp() throws Exception {
        cleanup();
        userId = registerUser();
        goodPublicId = createStrategyViaApi();
        barePublicId = insertVersionlessStrategy();
    }

    @AfterAll
    void tearDown() {
        cleanup();
    }

    @Test
    void listSkipsVersionlessStrategyAndReturnsOthers() throws Exception {
        String token = loginAccessToken();

        // 用户策略排最前：items[0] 是唯一一条正常策略；列表 200（修复前因缺版本行整体 404）
        MvcResult result = mockMvc.perform(
                        get("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[0].publicId").value(goodPublicId))
                .andExpect(jsonPath("$.items[0].ladderLevel").value("L0"))
                .andReturn();
        // 缺版本行的策略不应出现在列表里（平台内置策略仍在，此处只断言本用户的两条）
        String body = result.getResponse().getContentAsString();
        assertThat(body).doesNotContain(barePublicId);
    }

    // —— 辅助 ——

    /** 按依赖顺序删除本类的策略与用户（版本行随策略 CASCADE；无账号 / 订阅 / 信号可留）。 */
    private void cleanup() {
        // 策略删除连带版本（CASCADE）；refresh_sessions / strategies 对 users 无级联，按序先删
        transactionTemplate.executeWithoutResult(status -> {
            userRepository.findByEmailIgnoreCase(CLASS_EMAIL).ifPresent(user -> {
                entityManager.createQuery(
                                "DELETE FROM RefreshSession r WHERE r.user.id = :uid")
                        .setParameter("uid", user.getId()).executeUpdate();
                strategyRepository.findByUserIdOrderByUpdatedAtDesc(user.getId())
                        .forEach(strategyRepository::delete);
            });
        });
        transactionTemplate.executeWithoutResult(status ->
                userRepository.findByEmailIgnoreCase(CLASS_EMAIL).ifPresent(userRepository::delete));
    }

    private Long registerUser() {
        String email = CLASS_EMAIL;
        try {
            mockMvc.perform(
                            post("/api/v1/auth/register")
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                    .andExpect(status().isCreated());
        } catch (Exception ex) {
            throw new IllegalStateException("注册独占用户失败", ex);
        }
        return userRepository.findByEmailIgnoreCase(email).orElseThrow().getId();
    }

    private String loginAccessToken() throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/auth/login")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + CLASS_EMAIL + "\",\"password\":\"secret1\"}"))
                .andExpect(status().isOk())
                .andReturn();
        return jsonField(result, "accessToken");
    }

    private String createStrategyViaApi() throws Exception {
        String token = loginAccessToken();
        MvcResult created = mockMvc.perform(
                        post("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"robust-list-%s","assetClass":"CRYPTO","dialect":"PYTHON",
                                         "sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                                        """
                                                .formatted(UUID.randomUUID().toString().substring(0, 8))))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andReturn();
        return jsonField(created, "publicId");
    }

    /** 直接插一条没有任何版本行的策略（模拟脏数据；API 创建的必有版本行）。 */
    private String insertVersionlessStrategy() {
        Strategy bare = new Strategy(
                UUID.randomUUID(), userId, "robust-list-bare-" + UUID.randomUUID().toString().substring(0, 8),
                "CRYPTO", null, null, "ACTIVE", 0, null, Instant.now(), Instant.now());
        bare.setExecutionJson(ExecutionConfigFactory.defaultOff());
        return strategyRepository.save(bare).getPublicId().toString();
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
