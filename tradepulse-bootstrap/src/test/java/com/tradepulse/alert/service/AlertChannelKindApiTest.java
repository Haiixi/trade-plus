package com.tradepulse.alert.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import com.tradepulse.alert.domain.AlertChannel;
import com.tradepulse.alert.repo.AlertChannelRepository;
import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.repo.UserRepository;

/**
 * 渠道类型收窄端到端：EMAIL / SMS 拒绝新增与 PATCH；WECOM_GROUP 已下线——新增/修改 400、
 * 测试发送 400，存量行列表 supported=false、被规则选中时安全忽略（INBOX_ONLY，不是 FAILED）；
 * 存量 EMAIL 行被规则选中或测试发送时明确失败（设计 §8）。
 */
@SpringBootTest
@AutoConfigureMockMvc
class AlertChannelKindApiTest {

    private static final String PASSWORD = "123456";
    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private AlertChannelRepository channelRepository;

    @Autowired
    private UserRepository userRepository;

    private final List<String> createdChannelPublicIds = new ArrayList<>();

    @AfterEach
    void cleanupCreatedChannels() {
        // 清理本测试创建的渠道，避免污染共享 Testcontainers 库
        for (AlertChannel channel : channelRepository.findAll()) {
            if (createdChannelPublicIds.contains(channel.getPublicId().toString())) {
                channelRepository.delete(channel);
            }
        }
        createdChannelPublicIds.clear();
    }

    /** 每个用例注册独立用户，避免与种子用户或其它用例的渠道/规则互相影响。 */
    private record TestUser(String token, long userId) {
    }

    /** POST：EMAIL / SMS 一律 400（message 含「暂无投递实现」），FEISHU_WEBHOOK → 200。 */
    @Test
    void createChannel_rejectsLegacyKinds_acceptsFeishuWebhook() throws Exception {
        TestUser user = newUser();

        for (String kind : new String[] {"EMAIL", "SMS"}) {
            MvcResult result = mockMvc.perform(
                            post("/api/v1/alert-channels")
                                    .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content("{\"kind\":\"" + kind + "\",\"name\":\"旧类型渠道\","
                                            + "\"config\":\"smtp://legacy.example\"}"))
                    .andExpect(status().isBadRequest())
                    .andReturn();
            JsonNode body = readJson(result);
            assertThat(body.path("code").asString()).isEqualTo("VALIDATION_ERROR");
            assertThat(body.path("message").asString()).contains("暂无投递实现");
        }

        MvcResult created = mockMvc.perform(
                        post("/api/v1/alert-channels")
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"kind\":\"FEISHU_WEBHOOK\",\"name\":\"飞书机器人\","
                                        + "\"config\":\"http://127.0.0.1:1/alert-abc123\"}"))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode view = readJson(created);
        assertThat(view.path("kind").asString()).isEqualTo("FEISHU_WEBHOOK");
        assertThat(view.path("supported").asBoolean()).isTrue();
        createdChannelPublicIds.add(view.path("publicId").asString());
    }

    /** PATCH：kind=SMS → 400 且渠道不被改动；不带 kind 时改名、启停与现状一致。 */
    @Test
    void patchChannel_smsKindRejected_withoutKindStillWorks() throws Exception {
        TestUser user = newUser();
        String publicId = createChannel(user.token(), "FEISHU_WEBHOOK", "原名");

        mockMvc.perform(
                        patch("/api/v1/alert-channels/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"kind\":\"SMS\",\"name\":\"想改成短信\"}"))
                .andExpect(status().isBadRequest());
        AlertChannel untouched = byPublicId(publicId);
        assertThat(untouched.getName()).isEqualTo("原名");
        assertThat(untouched.getKind()).isEqualTo("FEISHU_WEBHOOK");
        assertThat(untouched.isEnabled()).isTrue();

        MvcResult updated = mockMvc.perform(
                        patch("/api/v1/alert-channels/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"name\":\"新名字\",\"enabled\":false}"))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode view = readJson(updated);
        assertThat(view.path("name").asString()).isEqualTo("新名字");
        assertThat(view.path("kind").asString()).isEqualTo("FEISHU_WEBHOOK");
        assertThat(view.path("enabled").asBoolean()).isFalse();

        // 带支持的类型也不修改 kind（kind 本就不可改），不报错
        MvcResult withSupportedKind = mockMvc.perform(
                        patch("/api/v1/alert-channels/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"kind\":\"FEISHU_APP\",\"name\":\"新名字\"}"))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(readJson(withSupportedKind).path("kind").asString()).isEqualTo("FEISHU_WEBHOOK");
    }

    /** 存量行：repository 直接插入 kind=EMAIL，列表可读且 supported=false。 */
    @Test
    void legacyEmailRow_listedRead_withSupportedFalse() throws Exception {
        TestUser user = newUser();
        AlertChannel legacy = saveChannel(
                AlertChannel.of(user.userId(), "EMAIL", "存量邮件渠道", "smtp://legacy.example"));

        MvcResult result = mockMvc.perform(
                        get("/api/v1/alert-channels")
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token())))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode row = null;
        for (JsonNode item : readJson(result)) {
            if (item.path("publicId").asString().equals(legacy.getPublicId().toString())) {
                row = item;
            }
        }
        assertThat(row).as("列表应包含存量 EMAIL 渠道").isNotNull();
        assertThat(row.path("kind").asString()).isEqualTo("EMAIL");
        assertThat(row.path("name").asString()).isEqualTo("存量邮件渠道");
        assertThat(row.path("supported").asBoolean()).isFalse();
    }

    /**
     * R30 F-72 新契约：测试上下文外发总开关默认关闭，规则只选中存量 EMAIL 渠道时，
     * 发布事件与测试发送均返回 INBOX_ONLY（不进入渠道循环、零 attempts、note 含「已禁用」）；
     * EMAIL 的「暂无投递实现」失败语义由 {@link AlertDispatcherUnsupportedKindTest} 显式开启开关单测覆盖。
     */
    @Test
    void emailOnlyChannel_publishFails_andTestSendFails() throws Exception {
        TestUser user = newUser();
        AlertChannel legacy = saveChannel(
                AlertChannel.of(user.userId(), "EMAIL", "存量邮件渠道", "smtp://legacy.example"));

        mockMvc.perform(
                        put("/api/v1/alert-rules")
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"rules\":[{\"eventType\":\"SIGNAL_CREATED\","
                                        + "\"level\":\"WARN\",\"channelPublicIds\":[\""
                                        + legacy.getPublicId()
                                        + "\"],\"silenceSeconds\":0,\"aggregateSeconds\":0,"
                                        + "\"enabled\":true}]}"))
                .andExpect(status().isOk());

        MvcResult published = mockMvc.perform(
                        post("/api/v1/alert-events/test-publish")
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"eventType\":\"SIGNAL_CREATED\",\"title\":\"投递兜底测试\"}"))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode event = readJson(published);
        assertThat(event.path("status").asString()).isEqualTo("INBOX_ONLY");
        assertThat(event.path("attempts").asInt()).isZero();
        assertThat(event.path("deliveryNote").asString()).contains("已禁用");

        MvcResult test = mockMvc.perform(
                        post("/api/v1/alert-channels/" + legacy.getPublicId() + "/test")
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"text\":\"渠道测试\"}"))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(readJson(test).path("status").asString()).isEqualTo("INBOX_ONLY");
    }

    /** 企业微信已下线：POST / PATCH 均 400 且 message 含「企业微信已下线」。 */
    @Test
    void wecomKind_createAndPatch_rejected() throws Exception {
        TestUser user = newUser();

        MvcResult created = mockMvc.perform(
                        post("/api/v1/alert-channels")
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"kind\":\"WECOM_GROUP\",\"name\":\"企微群\","
                                        + "\"config\":\"https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=abc\"}"))
                .andExpect(status().isBadRequest())
                .andReturn();
        JsonNode body = readJson(created);
        assertThat(body.path("code").asString()).isEqualTo("VALIDATION_ERROR");
        assertThat(body.path("message").asString()).contains("企业微信已下线");

        String publicId = createChannel(user.token(), "FEISHU_WEBHOOK", "原名");
        mockMvc.perform(
                        patch("/api/v1/alert-channels/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"kind\":\"WECOM_GROUP\",\"name\":\"想改成企微\"}"))
                .andExpect(status().isBadRequest());
        AlertChannel untouched = byPublicId(publicId);
        assertThat(untouched.getKind()).isEqualTo("FEISHU_WEBHOOK");
        assertThat(untouched.getName()).isEqualTo("原名");
    }

    /**
     * 存量 WECOM 行：列表 supported=false；测试发送 400（不下发）；
     * 测试上下文外发关闭时规则选中它发布事件 → INBOX_ONLY（不是 FAILED / PARTIAL）、attempts 为 0、
     * note 含「已禁用」；「已下线渠道被忽略」的明细由 {@link AlertDispatcherUnsupportedKindTest} 覆盖。
     */
    @Test
    void legacyWecomRow_ignoredOnDelivery_andTestSendRejected() throws Exception {
        TestUser user = newUser();
        AlertChannel retired = saveChannel(
                AlertChannel.of(user.userId(), "WECOM_GROUP", "存量企微渠道", "legacy-wecom-config"));

        MvcResult listed = mockMvc.perform(
                        get("/api/v1/alert-channels")
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token())))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode row = null;
        for (JsonNode item : readJson(listed)) {
            if (item.path("publicId").asString().equals(retired.getPublicId().toString())) {
                row = item;
            }
        }
        assertThat(row).as("列表应包含存量 WECOM_GROUP 渠道").isNotNull();
        assertThat(row.path("kind").asString()).isEqualTo("WECOM_GROUP");
        assertThat(row.path("supported").asBoolean()).isFalse();

        mockMvc.perform(
                        post("/api/v1/alert-channels/" + retired.getPublicId() + "/test")
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"text\":\"渠道测试\"}"))
                .andExpect(status().isBadRequest());

        mockMvc.perform(
                        put("/api/v1/alert-rules")
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"rules\":[{\"eventType\":\"SIGNAL_CREATED\","
                                        + "\"level\":\"WARN\",\"channelPublicIds\":[\""
                                        + retired.getPublicId()
                                        + "\"],\"silenceSeconds\":0,\"aggregateSeconds\":0,"
                                        + "\"enabled\":true}]}"))
                .andExpect(status().isOk());

        MvcResult published = mockMvc.perform(
                        post("/api/v1/alert-events/test-publish")
                                .header(HttpHeaders.AUTHORIZATION, bearer(user.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"eventType\":\"SIGNAL_CREATED\",\"title\":\"企微下线投递测试\"}"))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode event = readJson(published);
        assertThat(event.path("status").asString()).isEqualTo("INBOX_ONLY");
        assertThat(event.path("attempts").asInt()).isZero();
        assertThat(event.path("deliveryNote").asString()).contains("已禁用");
    }

    private TestUser newUser() throws Exception {
        String email = "kind-" + UUID.randomUUID() + "@tradepulse.local";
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

    private String createChannel(String token, String kind, String name) throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/alert-channels")
                                .header(HttpHeaders.AUTHORIZATION, bearer(token))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"kind\":\"" + kind + "\",\"name\":\"" + name + "\","
                                        + "\"config\":\"http://127.0.0.1:1/alert-abc123\"}"))
                .andExpect(status().isOk())
                .andReturn();
        String publicId = readJson(result).path("publicId").asString();
        createdChannelPublicIds.add(publicId);
        return publicId;
    }

    private AlertChannel saveChannel(AlertChannel channel) {
        AlertChannel saved = channelRepository.save(channel);
        createdChannelPublicIds.add(saved.getPublicId().toString());
        return saved;
    }

    private AlertChannel byPublicId(String publicId) {
        return channelRepository.findAll().stream()
                .filter(c -> c.getPublicId().toString().equals(publicId))
                .findFirst()
                .orElseThrow();
    }

    private static String bearer(String token) {
        return "Bearer " + token;
    }

    private static JsonNode readJson(MvcResult result) throws java.io.UnsupportedEncodingException {
        return MAPPER.readTree(result.getResponse().getContentAsString(StandardCharsets.UTF_8));
    }
}
