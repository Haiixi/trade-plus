"""Run from runtime/python with the project Python environment and JDK on PATH.

This fixture compiles the repository's Java components with local Maven jars,
exchanges synthetic data with Python and exits nonzero on a compatibility
difference. Temporary source and class files are removed automatically.
"""

import os
from pathlib import Path
import secrets
import subprocess
import tempfile
from uuid import UUID

from tradepulse_runtime.execution_engine import secrets_crypto
from tradepulse_runtime.public_api.config import ConfigError, Settings
from tradepulse_runtime.public_api.security import TokenError, create_access_token, parse_access_token


JAVA_FIXTURE = """
import com.tradepulse.auth.security.JwtService;
import com.tradepulse.config.TradePulseProperties;
import com.tradepulse.exchange.crypto.SecretCrypto;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.time.Duration;
import java.util.UUID;
import org.springframework.boot.convert.DurationStyle;

class Fixture {
    public static void main(String[] args) throws Exception {
        var input = new BufferedReader(new InputStreamReader(System.in));
        var jwtConfig = new TradePulseProperties.Jwt(
            input.readLine(), Duration.ofMinutes(15), Duration.ofDays(30));
        var jwt = new JwtService(new TradePulseProperties("1", null, jwtConfig, null, null, null, null));
        var aes = new SecretCrypto(input.readLine());
        var pythonToken = input.readLine();
        var pythonCiphertext = input.readLine();
        var user = UUID.fromString(args[0]);

        System.out.println(jwt.createAccessToken(user, "fixture@example.test", "USER", 1));
        try {
            System.out.println(jwt.parse(pythonToken).subject().equals(user));
        } catch (IllegalArgumentException failure) {
            System.out.println(false);
        }
        System.out.println(aes.open(pythonCiphertext).equals("fixture-only"));
        System.out.println(aes.seal("fixture-only"));
        System.out.println(DurationStyle.detectAndParse("60000").getSeconds());
        System.out.println(DurationStyle.detectAndParse("PT15M").getSeconds());
    }
}
"""


def main() -> int:
    java_root = Path(__file__).resolve().parents[5] / "tradepulse-bootstrap/src/main/java/com/tradepulse"
    maven = Path.home() / ".m2/repository"
    jar_paths = [
        "com/nimbusds/nimbus-jose-jwt/9.37.3/nimbus-jose-jwt-9.37.3.jar",
        "org/springframework/boot/spring-boot/4.1.0/spring-boot-4.1.0.jar",
    ]
    for name in ("spring-core", "spring-context", "spring-beans"):
        jar_paths.append(f"org/springframework/{name}/7.0.10/{name}-7.0.10.jar")

    classpath = os.pathsep.join(str(maven / path) for path in jar_paths)
    sources = [
        java_root / "config/TradePulseProperties.java",
        java_root / "auth/security/JwtService.java",
        java_root / "auth/security/ParsedAccessToken.java",
        java_root / "exchange/crypto/SecretCrypto.java",
    ]
    fixture_key = secrets.token_hex(24)
    user = UUID("00000000-0000-4000-8000-000000000001")
    checks = []

    with tempfile.TemporaryDirectory(prefix="tradepulse-review-interop-") as temporary_dir:
        source = Path(temporary_dir) / "Fixture.java"
        source.write_text(JAVA_FIXTURE, encoding="utf-8")
        subprocess.run(["javac", "-cp", classpath, "-d", temporary_dir, source, *sources], check=True)
        command = ["java", "-cp", os.pathsep.join([temporary_dir, classpath]), "Fixture", str(user)]

        for label, key in (("plain", fixture_key), ("outer_spaces", f" {fixture_key} ")):
            settings = Settings.from_env({"TRADEPULSE_JWT_SECRET": key})
            aes_key = secrets.token_hex(16)
            token = create_access_token(settings, user, "fixture@example.test", "USER", 1)
            ciphertext = secrets_crypto.seal("fixture-only", aes_key.encode())
            inputs = "\n".join((key, aes_key, token, ciphertext)) + "\n"
            result = subprocess.run(command, input=inputs, text=True, capture_output=True, check=True)
            java_token, token_accepted, aes_accepted, java_ciphertext, digits, iso = result.stdout.splitlines()
            try:
                java_token_accepted = parse_access_token(settings, java_token).subject == user
            except TokenError:
                java_token_accepted = False
            java_ciphertext_accepted = secrets_crypto.open(java_ciphertext, aes_key.encode()) == "fixture-only"
            print(f"{label} Java->Python JWT={java_token_accepted} AES={java_ciphertext_accepted}")
            print(f"{label} Python->Java JWT={token_accepted} AES={aes_accepted}")
            checks.extend((java_token_accepted, token_accepted == "true", java_ciphertext_accepted, aes_accepted == "true"))

        for value, java_seconds in (("60000", digits), ("PT15M", iso)):
            try:
                parsed = Settings.from_env({"TRADEPULSE_JWT_SECRET": fixture_key, "TRADEPULSE_JWT_ACCESS_TTL": value})
                python_seconds = str(parsed.access_ttl_seconds)
            except ConfigError:
                python_seconds = "ConfigError"
            print(f"TTL {value}: Java={java_seconds}, Python={python_seconds}")
            checks.append(java_seconds == python_seconds)
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
