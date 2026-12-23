package com.tradepulse.exchange.deepcoin;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import org.testcontainers.utility.DockerImageName;

/**
 * R20 迁移冒烟（V67 / V68）：真实 Testcontainers PostgreSQL，用 Flyway 把
 * {@code classpath:db/migration} 迁到最新，逐项断言新增约束与部分唯一索引生效：
 * client_order_id 正则、trade_tasks REAL 必须带连接、fills 的 (venue, venue_trade_id)
 * 部分唯一索引、order_submit_intents.order_id 唯一。
 */
@Testcontainers
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class DeepcoinMigrationSmokeTest {

    private static final String SQLSTATE_CHECK_VIOLATION = "23514";
    private static final String SQLSTATE_UNIQUE_VIOLATION = "23505";

    @Container
    private static final PostgreSQLContainer POSTGRES =
            new PostgreSQLContainer(DockerImageName.parse("postgres:16-alpine"))
                    .withDatabaseName("tradepulse")
                    .withUsername("test")
                    .withPassword("test");

    private java.sql.Connection jdbc;
    private long userId;
    private long accountId;
    private long connectionId;
    private long orderA;
    private long orderB;

    @BeforeAll
    void migrateAndSeed() throws Exception {
        Flyway flyway = Flyway.configure()
                .dataSource(POSTGRES.getJdbcUrl(), POSTGRES.getUsername(), POSTGRES.getPassword())
                .locations("classpath:db/migration")
                .load();
        assertThat(flyway.migrate().migrationsExecuted)
                .as("V67/V68 应包含在迁移中")
                .isPositive();

        jdbc = DriverManager.getConnection(
                POSTGRES.getJdbcUrl(), POSTGRES.getUsername(), POSTGRES.getPassword());
        jdbc.setAutoCommit(true);

        userId = insertReturningId(
                "INSERT INTO users (public_id, email, password_hash, role, status)"
                        + " VALUES (?, 'r20-mig@test.local', 'x', 'USER', 'ACTIVE') RETURNING id",
                UUID.randomUUID());
        accountId = insertReturningId(
                "INSERT INTO accounts (public_id, user_id, mode, asset_class, currency, cash, name)"
                        + " VALUES (?, ?, 'PAPER', 'CRYPTO', 'USDT', 1000, 'mig') RETURNING id",
                UUID.randomUUID(), userId);
        connectionId = insertReturningId(
                "INSERT INTO exchange_connections (public_id, user_id, venue, network, label,"
                        + " permissions, status)"
                        + " VALUES (?, ?, 'DEEPCOIN', 'MAINNET', 'mig', 'SPOT_READ', 'ACTIVE') RETURNING id",
                UUID.randomUUID(), userId);
        orderA = insertOrder("mig-order-a");
        orderB = insertOrder("mig-order-b");
    }

    @AfterAll
    void closeConnection() throws Exception {
        if (jdbc != null) {
            jdbc.close();
        }
    }

    // ------------------------------------------------------------------
    // V67：trade_tasks.execution_channel / execution_connection_id / status_reason

    @Test
    void v67_realRequiresConnection_andConnectionOnlyForReal() throws Exception {
        SQLException realWithoutConnection = assertSqlFails(
                () -> insertTask("REAL", null));
        assertThat(realWithoutConnection.getSQLState()).isEqualTo(SQLSTATE_CHECK_VIOLATION);
        assertThat(realWithoutConnection.getMessage())
                .contains("ck_trade_tasks_real_requires_connection");

        SQLException shadowWithConnection = assertSqlFails(
                () -> insertTask("SHADOW", connectionId));
        assertThat(shadowWithConnection.getSQLState()).isEqualTo(SQLSTATE_CHECK_VIOLATION);
        assertThat(shadowWithConnection.getMessage())
                .contains("ck_trade_tasks_connection_only_for_real");

        SQLException invalidChannel = assertSqlFails(
                () -> insertTask("LIVE", null));
        assertThat(invalidChannel.getSQLState()).isEqualTo(SQLSTATE_CHECK_VIOLATION);
        assertThat(invalidChannel.getMessage())
                .contains("ck_trade_tasks_execution_channel");

        assertThat(insertTask("REAL", connectionId)).as("REAL + 连接应可插入").isPositive();
        assertThat(insertTask("SHADOW", null)).as("SHADOW 无连接应可插入").isPositive();
        assertThat(insertTask(null, null)).as("存量 NULL 意图应可插入（一律影子）").isPositive();
    }

    @Test
    void v67_exchangeConnections_hasStatusReasonColumn() throws Exception {
        try (PreparedStatement ps = jdbc.prepareStatement(
                "SELECT status_reason FROM exchange_connections WHERE id = ?")) {
            ps.setLong(1, connectionId);
            try (ResultSet rs = ps.executeQuery()) {
                assertThat(rs.next()).isTrue();
                assertThat(rs.getString(1)).isNull();
            }
        }
    }

    // ------------------------------------------------------------------
    // V68：order_submit_intents 约束

    @Test
    void v68_clientOrderIdRegexAndOrderIdUnique() throws Exception {
        String validClientOrderId = "TP" + "0".repeat(16) + "01";
        assertThat(validClientOrderId).hasSize(20);
        assertThat(insertIntent(orderA, validClientOrderId)).isPositive();

        SQLException lowercase = assertSqlFails(
                () -> insertIntent(orderB, "tp" + "0".repeat(16) + "01"));
        assertThat(lowercase.getSQLState()).isEqualTo(SQLSTATE_CHECK_VIOLATION);
        assertThat(lowercase.getMessage()).contains("ck_osi_client_order_id");

        SQLException hyphen = assertSqlFails(
                () -> insertIntent(orderB, "TP-00000000000000001"));
        assertThat(hyphen.getSQLState()).isEqualTo(SQLSTATE_CHECK_VIOLATION);
        assertThat(hyphen.getMessage()).contains("ck_osi_client_order_id");

        SQLException duplicateOrder = assertSqlFails(
                () -> insertIntent(orderA, "TP" + "0".repeat(16) + "02"));
        assertThat(duplicateOrder.getSQLState()).isEqualTo(SQLSTATE_UNIQUE_VIOLATION);
        assertThat(duplicateOrder.getMessage()).contains("order_id");
    }

    @Test
    void v68_intentStateContractsAndLeverageChecks() throws Exception {
        SQLException badState = assertSqlFails(() -> insertIntentWith(
                orderB, "TP" + "0".repeat(16) + "03", 5, new BigDecimal("3"), "UNKNOWN_STATE"));
        assertThat(badState.getSQLState()).isEqualTo(SQLSTATE_CHECK_VIOLATION);
        assertThat(badState.getMessage()).contains("ck_osi_state");

        SQLException badContracts = assertSqlFails(() -> insertIntentWith(
                orderB, "TP" + "0".repeat(16) + "04", 5, new BigDecimal("1.5"), "PENDING"));
        assertThat(badContracts.getSQLState()).isEqualTo(SQLSTATE_CHECK_VIOLATION);
        assertThat(badContracts.getMessage()).contains("ck_osi_contracts");

        SQLException badLeverage = assertSqlFails(() -> insertIntentWith(
                orderB, "TP" + "0".repeat(16) + "05", 11, new BigDecimal("3"), "PENDING"));
        assertThat(badLeverage.getSQLState()).isEqualTo(SQLSTATE_CHECK_VIOLATION);
        assertThat(badLeverage.getMessage()).contains("ck_osi_leverage");
    }

    @Test
    void v68_fillsVenueTradeIdPartialUniqueIndex() throws Exception {
        insertFill(orderA, "DEEPCOIN", "trade-1");

        SQLException duplicate = assertSqlFails(
                () -> insertFill(orderA, "DEEPCOIN", "trade-1"));
        assertThat(duplicate.getSQLState()).isEqualTo(SQLSTATE_UNIQUE_VIOLATION);
        assertThat(duplicate.getMessage()).contains("uq_fills_venue_trade_id");

        insertFill(orderA, "OKX", "trade-1");
        insertFill(orderB, "DEEPCOIN", "trade-2");
        // venue_trade_id 为 NULL 的行不进入部分唯一索引，可重复写入
        insertFill(orderA, null, null);
        insertFill(orderA, null, null);
    }

    // ------------------------------------------------------------------
    // R29 F-61：保护与审计记录外键 ON DELETE RESTRICT（V72）

    @Test
    void v72_protectionForeignKeysRestrictDeletes() throws Exception {
        assertThat(fkDeleteAction("position_protections", "trade_task_id")).isEqualTo('r');
        assertThat(fkDeleteAction("position_protections", "entry_order_id")).isEqualTo('r');
        assertThat(fkDeleteAction("protection_legs", "protection_id")).isEqualTo('r');
        assertThat(fkDeleteAction("protection_events", "protection_id")).isEqualTo('r');
        assertThat(fkDeleteAction("protection_actions", "protection_id")).isEqualTo('r');
        // 保留既有 SET NULL 语义
        assertThat(fkDeleteAction("position_protections", "allocation_id")).isEqualTo('n');
        assertThat(fkDeleteAction("protection_events", "leg_id")).isEqualTo('n');
    }

    private char fkDeleteAction(String table, String column) throws Exception {
        try (PreparedStatement ps = jdbc.prepareStatement(
                "SELECT c.confdeltype FROM pg_constraint c"
                        + " JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]"
                        + " WHERE c.contype = 'f' AND c.conrelid = ?::regclass AND a.attname = ?"
                        + " AND array_length(c.conkey, 1) = 1")) {
            ps.setString(1, table);
            ps.setString(2, column);
            try (ResultSet rs = ps.executeQuery()) {
                assertThat(rs.next()).as("FK %s.%s 应存在", table, column).isTrue();
                char action = rs.getString(1).charAt(0);
                assertThat(rs.next()).as("FK %s.%s 应唯一", table, column).isFalse();
                return action;
            }
        }
    }

    // ------------------------------------------------------------------
    // R20：执行引擎 DB 角色授权

    @Test
    void r20_executorRoleGrantsAllowRealExecutionStatements() throws Exception {
        long roleOrderId = insertOrder("mig-role-order");
        long roleIntentId = insertIntent(roleOrderId, "TP" + "0".repeat(16) + "09");
        long roleTaskId = insertTask("REAL", connectionId);
        long roleAllocationId = insertReturningId(
                "INSERT INTO strategy_allocations (public_id, user_id, account_id, strategy_id,"
                        + " allocated_amount) SELECT ?, ?, ?, strategy_id, 100 FROM trade_tasks"
                        + " WHERE id = ? RETURNING id",
                UUID.randomUUID(), userId, accountId, roleTaskId);
        try (PreparedStatement ps = jdbc.prepareStatement(
                "INSERT INTO risk_states (account_id) VALUES (?) ON CONFLICT (account_id) DO NOTHING")) {
            ps.setLong(1, accountId);
            ps.executeUpdate();
        }

        Path script = locateRepoRoot()
                .resolve("tradepulse-bootstrap/scripts/create_runtime_executor_role.sql");
        runPsql(script);
        // 脚本必须可重复执行（部署升级会重跑授权）
        runPsql(script);

        jdbc.setAutoCommit(false);
        try (Statement st = jdbc.createStatement()) {
            st.execute("SET LOCAL ROLE runtime_executor");
            try (ResultSet rs = st.executeQuery("SELECT current_user")) {
                assertThat(rs.next()).isTrue();
                assertThat(rs.getString(1)).isEqualTo("runtime_executor");
            }

            try (PreparedStatement ps = jdbc.prepareStatement(
                    "SELECT order_id FROM order_submit_intents WHERE order_id = ? FOR UPDATE")) {
                ps.setLong(1, roleOrderId);
                try (ResultSet rs = ps.executeQuery()) {
                    assertThat(rs.next()).as("executor 可锁定本交易意图行").isTrue();
                    assertThat(rs.getLong(1)).isEqualTo(roleOrderId);
                }
            }

            try (PreparedStatement ps = jdbc.prepareStatement(
                    "UPDATE order_submit_intents SET state = 'SENDING' WHERE id = ? AND state = 'PENDING'")) {
                ps.setLong(1, roleIntentId);
                assertThat(ps.executeUpdate()).as("executor 可 CAS 更新意图状态").isEqualTo(1);
            }

            try (PreparedStatement ps = jdbc.prepareStatement(
                    "SELECT execution_channel, execution_connection_id FROM trade_tasks WHERE id = ?")) {
                ps.setLong(1, roleTaskId);
                try (ResultSet rs = ps.executeQuery()) {
                    assertThat(rs.next()).as("executor 可读取交易路由").isTrue();
                    assertThat(rs.getString("execution_channel")).isEqualTo("REAL");
                    assertThat(rs.getLong("execution_connection_id")).isEqualTo(connectionId);
                }
            }

            try (ResultSet rs = st.executeQuery("SELECT account_id FROM risk_states LIMIT 1")) {
                assertThat(rs.next()).as("executor 可读取账户风控状态").isTrue();
                assertThat(rs.getLong(1)).isPositive();
            }

            // F-34（第 25 轮）：桶串行化改为事务级 advisory gate，Python 只需 SELECT
            // 读取显式 allocation 的 account_id/strategy_id 解析规范门键；旧版桶行 FOR UPDATE
            // 所需 UPDATE 权限已撤销（升级幂等由角色脚本 REVOKE 保证）。
            try (PreparedStatement ps = jdbc.prepareStatement(
                    "SELECT account_id, strategy_id FROM strategy_allocations WHERE id = ?")) {
                ps.setLong(1, roleAllocationId);
                try (ResultSet rs = ps.executeQuery()) {
                    assertThat(rs.next()).as("executor 可读取资金桶身份以解析规范门键").isTrue();
                    assertThat(rs.getLong("account_id")).isEqualTo(accountId);
                    assertThat(rs.getLong("strategy_id")).isPositive();
                }
            }
            try (ResultSet rs = st.executeQuery(
                    "SELECT has_table_privilege(current_user, 'strategy_allocations', 'SELECT'), "
                            + "has_table_privilege(current_user, 'strategy_allocations', 'UPDATE')")) {
                assertThat(rs.next()).isTrue();
                assertThat(rs.getBoolean(1)).as("executor 保留 strategy_allocations SELECT 权限").isTrue();
                assertThat(rs.getBoolean(2)).as("executor 不应再有 strategy_allocations UPDATE 权限")
                        .isFalse();
            }

            // R29 F-61/C7：protection_events append-only；保护/腿/动作无 DELETE
            try (ResultSet rs = st.executeQuery(
                    "SELECT has_table_privilege(current_user, 'protection_events', 'SELECT'),"
                            + " has_table_privilege(current_user, 'protection_events', 'INSERT'),"
                            + " has_table_privilege(current_user, 'protection_events', 'UPDATE'),"
                            + " has_table_privilege(current_user, 'protection_events', 'DELETE')")) {
                assertThat(rs.next()).isTrue();
                assertThat(rs.getBoolean(1)).as("executor 可读 protection_events").isTrue();
                assertThat(rs.getBoolean(2)).as("executor 可追加 protection_events").isTrue();
                assertThat(rs.getBoolean(3)).as("protection_events 为 append-only，不应有 UPDATE").isFalse();
                assertThat(rs.getBoolean(4)).as("protection_events 不应有 DELETE").isFalse();
            }
            // R30 F-75：position_protections 只由 Java 登记，executor 不再拥有 INSERT；
            // 腿/动作仍需 SELECT/INSERT/UPDATE；四表均无 DELETE。
            try (ResultSet rs = st.executeQuery(
                    "SELECT has_table_privilege(current_user, 'position_protections', 'SELECT'),"
                            + " has_table_privilege(current_user, 'position_protections', 'INSERT'),"
                            + " has_table_privilege(current_user, 'position_protections', 'UPDATE'),"
                            + " has_table_privilege(current_user, 'position_protections', 'DELETE')")) {
                assertThat(rs.next()).isTrue();
                assertThat(rs.getBoolean(1)).as("executor 可读 position_protections").isTrue();
                assertThat(rs.getBoolean(2))
                        .as("position_protections 仅由 Java 登记，executor 不应有 INSERT").isFalse();
                assertThat(rs.getBoolean(3)).as("executor 可更新 position_protections").isTrue();
                assertThat(rs.getBoolean(4)).as("executor 不应有 position_protections DELETE").isFalse();
            }
            for (String table : List.of("protection_legs", "protection_actions")) {
                try (ResultSet rs = st.executeQuery(
                        "SELECT has_table_privilege(current_user, '" + table + "', 'SELECT'),"
                                + " has_table_privilege(current_user, '" + table + "', 'INSERT'),"
                                + " has_table_privilege(current_user, '" + table + "', 'UPDATE'),"
                                + " has_table_privilege(current_user, '" + table + "', 'DELETE')")) {
                    assertThat(rs.next()).isTrue();
                    assertThat(rs.getBoolean(1)).as("executor 可读 " + table).isTrue();
                    assertThat(rs.getBoolean(2)).as("executor 可写入 " + table).isTrue();
                    assertThat(rs.getBoolean(3)).as("executor 可更新 " + table).isTrue();
                    assertThat(rs.getBoolean(4)).as("executor 不应有 " + table + " DELETE").isFalse();
                }
            }

            String venueTradeId = "mig-role-trade-1";
            try (PreparedStatement ps = jdbc.prepareStatement(
                    "INSERT INTO fills (order_id, quantity, price, fee, venue, venue_trade_id)"
                            + " VALUES (?, 1, 100, 0, 'DEEPCOIN', ?)")) {
                ps.setLong(1, roleOrderId);
                ps.setString(2, venueTradeId);
                assertThat(ps.executeUpdate()).as("executor 可写入成交").isEqualTo(1);
            }
            try (PreparedStatement ps = jdbc.prepareStatement(
                    "SELECT 1 FROM fills WHERE venue = 'DEEPCOIN' AND venue_trade_id = ?")) {
                ps.setString(1, venueTradeId);
                try (ResultSet rs = ps.executeQuery()) {
                    assertThat(rs.next()).as("executor 可查询已写入的成交").isTrue();
                }
            }
        } finally {
            jdbc.rollback();
            jdbc.setAutoCommit(true);
        }
    }

    // ------------------------------------------------------------------
    // helpers

    private static Path locateRepoRoot() {
        Path current = Paths.get(System.getProperty("user.dir")).toAbsolutePath();
        while (current != null) {
            if (Files.isDirectory(current.resolve("tradepulse-bootstrap"))) {
                return current;
            }
            current = current.getParent();
        }
        throw new IllegalStateException("repository root not found from " + System.getProperty("user.dir"));
    }

    private static void runPsql(Path script) throws Exception {
        ProcessBuilder builder = new ProcessBuilder(List.of(
                "psql",
                "-h", POSTGRES.getHost(),
                "-p", String.valueOf(POSTGRES.getMappedPort(PostgreSQLContainer.POSTGRESQL_PORT)),
                "-U", POSTGRES.getUsername(),
                "-d", POSTGRES.getDatabaseName(),
                "-v", "ON_ERROR_STOP=1",
                "-v", "executor_password=test",
                "-f", script.toString()));
        builder.environment().put("PGPASSWORD", POSTGRES.getPassword());
        builder.redirectErrorStream(true);
        Process process = builder.start();
        boolean finished = process.waitFor(60, TimeUnit.SECONDS);
        String output = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        if (!finished) {
            process.destroyForcibly();
            throw new AssertionError("psql role script timed out:\n" + output);
        }
        assertThat(process.exitValue()).as("psql role script failed:\n%s", output).isZero();
    }

    private long insertOrder(String clientOrderId) throws Exception {
        return insertReturningId(
                "INSERT INTO orders (public_id, account_id, instrument_id, side, quantity, price,"
                        + " status, mode, client_order_id)"
                        + " VALUES (?, ?, 'BINANCE:SWAP:BTC-USDT', 'BUY', 1, 100, 'NEW', 'PAPER', ?)"
                        + " RETURNING id",
                UUID.randomUUID(), accountId, clientOrderId);
    }

    private long insertTask(String executionChannel, Long executionConnectionId) throws Exception {
        long strategyId = insertReturningId(
                "INSERT INTO strategies (public_id, user_id, name, asset_class, instrument_id,"
                        + " interval, status)"
                        + " VALUES (?, ?, ?, 'CRYPTO', 'BINANCE:SWAP:BTC-USDT', '1d', 'ACTIVE') RETURNING id",
                UUID.randomUUID(), userId, "mig-s-" + UUID.randomUUID());
        long subscriptionId = insertReturningId(
                "INSERT INTO strategy_subscriptions (public_id, strategy_id, user_id,"
                        + " instrument_id, interval, status)"
                        + " VALUES (?, ?, ?, 'BINANCE:SWAP:BTC-USDT', '1d', 'PAUSED') RETURNING id",
                UUID.randomUUID(), strategyId, userId);
        return insertReturningId(
                "INSERT INTO trade_tasks (public_id, user_id, name, account_id, strategy_id,"
                        + " subscription_id, instrument_id, bar_interval, amount,"
                        + " execution_channel, execution_connection_id)"
                        + " VALUES (?, ?, 'mig-task', ?, ?, ?, 'BINANCE:SWAP:BTC-USDT', '1d', 1000, ?, ?)"
                        + " RETURNING id",
                UUID.randomUUID(), userId, accountId, strategyId, subscriptionId,
                executionChannel, executionConnectionId);
    }

    private long insertIntent(long orderId, String clientOrderId) throws Exception {
        return insertIntentWith(orderId, clientOrderId, 5, new BigDecimal("3"), "PENDING");
    }

    private long insertIntentWith(
            long orderId, String clientOrderId, int leverage, BigDecimal contracts, String state)
            throws Exception {
        return insertReturningId(
                "INSERT INTO order_submit_intents (order_id, client_order_id, account_id, connection_id,"
                        + " venue, inst_id, market_instrument_id, direction, position_effect, order_type,"
                        + " leverage, contracts, contract_value, planned_base_qty, spec_json, state)"
                        + " VALUES (?, ?, ?, ?, 'DEEPCOIN', 'BTC-USDT-SWAP', 'BINANCE:SWAP:BTC-USDT',"
                        + " 'LONG', 'OPEN', 'MARKET', ?, ?, 0.001, 0.003, '{}'::jsonb, ?)"
                        + " RETURNING id",
                orderId, clientOrderId, accountId, connectionId, leverage, contracts, state);
    }

    private void insertFill(long orderId, String venue, String venueTradeId) throws Exception {
        insertReturningId(
                "INSERT INTO fills (order_id, quantity, price, fee, venue, venue_trade_id)"
                        + " VALUES (?, 1, 100, 0, ?, ?) RETURNING id",
                orderId, venue, venueTradeId);
    }

    private long insertReturningId(String sql, Object... params) throws Exception {
        try (PreparedStatement ps = jdbc.prepareStatement(sql)) {
            for (int i = 0; i < params.length; i++) {
                ps.setObject(i + 1, params[i]);
            }
            try (ResultSet rs = ps.executeQuery()) {
                if (!rs.next()) {
                    throw new SQLException("INSERT did not return id");
                }
                return rs.getLong(1);
            }
        }
    }

    private static SQLException assertSqlFails(SqlAction action) {
        return assertThrows(SQLException.class, action::run);
    }

    @FunctionalInterface
    private interface SqlAction {
        void run() throws Exception;
    }
}
