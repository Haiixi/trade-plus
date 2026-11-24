# 第 2 轮评审 · TradePulse Java → Python

**CHANGES_REQUESTED**。本轮的事务提交顺序、同步鉴权操作移出事件循环、显式候选 Compose profile 和缺失签名配置时拒启动已有证据。按原始目标，Python 实际接入 7/100 个 Java 方法，剩余 93 个和实时协议仍待实现。本轮还确认了签名密钥、令牌有效期与数据库 TLS 配置的兼容性差异。

任务 `2026-11-24-001-java-to-python`，第 2 轮，来源 PIR。当前分支 `codex/java-to-python-migration`，原始与当前 HEAD 均为 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`。核对原始方案和提示词、首轮评审及报告、本轮修复提示词、实施报告、五份实施证据和实际工作区。前两轮实现都在未提交工作区，归属据两轮清单、当前 Git 状态及实际代码对照；Git 本身没有第 1 轮实现的独立提交。受跟踪文件变更共 8 项；Java、历史 SQL、前端源码及 POM 对 HEAD 无差异。评审写入本轮报告、下一轮提示词和批次状态。 [原方案](../../plan.md) · [首次提示词](../../implementation-prompt.md) · [首轮评审](../../review-report.md) · [本轮提示词](repair-prompt.md) · [本轮实施报告](implementation-report.md) · [实施证据](evidence/)

## 需要继续修复的问题

以下位置相对于仓库根，Python 文件名简称指 `runtime/python/tradepulse_runtime/public_api/`。

| 级别 | 位置 | 发现及影响 | 完成条件 |
| --- | --- | --- | --- |
| P1 | `main.py:52`、`runtime/python/tests/compat/test_contract_coverage.py:69` | 公共入口只挂 auth 和 health。兼容测试把“恰好缺 93 项”写成通过条件；返回 49 passed 不能说明前端、采集器、PAPER、WS/SSE/MCP 或 worker 已能接续 | 实现剩余 89 个外部和 4 个内部方法、WS、Agent SSE、两种 MCP 及事务通知。用两端实际行为、协议帧、数据库结果和客户端闭环作最终验收 |
| P1 | `auth_service.py:64` | 登录用普通 SELECT 取得密码与用户版本，验证后直接创建刷新会话。若另一事务在这段时间完成改密或全端注销，已验证旧快照的登录仍可能在撤销后插入有效会话。独立于本轮已修的双 refresh 轮换；结论来自事务路径审查 | 登录按相同的用户行锁次序，基于最新状态校验并签发。补隔离 PG 对改密/注销与在途登录的并发测试，检查最终有效会话 |
| P1 | `config.py:56`、`config.py:103` | Python 裁剪密钥首尾空格，原 Java 取原始 UTF-8 字节。临时密钥普通样本两向通过，带空格样本两向均失败。使用同一配置值 `60000`，Java 得到 60 秒，Python 得到 60000 秒；合法的 `PT15M` 在 Python 启动时报错 | 保留有效密钥字节、校验空白配置；对齐 Spring Duration 语义，并将真实库双向 JWT 和 TTL 样本固化 |
| P1 | `config.py:126` | 实测 pgJDBC 42.7.11 对 `ssl=true` 选 `verify-full`，Python 生成 `require`，失去强制主机名校验；`ssl=false` 分别为 `prefer` 与 `disable`。此次核实的是驱动配置选择 | 保留 Java 的 TLS 策略及显式 sslmode 优先级；隔离证书环境验证正确主机可连接、错误主机按策略拒绝 |
| P1 | `deploy/tradepulse-public-api.service:5`、`docker-compose.yml:44` | unit 的互斥仍是注释，四份 worker 的 After 只规定顺序。两个入口同时启用时可能争用 8080。Compose 对候选服务的 environment 也未转发文档列出的专用 DSN、TTL、CORS 覆盖 | 明确 systemd 冲突及交接顺序，核验最终 Compose 配置和实际访问的库；在隔离环境完成 8080 切入/回切及 worker 恢复 |
| P1 | `store.py:209`、`docs/operations/python-public-api.md:53` | 就绪判断只取最后安装的成功版本并比较整数主版本；仅有 V28 baseline 标记、缺少业务表的库也满足该逻辑。启动说明在空库先做独立 validate 再 migrate，有待应用的迁移时严格执行可能止于第一条 | 核验所需历史和关键表，对空库/升级库/V28/残缺标记四种样本跑实际迁移及 validate。文档把空库 migrate 置于最终 validate 之前，记录失败时的可观测结果 |
| P2 | `runtime/python/tests/test_public_api_pg.py:114`、`runtime/python/tests/test_public_api_transactions.py:93` | PG 用例 finally 使用依赖前面步骤成功才赋值的 tokens/rotated，中途失败会掩盖原断言并阻止清理。慢登录测试以裸 TestClient 从两个线程发请求，未固定为同一个循环；本次另外验证了实际实现的非阻塞性 | 按随机测试邮箱无条件清理，访问测试库前明确验证隔离目标；在一个 ASGI loop 用同步点复现测试。补真实提交失败和注销/改密场景 |
| P2 | `router_auth.py:53` | 请求最小长度使用 Python 码点数，Java DTO 的 @Size 按 UTF-16 单元计数。3 个非 BMP 字符在 Java 长度为 6、UTF-8 占 12 字节，候选注册却返回 400 | 对齐 Java 请求校验，覆盖非 BMP、最小长度及既有 UTF-8 72 字节边界 |

## 首轮 R1–R9 的复核

| 项目 | 本轮判断 |
| --- | --- |
| R1 业务覆盖 | 未完成。OpenAPI 交集 7/100，新增测试确认范围；仍缺实际行为对照 |
| R2 提交顺序 | 已验证用例退出仓储事务后才构造成功响应。ASGI 单测验证提交先于 response.start，模拟提交失败得到 500 并回滚。真实 PG 的延迟提交故障场景尚缺用例 |
| R3 会话并发 | 刷新已按用户→会话持锁，密码与版本分别更新。登录仍存在上表的未协调路径 |
| R4 事件循环与口令 | 当前处理路径和同 loop 探针支持非阻塞结论；72 字节新口令/历史验证的专项通过。有待固定同 loop 回归，另有非 BMP 长度差异 |
| R5 默认启动/就绪 | profile、libpq5 声明及启动/health 模式检查已存在。Flyway 边界样本及候选镜像/8080 运行还需验证 |
| R6 测试隔离 | 公共 API 测试改读专用测试 DSN，正常种子登录按哈希清理。失败路径的清理仍有缺陷 |
| R7 部署与配置 | 应用 DSN 优先级和 worker unit 引用已更新，文档已将 93 项分解为 89 + 4，并将回切标明未演练。systemd 强制互斥、JWT/TTL、TLS 及实际回切仍待完成 |
| R8 缺密钥时启动失败 | 显式开发模式或有效配置才可启动。专项通过；合法含空格配置的互通问题在 R7 跟踪 |
| R9 注册冲突 | `users_email_key` 的冲突→409 映射和对应测试已补；实际数据库验证范围见下方 |

## 七项原始验收

| 标准 | 结果 | 依据 |
| --- | --- | --- |
| AC-1 HTTP/Web | FAIL | 7/100，React、采集器和其他公开入口未达行为等价 |
| AC-2 身份/密文 | FAIL | 有双向成功样本；合法配置会破坏互验，登录并发路径仍待修复，未验证同库应用切换 |
| AC-3 数据库/worker | FAIL | API 中四个业务通知的产生路径缺失；原迁移历史、角色、通知、升级场景整体仍待验收 |
| AC-4 行情/重算 | FAIL | 两套 ingest、聚合、重算和相关 API 尚缺 |
| AC-5 交易与计算 | FAIL | Python worker 已存在，公共策略、回测、Book、交易及指标闭环没有交付 |
| AC-6 实时协议 | FAIL | WS、Agent SSE、两种 MCP 处理器和客户端回归尚缺 |
| AC-7 启动/回切 | FAIL | 候选入口改为显式启用；Java→Python→Java、历史/新增数据和消费进度的演练证据缺失 |

## 独立验证记录

- 从 `runtime/python` 使用实施虚拟环境运行 `python -B -m pytest -q -ra --tb=line -p no:cacheprovider`，并清空 PG_DSN、TRADEPULSE_TEST_PG_DSN，关闭 LIVE 和 MAINNET。**292 passed、6 skipped、2 failed**，退出 1。4 个公共 PG 用例及 2 个策略 runner PG 用例在这次离线运行中跳过。失败仍是 OKX 错误码断言和 Windows 符号链接权限，首轮已在原始提交分别复现。
- 单独运行上述 pytest 命令的专项子集（auth、security、health、config、transactions 和 tests/compat），**49 passed**，退出 0。对应用运行时 `app.openapi()` 和原 Java 清单独立取 method/path 交集，结果 **100 / 7 / 93**（基线 / 匹配 / 缺失）。另在一个 asyncio loop，通过 ASGITransport 和阻塞测试替身，在登录尚未返回时收到 health 200。
- 使用 JDK 21、缓存中的 Nimbus 9.37.3、Boot 4.1.0，在临时目录直接编译原 `JwtService.java`、`ParsedAccessToken.java`、`TradePulseProperties.java`、`SecretCrypto.java`。使用随机测试材料双向检查实际 Java/Python 类，普通 JWT、AES-GCM 均成功；带首尾空格的 JWT 两个方向都失败。另以 Spring Security 7.1.0 验证含非 ASCII 的常规密码 bcrypt 双向通过。用相同 Boot DurationStyle 和 pgJDBC SslMode 读出上表配置值。组件互通不代表已运行 JDK 25 Spring 整栈。
- `codex review --uncommitted` 以只读配置完成，退出 0。独立核对修复提示词、源码、部署单元、配置、测试及 Git 状态；`git diff --check HEAD` 退出 0。
- 互通复核脚本已随批次保存。在 `runtime/python` 使用项目虚拟环境，PowerShell 设置 `$env:PYTHONPATH=(Get-Location).Path`，运行 `python -B ../../pir/2026-11-24-001-java-to-python/iterations/002/evidence/review-java-interop.py`。本次退出 1，准确标出双向空格密钥和两项 TTL 差异。 [复核脚本](evidence/review-java-interop.py)
- 真实数据库复核单独尝试了临时 Windows PostgreSQL 17.6。校验 Maven Central 包摘要后，服务日志确认只监听随机 loopback 端口并已就绪。首个验证脚本等待 pg_ctl 超时，补查时发现二进制包未包含 createdb；已停止该实例并核对临时目录清理。自动审批拒绝了重新下载并运行隔离实例的组合命令，返回“blocked by policy”，未提供细分原因。此尝试没有得到四项 PG 测试或 Flyway 的运行结果。没有使用共享数据库。另未演练 Docker 镜像、JDK 25 完整应用或同库回切。

同批次进入第 3 轮。先关闭登录并发、部署及配置差异，再用交付的公共业务闭环验收全部原目标。 [第 3 轮修复提示词](../003/repair-prompt.md)
