# 第 3 轮评审 · TradePulse 公共后端迁移

**CHANGES_REQUESTED**。本轮交付了行情标的列表与详情，Java 方法覆盖由 7/100 增至 9/100。已独立确认上轮两种密钥和两个 TTL 样本的互通修复。两条新行情接口对合法历史数据仍会丢失金额精度，极端但合法的涨跌幅会使整个请求返回 500。余下 91 个方法、实时协议和应用回切尚未达到交付条件。

任务 `2026-11-24-001-java-to-python`，轮次 3，来源 PIR，无 ACP。分支 `codex/java-to-python-migration`，初始和当前源码 HEAD 均为 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`。审核了当前未提交实现、测试及部署文件，9 个受跟踪文件有变更，新增文件另按完整 Git 清单核对；Java 源码、历史 SQL、POM 和 Web 源码相对 HEAD 无差异。各轮共享同一未提交工作区，轮次归属以已知清单、前序结论及当前源码对照。 [方案](../../plan.md) · [首次实施提示词](../../implementation-prompt.md) · [首轮评审](../../review-report.md) · [上轮评审](../002/review-report.md) · [本轮修复提示词](repair-prompt.md) · [实施报告](implementation-report.md) · [实施方证据](evidence/)

## 影响验收的问题

文件简称以 `runtime/python/tradepulse_runtime/public_api/` 为基准。观测自运行输出或标明为静态核查。

| 编号 | 等级与位置 | 实际影响 | 修复与验证 |
| --- | --- | --- | --- |
| F1 | P1 · `main.py:53`、`runtime/python/tests/compat/backlog.json` | 独立将运行时 OpenAPI 与 Java 清单按方法和路径取交集，结果为 9/100。缺 87 个 `/api/v1` 和全部 4 个内部方法。WS、聊天 SSE、MCP 两种传输均缺处理器。已实现/待办的分组测试通过，仍缺业务输入输出和副作用差分 | 按原目标补齐名单、通知和客户端闭环，用同样本验证状态码、响应、写入及协议帧。继续推进其余业务不依赖于容器是否可用 |
| F2 | P1 · `marketdata_service.py:112`、`:123`；V3 SQL 第 91–95 行 | 列表与详情对同一个 `NUMERIC(36,18)` 合法价格和成交量 `123456789012345678.123456789123456789` 都返回 `123456789012345678.1234567891`。开盘 `0.000000000000000001`、收盘 `999999999999999999.999999999999999999` 时，两端点都返回 500；Java 基线公式用 BigDecimal 可正常计算 | 格式化时仅删除小数尾零，保留有效数字。涨跌幅使用可覆盖完整 SQL 范围的精度，在末次除法做 HALF_UP 到四位。用上述两行和临界值对两条 API 作回归 |
| F3 | P1 · `config.py:158` | 用实际 pgJDBC 42.7.11 解析 `?ssl` 和 `?ssl=` 均得到 `verify-full`，Python 生成空的 `sslmode=`，无法保证 Java 要求的主机名校验。显式 `ssl=true`、`false`、`sslmode` 样本已对齐 | 在未显式提供 sslmode 时处理 JDBC 的空值开关，固定全部形式并验证 TLS 连接策略 |
| F4 | P1 · `docker-compose.yml:23`、`:48`；`deploy/tradepulse-public-api.service:6` | Flyway 的数据库地址固定在 Compose 本地库，公共 API 可使用外部 DSN；迁移/验证成功可能针对另一实例。两个 systemd unit 已互设 Conflicts，但均只排序到网络/Postgres，直接切换缺少两个入口间的 stop-before-start 顺序。结论来自模板检查 | 迁移和 API 的有效配置绑定同一数据库，测自定义 DSN。增设单向 systemd 排序并保留显式停旧启新步骤，验证双向交接与 worker 状态 |
| F5 | P1 · `store.py:22`、`:265`；`V8__backtest.sql:66` | 从 V1–V28 的 DDL 取出 33 张表，启动/health 清单含 32 张，唯一遗漏 `backtest_equity_points`。有完整成功历史但缺这张回测净值表时，现有检查可误报就绪 | 对照完整迁移及实际读写依赖检查关系；验收空库、升级库、残缺历史和缺必需表的状态。对连接选择的 schema 与实际服务查询保持一致 |
| F6 | P2 · `config.py:131`、`auth_service.py:134`；Java `AuthService.java:158` | Java 将完整 Duration 加到 refresh 到期时间。实测 `1500ms` 在 Python 只保留 1 秒，`500ms` 触发配置错误；Java 分别保留 1500/500 毫秒 | 在 refresh 存储路径保留所需的持续时间精度，展示的 expiresIn 单独按 Java 转秒；验证两端实际过期边界 |
| F7 | P2 · `router_marketdata.py:22`，Java `InstrumentController.java:29` | 空 `page=`/`size=` 在 Spring 使用默认值，Python 解析空串报 400；超过 32 位整数的分页参数原服务应在绑定时拒绝，Python 接受后再计算 offset | 将空参数、正负边界、溢出、无效格式与基线对照，确保 SQL 前完成校验 |
| F8 | P1 · `runtime/python/tests/test_public_api_pg.py:23`、`:286`；P2 · `tests/test_public_api_transactions.py:102`（相对 runtime/python） | PG 测试现在用专用变量，失败清理已改善，但写入/清理前未核实目标确为隔离库；并发测试只同步请求开始。六项公共 PG 用例中没有真实 COMMIT 阶段故障，报告把缺少的场景列为 SKIPPED。同 loop 慢登录测试在 sleep 返回后才计时，无法捕捉休眠期间已经发生的阻塞 | 用临时库或可信隔离标记，增加确定性交错、延期提交失败及全端注销并发验证。在同一 loop 通过进入/释放信号证明登录尚未结束时 health 已返回；报告区分缺用例与已收集但跳过 |

另有一项与基线相同的归属规则需要核对。Java 分类服务会限制 USER 分类的可见性，Java 和 Python 的标的详情/筛选查询都未按当前用户过滤分类绑定（Python `store.py:329`、`:365`）。用两个测试用户明确预期并记录基线分歧；变更原可见性语义时单列决定。

## 原始验收和既有发现

| 标准 | 本轮判断 |
| --- | --- |
| AC-1 HTTP / Web | FAIL。9/100，2 个 Actuator GET 另计。新增两个方法各有实际响应差异，尚无 React 对候选入口的完整联调 |
| AC-2 身份与密文 | 部分通过，整体未验收。JWT/AES 的普通及空格密钥双向夹具通过，`60000`、`PT15M` 互认；亚秒 refresh 配置仍有差异，缺历史会话和完整应用同库切换证据 |
| AC-3 数据与 worker | FAIL。历史版本和表检查比上轮严格，但回测表被遗漏，真实 Flyway/角色、四个提交后通知及回滚尚待验证 |
| AC-4 行情 | FAIL。新增的是标的读接口。两套 ingest、聚合、重算与推送缺失，金额响应存在 F2 |
| AC-5 交易与计算 | FAIL。公共策略、订阅、PAPER、回测、Book 和指标链路仍未接续已有 worker |
| AC-6 实时协议 | FAIL。WS/SSE/MCP 未提供实现和黑盒验证 |
| AC-7 独立启动与回切 | FAIL。显式 Compose profile 和 unit 互斥已在模板中；实际迁移目标、停启顺序和同库双向演练仍待验收 |

对首轮发现逐项追踪：R1 新增 2 个方法，覆盖留在 9/100；R2 用例在构造成功响应前提交，替身失败/回滚回归通过；R3 登录现在持用户行锁重新验密，刷新/改密按用户锁顺序写入，真实库并发未验证；R4 同步用例在工作线程执行，UTF-16 最小长度和 UTF-8 上限样本通过，健康响应独立探针通过；R5 默认 Java 入口得以保留，真实容器与就绪完整性见 F4/F5；R6 专用 DSN 和清理已改善，见 F8；R7 常用密钥、TTL、TLS 和 Compose 透传已改善，见 F3–F6；R8 缺密钥启动失败的专项仍通过；R9 唯一冲突到 409 的单机测试通过，真实库并发断言尚未执行。

## 评审者独立验证

- 在 `runtime/python` 使用项目虚拟环境，清空 `PG_DSN` 和 `TRADEPULSE_TEST_PG_DSN`，开启测试开发默认值、关闭 LIVE 和 MAINNET。`python -B -m pytest -q -ra --tb=line -p no:cacheprovider` 得到 **303 passed、8 skipped、2 failed**，退出 1。8 个跳过为 6 个公共 PG 用例和 2 个策略 runner PG 用例；失败为既有 OKX 错误码文案与 Windows 创建符号链接权限，首轮已对原始提交独立复现。
- 同命令仅选择 `test_public_api_{auth,security,health,config,transactions,marketdata}.py` 六个文件及 `tests/compat` 得到 **60 passed**，退出 0。另用一个 ASGI loop 和进入/释放信号独立验证慢登录仍在等待时 health 返回 200。
- 运行已有 `review-java-interop.py`，退出 0。JDK 21 编译原 Java 组件、使用原 Maven 依赖，与 Python 对照合成材料；两类 JWT/AES 双向样本通过，Spring 和 Python 的两个整秒 TTL 样本分别得到 60、900 秒。额外用 pgJDBC、Spring DurationStyle 与 JDK BigDecimal 核对 F2、F3、F6，并以真实 ASGI 路由加内存行情仓储观测 F2 两个样本。行情观测覆盖响应构造，不含真实 SQL 查询。 [互操作脚本](../002/evidence/review-java-interop.py)
- `git diff --check HEAD`、排除范围的 `git diff --exit-code HEAD` 均为 0；`codex review --uncommitted` 只读审查已完成。当前检查未发现可用的 Docker/本地 PostgreSQL 服务端或 JDK 25。未运行完整 Spring 应用、真实 PG/Flyway、容器、证书握手或 systemd 回切；仅凭模板及单测无法批准切换。

同一批次进入第 4 轮。保留已验证的修复，完成 F1–F8 和原始七项验收。 [第 4 轮修复提示词](../004/repair-prompt.md)
