package com.tradepulse.platform;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;

/**
 * 孤儿一致性检查脚本回归（需求 D11 全量）：scripts/check_orphans.sql 是单条只读 SQL，
 * 可被 JDBC 执行；测试先取基线，再制造一条本测试自己的孤儿订单（strategy_id 指向不存在的
 * 策略），断言对应检查项计数 +1 且 sample 命中该行；整个用例在事务内回滚。
 * 不断言全库为 0——共享测试库里可能有其它测试留下的数据。
 */
@SpringBootTest
class OrphanConsistencyCheckTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Autowired
    private AccountRepository accountRepository;

    /** 与 ChartPackageIsolationTest 同源：模块内/仓库根两种 cwd 的候选序（surefire cwd = 模块目录）。 */
    private static String scriptSql() throws Exception {
        for (Path candidate : new Path[] {
                Path.of("scripts", "check_orphans.sql"),
                Path.of("tradepulse-bootstrap", "scripts", "check_orphans.sql")}) {
            if (Files.exists(candidate)) {
                return Files.readString(candidate, StandardCharsets.UTF_8);
            }
        }
        throw new IllegalStateException("check_orphans.sql not found");
    }

    @Test
    @Transactional
    void scriptIsPureSql_detectsManufacturedOrderStrategyOrphan() throws Exception {
        String sql = scriptSql();

        List<Map<String, Object>> baseline = jdbcTemplate.queryForList(sql);
        assertThat(baseline).as("脚本必须返回检查项行").isNotEmpty();
        long baselineOrdersStrategy = orphanCount(baseline, "orders.strategy_id");

        // 造一条本测试自己的孤儿：真实账户 + strategy_id 指向不存在的策略
        Long userId = jdbcTemplate.queryForObject(
                "SELECT id FROM users WHERE email = ?", Long.class, SEED_EMAIL);
        Account account = accountRepository.save(new Account(
                UUID.randomUUID(),
                userId,
                "PAPER",
                "CRYPTO",
                "USDT",
                new BigDecimal("1000"),
                "orphan-consistency-check",
                Instant.now()));
        String clientOrderId = "orphan-check-" + System.nanoTime();
        jdbcTemplate.update(
                """
                INSERT INTO orders (public_id, account_id, instrument_id, side, quantity, price,
                                    status, mode, strategy_id, client_order_id, created_at, updated_at)
                VALUES (?, ?, 'BINANCE:SPOT:BTCUSDT', 'BUY', 1, 1, 'FILLED', 'PAPER', 999999999, ?, NOW(), NOW())
                """,
                UUID.randomUUID(),
                account.getId(),
                clientOrderId);

        List<Map<String, Object>> after = jdbcTemplate.queryForList(sql);
        assertThat(orphanCount(after, "orders.strategy_id"))
                .as("人为孤儿必须让 orders.strategy_id 检查计数 +1")
                .isEqualTo(baselineOrdersStrategy + 1);
        assertThat(sampleOf(after, "orders.strategy_id"))
                .as("sample 必须命中人为制造的订单")
                .contains(clientOrderId);

        // 期望覆盖的检查项必须齐全（其余项只要求存在，计数不强约束）
        assertThat(checkNames(after)).contains(
                "orders.strategy_id",
                "orders.book_id",
                "positions.strategy_id",
                "risk_snapshots.order_id",
                "risk_snapshots.position_id",
                "execution_audits.plan_id",
                "position_plans.order_public_id",
                "strategy_subscriptions.execution_json.connectionPublicId",
                "strategy_subscriptions.execution_json.accountPublicId",
                "strategies.execution_json.connectionPublicId",
                "strategies.execution_json.accountPublicId");
    }

    // ------------------------------------------------------------------
    // helpers

    private static long orphanCount(List<Map<String, Object>> rows, String checkName) {
        return rows.stream()
                .filter(row -> checkName.equals(String.valueOf(row.get("check_name"))))
                .findFirst()
                .map(row -> ((Number) row.get("orphan_count")).longValue())
                .orElseThrow(() -> new AssertionError("缺少检查项: " + checkName));
    }

    private static String sampleOf(List<Map<String, Object>> rows, String checkName) {
        return rows.stream()
                .filter(row -> checkName.equals(String.valueOf(row.get("check_name"))))
                .findFirst()
                .map(row -> String.valueOf(row.get("sample")))
                .orElseThrow(() -> new AssertionError("缺少检查项: " + checkName));
    }

    private static List<String> checkNames(List<Map<String, Object>> rows) {
        return rows.stream().map(row -> String.valueOf(row.get("check_name"))).toList();
    }
}
