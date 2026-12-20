package com.tradepulse.execution;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.stream.Stream;

import org.junit.jupiter.api.Test;

/**
 * 结构守卫（AC-5）：Java 主源码与资源中不得出现任何 Deepcoin 写/设置/划转端点字符串，
 * 从结构上保证 Java 侧不会发出下单、撤单、设杠杆、合并仓位或划转请求。
 * 扫描范围仅 src/main（测试源码需要写这些字面量来断言它们不存在）。
 */
class RealExecutionStructureGuardTest {

    private static final List<String> FORBIDDEN = List.of(
            "/deepcoin/trade/order",
            "/deepcoin/trade/cancel-order",
            "set-leverage",
            "merge-positions",
            "/deepcoin/asset/transfer",
            "internal-transfer");

    @Test
    void javaMainSourcesContainNoDeepcoinWriteOrSettingsEndpoints() throws Exception {
        Path repoRoot = locateRepoRoot();
        Path mainDir = repoRoot.resolve("tradepulse-bootstrap/src/main");
        assertThat(mainDir).isDirectory();

        List<String> violations = new ArrayList<>();
        try (Stream<Path> files = Files.walk(mainDir)) {
            for (Path file : files.filter(Files::isRegularFile).toList()) {
                byte[] bytes = Files.readAllBytes(file);
                String text = new String(bytes, StandardCharsets.UTF_8).toLowerCase(Locale.ROOT);
                for (String forbidden : FORBIDDEN) {
                    if (text.contains(forbidden.toLowerCase(Locale.ROOT))) {
                        violations.add(file + " contains forbidden token: " + forbidden);
                    }
                }
            }
        }
        assertThat(violations)
                .as("Java main sources/resources must not contain Deepcoin write/settings/transfer endpoints")
                .isEmpty();
    }

    @Test
    void javaMainSourcesOnlyReferenceReadOnlyDeepcoinClientPaths() throws Exception {
        Path repoRoot = locateRepoRoot();
        Path client = repoRoot.resolve(
                "tradepulse-bootstrap/src/main/java/com/tradepulse/exchange/deepcoin/DeepcoinClient.java");
        String text = Files.readString(client, StandardCharsets.UTF_8);
        // 下单/撤单/设置杠杆/划转字符串均不存在；只允许只读订单查询路径（orders-pending）
        assertThat(text).doesNotContain("POST");
        assertThat(text).contains("/deepcoin/trade/v2/orders-pending");
        assertThat(text).contains("/deepcoin/account/uid");
        assertThat(text).contains("/deepcoin/account/balances");
        assertThat(text).contains("/deepcoin/account/positions");
        assertThat(text).contains("/deepcoin/account/leverage-info");
        assertThat(text).contains("/deepcoin/market/instruments");
    }

    private static Path locateRepoRoot() {
        Path current = Paths.get(System.getProperty("user.dir")).toAbsolutePath();
        while (current != null) {
            if (Files.isDirectory(current.resolve("runtime/python"))
                    && Files.isDirectory(current.resolve("tradepulse-bootstrap"))) {
                return current;
            }
            current = current.getParent();
        }
        throw new IllegalStateException("repository root not found from " + System.getProperty("user.dir"));
    }
}
