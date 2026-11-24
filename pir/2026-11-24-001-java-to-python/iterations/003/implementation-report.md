# 第 3 轮实施报告 — 2026-11-24-001-java-to-python

## 1. 状态与基线

| 项目 | 值 |
| --- | --- |
| 状态 | **PARTIAL**：第 2 轮评审的 6 项具体问题已关闭；业务覆盖由 7/100 推进到 9/100，余 91 项（87 `/api/v1` + 4 `/internal/v1`）及 WS/SSE/MCP 未交付 |
| 任务 / 轮次 | `2026-11-24-001-java-to-python`，iteration 3 |
| 批次 | `pir/2026-11-24-001-java-to-python/`（输入：第 2 轮评审、`iterations/003/repair-prompt.md`） |
| 根 / 分支 / SHA | `.` / `codex/java-to-python-migration` / `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`（未提交） |
| 校验 | `git diff --check` 退出 0；Java、POM、V1–V28 无差异（`evidence/git-checks.txt`） |

## 2. 本轮改动

### 2.1 登录并发（评审第 2 项）

- `auth_service.login`：按邮箱只做候选查找，随后 `find_user_by_id_for_update` 持用户行锁，**在锁内重新读取并校验密码/状态/版本**，再签发刷新会话。与改密、全端退出、刷新使用同一“用户行 → 会话行”顺序。
- 单机测试：用会在锁内改写密码的替身证明旧口令在锁内验密失败（401）。

### 2.2 配置语义（评审第 3 项）

- JWT 密钥：不再裁剪首尾空格；全空白视为缺失；保留原始 UTF-8 字节（Java `getBytes(UTF_8)` 语义）。
- 时长：实现 Spring DurationStyle——无单位为毫秒（`60000`→60s）、简单单位（`15m`/`30d`）、ISO（`PT15M`/`P1D`）。
- JDBC TLS：`ssl=true`→`sslmode=verify-full`、`ssl=false`→`prefer`（pgJDBC 42.7.11）；显式 `sslmode` 优先且不向 libpq 传递 `ssl`。
- Compose 透传 `TRADEPULSE_PUBLIC_API_DSN`、两个 TTL、CORS、contract version。
- 复跑评审方 Java/Python 夹具：**纯样本与带首尾空格密钥双向 JWT/AES 全部通过，`60000` 两侧均为 60 秒，`PT15M` 均为 900 秒，退出 0**（`evidence/review-java-interop-rerun.txt`）。

### 2.3 就绪、部署与互斥（评审第 4 项）

- `schema_ready` 改为校验 Flyway 历史包含 **V1–V28 全部成功版本** 且 **32 张关键业务表存在**；仅有一条 baseline 版本标记或残缺历史不再视为就绪。health/启动 schema 检查共用该逻辑。
- 两个入口 unit 增加 `Conflicts=`（互相停止），不再只靠注释；worker `After` 仍同时引用两者。
- 文档改为先 `migrate` 再独立 `validate`，说明空库先 validate 的预期失败；修正 89→87 的剩余计数并把回切标为未演练。

### 2.4 测试与覆盖清单（评审第 5、1 项）

- PG 用例：`finally` 不再引用未赋值变量；按测试邮箱与令牌哈希无条件清理；新增注册可见性、并发刷新、并发注册、**登录 vs 改密并发**用例（均需 `TRADEPULSE_TEST_PG_DSN`）。
- 慢登录测试改为同一 ASGI 事件循环 + 同步点，验证 1.5s 鉴权期间 health 仍 <1s 返回。
- 请求校验按 Java `String.length`（UTF-16 单元）计算 `@Size`，新增 3 个非 BMP 字符口令（Java 长度 6）注册成功用例；保留 72 UTF-8 字节编码边界。
- 契约测试改为“已实现集合 + `tests/compat/backlog.json`”分类校验：每个 Java 端点必须恰好属于一边，新增实现即从 backlog 删除；当前 **9/100，backlog 91（87 + 4）**。

### 2.5 业务切片：行情工具（2 个端点）

- 新增 `GET /api/v1/marketdata/instruments`（分页、`q` 模糊匹配、`categoryId` 过滤、排序、删除态排除、最新 1d 收盘/涨跌/成交量/asOf）与 `GET /api/v1/marketdata/instruments/{instrumentId}`（分类摘要、最新日线、NOT_FOUND）。
- SQL 使用参数化查询、`DISTINCT ON` 取最新日线；金额按 `BigDecimal.stripTrailingZeros().toPlainString()`、涨跌幅 `scale=4 HALF_UP` 实现；`Instant` 输出按 Java `Instant.toString` 分 3/6/9 位小数。
- 单机测试覆盖列表/过滤/分页夹取/详情/404/鉴权/非法参数/零值格式；真实 SQL 的列表与详情用例已加入 PG 集成（当前跳过）。

## 3. 评审项与验收对照

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| 第 2 轮评审 1（补业务） | **PARTIAL** | 9/100；backlog 91；WS/SSE/MCP 未实现 |
| 第 2 轮评审 2（登录并发） | **PASS（单机）** | 锁内验密单测；PG 并发用例 **SKIPPED**（无库） |
| 第 2 轮评审 3（密钥/时长/TLS） | **PASS（密钥与时长双向实测；TLS 单测）** | `review-java-interop-rerun.txt` 退出 0；TLS 映射单测；真实证书环境 ENV_BLOCKED |
| 第 2 轮评审 4（启动/回切/就绪） | **PARTIAL** | `Conflicts=`、V1–V28+关键表就绪、文档顺序已改；Flyway/Docker/回切 ENV_BLOCKED |
| 第 2 轮评审 5（测试缺口） | **PASS（可执行部分）** | 同 loop 慢登录、UTF-16、清理修复；真实提交失败需 PG，**SKIPPED** |
| 第 2 轮评审 6（证据） | **PARTIAL** | 互操作复跑、pytest、冒烟齐备；PG/Flyway/回切缺失 |
| AC-1 | FAIL | 9/100，React/WS/SSE/MCP 未接续 |
| AC-2 | PARTIAL | 双向 bcrypt/JWT/AES 夹具通过；同库应用切换未验证 |
| AC-3 | FAIL | 迁移/角色/通知/回滚未验证 |
| AC-4 | FAIL | 行情聚合/ingest/重算/WS 未实现 |
| AC-5 | FAIL | 策略/PAPER/回测/Book 未实现 |
| AC-6 | FAIL | SSE/MCP/WS 未实现 |
| AC-7 | FAIL | 回切未演练 |

## 4. 验证

- 专项：`pytest -q tests/test_public_api_{auth,security,health,config,transactions,marketdata}.py tests/compat` → **60 passed**，退出 0（`evidence/pytest-public-api.txt`）。
- 全量（清空 `PG_DSN`/`TRADEPULSE_TEST_PG_DSN`，关闭 LIVE/MAINNET）：**303 passed, 8 skipped, 2 failed**，退出 1；两个失败仍为既有 OKX 文案与 Windows 符号链接权限（`evidence/pytest-full.txt`，首轮已证实基线）。
- 冒烟：缺密钥启动失败；`TRADEPULSE_ALLOW_DEV_DEFAULTS=1` 下 health 503（无库）、行情端点未鉴权 401（`evidence/smoke-8089.txt`、`strict-startup.txt`）。
- Compose：候选仍为 `python-api` profile、schema 检查开启、密钥无默认、透传变量齐备；`docker compose` 不可用（`evidence/compose-check.txt`）。

## 5. 风险与后续

- 行情 SQL 尚未在真实库执行；PG 集成用例覆盖列表/详情/并发，但本机无 PostgreSQL。
- 每次受保护请求会建立两次连接（鉴权 + 用例）；行情/WS 全面接入前应引入连接池。
- 就绪表清单需随 V29+ 迁移维护，否则会按预期判为未就绪。
- 下一轮：继续 backlog 的行情其余读接口/分类/自选与 ingest，再推进策略、PAPER、Agent/实时协议；有 PG/Docker/JDK 25 后优先跑 `-m integration`、Flyway 与回切演练。