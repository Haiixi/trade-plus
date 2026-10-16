package com.tradepulse.agent;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import com.tradepulse.agent.service.AgentToolService;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.indicator.dto.response.CustomIndicatorResponse;
import com.tradepulse.indicator.repo.CustomIndicatorRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

/**
 * 自定义指标三件套工具（list/get/create）直连 invoke 验证——LLM 编排链路
 * （tool-call 解析→invoke→回灌）由 AgentToolCallingApiTest 覆盖，这里只测
 * 参数装配与 CustomIndicatorService 的衔接。
 */
@SpringBootTest(properties = "tradepulse.python-runtime.base-url=http://127.0.0.1:59999")
class AgentIndicatorToolsTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    private static final String VALID_SOURCE = """
            META = {
                "overlay": True,
                "warmup": 5,
                "params": [{"key": "n", "type": "int", "default": 3, "min": 2, "max": 50}],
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
    private AgentToolService toolService;

    @Autowired
    private CustomIndicatorRepository customIndicatorRepository;

    @Test
    void create_list_get_roundTrip() {
        AuthUserPrincipal principal = loginPrincipal();
        UUID createdId = null;
        try {
            CustomIndicatorResponse response =
                    (CustomIndicatorResponse)
                            toolService.invoke(
                                    principal,
                                    AgentToolService.CREATE_INDICATOR,
                                    Map.of(
                                            "name", "Agent动量",
                                            "description", "由 agent 工具创建",
                                            "sourceText", VALID_SOURCE));
            assertThat(response.status()).isEqualTo("ACTIVE");
            assertThat(response.params()).hasSize(1);
            final UUID created = response.publicId();
            createdId = created;

            @SuppressWarnings("unchecked")
            List<CustomIndicatorResponse> listed =
                    (List<CustomIndicatorResponse>)
                            toolService.invoke(principal, AgentToolService.LIST_CUSTOM_INDICATORS, Map.of());
            assertThat(listed).extracting(CustomIndicatorResponse::publicId).contains(created);

            CustomIndicatorResponse fetched =
                    (CustomIndicatorResponse)
                            toolService.invoke(
                                    principal,
                                    AgentToolService.GET_CUSTOM_INDICATOR,
                                    Map.of("publicId", created.toString()));
            assertThat(fetched.sourceText()).contains("def compute(ctx)");
        } finally {
            if (createdId != null) {
                final UUID created = createdId;
                customIndicatorRepository.deleteById(
                        customIndicatorRepository.findAll().stream()
                                .filter(i -> i.getPublicId().equals(created))
                                .findFirst()
                                .orElseThrow()
                                .getId());
            }
        }
    }

    @Test
    void create_rejectsPineMispasteThroughAgentPath() {
        AuthUserPrincipal principal = loginPrincipal();
        Map<String, Object> pine =
                Map.of(
                        "name", "误贴",
                        "sourceText", "//@version=5\nindicator(\"T\")\nplot(close)\n");

        assertThatThrownBy(
                        () ->
                                toolService.invoke(
                                        principal, AgentToolService.CREATE_INDICATOR, pine))
                .isInstanceOf(ApiException.class)
                .satisfies(
                        ex ->
                                assertThat(((ApiException) ex).getCode())
                                        .isEqualTo(ErrorCode.VALIDATION_ERROR))
                .hasMessageContaining("导入转译");
    }

    @Test
    void get_rejectsMalformedUuid() {
        AuthUserPrincipal principal = loginPrincipal();
        assertThatThrownBy(
                        () ->
                                toolService.invoke(
                                        principal,
                                        AgentToolService.GET_CUSTOM_INDICATOR,
                                        Map.of("publicId", "not-a-uuid")))
                .isInstanceOf(ApiException.class)
                .hasMessageContaining("UUID");
    }

    @Autowired
    private org.springframework.jdbc.core.JdbcTemplate jdbcTemplate;

    private AuthUserPrincipal loginPrincipal() {
        // 种子账号（CustomIndicatorApiTest 同款）：查库拿 userId，绕开 MockMvc 登录
        Long userId =
                jdbcTemplate.queryForObject(
                        "SELECT id FROM users WHERE email = ?", Long.class, SEED_EMAIL);
        return new AuthUserPrincipal(
                UUID.nameUUIDFromBytes(SEED_EMAIL.getBytes()), userId, UserRole.USER, 1);
    }
}
