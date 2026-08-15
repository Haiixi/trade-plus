package com.tradepulse.marketdata.ingest;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.HexFormat;
import java.util.UUID;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

@SpringBootTest(properties = "tradepulse.binance-futures-ingest.secret=test-ingest-secret")
@AutoConfigureMockMvc
class CryptoIngestApiTest {

    @Autowired
    private MockMvc mockMvc;

    @Test
    void signedCheckpointRequestUsesGenericFeedContract() throws Exception {
        String path = "/internal/v1/marketdata/crypto/checkpoints";
        byte[] body = """
                {"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT","SOLUSDT"]}
                """.strip().getBytes(StandardCharsets.UTF_8);
        long timestamp = Instant.now().getEpochSecond();
        String nonce = UUID.randomUUID().toString();

        mockMvc.perform(post(path)
                        .contentType(MediaType.APPLICATION_JSON)
                        .header("X-TradePulse-Timestamp", Long.toString(timestamp))
                        .header("X-TradePulse-Nonce", nonce)
                        .header(
                                "X-TradePulse-Signature",
                                signature(timestamp, nonce, "POST", path, body))
                        .content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(2))
                .andExpect(jsonPath("$.items[0].instrumentId").value("BINANCE:SPOT:BTCUSDT"))
                .andExpect(jsonPath("$.items[1].instrumentId").value("BINANCE:SPOT:SOLUSDT"));
    }

    private static String signature(
            long timestamp, String nonce, String method, String path, byte[] body) throws Exception {
        String canonical = String.join(
                "\n",
                Long.toString(timestamp),
                nonce,
                method,
                path,
                BinanceFuturesIngestAuthenticator.sha256Hex(body));
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(
                "test-ingest-secret".getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        return HexFormat.of().formatHex(mac.doFinal(canonical.getBytes(StandardCharsets.UTF_8)));
    }
}
