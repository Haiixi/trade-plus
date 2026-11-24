# TradePulse Python 迁移 · 第 1 轮评审

**CHANGES_REQUESTED**。候选服务已有鉴权与健康检查，100 个 Java HTTP 映射中接入 7 个。当前默认 Compose 启动会占用 Java 的 8080，已交付的鉴权还存在事务提交时序和并发一致性问题。本轮无法交付可切换的公共后端。

## 核验对象

任务 `2026-11-24-001-java-to-python`，第 1 轮，规划来源 PIR。分支 `codex/java-to-python-migration`，原始与当前 HEAD 均为 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`。核对了同目录 [原始方案](plan.md)、[实施提示词](implementation-prompt.md)、[实施报告](implementation-report.md)、[实现方证据](evidence/) 及未提交工作区。实现方报告 PARTIAL。相对该提交，4 个受跟踪文件有改动，另有实现、测试、部署和证据文件未跟踪；范围与报告对应。原 Java 源码及 Flyway 历史文件无差异。

## 发现与修复要求

| 编号 | 严重性与位置（相对仓库根） | 可观察影响 | 修复及复验 |
| --- | --- | --- | --- |
| R1 | **P1**　`runtime/python/tradepulse_runtime/public_api/main.py:28`，`evidence/api-contract-inventory.json`（本批次） | 应用只挂载 auth 和 health。动态 OpenAPI 与 Java 清单交集为 7，缺 89 个外部和 4 个内部方法；WS、聊天 SSE、两种 MCP、业务事件发布均缺实现。清单仅记方法、路径、控制器、文件、行号。`runtime/python/tests/compat/` 缺失 | 按原范围完成行情/重算、策略/指标/订阅、交易/回测、Agent/实时协议。给 100 个方法绑定输入、权限、响应、失败、状态及副作用；用真实客户端和 worker 对照两端 |
| R2 | **P1**　`runtime/python/tradepulse_runtime/public_api/router_auth.py:23`，`store.py:172`（同一包） | request-scope 的 yield 依赖在响应发完后退出并提交事务。用 ASGI 事件记录器与仓储替身实测注册顺序为 `response start 201 → response body finished → store context exit`。提交若失败，客户端已经拿到成功响应和令牌 | 将用例事务提交放在发送响应前，覆盖提交失败时的响应、回滚和另一连接的可见性 |
| R3 | **P1**　同包 `store.py:142`、`store.py:148`、`store.py:118`，`auth_service.py:125` | 刷新先查后无条件撤销，两笔并发事务可各签发一个后继。全端退出也回写此前读取的 password_hash 和版本，可能覆盖并发改密。本项为 SQL 和事务边界静态核验，现有顺序测试无法验证并发语义 | 用数据库原子消费、用户级一致锁序及针对字段的更新；以两条隔离 PG 连接验证唯一后继、改密与注销并发后版本和密码一致 |
| R4 | **P1**　同包 `router_auth.py:75`、`security.py:35` | async 路由直接执行同步 SQL 和 bcrypt，在单进程入口可阻塞其他请求。新口令编码还静默截断到 72 个 UTF-8 字节，而本地 Spring Security 7.1.0 的 BCrypt 编码分支对超限输入抛出异常 | 将整段同步用例移出事件循环，保持提交时序；区分新口令编码与历史哈希验证，测试多字节边界、长口令及慢请求期间的响应 |
| R5 | **P1**　`docker-compose.yml:35`、`docker-compose.yml:49`、`README.md:99`、同包 `store.py:158` | 默认 Compose 会让部分实现先绑定 8080，随后 README 的 Java 启动命令无法绑定端口。API 只等待 PG 健康就绪，一次性迁移在独立 profile；空库也能通过 SELECT 1，此时鉴权查表会失败 | 候选 API 显式启用，保留默认 Java 流程；为候选入口落实迁移完成/模式就绪条件。分别验空库启动、V28 重启、旧版启动和同库回切 |
| R6 | **P1**　`runtime/python/tests/test_public_api_pg.py:19`、`:38`、`:70` | 只要设置通用 PG_DSN，全量 pytest 即会对该库写入会话及测试账户并执行清理；种子登录新增的会话无对应清理。本次复跑刻意清空 PG_DSN | 使用临时库或显式专用测试 DSN 并验证隔离，清理所创建会话；验证配置缺失时不会访问共享数据库 |
| R7 | **P1**　`deploy/tradepulse-public-api.service:5`、同包 `config.py:45`、`docs/operations/python-public-api.md:73` | 单元互斥只有注释，原四个 worker 的启动顺序仍引用 Java；同一环境文件内若同时设置应用与 worker DSN，API 会优先选通用 PG_DSN。文档把尚未演练的回切写成已成立；第 9 行还把剩余接口多算 4 项 | 明确服务互斥、数据库身份和启动顺序，对照 Java 的实际密钥字节及 TTL 配置。实测候选镜像内 psycopg/libpq、空库升级、受限角色和 Java→Python→Java 后再标记可用，修正文档数量及结论 |
| R8 | **P1**　`runtime/python/tradepulse_runtime/public_api/config.py:56`、`docker-compose.yml`、`deploy/tradepulse-public-api.service:11` | 缺少签名配置时回落到仓库中的开发密钥，Compose 发布公共端口，systemd 允许环境文件缺失；配置遗漏的部署仍可对外提供鉴权服务 | 对外部署在配置缺失时启动失败，开发默认值限显式本地测试；用测试值验证 Java/Python 互认与配置缺失行为 |
| R9 | **P2**　同包 `auth_service.py:52`、`store.py:97` | 注册用例先查后插，现有数据库唯一键保证邮箱唯一，但并发冲突未映射为 EMAIL_TAKEN，后到的请求可能返回 500 | 明确映射邮箱唯一约束，隔离库验证同邮箱的并发注册得到 201 和 409 |

## 验收判定

| 标准 | 结果 | 已有证据与缺口 |
| --- | --- | --- |
| AC-1 HTTP / Web | FAIL | 7/100 个映射及 health/info；无两端可执行契约套件、React 端到端和余下 93 项实现 |
| AC-2 身份 / 密文 | FAIL | 30 个专项测试通过；R2–R4、R8 直接影响已交付路径。Nimbus 真双向、密文与历史会话同库互操作仍 UNVERIFIED |
| AC-3 数据库 / worker | FAIL | 有 Flyway 模板，但候选服务里四个业务通知的发布逻辑尚缺；空库/旧库/V28 校验和、角色、真实提交与回滚均 UNVERIFIED |
| AC-4 行情 / 重算 | FAIL | 两套 ingest、指标、重算、推送的公共端实现尚缺 |
| AC-5 交易 / 计算 | FAIL | 现有 worker 可作参照，候选策略/订阅、PAPER、回测、Book、指标入口及对照闭环尚缺 |
| AC-6 WS / SSE / MCP | FAIL | 鉴权路径前缀存在，处理器、握手/事件/工具协议对照均缺 |
| AC-7 启动 / 回切 | FAIL | 默认端口归属已发生回归；现有 8089 冒烟只见无库时 health 503、login 500。8080 独立运行与同库回切尚未实测 |

## 本次独立验证

| 检查 | 命令或方法与结果 |
| --- | --- |
| 版本与文件 | 根目录 `git rev-parse HEAD`、`git status --short --branch --untracked-files=all`、`git diff --stat HEAD`、`git diff --check HEAD`。核对未跟踪的实现和测试；受跟踪差异的格式检查退出 0 |
| 路由 | 在 `runtime/python` 导入 `tradepulse_runtime.public_api.main:app`，将 `app.openapi()["paths"]` 的 method/path 对与本批次清单取交集。匹配 7/100，清单之外另有两个 Actuator GET |
| 鉴权专项 | 同目录，使用实施虚拟环境执行 `python -B -m pytest -q -ra -p no:cacheprovider tests/test_public_api_auth.py tests/test_public_api_security.py tests/test_public_api_health.py`。**30 passed**，退出 0 |
| 事务顺序 | 通过 ASGITransport 在内存替身上执行正常的注册用例；在 ASGI send 和仓储上下文退出各记录一次事件。结果见 R2。该观察确认响应顺序，真实 PG 提交失败仍需回归 |
| Python 全量 | 同目录清空 PG_DSN、关闭 LIVE/MAINNET，执行 `python -B -m pytest -q -ra --tb=line -p no:cacheprovider`。**273 passed、4 skipped、2 failed**，退出 1。跳过的是两项公共 API PG 测试和两项策略 runner PG 测试 |
| 原始版本对照 | 用 `git archive HEAD` 的 Python 源码、脚本和测试在临时目录分别运行 `test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen` 与 `test_sync_cn_sina_data.py::test_publish_snapshot_replaces_symlink`。原始提交同样两项失败，分别是错误码断言差异和 Windows 创建符号链接权限。这两项不归责于候选实现 |
| 补充代码审查 | 在同一工作区执行 `codex review --uncommitted`（只读配置），退出 0。对照实际文件复核其静态发现，包括签名配置缺失回退、镜像 libpq 依赖与并发注册冲突；测试数字来自本次由评审者单独执行的 pytest |
| 核验限制 | 当前 PATH 为 JDK 21，未发现 Docker/Podman 及 PG 服务端工具，未运行 JDK 25/Testcontainers、Flyway、真实 PG 并发、8080/Web 或回切。实施方 Java 日志还带 `-DskipTests` 并在编译中止，没有 Java 测试结果 |

## 后续

同批次进入第 2 轮，先修复已交付部分的事务和默认启动路径，再补齐原范围及差分证据。完整下一轮边界见 [第 2 轮修复提示词](iterations/002/repair-prompt.md)。
