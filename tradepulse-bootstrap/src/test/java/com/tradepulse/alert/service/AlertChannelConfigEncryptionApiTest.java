package com.tradepulse.alert.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.alert.domain.AlertChannel;
import com.tradepulse.alert.repo.AlertChannelRepository;

/** 渠道配置加密端到端：API 写入落密文、列表脱敏容错、存量明文迁移幂等（设计 §8）。 */
@SpringBootTest
@AutoConfigureMockMvc
class AlertChannelConfigEncryptionApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    /** 回环不可达地址（127.0.0.1:1），不再使用真实 open.feishu.cn 域名。 */
    private static final String PLAIN_CONFIG =
            "{\"webhookUrl\":\"http://127.0.0.1:1/alert-it-abc123\",\"secret\":\"app-secret-xyz\"}";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private AlertChannelRepository channelRepository;

    @Autowired
    private AlertChannelConfigMigrator migrator;

    @Autowired
    private AlertChannelCrypto channelCrypto;

    private final List<String> createdPublicIds = new ArrayList<>();

    @AfterEach
    void cleanupCreatedChannels() {
        // 清理本测试创建的渠道，避免污染共享 Testcontainers 库
        for (AlertChannel channel : channelRepository.findAll()) {
            if (createdPublicIds.contains(channel.getPublicId().toString())) {
                channelRepository.delete(channel);
            }
        }
        createdPublicIds.clear();
    }

    @Test
    void createAndUpdate_storeSealedConfig() throws Exception {
        String token = loginAccessToken();
        String publicId = createChannel(token);

        AlertChannel channel = byPublicId(publicId);
        assertThat(channel.getConfig()).startsWith(AlertChannelCrypto.PREFIX);
        assertThat(channel.getConfig()).doesNotContain("alert-it-abc123").doesNotContain("app-secret-xyz");
        assertThat(channelCrypto.openForUse(channel.getConfig())).isEqualTo(PLAIN_CONFIG);

        String newConfig =
                "{\"webhookUrl\":\"http://127.0.0.1:1/alert-it-upd456\",\"secret\":\"s2\"}";
        mockMvc.perform(
                        patch("/api/v1/alert-channels/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"kind\":\"FEISHU_WEBHOOK\",\"config\":\""
                                        + escapeJson(newConfig) + "\"}"))
                .andExpect(status().isOk());

        AlertChannel updated = byPublicId(publicId);
        assertThat(updated.getConfig()).startsWith(AlertChannelCrypto.PREFIX);
        assertThat(updated.getConfig()).doesNotContain("alert-it-upd456");
        assertThat(channelCrypto.openForUse(updated.getConfig())).isEqualTo(newConfig);
    }

    /** 库里密文被篡改时，列表接口不报错，该渠道降级显示「***（配置无法解密）」。 */
    @Test
    void tamperedStoredConfig_listStillOk_maskFallsBack() throws Exception {
        String token = loginAccessToken();
        String publicId = createChannel(token);

        AlertChannel channel = byPublicId(publicId);
        channel.setConfig(AlertChannelCrypto.PREFIX + "bm90LXJlYWwtY2lwaGVydGV4dA==");
        channelRepository.save(channel);

        MvcResult result =
                mockMvc.perform(
                                get("/api/v1/alert-channels")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .andExpect(status().isOk())
                        .andReturn();
        String body = result.getResponse().getContentAsString(StandardCharsets.UTF_8);
        assertThat(body).contains("***（配置无法解密）");
    }

    /** 存量明文行：openForUse 原样返回；启动例程执行后变密文且可解密；再执行一次不再改动。 */
    @Test
    void legacyPlaintextRow_migratedOnce_idempotent() throws Exception {
        String publicId = createChannel(loginAccessToken());
        AlertChannel legacy = byPublicId(publicId);
        // 启动例程已在应用启动时跑过；这里把该行改回明文，直接调用同一例程验证迁移行为
        legacy.setConfig(PLAIN_CONFIG);
        channelRepository.save(legacy);
        assertThat(channelCrypto.openForUse(legacy.getConfig())).isEqualTo(PLAIN_CONFIG);

        migrator.encryptPlaintextConfigs();
        String afterFirstRun = byPublicId(publicId).getConfig();
        assertThat(afterFirstRun).startsWith(AlertChannelCrypto.PREFIX);
        assertThat(channelCrypto.openForUse(afterFirstRun)).isEqualTo(PLAIN_CONFIG);

        migrator.encryptPlaintextConfigs();
        assertThat(byPublicId(publicId).getConfig()).isEqualTo(afterFirstRun);
    }

    private AlertChannel byPublicId(String publicId) {
        return channelRepository.findAll().stream()
                .filter(c -> c.getPublicId().toString().equals(publicId))
                .findFirst()
                .orElseThrow();
    }

    private String createChannel(String token) throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/alert-channels")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"kind\":\"FEISHU_WEBHOOK\",\"name\":\"集成测试机器人\","
                                                + "\"config\":\"" + escapeJson(PLAIN_CONFIG) + "\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        String publicId = jsonField(result, "publicId");
        createdPublicIds.add(publicId);
        return publicId;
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

    private static String escapeJson(String raw) {
        return raw.replace("\\", "\\\\").replace("\"", "\\\"");
    }
}
