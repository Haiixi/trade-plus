# TradePulse 公共后端迁移 · 第 6 轮评审

**CHANGES_REQUESTED。** 本轮新增 5 个分类写方法。创建、更新、增删成员、删除分类和失败回滚均经 Java/Python 对照，已注册的方法达到 27/100。仍缺 69 个公共方法、4 个内部方法和实时协议。独立 PG16 验证发现，API 与 worker 可以同时连接成功却访问不同的数据，当前不能切换公共 8080。

## 评审范围

任务 `2026-11-24-001-java-to-python`，来源 PIR，批次 `pir/2026-11-24-001-java-to-python/`，轮次 6。分支 `codex/java-to-python-migration`，原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，当前提交 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 4–6 轮共享未提交改动，轮次归属依据实施索引和前轮清单。实际 36 项源码、部署、测试和文档路径与实施索引一致。授权 SQL 脚本属于本轮允许范围。Java 源码、历史 SQL、POM、Web/UI 相对原始基线无差异。另有其他现场未跟踪目录 `.zcode/` 和 `runtime/python/tradepulse_runtime/quant/`。[原方案](../../plan.md) · [首次实施提示词](../../implementation-prompt.md) · [上轮评审](../005/review-report.md) · [本轮提示词](repair-prompt.md) · [实施报告](implementation-report.md)

## 必须修复的问题

以下 Python 服务文件位于 `runtime/python/tradepulse_runtime/public_api/`，`tests/` 相对 `runtime/python/` 解析。

| 等级 | 位置、复核结果及影响 | 修复与验证 |
| --- | --- | --- |
| P1 | `main.py`、`tests/compat/backlog.json`。73 个 Java 方法仍在待办清单，采集、重算、交易、Agent 与实时客户端不能接续。四类事务通知及回切期间在途订单、信号和任务的恢复尚无端到端交付。 | 补齐清单和协议。先形成可由公共 API 驱动、由独立 worker 消费的业务链，观察持久化结果、事务提交/回滚与重试，再完成七项整体验收。 |
| P1 | `config.py:189`、`docker-compose.yml:25`、`docs/operations/python-public-api.md:64`。两个 schema 各自完整迁至 V28，API 在 review_api 报就绪并读到 0 条信号，worker 在 public 已写入 2 条。同名主机、端口、库名但不同 libpq 实际地址也能通过检查，两个连接实测落在不同 PG 实例。仅设旧 DSN 时，API 已拒绝启动，但按文档先执行的独立 Flyway 作业仍解析为默认库。 | 在执行迁移及启动相关进程的实际入口核对数据库目标与业务表所属 schema，覆盖不同角色、hostaddr、search_path、旧变量冲突。用隔离库验证错误目标在首次写入前被拒，正确配置下 API 与独立 worker 互见同一任务。同步运维文档对旧变量透传的表述。 |
| P1 | `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql:28`。在仅有自定义业务库、没有名为 tradepulse 的库的实例上，对目标库执行发布脚本，psql 以退出码 3 停在固定库名的 CONNECT 授权，后续授权未执行。固定库名来自原始脚本，默认库下 runner 已能生成信号。 | 依据实际连接的目标库安全授予 CONNECT。在自定义库和默认库分别以实际角色跑策略，并核对信号与敏感表权限。 |
| P1 | `tests/pg_isolation.py:42`、`:62`、`:79`。非所有者超级用户、常见 socket/localhost 别名及并行测试现已被拒。守卫仍只检查名称、所有者和协作锁，无法证明目标可供本次测试清理，解析出的身份还遗漏实际 hostaddr。两个不同表示可指向同一共享数据库却通过预检查。该路径后续执行 DDL 与清理。 | 用本次创建的一次性数据库或可核验的专属目标运行写测试。在专属实例中覆盖实际同库的连接别名、非专属 owner 连接和并行运行，失败发生在业务写入前。 |
| P2 | `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql:35`。新增 signals 整表 SELECT 使该角色也能读取所有信号载荷。评审在 PG16 仅授予四个冲突键列的读取权，实际 runner 仍可重复处理同一根 bar 并只保留一条信号，读取 payload 返回 42501。 | 按实际 INSERT/ON CONFLICT 收窄新增权限，并验证对已应用旧授权的角色同样生效。分别测试策略信号、重复消费和敏感列拒绝。 |
| P2 | `router_marketdata.py:148`、`:177`、`:241`、`router_watchlist.py:29`。真实服务对照中，分类 sortOrder 为空串或 scope 为带外空白的 USER 时，Java 创建成功，Python 返回 400。scope 为 null 时，Java 返回字段级 VALIDATION_ERROR，Python 返回通用 400。另经控制器对照，部分非 application 类型的 +json 被 Python 接受，过大 JSON 数值可能触发 Python 500。 | 对分类、自选写入按 Java 的媒体类型、Jackson 字段转换及校验错误体实现。覆盖空可选整数、枚举空白/null、列表元素、数值越界、application 厂商 +json 和不支持的媒体类型。通过独立读请求核对失败后的数据。 |
| P2 | `spring_binding.py:103`、`router_custom_indicator.py:41`。常见短写及分组掩码样本已修正。JDK 拒绝的总长超过 36 的 UUID 仍可能被 Python 解析到现有记录。指标详情使用 Spring UUID 参数绑定，合法短写前后的空白在 Java 会被裁剪，Python 返回 400。 | 分别按 Spring 控制器参数和直接调用 JDK 的服务路径处理，验证总长、分组和裁剪结果。比较返回的实际记录与 400/404。 |
| P2 | `tests/test_public_api_pg.py:360`、`:377`、`:381`。已有顺序回归和独立连接的版本读取。两次 204 与最终版本仅增加一次仍能通过并发测试，因为响应和版本各自用独立的允许集合断言。请求发出前的屏障也未确定两次鉴权和锁的先后。 | 确定性安排两次鉴权完成再竞争锁、首个事务提交后再鉴权等交错。按实际成功次数关联断言精确版本、会话状态和失效原因，同时保留登录与改密回归。 |
| P2 | `config.py:30`。已验证上轮的显式 REQUIRE、有效 schema 连接以及带符号 Duration 样本修复。剩余配置边界包括 Java 接受的 PT1.S（1 秒）使 Python 拒绝启动，Python 接受 Spring 拒绝的十位小数秒。 | 用 Spring Boot 4.1.0 对照持续时间边界，校验启动结果及实际存储的过期时间。 |

## 原始验收

| 标准 | 结论 | 已确认及缺口 |
| --- | --- | --- |
| AC-1 HTTP 与 Web | FAIL | 27/100，health/info 另计。本轮新增分类正常写入、幂等和回滚与 Java 相符。仍有绑定差异，React 业务全流程待交付。 |
| AC-2 身份与密文 | UNVERIFIED | Java 与 Python 可接续密码、JWT、refresh 和改密撤销。两端 JWT/AES 夹具已有记录。交易所和 Agent 的历史密文经实际业务入口使用仍未验收。 |
| AC-3 数据库与 worker | FAIL | PG16 空库、V28 重跑及上轮 V22 历史升级已有证据。无版本失败记录可阻止就绪，默认库的受限 runner 可运行。自定义库授权、数据目标一致性、API 入队到独立消费及四类提交通知未满足。 |
| AC-4 行情与重算 | FAIL | 分类读写已接续。两套 ingest、聚合、重算和推送链路仍缺。 |
| AC-5 交易与计算 | FAIL | 实际受限角色能写信号，公共策略写入、回测、PAPER 成交/持仓、Book、指标计算及风控闭环尚缺。 |
| AC-6 实时协议与 Agent | FAIL | 仍缺可由原客户端使用的 WS、聊天 POST SSE 和两种 MCP 传输。 |
| AC-7 接管与回切 | FAIL | 隔离库回接 Java 的账号、分组样本通过。未完成 PG17 Compose 及真实 8080、8091、各常驻 worker 的单写切换、积压交接与回切。 |

## 验证记录

- 评审在一次性 PG16 上运行 JDK 25 / Spring Boot 4.1.0 JAR，核对其内嵌 28 份 SQL 与仓库逐字节一致。用已鉴权账号在 Java 和同样本的 Python 克隆库上分别执行分类接口。两端创建 201、重复创建 409、更新 200。含有效及缺失标的的批次返回 404，随后成员数均为 0。重复添加有效成员两次均为 204，最终成员数均为 1。移除和删除返回 204。Java 接回 Python 写过的库后，旧令牌失效，新密码、令牌与自选分组可读。[双端运行输出](evidence/review-category-pg16.txt)
- 在新 PG16 库用普通库所有者复跑全量 `pytest -p no:cacheprovider -q -ra --tb=line`，得到 **380 passed、2 skipped、1 failed**，退出 1。失败为首轮已有的 OKX 文案断言，两个 worker 冒烟因 PG_DSN 未配置跳过。单跑公共 API 数据库专项 **16 passed**。受限角色的一条信号由独立角色测试取得。路由清单复跑 2 passed，27/100。[实施方全量记录](evidence/pytest-full-with-pg.txt) · [路由计数](evidence/contract-coverage.txt)
- 独立执行 Compose 渲染并从实际环境构造 Settings，默认配置和一致的新配置可启动，仅旧 DSN 或仅 JDBC 的 API 均拒绝。独立 Flyway 容器配置不经过此 API 检查。两实例与两 schema 的实际连接结果见评审发现。PG16 临时 CA 验证裸 ssl 在主机名匹配时成功、不匹配时拒绝，显式 REQUIRE 两端均建立加密连接。配置、部署及健康专项 22 项通过，systemd 静态验证退出 0。[数据库与部署复验](evidence/review-database-checks.txt)
- 第 5 轮取得的 V22→V28 策略、订阅和 PAPER 订单升级样本仍适用于同一组 SQL。本轮评审使用已有 JAR，未重建完整 Maven/Testcontainers 基线。PG17 容器、真实 8080 切换及客户端实时协议未在本轮评审实跑。[上轮历史升级证据](../005/review-report.md)

本轮结论已记录在同一批次，第 7 轮修复产物已有独立路径。[第 7 轮修复提示词](../007/repair-prompt.md)
