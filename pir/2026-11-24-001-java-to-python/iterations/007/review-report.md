# 第 7 轮独立评审

**CHANGES_REQUESTED** · 2026-11-25。第 7 轮新增的两个回测查询已注册，受限角色现在能在自定义数据库内运行策略。优先分配的行情写入与独立 worker 消费尚未交付。实施报告标为通过的数据库目标检查、测试隔离和 UUID 兼容均有可复核的反例。

任务 `2026-11-24-001-java-to-python`，规划来源 PIR。原始基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，当前分支 `codex/java-to-python-migration`，HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 4–7 轮改动在共享工作树，40 个源文件、部署、测试和文档路径由批次状态追踪，逐轮归属参考实施报告。Java、POM、历史迁移、Web/UI 及规格目录相对原始基线的跟踪文件检查无差异。评审只写批次产物。[原方案](../../plan.md) · [首次派工](../../implementation-prompt.md) · [本轮派工](repair-prompt.md) · [本轮实施报告](implementation-report.md) · [上轮评审](../006/review-report.md)

## 需要修改

| 等级 | 实际结果与影响 | 修复及验收 |
| --- | --- | --- |
| P1 | 本轮要求优先通过公共服务入口写入并让独立 worker 消费。覆盖测试实得 29/100，余 67 个公共方法、4 个内部方法。新增的是两个回测 GET。受限角色成功直接调用策略处理函数仍缺 HTTP 写入、提交后通知与常驻进程消费三者的共同证据。 | 下一轮用一条固定的 5m 行情，从签名 HTTP 请求跑到数据库、已提交的 `candle_updated` 和独立策略进程写出的信号，保留可复跑命令。 |
| P1 | `runtime/python/tradepulse_runtime/public_api/db_guard.py:20` 只解析配置。在同一临时库让 JDBC 指定另一 schema，旧 API DSN 和 worker 均指向 public。Compose 渲染后的前置检查退出 0，API 与 worker 的实际连接比较也通过。同版 Flyway 按渲染后的 JDBC 地址又在另一 schema 写入了 28 项迁移，两个 schema 都有完整历史。 | 在迁移首笔写入前核对 Flyway、API 实际选中的 DSN 和 worker 的有效数据库及业务 schema，覆盖不同角色与旧变量的优先级。复核错配时目标 schema 无新增迁移记录，匹配时可正常迁移。 |
| P1 | `runtime/python/tests/pg_isolation.py:125` 对固定名称的表执行清理。正常退出只解锁和关闭，单独运行后仍能查到标记表。进入失败时异常分支执行 `DROP TABLE IF EXISTS`，包括第二个调用未取得锁的情况。库名、所有者及能够创建表不足以确认整库可供本轮清理。 | 用本次创建或能验证归属的专用测试目标。进入失败不得修改其中的对象，持锁者只清理本次创建的对象。在一次性实例分别验证正常退出、并行拒绝、已有同名对象的保留。 |
| P2 | `runtime/python/tradepulse_runtime/public_api/spring_binding.py:144` 删除指标 ID 内部空格，`backtest_service.py:33` 的 `strip()` 接受回测 ID 两端的不换行空格。相同输入下 Spring MVC 夹具返回 400，Python 实际路由访问到测试记录并返回 200。普通短写及两端 ASCII 空格，两端均接受。 | 分别对照 Spring 路径绑定与 Java 服务的 `String.trim()`、`UUID.fromString`，保留合法短写，查询归属与错误状态一起回归。 |
| P2 | `runtime/python/tests/test_public_api_pg.py:360` 已把版本增长与成功请求数关联，并有顺序执行用例。并发用例的屏障仍在发请求之前，无法确定两次鉴权都已结束、随后才竞争数据库锁。 | 在隔离库可观察的鉴权或事务边界控制交错，确定性验证两个请求都已获准时的提交计数，保留现有先提交再鉴权场景。 |

## 独立验证与环境

- 在项目虚拟环境取消两项业务/测试 DSN 后执行 `python -m pytest -q -ra -m 'not integration' -p no:cacheprovider`。369 通过，1 项既有 OKX 错误文案断言失败，20 项集成测试未选。另跑 `pytest -qs tests/compat` 两项通过，计数覆盖 HTTP 方法和路径。Java/Python 临时 JWT 与 AES 双向夹具退出 0，systemd unit 静态校验和 `git diff --check HEAD` 均退出 0。[Python 输出](evidence/reviewer-pytest.txt) · [双向夹具](../004/evidence/review-java-interop-708.py)
- 在临时目录初始化 PG16 独立实例，使用随机回环端口，Flyway 12.4.0 对仓库 V1–V28 完成迁移与校验。运行 `pytest -q -p no:cacheprovider tests/test_public_api_pg.py`，18 项通过。在自定义库应用发布授权脚本，以实际 `runtime_sandbox` 角色两次处理同一根 bar，信号计数均为 1。CONNECT 和四个冲突键的读取权符合预期，payload 和 users 均不可读。该角色验证调用了实际处理函数，本次未演练常驻进程从 API 接收事件。Flyway 反例同样使用该临时实例和 Compose 渲染的配置。已关闭临时实例。[PG16 复核输出](evidence/reviewer-pg16.txt)
- UUID 对照使用项目版本 Spring 7.0.8 的 MockMvc 控制器夹具绑定及 Java 回测服务使用的解析表达式，Python 使用实际 FastAPI 路由和内存样本。指标路径样本为 `0-1%200000-0-0-1`，回测路径样本为 `%C2%A00-10000-0-0-1%C2%A0`，都返回了上述 400/200 差异。正常查询的所有者、状态筛选、时间排序及字段另以源码及测试核对。分类 JSON 和 Duration 的本轮回归样本在 Python 套件通过，Java 对照沿用实施证据。[分类 Java 样本](evidence/java-category-binding-probe.txt) · [Java 回测参照](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/backtest/service/BacktestService.java)
- 本机是 Ubuntu 24.04.2 LTS。systemd 运行 8091 内部 Python、Web、策略、回测、执行和融合 6 项服务，宿主 PG16 在线。Java bootstrap 停止，迁移用 public-api unit 未安装，8080 无监听。长期运行服务的工作目录属当前仓库，无法据此追认其已加载当前提交。本机 Docker daemon 实测 0 镜像、0 容器。Compose 所需 PG17、Flyway、项目服务镜像和 Java 测试所需 PG16 Alpine 均无本地缓存。此次限时匿名探测 Docker Hub registry 超时。尚无 PG17 容器、完整 Testcontainers 或实际切换演练的通过证据。[服务器核查](evidence/reviewer-host.txt)

## 七项发版验收

| 验收项 | 本次结论 |
| --- | --- |
| AC-1 HTTP 与前端 | 未通过。已注册 29/100，UUID 绑定仍有差异，React 全流程待验。 |
| AC-2 身份与密文 | 部分验证。双向夹具通过，第 5 轮已验跨运行时会话。交易所及 Agent 的历史密文仍缺业务入口验证。 |
| AC-3 数据库与 worker | 部分验证。PG16 空库迁移、校验和受限角色已验。第 5 轮已有 V22 历史升级证据。本轮仍有迁移目标和测试隔离问题，四类事务事件的完整证据待补。 |
| AC-4 行情与重算 | 未通过。完整采集、聚合、重算和重启恢复待交付。 |
| AC-5 交易与计算 | 未通过。部分策略处理和回测读可用，策略、回测、PAPER、Book 全流程待验。 |
| AC-6 实时与 Agent | 未通过。WS 原始帧、聊天 SSE 及两种 MCP 传输待验。 |
| AC-7 部署与回切 | 未通过。线上 8091 已运行，仍缺隔离环境中公共 8080 的接管、回切和在途任务恢复。 |

当前 0/7 项达到发版标准。为减少重复送审，第 8 轮优先交付已在原计划排在前面的行情写入与消费。迁移和隔离缺陷继续作为独立待办追踪，相关部署验收与共享环境写测试须先解决对应问题。[第 8 轮派工](../008/repair-prompt.md)
