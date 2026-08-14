package com.tradepulse.exchange;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import org.junit.jupiter.api.Test;

import com.tradepulse.exchange.crypto.SecretCrypto;
import com.tradepulse.exchange.crypto.SecretCrypto.CryptoException;

class SecretCryptoTest {

    private static final String TEST_KEY = "tradepulse-dev-aes-key-32bytes!!";

    @Test
    void sealOpen_roundtrip() {
        SecretCrypto crypto = new SecretCrypto(TEST_KEY);
        String sealed = crypto.seal("plain-api-secret");

        assertThat(sealed).isNotBlank().doesNotContain("plain-api-secret");
        assertThat(crypto.open(sealed)).isEqualTo("plain-api-secret");
        assertThat(crypto.open(crypto.seal(""))).isEmpty();
    }

    @Test
    void open_rejectsTamperedCiphertext() {
        SecretCrypto crypto = new SecretCrypto(TEST_KEY);
        String sealed = crypto.seal("secret-value");
        String tampered = sealed.substring(0, sealed.length() - 2) + "AA";

        assertThatThrownBy(() -> crypto.open(tampered)).isInstanceOf(CryptoException.class);
    }
}
