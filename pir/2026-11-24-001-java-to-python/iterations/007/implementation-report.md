# 第 7 轮实施报告 — 2026-11-24-001-java-to-python

## 1. 状态与基线

| 项目 | 值 |
| --- | --- |
| 状态 | **PARTIAL**：第 6 轮评审的 8 项问题全部处理；覆盖 27/100 → **29/100**（+2 回测读），仍余 67 个 `/api/v1` + 4 个 `/internal/v1` 与实时协议 |
| 任务 / 轮次 | `2026-11-24-001-java-to-python`，iteration 7 |
| 批次 | `pir/2026-11-24-001-java-to-python/`（输入：第 6 轮评审、`iterations/007/repair-prompt.md`） |
| 根 / 分支 | `.` / `codex/java-to-python-migration` |
| 版本 | 原始基线 `8e84954`；HEAD `5b55a52`；第 4–7 轮修改未提交 |
| 归属 | 第 6 轮清单与工作树一致；`.zcode/`、`runtime/python/tradepulse_runtime/quant/` 为既有未跟踪现场 |

## 2. 本轮改动

### 2.1 数据库目标一致性（评审 P1）

- 新增一次性 Compose 服务 `db-config-check`，在 `db-migrate` 前运行 `tradepulse_runtime.public_api.db_guard`；旧 DSN/JDBC/worker 目标冲突时退出 2，Flyway 不执行。`db-migrate` 使用 `service_completed_successfully` 依赖。
- 公共 API 启动时（schema 检查之前）实际连接 API 与 worker 两个目标，比较数据库名、`current_schema`、服务器地址/端口与实例启动时间；同名同端口但不同实例、或不同 schema 均拒绝启动。字符串预检补齐 `hostaddr`、Unix socket、localhost、缺省端口与缺省库名。
- 实测：Compose 默认/一致配置接受，仅旧变量/仅 JDBC 拒绝（`db-guard-cases.txt`）；同一目标 health 200，worker 指向 `alt,public` 时启动退出 3 且拒绝信息明确（`runtime-target-verify.txt`）；Compose 渲染显示 `db-config-check` 与依赖（`compose-config.txt`）。
- 说明：同一主机/端口/库名但两个不同 PG 实例的场景未在本机搭建双实例复跑；校验逻辑使用实际连接的地址与 `pg_postmaster_start_time()`，测试覆盖了同目标 hostaddr 与不同 schema。

### 2.2 沙箱角色（评审 P1/P2）

- CONNECT 改为按 `current_database()` 动态授权；自定义库脚本退出 0 且 `has_database_privilege` 为真（`sandbox-custom-db.txt`）。
- `signals` 由整表 SELECT 收窄为四个冲突键列；对已存在旧表级授权的角色重跑脚本会先 REVOKE。实测 `strategy_id/instrument_id/interval/bar_time` 可读、`payload` 与 `users` 仍 42501（`sandbox-grants.txt`）。
- 以该角色运行真实策略：信号 1 条，重复消费仍为 1 条，payload 读取被拒（`sandbox-runner-column-grants.txt`）。

### 2.3 测试隔离守卫（评审 P1）

- 去掉超级用户豁免：必须由当前连接角色拥有目标库。
- 字符串身份加入 `hostaddr`，仅把 127.0.0.1/::1 与 Unix socket 视为本地；设置 `PG_DSN` 时会实际连接两者比较数据库/schema/地址/端口/实例启动时间。
- 守卫在同一库内创建并删除本轮随机 token 的 `pir_test_guard` 标记表（证明可清理），持有会话级 advisory lock 拒绝并行运行；失败路径也清理标记。
- 证据：超级用户非所有者、socket/TCP 别名、并行运行均拒绝；正常运行后标记表不存在。

### 2.4 分类/自选 JSON 绑定（评审 P2）

- 必填枚举：`null` 返回字段级 `VALIDATION_ERROR`（如 `scope must not be null`）；JSON 枚举值裁剪首尾空白后比较。
- 可选整数：`""`/全空白视为 null（分类默认 0）；浮点截断；非有限/超 32 位返回 400；字符串数字按 Java 规则。
- 媒体类型：仅 `application/json` 与 `application/*+json`；`text/foo+json` 返回 415。
- `instrumentIds` 元素按 Jackson 将数字/布尔转字符串；空串/null 报 `instrumentIds[i] must not be blank`，空列表报 `instrumentIds must not be empty`。
- Java 探针与 Python 测试覆盖上述样本；失败请求不产生分类或成员（`java-category-binding-probe.txt`、测试用例）。

### 2.5 UUID/时长边界（评审 P2）

- JDK 解析总长限制 ≤36；分组按 32/16/16/16/48 位掩码；保留全角数字与 `Long.MAX` 溢出拒绝。
- 指标详情走 Spring `@PathVariable UUID` 绑定：裁剪全部空白后再解析，花括号/无连字符/超长仍 400；合法短写与前后空白返回 200。
- Duration 允许 `PT1.S`（1 秒）与最多 9 位小数；10 位小数与 `P1DT` 拒绝；`PT1M-30S` 保持 30 秒。
- Java 探针与单测覆盖（`java-indicator-uuid-probe.txt`）。

### 2.6 注销/改密并发断言（评审 P2）

- 并发全端注销的最终 `token_version` 改为与实际 204 次数绑定：1 次成功→1，2 次成功→2；活动会话始终为 0，旧令牌失效原因符合中间件。
- 保留刷新→注销、注销→刷新、登录→改密、改密→登录四种顺序用例，并独立连接核对 `token_version`。

### 2.7 回测读接口（覆盖）

- 新增 `GET /api/v1/backtests`（状态过滤、创建时间倒序）与 `/{publicId}`（JDK trim+UUID，非法 400、他人/缺失 404）；金额/时间序列化与 Java 一致。
- 覆盖 27/100 → **29/100**（backlog 71 = 67 + 4）。

## 3. 验证

| 命令 | 结果 | 证据 |
| --- | --- | --- |
| 全量（真实 PG16） | **387 passed, 2 skipped, 1 failed**，退出 1；失败为既有 OKX 文案；跳过为 2 个 worker 冒烟 | `pytest-full-with-pg.txt` |
| PG 专项 | **18 passed**，退出 0（含目标校验、沙箱、回测读、分类边缘） | `pytest-pg-real.txt` |
| 公共 API 定向（含回测） | **125 passed**，退出 0 | `pytest-public-api.txt` |
| `pytest -s tests/compat` | **29/100**，backlog 71 | `contract-coverage.txt` |
| Java 互操作夹具 | 退出 0 | `review-java-interop-rerun.txt` |
| `db_guard` 四组配置 | 默认/不同角色 0；仅旧 DSN/仅 JDBC 2 | `db-guard-cases.txt` |
| API/worker 实际目标校验 | 同目标 200；不同 schema 启动退出 3 | `runtime-target-verify.txt` |
| 沙箱 CONNECT 自定义库 | 脚本退出 0，CONNECT=true | `sandbox-custom-db.txt` |
| 沙箱列级授权 | 四个冲突键可读、payload/users 42501；runner 信号 1/1 | `sandbox-grants.txt`、`sandbox-runner-column-grants.txt` |
| Compose 渲染 | `db-config-check` + completed 依赖，默认目标一致 | `compose-config.txt` |
| Java 分类绑定探针 | 空/空白 sortOrder、空白/null scope、1e999、厂商 +json、列表元素 | `java-category-binding-probe.txt` |
| Java 指标 UUID 探针 | 短写/空白 200，花括号/无连字符/超长 400 | `java-indicator-uuid-probe.txt` |
| Flyway 重启 | V28、up to date、health 200 | `flyway-validate.txt` |
| systemd / git | verify 退出 0；`git diff --check` 0，排除范围无变更 | `systemd-verify.txt`、`git-checks.txt` |

## 4. 评审项对照

| 评审项 | 结果 | 说明 |
| --- | --- | --- |
| P1 覆盖与实时协议 | **PARTIAL** | 29/100；实时协议、入队闭环仍缺 |
| P1 实际库/schema/实例目标 | **PASS（连接级校验）** | Flyway 前置检查 + 启动连接比较；双实例物理复跑未做 |
| P1 沙箱自定义库 CONNECT | **PASS** | 动态 current_database 授权 |
| P1 隔离守卫 | **PASS（增强）** | 所有者、hostaddr、连接比较、标记清理、并行锁 |
| P2 signals 过宽读取 | **PASS** | 列级 SELECT，payload 拒绝 |
| P2 分类/自选媒体与标量 | **PASS** | 空整数、枚举空白/null、厂商 +json、大数、列表元素 |
| P2 UUID 绑定/总长 | **PASS** | 指标参数裁剪 + 36 长度 + 掩码 |
| P2 注销版本关联 | **PASS** | 版本=成功次数；四种顺序 |
| P2 Duration 边界 | **PASS** | PT1.S/9 位小数/拒绝 10 位 |

## 5. 七项验收

AC-1 FAIL（29/100，React 全流程未跑）；AC-2 PARTIAL；AC-3 PARTIAL（目标/沙箱/回测读增强，历史升级与四类事件仍缺）；AC-4 FAIL；AC-5 FAIL；AC-6 FAIL；AC-7 FAIL（真实 8080 切换未演练）。

## 6. 未运行、未编写与缺口

- **未运行**：Maven/Testcontainers（Docker 0 镜像、registry 不可达）；Compose PG17 容器迁移（镜像不可拉取）；真实 8080 停启/回切；React/WS/SSE/MCP；同一主机/端口/库名但不同 PG 实例的双实例实验；TLS 握手（沿用评审证书样本）。
- **未编写**：历史升级样本、四类事务通知、API 入队→独立 worker 消费、受限角色完整权限矩阵。
- **跳过**：2 个 worker 冒烟（`PG_DSN` 未设）；PG 专项 18 项全部执行。
- **既有失败**：OKX 文案断言。

## 7. 环境与遗留

- JDK 25.0.3、Maven 3.8.7、PostgreSQL 16.14、Docker 29.1.3（0 镜像）、Python 3.12。
- 测试库 `tradepulse_test` 已清理合成数据（仅种子用户）；`runtime_sandbox`、`pir_super` 等临时角色已删除；变体库/标记表已删除。
- 未提交、未推送。

## 8. 下一步

补齐行情 ingest/candles/聚合/重算/WS 与策略/PAPER/Agent 链路，再完成事件通知、历史升级和 8080 同库切换演练。