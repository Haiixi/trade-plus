# 第 6 轮实施报告 — 2026-11-24-001-java-to-python

## 1. 状态与基线

| 项目 | 值 |
| --- | --- |
| 状态 | **PARTIAL**：第 5 轮评审的 10 项具体问题全部处理；覆盖 22/100 → **27/100**（+5 分类写），仍余 69 个 `/api/v1` + 4 个 `/internal/v1` 与实时协议 |
| 任务 / 轮次 | `2026-11-24-001-java-to-python`，iteration 6 |
| 批次 | `pir/2026-11-24-001-java-to-python/`（输入：第 5 轮评审、`iterations/006/repair-prompt.md`） |
| 根 / 分支 | `.` / `codex/java-to-python-migration` |
| 版本 | 原始基线 `8e84954`；HEAD `5b55a52`；第 4–6 轮修改未提交 |
| 归属 | 第 5 轮文件清单与工作树一致；`.zcode/`、`runtime/python/tradepulse_runtime/quant/` 为既有未跟踪现场 |

## 2. 本轮改动

### 2.1 Compose 旧变量与连接身份（评审 P1）

- `public-api` 重新透传 `TRADEPULSE_PUBLIC_API_DSN`，**仅用于冲突检测**：只设置旧库地址时，Compose 默认 JDBC 与旧地址不同，API 启动即拒绝，不再静默落到默认库（`compose-output-settings.txt`）。
- 数据库身份归一化补齐 libpq 规则：省略库名时按用户名处理；Unix socket、localhost、127.0.0.1、省略端口视为同一本地目标；不同角色连接同库允许通过。
- Compose 输出驱动测试覆盖默认、仅旧变量、仅 JDBC、一致且不同角色四种渲染；结果分别为接受、拒绝、拒绝、接受。

### 2.2 受限角色授权（评审 P1）

- `create_runtime_sandbox_role.sql` 的 SELECT 清单加入 `custom_indicators`，并为 `signals` 增加 SELECT（`ON CONFLICT` 需要读取冲突键）。
- 真实验证：撤权后查询 `custom_indicators` 返回 permission denied，授权后成功；`users` 仍返回 permission denied；以 `runtime_sandbox` 运行同一策略引擎成功写入 1 条信号（`sandbox-permissions.txt`、`sandbox-runner.txt`）。
- 该角色在本轮验证后已从测试库删除，脚本可重建。

### 2.3 测试隔离守卫（评审 P1）

- 去掉超级用户豁免：必须由当前连接角色拥有目标库；非库所有者的超级用户被拒绝。
- socket 与 TCP localhost 视为同一目标；同库两种写法、共享 `PG_DSN`、并行运行均被拒绝；DDL 继续使用每次运行随机名称。
- 真实 PG 证据：超管非所有者拒绝、socket/TCP 别名拒绝、第二个测试运行拒绝（`pg-guard-evidence.txt`）。

### 2.4 自选写请求语义（评审 P2）

- 非 `application/json`（含 `text/plain` 携带 JSON）返回 415，且不落库；创建/更新/加成员一致。
- 标量转换对齐 Jackson：`sortOrder:"8"`→8、`5.75`→5、布尔名称→`"true"`、数字名称→`"5.75"`；失败请求不改变名称或成员。
- Java 与 Python 同一组样本状态码/字段一致（`java-watchlist-media-probe.txt`、`python-round6-probe.txt`）。

### 2.5 指标 ID 与 JDK 数值解析（评审 P2）

- 自定义指标详情在控制器绑定 UUID：非法标识返回 400，业务查无/他人返回 404 "Indicator not found"。
- UUID 解析按 JDK 观察结果：允许分组缩写与全角数字；各分组按 32/16/16/16/48 位掩码；超出 `Long.MAX` 的 16 位分组拒绝；无连字符、花括号、空白仍拒绝。`0-10000-0-0-1` 解析为 `00000000-0000-0000-0000-000000000001`，与 Java 一致。
- `Long.parseLong` 接受全角十进制数字与 ASCII 符号，仍拒绝下划线/空白；全角 `１０` 对应组 10，Python/Java 均 200。

### 2.6 重复字符串过滤（评审 P2）

- `q`、`categoryId` 的重复值按 Spring 规则用逗号连接；分页整数仍取第一个值。
- 构造数据使两种语义产生不同结果：`categoryId=catA&categoryId=catB` 与 `q=Alpha&q=NoSuch` 两端均返回 0 条（`java-long-filters-probe.txt`、`python-round6-probe.txt`）。

### 2.7 就绪检查失败历史（评审 P2）

- 先读取全部 Flyway 历史行，任一条 `success=false` 即不就绪（包括 version 为 NULL 的失败行），再单独从成功行核对 V1–V28。
- 变体验证：正确库/重复成功行=True；无版本失败行、28.1、缺表、alt schema=False（`schema-readiness-variants.txt`）。

### 2.8 SSL / currentSchema / Duration（评审 P2）

- `sslmode` 值统一小写，`REQUIRE` 不再被 libpq 拒绝；`currentSchema` 翻译为 libpq `options=-c search_path=...`，真实连接验证 `current_schema=public` 时就绪为 True，`alt,public` 时 current_schema=alt、就绪 False（`current-schema-config.txt`）。
- Duration 支持带符号分量与整体符号：`PT1M-30S`=30s、`P1D`=86400、`+500ms`、`PT0,5S`；拒绝 `P1DT`、空时间分量和非正 TTL。

### 2.9 注销/改密顺序与版本（评审 P2）

- 并发全端注销允许一次或两次版本递增，独立连接核对最终 `token_version ∈ {1,2}`、活动会话为 0。
- 新增顺序两种交错：刷新→全端注销、全端注销→刷新；登录→改密、改密→登录。断言旧令牌失效原因、活动会话与 token_version。
- 全部在真实 PG16 执行。

### 2.10 分类写接口（覆盖）

- 新增 5 个方法：创建/更新/删除分类、批量加成员、移除成员。实现 `SYS:<ASSET>:<slug>` / `USR:<userId>:<slug>` 主键、slug 冲突 409、USER 分类归属 404、资产类别不匹配 400、成员缺失 404、默认成员重复幂等；请求体媒体类型与标量转换同自选。
- 覆盖 22/100 → **27/100**（backlog 73 = 69 + 4）。

## 3. 验证

| 命令 | 结果 | 证据 |
| --- | --- | --- |
| 全量（真实 PG16） | **380 passed, 2 skipped, 1 failed**，退出 1；失败为既有 OKX 文案；跳过为 2 个 worker 冒烟 | `pytest-full-with-pg.txt` |
| PG 专项 | **16 passed**，退出 0（含新增顺序/版本、分类写、沙箱 runner、隔离守卫） | `pytest-pg-real.txt` |
| 公共 API 13 个测试文件 + compat | **120 passed**，退出 0 | `pytest-public-api.txt` |
| `pytest -s tests/compat` | **27/100**，backlog 73 | `contract-coverage.txt` |
| Java 互操作夹具 | 退出 **0**；JWT/AES、60/900 秒 | `review-java-interop-rerun.txt` |
| Java JAR 重启 | 当前 V28、up to date、health 200 | `flyway-validate.txt` |
| 就绪 6 变体 | 全部符合预期 | `schema-readiness-variants.txt` |
| Java 请求体/ID/过滤探针 | 415、标量转换、UUID/Long、重复过滤 | `java-watchlist-media-probe.txt`、`java-long-filters-probe.txt` |
| Python 同库探针 | 与 Java 状态码/字段/解析一致 | `python-round6-probe.txt` |
| 沙箱角色前后权限与策略运行 | 撤权 42501 → 授权可读；users 仍拒绝；信号 1 条 | `sandbox-permissions.txt`、`sandbox-runner.txt` |
| Compose 渲染 → Settings | 默认接受；仅旧变量/仅 JDBC 拒绝；不同角色接受 | `compose-output-settings.txt` |
| 隔离守卫 | 超管非所有者、socket 别名、并行运行均拒绝 | `pg-guard-evidence.txt` |
| `systemd-analyze verify` | 退出 0 | `systemd-verify.txt` |
| git 状态/排除范围 | `git diff --check` 0；Java/POM/SQL/Web 无变更 | `git-checks.txt` |

## 4. 评审项对照

| 评审项 | 结果 | 说明 |
| --- | --- | --- |
| P1 覆盖与实时协议 | **PARTIAL** | 27/100；新增分类写；WS/SSE/MCP 未实现 |
| P1 Compose 旧变量/身份 | **PASS（配置与拒绝路径）** | Compose 输出驱动；旧变量/仅 JDBC 拒绝；不同角色接受；API 入队闭环仍缺写接口 |
| P1 沙箱角色缺权 | **PASS** | 最小授权 + 真实 runner 信号 + users 仍拒绝 |
| P1 隔离守卫 | **PASS** | 所有者强制、socket/TCP、并行、随机 DDL |
| P2 自选媒体/标量 | **PASS** | 415、字符串/浮点/布尔名称，失败不落库 |
| P2 指标 UUID/Long/UUID 溢出 | **PASS** | 400 绑定失败，JDK 掩码/全角规则对齐 |
| P2 重复过滤 | **PASS** | 逗号连接，结果集对照 |
| P2 就绪失败历史 | **PASS** | 无版本失败行、重复成功行 |
| P2 sslmode/currentSchema/Duration | **PASS（解析与连接）** | 大写 require、真实 search_path、带符号 Duration；TLS 握手沿用评审证据 |
| P2 注销顺序/版本 | **PASS** | 两种顺序 + 独立连接版本检查；并发为结果集合 |

## 5. 七项验收

| 标准 | 结果 |
| --- | --- |
| AC-1 HTTP/Web | FAIL（27/100，未跑 React 全流程） |
| AC-2 身份与密文 | PARTIAL（真实库身份/密钥/顺序通过；历史交易所/Agent 密文业务入口未验证） |
| AC-3 数据与 worker | PARTIAL（V28/变体/沙箱角色/同库 runner；历史升级与四类事件未完成） |
| AC-4 行情与重算 | FAIL |
| AC-5 交易与计算 | FAIL（分类/自选写与指标读已接通） |
| AC-6 实时协议 | FAIL |
| AC-7 独立接管与回切 | FAIL（真实 8080 切换未演练） |

## 6. 未运行、未编写与缺口

- **未运行**：`mvn -pl tradepulse-bootstrap -am test`（Docker 0 镜像、registry 不可达）；Compose PG17 容器迁移（镜像不可拉取）；真实 8080 停启/回切；React/WS/SSE/MCP；TLS 握手（本轮沿用评审的隔离证书结果，本地未重建）。
- **未编写**：历史升级样本、四类事务提交/回滚通知、API 入队→独立 worker 消费（当前无入队写接口）、受限角色的完整权限矩阵。
- **跳过**：2 个 `test_strategy_runner_integration`（`PG_DSN` 未设）；其余 PG 专项 16 项全部执行。
- **既有失败**：OKX 文案断言（首轮基线）。

## 7. 环境与遗留

- JDK 25.0.3、Maven 3.8.7、PostgreSQL 16.14、Docker 29.1.3（0 镜像）、Python 3.12 venv。
- 测试库 `tradepulse_test` 保留并清理合成数据（仅种子用户）；`runtime_sandbox` 角色在取证后删除，脚本可重建；临时变体库与超管测试角色已删除。
- 未提交、未推送。

## 8. 下一步

补齐行情 candles/ingest/重算与 WS/SSE/MCP，再完成四类事件、历史升级和 8080 同库切换演练。