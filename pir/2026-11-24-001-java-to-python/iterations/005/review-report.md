# TradePulse 公共后端迁移 · 第 5 轮评审

**CHANGES_REQUESTED。** Python 已接入 22/100 个 Java HTTP 方法，本轮新增 5 个自选写方法和 2 个自定义指标读方法。余下 74 个公共方法、4 个内部方法及实时协议尚缺。升级时只配置旧数据库变量，Compose 仍可能让服务成功启动在错误的库上。当前候选服务不具备接管 8080 的条件。

## 范围与基线

任务 `2026-11-24-001-java-to-python`，来源 PIR，批次 `pir/2026-11-24-001-java-to-python/`。原始干净基线为 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，分支 `codex/java-to-python-migration` 当前 HEAD 为 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 4、5 轮共用未提交工作树。35 条源码、测试、运维文档及部署文件记录与实施索引一致。Java 源码、迁移 SQL、POM、Web/UI 自原基线无差异。`.zcode/` 和现存未跟踪的 `runtime/python/tradepulse_runtime/quant/` 由实施者标注为其他现场文件，未计入交付。轮次归属依据前轮清单和现存证据，Git 没有单独的第 4 轮提交。[原方案](../../plan.md) · [首轮实施提示词](../../implementation-prompt.md) · [前轮评审](../004/review-report.md) · [本轮任务边界](repair-prompt.md) · [实施报告](implementation-report.md)

## 需要修复的问题

下表的 Python 业务文件位于 `runtime/python/tradepulse_runtime/public_api/`，表内 `tests/` 相对于 `runtime/python/`。各项均对照当前候选工作树。

| 等级 | 位置与实际影响 | 修复及验收 |
| --- | --- | --- |
| P1 | `main.py` 与 `tests/compat/backlog.json`。已接入的方法可从 OpenAPI 核对，78 个未实现。采集入库、重算、策略写入、PAPER 与 Agent 无法跑完。WS、聊天 SSE、两种 MCP 传输待交付。 | 完成剩余方法，逐个对照响应、持久化与通知，运行现有 React、采集器和常驻 worker。验收包含原始协议帧和回切观测。 |
| P1 | `docker-compose.yml:46`、`tests/test_public_api_deploy.py:19`、`config.py:158`。真实 Compose 渲染会丢弃旧的 `TRADEPULSE_PUBLIC_API_DSN`。只指定旧库地址时，API 配置检查成功，Flyway 和 API 均选择默认库。直接给 Settings 传旧变量的用例绕过了这个入口。配置比较还遗漏 libpq 的实际地址和省略库名时的用户默认值，也会拒绝部分同库别名。 | 在迁移或启动前兼容旧目标，或明确拒绝有冲突的配置。从 Compose 输出驱动测试，分别验证默认、仅旧变量、仅 JDBC、一致/冲突配置与不同角色，再由独立消费者确认收到 API 创建的任务。 |
| P1 | `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql:30`、`runtime/python/tradepulse_runtime/strategy_runner/engine.py:171`。在真实 PG16 用授权脚本创建的 runtime_sandbox 可读订阅，但查 custom_indicators 返回 SQLSTATE 42501。runner 会在执行有属主的活动策略前查询该表，即使策略未引用指标，也会在计算信号前中断。 | 在原方案允许的角色脚本中补足该查询所需的最小读取权限。以该角色运行同样本策略，确认生成信号，并用独立事务复核 users 等敏感表仍不可读。 |
| P1 | `tests/pg_isolation.py:47`、`:71`。随机 DDL 名及排他锁已实现。但非库所有者的超级用户仍可通过。Unix socket 和 TCP 访问同一 PostgreSQL 时，守卫可能给出不同身份。库名与 advisory lock 无法证明被选中的库确属本次测试。 | 使用测试夹具创建或能核验专属归属的临时库，按实际目标识别连接别名。覆盖非所有者、共享目标及两个并行测试运行，只清理本轮创建的对象。 |
| P2 | `router_watchlist.py:29`、`:50`、`:66`。在已鉴权的新建分组请求中，携带 JSON 的 `text/plain` 在 Java 返回 415，在 Python 返回 201 并持久化。JSON 排序值 `"8"`、`5.75` 在 Java 被接受为 8、5，在 Python 均为 400。布尔名称也被序列化成不同的字符串。 | 对创建、更新和添加成员按 Java 的消息转换器、校验与错误体对照媒体类型和标量转换。断言状态、响应字段及失败后的库状态。 |
| P2 | `custom_indicator_service.py:30`、`tests/test_public_api_custom_indicators.py:99`、`spring_binding.py:65`、`:78`。指标详情的 Java 控制器直接绑定 UUID，无效标识为 400，Python 返回 404。组号全角 １０ 在 JDK 对应 10，Python 拒绝。非标准 UUID 的分组溢出在两端可能解析为不同记录，例如 `0-10000-0-0-1`。 | 区分 Spring 参数绑定失败和业务查无记录，按 JDK 输入长度、各分组位宽和字符规则转换。对本人、他人、缺失和非法输入比较响应及实际选中的 ID。 |
| P2 | `router_marketdata.py:72`。整数分页的已报告样本对齐。对重复的字符串过滤条件，Spring 把 q 或 categoryId 的多个值用逗号连接，Python 只取第一个值，可返回不同的标的。 | 按目标参数类型处理多值，保留分页取首个值的规则，使用会改变结果集的样本对照两端查询。 |
| P2 | `store.py:289`。完整 V1–V28、缺表、版本 28.1 及带版本的失败记录均可辨别。加入 version 为 NULL 的失败迁移后，PG16 上 `schema_ready()` 仍返回 True。该 SQL 在检查 success 前排除了这类历史行。 | 对目标 schema 的全部失败记录做检查，单独从有效成功记录核对必需版本。添加无版本失败记录与成功重复迁移的回归。 |
| P2 | `config.py:123`、`:179`。隔离证书握手中，显式 `sslmode=REQUIRE` 在 pgJDBC 成功，在 Python 被 libpq 拒绝。合法 JDBC `currentSchema` 也不能原样交给 libpq。Spring 接受正总时长 `PT1M-30S`，Python 拒绝；Python 接受 Spring 拒绝的 `P1DT`。 | 对照实际驱动处理模式值和 schema 选择，验证生效的连接与就绪结果。按 Spring Duration 的合法及非法输入校准配置，保留常用亚秒值的修复。 |
| P2 | `tests/test_public_api_pg.py:297`、`:352`。已验证首个注销提交后旧令牌返回 401。发送请求前的屏障仍不能确定两次鉴权和锁的先后。最终会话计数已断言，版本计数仍缺独立连接验证。 | 控制鉴权完成、锁竞争与提交的顺序，分别验证登录与改密、刷新、全端注销的两种合法交错，并核对失效原因、有效会话与最终 token_version。 |

## 七项验收

| 标准 | 结果 | 证据与缺口 |
| --- | --- | --- |
| AC-1 HTTP 与 Web | FAIL | 22/100 个方法已注册，health/info 另计。自选请求体、指标 ID、重复筛选存在实测差异，未完成原 React 业务流程。 |
| AC-2 身份与密文 | UNVERIFIED | Java 账号、JWT、refresh 可由 Python 接续。Python 改密后切回 Java，旧 JWT/refresh 均为 401，新密码和新 JWT 可用，新 refresh 轮换 200、重放 401。双向 JWT/AES 夹具通过，仍缺历史交易所/Agent 密文经业务入口使用及其完整归属验证。 |
| AC-3 数据与 worker | FAIL | PG16 通过空库、V22 历史样本升级、V28 重跑及校验和负例。普通测试连接直接调用两次 handle_candle 只产生一条信号，部署授权角色则缺少指标读取权限。API 入队到独立 worker 消费，以及四类事务提交后通知和回滚静默，仍缺完整证据。 |
| AC-4 行情与重算 | FAIL | 标的读路径与金额回归保留，采集、聚合、重算及推送未交付。 |
| AC-5 交易与计算 | FAIL | 自选写入和指标查询已接通，策略、订阅、回测、PAPER、Book、指标计算和风险控制闭环尚缺。 |
| AC-6 实时协议与 Agent | FAIL | 原客户端所需的 WS、聊天 SSE、MCP 两种传输尚无可用协议实现。 |
| AC-7 独立运行与回切 | FAIL | 已在隔离库验证 Java 可用 Python 新写的分组及会话。实际公共 8080、PG17 Compose、8091 及多 worker 的停启、断线重连和积压恢复仍待演练。 |

## 独立验证及前轮追踪

- 用 `pg_virtualenv -t -v 16` 启动一次性 PG16，JDK 25 在随机回环端口运行已有的 Spring Boot 4.1.0 JAR。JAR 内的 28 份 SQL 与仓库逐字节匹配。Java 注册测试账号并执行请求样例后停机，Python TestClient 在克隆库验证同一账号、分页、写入和改密，退出后再在该库启动 Java。Java 读到 Python 新建分组的相同 ID 和名称。自选请求样例均使用临时账号并核对状态与返回字段。[应用对照与测试输出](evidence/review-local-pg16.txt)
- 在该一次性集群上运行 `python -B -m pytest -q -ra --tb=line -p no:cacheprovider`，结果 **370 passed、2 skipped、1 failed**，退出 1。失败为首轮已记录的 OKX 文案断言。两项跳过为未设置 worker PG_DSN 的集成冒烟。另以普通测试库所有者在新库单跑公共 PG 专项，13 项通过。运行 `pytest -sq tests/compat`，2 项通过，覆盖清单为 22/100。现有契约测试核对路由登记及待办集合。[PG 专项](evidence/pytest-pg-real.txt) · [契约清单计数](evidence/contract-coverage.txt)
- 独立执行 `docker compose --env-file /dev/null --profile migrate --profile python-api --profile workers config --format json` 并用输出构造 Settings。默认配置成功，只给旧 DSN 时同样成功且目标为默认库，仅覆盖 JDBC 时拒绝，新 JDBC 和 worker DSN 一致时成功。`systemd-analyze verify deploy/*.service` 退出 0，两个入口现保留一条排序边。自选成员已批量读取，双用户分类可见性已有测试及运维记录。
- 在独立 PG16 使用 Flyway 12.4.0 API 运行 migrate、validateWithResult、再 migrate，计数依次为 28、28 条通过、0 项新增，改变临时 V28 校验和后得到 CHECKSUM_MISMATCH。临时 CA 和只含 localhost 的证书下，裸 ssl 的主机成功、地址不匹配失败，两端结果一致；显式小写 require 两端成功，大写 REQUIRE 仍有差异。完整 Maven/Testcontainers、PG17 容器、Web 客户端和真实 8080 切换均未在本轮评审运行。

- 在 PG16 用原 Flyway 迁至 V22，写入账号、策略及版本、订阅、PAPER 账户和订单，再迁至 V28（6 项），validate 成功。前后核对 public_id、用户归属、源码、周期、订单幂等键、数量 2.125 和价格 3.75 均一致。另用授权脚本创建的 runtime_sandbox 登录，读取订阅成功，读取 custom_indicators 和 users 各返回 SQLSTATE 42501。后者符合角色隔离预期。

第 5 轮评审已归档，同一批次进入第 6 轮。[修复提示词](../006/repair-prompt.md)
