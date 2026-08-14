package com.tradepulse.exchange.domain;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

@Entity
@Table(name = "exchange_secrets")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Secret {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "connection_id", nullable = false, unique = true)
    private Long connectionId;

    @Column(name = "api_key_enc", nullable = false, columnDefinition = "text")
    private String apiKeyEnc;

    @Column(name = "api_secret_enc", nullable = false, columnDefinition = "text")
    private String apiSecretEnc;

    @Column(name = "passphrase_enc", columnDefinition = "text")
    private String passphraseEnc;

    public Secret(Long connectionId, String apiKeyEnc, String apiSecretEnc, String passphraseEnc) {
        this.connectionId = connectionId;
        this.apiKeyEnc = apiKeyEnc;
        this.apiSecretEnc = apiSecretEnc;
        this.passphraseEnc = passphraseEnc;
    }
}
