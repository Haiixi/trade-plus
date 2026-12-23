package com.tradepulse.alert;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.core.env.Environment;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.JdbcTemplate;

import com.sun.net.httpserver.HttpServer;
import com.tradepulse.alert.domain.AlertChannel;
import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.dto.request.ChannelRequest;
import com.tradepulse.alert.service.AlertConfigService;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.alert.service.FeishuAppClient;
import com.tradepulse.alert.service.FeishuWebhookClient;
import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.UserRepository;

/**
 * R30 F-72：测试期间告警零外网回归保护。
 *
 * <p>测试配置把 {@code tradepulse.alerts.outbound-enabled} 设为 false；断言测试上下文
 * 生效值为 false、经 {@link AlertEventService#publish}/{@link AlertEventService#testChannel}
 * 不向本地回环计数服务发出任何请求且结果 attempts=0，同时断言主 application.yml 的生产
 * 环境变量缺省值仍为 true（避免把生产默认改成关闭）。
 */
@SpringBootTest
class AlertOutboundDisabledInTestsTest {

    @Value("${tradepulse.alerts.outbound-enabled:true}")
    private boolean outboundEnabled;

    @Autowired
    private Environment environment;

    @Autowired
    private AlertConfigService configService;

    @Autowired
    private AlertEventService eventService;

    @Autowired
    private FeishuWebhookClient feishuWebhookClient;

    @Autowired
    private FeishuAppClient feishuAppClient;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    private final List<Long> createdUserIds = new ArrayList<>();
    private final List<String> createdChannelPublicIds = new ArrayList<>();
    private HttpServer countingServer;
    private final AtomicInteger requestCount = new AtomicInteger();

    @AfterEach
    void cleanup() {
        if (countingServer != null) {
            countingServer.stop(0);
            countingServer = null;
        }
        for (String publicId : createdChannelPublicIds) {
            jdbcTemplate.update(
                    "DELETE FROM alert_channels WHERE public_id = ?::uuid", publicId);
        }
        createdChannelPublicIds.clear();
        for (Long userId : createdUserIds) {
            jdbcTemplate.update("DELETE FROM alert_events WHERE user_id = ?", userId);
            jdbcTemplate.update("DELETE FROM alert_rules WHERE user_id = ?", userId);
            jdbcTemplate.update("DELETE FROM alert_channels WHERE user_id = ?", userId);
            jdbcTemplate.update("DELETE FROM users WHERE id = ?", userId);
        }
        createdUserIds.clear();
        requestCount.set(0);
    }

    @Test
    void testContextOutboundSwitchIsDisabled() {
        assertThat(outboundEnabled).isFalse();
        assertThat(environment.getProperty("tradepulse.alerts.outbound-enabled"))
                .isEqualTo("false");
    }

    @Test
    void publishAndTestChannel_doNotSendAnyRequest_andStayInboxOnly() throws Exception {
        startCountingServer();
        User user = newUser();
        AlertChannel channel = configService.createChannel(
                user.getId(),
                new ChannelRequest(
                        "FEISHU_WEBHOOK",
                        "R30 回环计数渠道",
                        "{\"webhookUrl\":\"http://127.0.0.1:" + serverPort() + "/hook\"}",
                        true));
        createdChannelPublicIds.add(channel.getPublicId().toString());
        assertThat(channel.isEnabled()).isTrue();

        AlertEvent event = eventService.publish(
                user.getId(),
                "R30_OUTBOUND_TEST",
                AlertLevel.INFO,
                "零外网回归",
                "测试期间不得发送飞书请求",
                null,
                "r30-outbound-" + UUID.randomUUID());
        assertThat(event.getStatus()).isEqualTo("INBOX_ONLY");
        assertThat(event.getAttempts()).isZero();
        assertThat(event.getDeliveryNote()).contains("已禁用");

        String testStatus = eventService.testChannel(channel, "渠道测试");
        assertThat(testStatus).isEqualTo("INBOX_ONLY");
        assertThat(requestCount.get()).isZero();
    }

    @Test
    void feishuClients_areDefensivelyDisabled_withoutAnyRequest() throws Exception {
        startCountingServer();
        String webhookConfig =
                "{\"webhookUrl\":\"http://127.0.0.1:" + serverPort() + "/hook\"}";
        String error = feishuWebhookClient.sendText(webhookConfig, "测试文本");
        assertThat(error).contains("已禁用");
        assertThat(requestCount.get()).isZero();

        String appConfig =
                "{\"appId\":\"cli_r30\",\"appSecret\":\"secret_r30\",\"chatId\":\"oc_r30\"}";
        String cardError = feishuAppClient.sendCard(appConfig, "测试卡片", null);
        assertThat(cardError).contains("已禁用");
        assertThat(requestCount.get()).isZero();

        assertThatThrownBy(() -> feishuAppClient.uploadImage(
                        appConfig, new byte[] {1, 2, 3}, "snapshot.png"))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("已禁用");
        assertThat(requestCount.get()).isZero();
    }

    @Test
    void mainApplicationYmlKeepsProductionDefaultEnabled() throws IOException {
        String yaml;
        try (InputStream in = new ClassPathResource("application.yml").getInputStream()) {
            yaml = new String(in.readAllBytes(), StandardCharsets.UTF_8);
        }
        assertThat(yaml).contains("tradepulse:");
        assertThat(yaml).contains("outbound-enabled: ${TRADEPULSE_ALERTS_OUTBOUND_ENABLED:true}");
        assertThat(yaml).doesNotContain("TRADEPULSE_ALERTS_OUTBOUND_ENABLED:false");
    }

    private User newUser() {
        String email = "r30-outbound-" + UUID.randomUUID() + "@tradepulse.local";
        Instant now = Instant.now();
        User user = new User(
                UUID.randomUUID(),
                email,
                "$2a$10$r30outboundfixturehash00000000000000000000000000",
                UserRole.USER,
                UserStatus.ACTIVE,
                0,
                now,
                now);
        User saved = userRepository.save(user);
        createdUserIds.add(saved.getId());
        return saved;
    }

    private void startCountingServer() throws IOException {
        requestCount.set(0);
        countingServer = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        countingServer.createContext("/", exchange -> {
            requestCount.incrementAndGet();
            try (InputStream in = exchange.getRequestBody()) {
                in.readAllBytes();
            }
            byte[] body = "{\"code\":0,\"msg\":\"ok\"}".getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, body.length);
            try (OutputStream out = exchange.getResponseBody()) {
                out.write(body);
            }
        });
        countingServer.start();
    }

    private int serverPort() {
        assertThat(countingServer).isNotNull();
        return countingServer.getAddress().getPort();
    }
}
