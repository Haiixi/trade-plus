package com.tradepulse.exchange.crypto;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.util.Base64;

import javax.crypto.Cipher;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

@Component
public class SecretCrypto {

    private static final String TRANSFORMATION = "AES/GCM/NoPadding";
    private static final int GCM_IV_LENGTH = 12;
    private static final int GCM_TAG_BITS = 128;

    private final SecretKey key;
    private final SecureRandom random = new SecureRandom();

    public SecretCrypto(@Value("${tradepulse.secrets.aes-key}") String aesKey) {
        this.key = decodeKey(aesKey);
    }

    public String seal(String plaintext) {
        if (plaintext == null) {
            throw new IllegalArgumentException("plaintext is required");
        }
        try {
            byte[] iv = new byte[GCM_IV_LENGTH];
            random.nextBytes(iv);
            Cipher cipher = Cipher.getInstance(TRANSFORMATION);
            cipher.init(Cipher.ENCRYPT_MODE, key, new GCMParameterSpec(GCM_TAG_BITS, iv));
            byte[] ciphertextAndTag = cipher.doFinal(plaintext.getBytes(StandardCharsets.UTF_8));
            ByteBuffer packed = ByteBuffer.allocate(iv.length + ciphertextAndTag.length);
            packed.put(iv);
            packed.put(ciphertextAndTag);
            return Base64.getEncoder().encodeToString(packed.array());
        } catch (GeneralSecurityException ex) {
            throw new CryptoException("Failed to seal secret", ex);
        }
    }

    public String open(String sealed) {
        if (sealed == null || sealed.isBlank()) {
            throw new CryptoException("sealed value is required", null);
        }
        try {
            byte[] packed = Base64.getDecoder().decode(sealed);
            if (packed.length <= GCM_IV_LENGTH) {
                throw new CryptoException("sealed value is truncated", null);
            }
            byte[] iv = new byte[GCM_IV_LENGTH];
            byte[] ciphertextAndTag = new byte[packed.length - GCM_IV_LENGTH];
            System.arraycopy(packed, 0, iv, 0, GCM_IV_LENGTH);
            System.arraycopy(packed, GCM_IV_LENGTH, ciphertextAndTag, 0, ciphertextAndTag.length);
            Cipher cipher = Cipher.getInstance(TRANSFORMATION);
            cipher.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(GCM_TAG_BITS, iv));
            return new String(cipher.doFinal(ciphertextAndTag), StandardCharsets.UTF_8);
        } catch (CryptoException ex) {
            throw ex;
        } catch (IllegalArgumentException | GeneralSecurityException ex) {
            throw new CryptoException("Failed to open secret", ex);
        }
    }

    private static SecretKey decodeKey(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new IllegalStateException("tradepulse.secrets.aes-key is required");
        }
        byte[] utf8 = raw.getBytes(StandardCharsets.UTF_8);
        if (utf8.length == 16 || utf8.length == 32) {
            return new SecretKeySpec(utf8, "AES");
        }
        try {
            byte[] decoded = Base64.getDecoder().decode(raw.trim());
            if (decoded.length == 16 || decoded.length == 32) {
                return new SecretKeySpec(decoded, "AES");
            }
        } catch (IllegalArgumentException ignored) {
            // fall through to the explicit error below
        }
        throw new IllegalStateException(
                "tradepulse.secrets.aes-key must be 16 or 32 bytes (raw UTF-8 or base64)");
    }

    public static class CryptoException extends RuntimeException {
        public CryptoException(String message, Throwable cause) {
            super(message, cause);
        }
    }
}
