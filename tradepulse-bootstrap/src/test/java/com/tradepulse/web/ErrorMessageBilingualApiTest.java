package com.tradepulse.web;

import static org.hamcrest.Matchers.containsString;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

/**
 * 错误体双语机制（需求 §15.7 D3 / §15.1 Q3）：{code, message, messageZh?}。
 *
 * <ul>
 *   <li>(a) 业务错误：message 保持英文原文不变（英文模式与既有测试依赖），
 *       messageZh 非空且含中文；</li>
 *   <li>(b) 校验错误：message 仍是「字段名 + 默认英文消息」，messageZh 用简体中文
 *       插值校验注解默认消息模板（字段名 + 中文）；</li>
 *   <li>(c) 无 messageZh 的错误（position 包，本批未处理）：响应体不含 messageZh 键
 *       （@JsonInclude(NON_NULL)，无中文消息时错误体与旧格式逐字节一致）；</li>
 *   <li>(d) 畸形 JSON 请求体 → 400 / VALIDATION_ERROR，带中文消息；</li>
 *   <li>(e) query 参数类型不匹配（?page=abc）→ 400，带含参数名的中文消息。</li>
 * </ul>
 */
@SpringBootTest
@AutoConfigureMockMvc
class ErrorMessageBilingualApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    /** (a) 英文 message 的业务错误：message 原文不变 + messageZh 含中文。 */
    @Test
    void businessError_messageUnchanged_andMessageZhPresent() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"zh-err","assetClass":"CN_STOCK","dialect":"BOGUS","sourceText":"x"}
                                        """))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                // 与改动前完全一致的英文 message
                .andExpect(jsonPath("$.message")
                        .value("dialect must be PYTHON|PINE_LIKE|PINE_SCRIPT|AISCRIPT"))
                .andExpect(jsonPath("$.messageZh", containsString("dialect")))
                .andExpect(jsonPath("$.messageZh", containsString("必须是")));
    }

    /** (b) 校验错误：message 保持「字段 + 默认英文消息」，messageZh 为字段名 + 中文默认消息。 */
    @Test
    void validationError_messageKeepsFormat_andMessageZhLocalized() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":" ","assetClass":"CN_STOCK","dialect":"PYTHON","sourceText":"x"}
                                        """))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value("name must not be blank"))
                .andExpect(jsonPath("$.messageZh", containsString("name")))
                .andExpect(jsonPath("$.messageZh", containsString("不能为空")));
    }

    /** (c) 未带中文消息的错误（position 包，本批未处理）：响应体没有 messageZh 键。 */
    @Test
    void errorWithoutMessageZh_keyAbsentFromPayload() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/risk/limits?accountPublicId=not-a-uuid")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value("accountPublicId 非法"))
                .andExpect(jsonPath("$.messageZh").doesNotExist());
    }

    /** (d) 畸形 JSON 请求体：统一错误体 + 中文消息。 */
    @Test
    void malformedJsonBody_returns400WithMessageZh() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"name\": not-json"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value("malformed JSON request body"))
                .andExpect(jsonPath("$.messageZh", containsString("请求体")));
    }

    /** (e) query 参数类型不匹配：400 + 含参数名的中文消息。 */
    @Test
    void typeMismatchParameter_returns400WithParameterNameInMessageZh() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/position-plans?page=abc")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value("parameter 'page' has an invalid value"))
                .andExpect(jsonPath("$.messageZh", containsString("page")))
                .andExpect(jsonPath("$.messageZh", containsString("取值无效")));
    }

    private String loginAccessToken() throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\""
                                                        + SEED_EMAIL
                                                        + "\",\"password\":\""
                                                        + SEED_PASSWORD
                                                        + "\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        return jsonField(result, "accessToken");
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
