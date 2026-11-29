# 第 5 轮实施报告 — 2026-11-24-001-java-to-python

## 1. 状态与基线

| 项目 | 值 |
| --- | --- |
| 状态 | **PARTIAL**：第 4 轮评审的 10 项具体问题全部处理；覆盖 15/100 → **22/100**（+5 自选写、+2 自定义指标读），仍余 74 个 `/api/v1` + 4 个 `/internal/v1`，实时协议与 8080 回切未交付 |
| 任务 / 轮次 | `2026-11-24-001-java-to-python`，iteration 5 |
| 批次 | `pir/2026-11-24-001-java-to-python/`（输入：第 4 轮评审、`iterations/005/repair-prompt.md`） |
| 根 / 分支 | `.` / `codex/java-to-python-migration` |
| 版本 | 原始基线 `8e84954`；HEAD `5b55a52`（前三轮已入库）；本轮修改未提交 |
| 归属 | 第 4 轮文件清单与工作树一致；`.zcode/`、`runtime/python/tradepulse_runtime/quant/` 为既有未跟踪现场，未改动 |

## 2. 本轮改动

### 2.1 Compose 六进程同库（评审 P1）

- 四个 worker 的 `PG_DSN` 统一改为 `${TRADEPULSE_WORKER_DSN:…}`；公共 API 同时获得该值。
- `Settings.from_env` 新增数据库身份守卫：API 连接与 `TRADEPULSE_WORKER_DSN` 的主机/端口/库名不一致时**拒绝启动**；旧 `TRADEPULSE_PUBLIC_API_DSN` 与 Spring 连接冲突时同样拒绝。身份比较会归一化默认端口与 localhost/127.0.0.1，错误信息不含凭证。
- 实测：默认与自定义一致配置下六个进程指向同一库；仅覆盖 JDBC 时 API 拒绝启动；旧变量冲突拒绝启动（`compose-db-targets.txt`、`split-db-refusal.txt`）。
- 真实 PG 上新增 `test_strategy_runner_consumes_the_same_database`：同一库内 `handle_candle` 两次只产生一条信号。**API 入队→worker 消费**仍无法端到端演练，因为当前 22 个已实现方法中没有会入队的写接口（指标重算/回测/策略创建仍在 backlog），该限制在报告中单列。

### 2.2 测试隔离守卫（评审 P1）

- 守卫改为：连接别名归一化后不得等于 `PG_DSN`；当前角色必须拥有目标库；数据库名含 test/pir/tmp 等标记；测试会话持有 `pg_try_advisory_lock`，同一库的第二个测试运行被拒绝。
- 延期 COMMIT 用例的函数/触发器名称加入每次运行随机后缀，只用 `sql.Identifier` 创建和删除当次对象。
- 单测覆盖同库两种写法与 localhost 别名；真实 PG 用例验证第二个守卫被拒绝。

### 2.3 分页/枚举/重复参数（评审 P2）

- 新增 `spring_binding.py`，按实测 Spring MVC 行为实现：
  - 分页：去除全部空白（含内部空白）、Unicode 十进制数字、`0x`/`#` 十六进制、`-0x`、`+1`、八进制外观按十进制；溢出与 `1_0` 返回 400；空串走默认值；重复参数取第一个。
  - 枚举：仅裁剪首尾空白；`assetClass` 空值 400；`scope` 空值为 null；内部空白/小写仍 400。
- 用本机 JDK 25 + Spring Boot 4.1 JAR 与同一迁移库实测 15 个分页值、重复参数、枚举空/空白/内部空白，Python 逐项对齐（`java-binding-probe.txt`、`python-binding-probe.txt`）。

### 2.4 Long / UUID 解析（评审 P2）

- 路径组 ID 使用 `Long.parseLong` 语义：仅 ASCII 数字和可选符号、64 位范围，拒绝 `1_0` 与空白。
- 策略/指标 ID 使用 JDK `UUID.fromString` 语义：允许分组缩写；拒绝无连字符、花括号、首尾空白。实测 Java 与 Python 对 5 种表示一致（`java-uuid-long-probe.txt`、`python-binding-probe.txt`）。
- 说明：上一轮用 curl 测试花括号时被 curl 通配符展开；本轮用 `--globoff` + URL 编码复测，确认 Java 拒绝花括号，Python 已对齐。

### 2.5 自选批量读取与写接口（评审 P2 + 覆盖）

- 成员列表改为一次 `find_instruments(ids)` 批量查询，保留 `added_at DESC` 与缺失字段 null；单测断言 `find_instrument` 调用 0 次、批量调用 1 次。
- 新增 5 个方法：创建/改名排序/删除分组、增删成员。默认分组禁改删（`DEFAULT_GROUP_IMMUTABLE`）、重名 409、成员重复 204、缺失标的/成员 404；真实 PG 专项覆盖。

### 2.6 就绪检查（评审 P2）

- `schema_ready` 使用 `current_schema()` 定位 Flyway 历史与业务表，不再硬编码 `public`；任一条 `success=false` 历史即不就绪；版本按完整字符串匹配，`28.1` 不满足 V28；33 张业务表全部检查。
- 真实克隆库变体：正确 V28=True；失败历史=False；仅 28.1=False；缺回测净值表=False；`search_path=alt,public`=False（`schema-readiness-variants.txt`）。

### 2.7 SSL / Duration 边缘（评审 P2）

- pgJDBC 属性名区分大小写：仅识别小写 `ssl`/`sslmode`；空值/`true`（大小写不敏感、不裁剪空白）→ verify-full；`ssl= true `、`1`、`yes` → prefer；大小写变体丢弃。
- Spring Duration 增加 `+500ms`、ISO 逗号小数 `PT0,5S`；仍拒绝 0/负值。
- 互操作夹具复跑退出 0（JWT/AES 双向、60/900 秒）。

### 2.8 全端注销并发（评审 P2）

- 并发用例允许合法结果 `[204,204]` 或 `[204,401]`，断言最终活动会话为 0、旧令牌失效；新增顺序用例：首个 `logout-all` 提交后，第二个旧令牌必定 401 `TOKEN_VERSION_MISMATCH`。
- 登录/改密并发仍以屏障对齐发送；本轮未引入可控锁顺序钩子，保留真实 PG 下结果集合断言。

### 2.9 systemd 与文档（评审 P2）

- 保留双方 `Conflicts=`，只保留一条排序边：Python 入口 `After=tradepulse-bootstrap.service`；移除 Java 入口对 Python 的 `After`，避免互指排序。`systemd-analyze verify` 退出 0。
- 文档更新：当前环境已具备 JDK 25/PG16 并完成真实 Flyway 与库验证；Docker 镜像无法拉取；8080 停启/回切未演练；新增分类可见性决定与数据库一致性说明。

### 2.10 分类可见性设计记录

- 双用户测试固化：分类列表/分类成员对 USER 分类按本人限制；标的详情与 `categoryId` 筛选沿用 Java 基线，不按用户过滤分类绑定。该兼容决定已写入运维文档；改变语义需两端同步并单列验收。

### 2.11 自定义指标读（覆盖）

- 新增 `GET /api/v1/custom-indicators` 与 `/{publicId}`：本人列表按 `updated_at DESC`、详情含 META/状态/源码；他人与非法 ID 均 404；真实 PG 与内存测试覆盖。

## 3. 验证

| 命令 | 结果 | 证据 |
| --- | --- | --- |
| `env -u PG_DSN TRADEPULSE_TEST_PG_DSN=…pytest -q -ra` | **370 passed, 2 skipped, 1 failed**，退出 1；失败为既有 OKX 文案；跳过为 2 个 worker 冒烟（`PG_DSN` 未设） | `pytest-full-with-pg.txt` |
| `pytest -q tests/test_public_api_pg.py`（真实 PG16 + V28） | **13 passed**，退出 0（含真实 COMMIT 失败、全端注销、自选写、策略 runner 消费、指标读） | `pytest-pg-real.txt` |
| 公共 API 12 个测试文件 + `tests/compat` | **113 passed**，退出 0 | `pytest-public-api.txt` |
| `pytest -q -s tests/compat` | **22/100**，backlog 78（74+4） | `contract-coverage.txt` |
| Java 互操作夹具 | 退出 **0**；JWT/AES 双向、TTL 60/900 通过 | `review-java-interop-rerun.txt` |
| Java JAR 重启（同库） | `Current version: 28`、`up to date`、health 200、`schema_ready=True` | `flyway-validate.txt` |
| 就绪变体（5 个克隆库/搜索路径） | True/False 全部符合预期 | `schema-readiness-variants.txt` |
| Java 分页/枚举/UUID/Long 探针 | 15 组分页、重复参数、枚举、5 种 ID 表示 | `java-binding-probe.txt`、`java-uuid-long-probe.txt` |
| Python 同库探针 | 与 Java 状态码/解析值逐项一致 | `python-binding-probe.txt` |
| Compose 默认/自定义/仅 JDBC | 六进程目标一致；仅 JDBC 时 worker 仍默认库（API 守卫拒绝） | `compose-db-targets.txt`、`split-db-refusal.txt` |
| `systemd-analyze verify` | 退出 0 | `systemd-verify.txt` |
| `git status --untracked-files=all`、`git diff --check`、排除范围差异 | 退出 0；Java/POM/SQL/Web 无变更 | `git-checks.txt` |

## 4. 评审项对照

| 评审项 | 结果 | 说明 |
| --- | --- | --- |
| P1 覆盖与实时协议 | **PARTIAL** | 22/100；新增自选写与指标读；WS/SSE/MCP 未实现 |
| P1 Compose 跨进程同库 | **PASS（配置/守卫/同库消费）** | 六目标一致、冲突拒绝、runner 同库消费；API 入队闭环因缺写接口未演练 |
| P1 测试隔离与固定 DDL 名 | **PASS** | 别名、所有权、并行运行、随机 DDL 名 |
| P2 分页/枚举/重复参数 | **PASS** | 以真实 Spring 为参照逐项对齐 |
| P2 Long/UUID 解析 | **PASS** | JDK 语义与真实接口对照 |
| P2 自选 N+1 | **PASS** | 单次批量查询 + 调用计数断言 |
| P2 就绪版本/失败历史/schema | **PASS** | 5 个真实变体 |
| P2 ssl 空白/大小写、Duration | **PASS（解析层）** | pgJDBC 直接探针；TLS 握手未执行 |
| P2 全端注销并发 | **PARTIAL** | 合法结果放宽、顺序旧令牌 401；登录/改密锁顺序仍由 PG 调度决定 |
| P2 systemd 单向排序/文档 | **PASS（模板）** | 单排序边 + verify 0；真实停启未演练 |
| 分类归属设计记录 | **PASS** | 双用户测试 + 运维文档决定 |

## 5. 七项验收

| 标准 | 结果 | 说明 |
| --- | --- | --- |
| AC-1 HTTP/Web | FAIL | 22/100；绑定差异已关闭，React 全流程未联调 |
| AC-2 身份与密文 | PARTIAL | 真实 PG 注册/登录/刷新并发、JWT/AES 双向通过；Java 回写撤销未验证 |
| AC-3 数据与 worker | PARTIAL | 空库 V28、重跑、失败/版本/缺表/schema 变体、同库 runner；历史升级、受限角色、四类事件未验证 |
| AC-4 行情与重算 | FAIL | 读接口金额精度保留；ingest/聚合/重算/WS 未实现 |
| AC-5 交易与计算 | FAIL | 自选写与指标读已连库；策略写、PAPER、回测、Book 闭环未交付 |
| AC-6 实时协议 | FAIL | WS/SSE/MCP 未实现 |
| AC-7 独立接管与回切 | FAIL | Java/Python 同库读写已验证；8080 单写切换与回切未演练 |

## 6. 未运行、未编写与缺口

- **未运行**：`mvn -pl tradepulse-bootstrap -am test`（Docker 无缓存镜像、registry 超时；本轮未改 Java）；`flyway/flyway:12.4.0` 容器迁移（镜像不可拉取）；真实 TLS 握手；systemd 真实停启/8080 回切；React/WS/SSE/MCP 联调。
- **未编写**：含历史策略/订阅/订单的升级样本；四个领域事件的提交可见/回滚静默；受限角色跨表权限；API 写接口入队→worker 消费（当前无此类已实现接口）。
- **已编写但跳过**：2 个 `test_strategy_runner_integration`（`PG_DSN` 未设）；公共 PG 专项 13 项全部在真实库执行，无跳过。
- **既有失败**：`test_live_okx` 文案（`LIVE_SPOT_ONLY`），与首轮一致。

## 7. 环境、偏离与遗留

- 环境：JDK 25.0.3、Maven 3.8.7、PostgreSQL 16.14、Docker 29.1.3（0 个镜像，无法拉取）、Python 3.12 venv。真实验证使用本地 PG16 与已迁移 `tradepulse_test`（角色 `pir_test`）；Compose 目标为 PG17，未运行。
- 迁移证据沿用已构建 JAR；其内嵌 V1–V28 与仓库 SQL 字节一致（第 4 轮 28/28 SHA-256），本轮重启显示零迁移。
- 花括号 UUID 的上一轮观测受 curl 通配符影响，本轮以 `--globoff` 复测并修正结论；Python 已按真实结果实现。
- 测试库已清理合成数据（1 个种子用户、无策略/自选/指标/信号/告警触发器），保留库与角色以便复跑。
- 未提交、未推送。

## 8. 下一步

优先补齐高频写/读接口与实时协议（行情 candles/ingest/重算 → WS/SSE/MCP），再完成历史升级、四类事件与 8080 同库切换演练。