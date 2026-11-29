# 第 18 轮 Java 行为基线（11 个映射，可由评审者复跑）

本目录交付一套可独立复跑的 Java 单端行为基线：用可追溯到基线提交 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb` 的 Java 25 制品和两份相同种子克隆的隔离 PG16，对认证 7 个映射与两套行情采集 4 个映射（共 11 个）运行真实 Java HTTP 接口，保存逐映射结果、机读断言和脱敏样本。业务字段、SQL 状态或 `candle_updated` 事件有差异时命令以失败退出（退出码 1）。

## 环境条件

- JDK 25（`java -version` → openjdk 25.0.3）与 Maven 3.8.7，`~/.m2` 已含离线构建所需依赖（首跑离线失败时用 `--online` 重试并记录）。
- PostgreSQL 16 客户端/服务端二进制：`/usr/lib/postgresql/16/bin`；系统用户 `postgres`（通过 `su postgres` 执行 initdb/pg_ctl/psql）；以 root 运行本套件。
- 项目虚拟环境：`runtime/python/.venv`（Python 3.12，httpx、psycopg）。
- 运行机器可绑定随机回环端口；不需要外部数据库。**不触碰** 5432 上的系统 PostgreSQL 与 8091/8000/5173 端口上的现有服务；所有临时集群只监听随机回环端口，socket 目录与数据目录都在一次性工作区内。
- Maven 制品缓存在 `/tmp/pir18-java-baseline/<source_tree_digest 前 12 位>/tradepulse-bootstrap-baseline.jar`，可长期保留以加速重复运行（删除后下次 `--build` 会重建）。

## 从仓库根执行的命令

```sh
# 1) 构建可追溯制品（断言基线/HEAD/工作区三方一致，git archive 导出基线源码到 /tmp 构建）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/build_java_artifact.py
#    缺少离线插件时：加 --online 重试（记录实际使用的模式）

# 2) 运行回放（默认读取 java-artifact.json 并校验 JAR SHA-256）
runtime/python/.venv/bin/python -B \
  pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/run_java_baseline.py \
  --label <本次运行说明>

#    一步构建并回放：加 --build；制品路径不同：--artifact PATH
#
#    验证辅助通道（可选）：设置环境变量 PIR18_SECRETS_DUMP=<路径> 时，运行结束会把
#    本次运行的全部口令/令牌/密钥原文写到该路径（必须在 evidence 树之外），
#    供独立脱敏复扫（rescan_secrets.py）使用；不设置时任何敏感原文都不会写出 evidence 树。
```

重复运行直接重复第 2 条命令。每次运行在 `runs/run-<UTC时间>-<随机>/` 下生成独立证据；成功运行会用最新结果覆写本目录的 `latest.json`（`latest.json` 始终指向最近一次成功运行）。第二次运行起，`compare.json` 会附带与上一次运行的归一化比较（`cross_run_identical`）。**`runs/` 只保留最近一次送验的最终两次运行**（`--label final-run-1`、`final-run-2`）；更早的运行目录在送验前删除。

## 产物说明（`runs/run-*/`）

| 文件 | 内容 |
| --- | --- |
| `results.json` | 主结果，schema `pir18-java-baseline-results/1`：11 个映射各自的步骤（归一化请求/响应、SQL 快照、通知增量）、扁平断言、克隆比较、跨运行比较、清理核验、退出码 |
| `assertions.json` | 扁平断言列表（`clone-a`/`clone-b` 逐条 PASS/FAIL） |
| `compare.json` | 克隆间差异与 `cross_run_identical`（第二次运行起有值） |
| `samples.redacted.json` | 每个映射的代表性脱敏请求/响应样本 |
| `summary.txt` | 运行进度日志 |
| `java-clone-a.log`、`java-clone-b.log`、`seed-java.log` | Java 服务日志（已脱敏） |
| `postgres.log` | 临时集群日志（由 harness 清理时复制） |
| `notifications-clone-a.jsonl`、`notifications-clone-b.jsonl` | 各克隆 LISTEN `candle_updated` 的原始载荷 |

## 退出码

- `0`：11 个映射在两个克隆上全部 PASS、失败断言 0、克隆间归一化观测无差异、清理确认（临时集群确认停止、端口无监听、无 Java 进程残留、无 `pir11_work_*` 工作区残留）、脱敏扫描完成。
- `1`：以上任一不成立。`summary.txt` 末尾与 `results.json` 的 `comparison`/`cleanup`/`assertions` 指明差异来源。

## 每个映射验证了什么

| 映射 | 覆盖 |
| --- | --- |
| `POST /api/v1/auth/register` | 成功注册（201、`tokenType=Bearer`、`expiresIn=900`；注册 C 用首尾空白 + 大小写混合邮箱，断言响应 email 为 trim+小写）；重复邮箱（含大小写变体）409 `EMAIL_TAKEN`；口令过短 400；邮箱无 `@` 400 `Invalid email`；两字段同时非法 400（记录框架先报哪个字段，克隆一致） |
| `POST /api/v1/auth/login` | 成功；错误口令与未知邮箱 401 `UNAUTHORIZED`；空 email/空 password 400 `VALIDATION_ERROR`；坏 JSON 400（框架默认错误体）；`text/plain` 415 |
| `GET /api/v1/auth/me` | 有效令牌 200（`publicId`/`role`/`status`）；缺令牌 401 `Authentication required`；伪造 JWT 401 `Invalid access token`；`logout-all` 后旧令牌 401 `TOKEN_VERSION_MISMATCH` |
| `POST /api/v1/auth/refresh` | 轮换成功（旧 refresh 失效、活跃会话数守恒）；重放旧 refresh 401 `REFRESH_REVOKED`；未知 refresh 401；全端注销后旧 refresh 401；空 refreshToken 400；`text/plain` 415。SQL：库内 `token_hash` 等于所发 refresh 的 SHA-256（只记布尔）、`expires_at - created_at` 恰为 30 天。JWT：解码（不验签）access token，断言 `alg=HS256`、六声明（sub/email/role/ver/iat/exp）、`exp-iat=900`、sub/ver 与库一致 |
| `POST /api/v1/auth/logout` | 204（断言无响应体且无 content-type）；无令牌 401 `Authentication required`；不带请求体 → 204 且零撤销；拿他人 refresh 调用返回 204 但不撤销对方会话；撤销本人会话 |
| `POST /api/v1/auth/logout-all` | 204；无令牌 401；全部会话撤销、`token_version` +1；另一用户不受影响 |
| `POST /api/v1/auth/change-password` | 错误旧口令 401；无令牌 401；新口令过短 400；成功后口令哈希变化、全部会话撤销、`token_version` 再 +1、旧口令登录 401、新口令登录 200 |
| `POST /internal/v1/marketdata/crypto/checkpoints` | 空查（两 symbol、6 字段顺序、`missingBarsIn72h=864`、`lagSeconds=-1`、顺序=请求顺序）；写后查询（863、lag 落界限内）；查询零写入零通知；跨路由 nonce 重用 401；venue 非法/空 symbols/非法 symbol 各 400（文案见源码） |
| `POST /internal/v1/marketdata/crypto/candles` | 已收盘对齐 5m 写入（received/changed/unchanged、SQL 精确核对 instruments/candles 行、通知载荷 1 条）；同样本重发 changed=0（幂等）；错签/过期 401；未收盘、校验失败、venue 非法、不支持计价币（`unsupported BINANCE quote currency: TPTEST`）各 400；合法+非法混合批次 400 且零写入 |
| `GET /internal/v1/marketdata/binance-futures/checkpoints` | 对空字节签名、签名目标为请求路径、可携带独立查询串；错签/过期时间戳 401 `Invalid ingest credentials`；空库两合同各 4 字段、`latestOpenTime=null`、instrumentId 为 `BINANCE:SWAP:BTC-USDT`/`BINANCE:SWAP:ETH-USDT`；`Map.copyOf` 顺序仅作进程内稳定性断言、跨克隆按 symbol 字典对照；写入后 BTC 移到开盘时刻；历史口径（SQL 种子后取所有 venue 中该合同最新 5m 时间）；查询前后行数不变零通知 |
| `POST /internal/v1/marketdata/binance-futures/candles` | 已收盘对齐写入（venue `BINANCE`、source `BINANCE_FUTURES_REST`、instruments 行 `BINANCE:SWAP:BTC-USDT`/SWAP）；同样本重发不变；错签/过期/GET 与 POST 共用 nonce 重用/缺 nonce 401 `Invalid ingest credentials`；不允许 symbol、非 5m、未对齐、未收盘、批内重复 400 `VALIDATION_ERROR`；坏 JSON 400 `Invalid candle batch JSON`；`text/plain` 415 |

每个 HTTP 步骤均断言媒体类型（`Content-Type` 以 `application/json` 开头；204 无响应体且无 `Content-Type`）。a37（SQL 核对）与 a38（JWT 解码）不是 HTTP 响应，不计。

## 归一化规则

- 动态值用固定别名：用户 UUID → `<userA>`/`<userB>`/`<userC>`；令牌 → `<access:步骤>`/`<refresh:步骤>`；口令 → `<passwordA>`/`<passwordA2>`/`<passwordB>`/`<passwordC>`/`<passwordBad>`；nonce → `<nonce:步骤>`；运行级密钥（JWT/采集/AES/PG 口令）→ `<jwt-secret>` 等。
- 克隆间/跨运行比较时：旧 GET 与 ingest 响应内嵌 checkpoints 的 `Map.copyOf` 原始顺序只记录不比较（按 symbol 字典对照）；令牌别名抽象为统一的 `<access>`/`<refresh>` 标记（确定性 HS256 在同秒签发时字节相同，首个注册别名在克隆间可能漂移，断言本身不受影响）。
- 行情业务时间在运行开始时固定一次：`aligned = now - now % 300`，写入用开盘时刻 `aligned - 600`（别名 `<open:main>`）；历史种子相对 `aligned` 计算（`<open:hist-okx>` = `aligned-300`、`<open:hist-eth>` = `aligned-3300` 等），两克隆共用同一组值。
- `lagSeconds` 断言落在请求时刻的可校验界限内后归一为 `<lag>`；框架错误体（415）中的时间戳归一为 `<ts>`；`expiresIn` 必须恰为 900。
- SQL 快照只记计数与状态字段（users 数、每用户活跃会话数、`token_version`、instruments/candles 行数与内容），口令哈希与令牌哈希不落盘（改密步骤只记录哈希“变化”布尔值）。
- 落盘前对 `runs/` 下所有文件执行脱敏扫描：任何口令/令牌/密钥/PG 口令的原文出现都会被替换为别名（替换计数记入 `results.json` 的 `cleanup.sanitized_aliases`）。
