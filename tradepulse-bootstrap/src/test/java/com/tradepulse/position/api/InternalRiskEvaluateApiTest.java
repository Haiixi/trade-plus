package com.tradepulse.position.api;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

/** 内部风控评估：未配置 tradepulse.internal-token 时端点不可用（404）。 */
@SpringBootTest
@AutoConfigureMockMvc
class InternalRiskEvaluateApiTest {

    @Autowired
    private MockMvc mockMvc;

    @Test
    void evaluate_withoutConfiguredToken_returns404() throws Exception {
        mockMvc.perform(
                        post("/internal/v1/risk/evaluate")
                                .header(InternalRiskController.TOKEN_HEADER, "any-token")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"accountId":1,"instrumentId":"CN:SPOT:000001.SZ",
                                         "side":"BUY","qty":"1","price":"10",
                                         "stop":null,"leverage":null,"period":null,"source":"SIGNAL"}
                                        """))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("NOT_FOUND"));
    }
}
