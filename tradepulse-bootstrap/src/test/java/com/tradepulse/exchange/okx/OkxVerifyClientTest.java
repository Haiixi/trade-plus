package com.tradepulse.exchange.okx;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Instant;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;

class OkxVerifyClientTest {

    private MockWebServer server;
    private OkxVerifyClient client;

    @BeforeEach
    void startServer() throws Exception {
        server = new MockWebServer();
        server.start();
        String base = server.url("/").toString().replaceAll("/$", "");
        client = new OkxVerifyClient(base, base);
    }

    @AfterEach
    void stopServer() throws Exception {
        server.shutdown();
    }

    @Test
    void demoBalanceSendsSignedHeadersAndSimulatedFlag() throws Exception {
        server.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody("{\"code\":\"0\",\"data\":[],\"msg\":\"\"}"));

        Instant now = Instant.parse("2020-12-08T09:08:57.715Z");
        client.verify("api-key", "secretKey", "pass-phrase", true, now);

        RecordedRequest request = server.takeRequest();
        assertThat(request.getMethod()).isEqualTo("GET");
        assertThat(request.getPath()).isEqualTo("/api/v5/account/balance");
        assertThat(request.getHeader("OK-ACCESS-KEY")).isEqualTo("api-key");
        assertThat(request.getHeader("OK-ACCESS-PASSPHRASE")).isEqualTo("pass-phrase");
        assertThat(request.getHeader("OK-ACCESS-TIMESTAMP")).isEqualTo("2020-12-08T09:08:57.715Z");
        assertThat(request.getHeader("OK-ACCESS-SIGN"))
                .isEqualTo("7LUfwTZVITlRERwHAoltpL5+YJn3IpYhdbNotYSCpdw=");
        assertThat(request.getHeader("x-simulated-trading")).isEqualTo("1");
    }

    @Test
    void prodBalanceOmitsSimulatedHeader() throws Exception {
        server.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody("{\"code\":\"0\",\"data\":[],\"msg\":\"\"}"));

        client.verify("k", "s", "p", false, Instant.parse("2020-12-08T09:08:57.715Z"));

        RecordedRequest request = server.takeRequest();
        assertThat(request.getHeader("x-simulated-trading")).isNull();
    }

    @Test
    void rejectsNonZeroOkxCode() {
        server.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody("{\"code\":\"50111\",\"msg\":\"Invalid OK-ACCESS-KEY\"}"));

        assertThatThrownBy(
                        () ->
                                client.verify(
                                        "k",
                                        "s",
                                        "p",
                                        true,
                                        Instant.parse("2020-12-08T09:08:57.715Z")))
                .isInstanceOf(OkxVerifyClient.OkxVerifyException.class)
                .hasMessageContaining("50111");
    }
}
