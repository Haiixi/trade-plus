# 第 20 轮 R4 · 行情搜索、详情与 K 线回放（marketdata-read）

本目录是 R4 必达项的证据目录：用固定 Java 25 制品、V28 迁移与一次性 PG16
克隆，以真实 HTTP 贯通行情页的三条 Java GET 映射，并在相同种子克隆上比对
前两个已注册的 Python 公共 API GET。整个查询流程零写入、零通知。

| GET 路由 | Java | Python | 控制器/处理器 |
| --- | --- | --- | --- |
| `GET /api/v1/marketdata/instruments` | 17 步（li01–li17） | 同 17 步同输入 | `InstrumentController.list` |
| `GET /api/v1/marketdata/instruments/{instrumentId}` | 5 步（de01–de05） | 同 5 步同输入 | `InstrumentController.get` |
| `GET /api/v1/marketdata/candles` | 9 步（ca01–ca09） | 不在（留给后续迁移步骤） | `CandleController.list` |

## 与第 19 轮驱动的异同

- **复用**：一次性 PG16 集群的建立/停止/清理、`Resources`/`Listener`/`Service`、
  运行目录与脱敏扫描、参照/指针/退出码语义、制品身份闸门，全部沿用
  `iterations/019/evidence/java-baseline/run_java_baseline.py` 的流程；公共原语
  只从 `iterations/020/evidence/java-baseline/baseline_common.py` import（含
  引擎任务新增的 `finalize_listener`），本任务绝不写入 `java-baseline/`。
- **不同**：
  - 后端从「一个 jar × 两个克隆」变为「jar × clone-java + Python 公共 API
    （uvicorn，cwd `runtime/python`）× clone-python」，串行各跑一遍；
    `TRADEPULSE_JWT_SECRET` 两端相同，种子登录签发的 Bearer 在两端都有效。
  - 判定核心从「跨 JVM 克隆比较」变为「Java/Python 双端逐步零差异比较」+
    与受控参照比较；记录的数组**顺序是契约**，比较不排序（第 19 轮评审的
    顺序反例正是要被拒绝的）。
  - 只读场景：每步断言四张表快照不变 + `candle_updated` 通知增量为 0；
    每个后端在首查前/末查后取四表计数+内容 md5 与全库每表计数，必须相同。
  - Python 公共 API 的启动弃用第 9 轮 `start_python_api` 直接复用，改为等价
    启动但**剥离冲突数据库环境变量**（`SPRING_DATASOURCE_URL`、
    `TRADEPULSE_WORKER_DSN`、`DATABASE_URL`、`PG_DSN` 等），保证服务只见本
    次克隆（见 `start_python_backend`）。
  - 输出目录默认本目录 `runs/`、`latest.json`、`reference.json`（第 19 轮
    驱动用公共模块属性，本驱动用自身模块属性 + `redirect()`）。

## 入口与命令

所有命令从仓库根执行。**驱动与反例脚本自身持有服务互斥锁**
`/tmp/pir20-services.lock`（`fcntl.flock`，阻塞等待，整个运行期间持有）——
不要再套 `flock(1)` 外壳：脚本检测到本进程已持锁（被 `flock(1)` exec 继承或
checks 进程内已持有）会跳过自锁，直接运行；裸跑时则阻塞等待。

```sh
D=pir/2026-11-24-001-java-to-python/iterations/020/evidence/marketdata-read
py=runtime/python/.venv/bin/python

# 1) 建立受控成功参照（只在通过全部内部闸门后写 reference.json；
#    已有参照且不一致时拒绝覆盖，需 --force 才替换）
$py -B $D/run_marketdata_read.py --establish-reference --label establish-reference

# 2) 正常运行（与参照比较；一致才退出 0 并推进 latest.json）
$py -B $D/run_marketdata_read.py --label <名称>

# 3) 全部反例 + 正例（经 redirect() 的真实入口；反例只重定向 runs_dir，
#    latest.json/reference.json 留在真实路径并断言字节不变）
$py -B $D/checks_marketdata_read.py

#    也可单跑：checks_marketdata_read.py positive reverse-items mutate-value \
#      drop-step drop-assertions inject-write add-notification python-deviation \
#      ts-format

# 4) 指定制品记录（jar 仍必须是固定基线 jar；身份不符在启动集群前拒绝）
$py -B $D/run_marketdata_read.py --artifact <path-to-java-artifact.json> \
  --label <名称>
```

环境前提：JDK 25（只运行缓存的固定 jar，不编译）、PostgreSQL 16
（`PIR_PG_BIN` 可覆盖）、`su postgres` 可用、以 root 运行、项目 venv。
不触碰 5432 的系统 PostgreSQL、8091/8000/5173 的既有服务；临时集群只监听
随机回环端口，数据/套接字目录在一次性 `pir11_work_*` 工作区内。

## 制品身份闸门

固定制品 `/tmp/pir19-java-baseline-root/7c09c149f6e8/tradepulse-bootstrap-baseline.jar`
（SHA-256 `be57b060…f6b017`）。默认记录用第 20 轮引擎任务自己的副本
`iterations/020/evidence/java-baseline/java-artifact.json`（与本轮开始时核验
的第 19 轮原件逐字节相同，文件 SHA-256 `928809e3…42c659`；只读，`--artifact`
可改指副本）。启动任何集群前核验：jar 路径必须是固定路径、SHA-256 必须等于
记录与冻结常量、source_revision/source_tree_digest/classes_digest（从 jar
重算）与 28 份迁移逐字节等于仓库。任一不满足 → 退出 1，无集群启动。

## 种子（固定、逐字节确定）

克隆前经独立 PG 连接写入基础库；所有时间/金额都是字面量：

- 用户经真实 `POST /api/v1/auth/register`（A、B）与 `POST /api/v1/auth/login`
  （A）产生；SQL 校验 users=3、active_refresh_sessions=3、flyway 28/28。
- 1 个 SYSTEM 分类 `SYS:CRYPTO:pir20-major`（CRYPTO / Pir20 Majors / pir20-major）。
- 5 个标的，**插入顺序与 symbol 序不同**（ZEC → BTC → AAA → DEAD → CN）：

| instrument_id | class/venue | status | K 线 | 用途 |
| --- | --- | --- | --- | --- |
| `BINANCE:SPOT:ZECUSDT` | CRYPTO/BINANCE | ACTIVE | 0 | 无行情 → 列表/详情空值 |
| `BINANCE:SPOT:BTCUSDT` | CRYPTO/BINANCE | ACTIVE | 5 根 1d | 分类成员 + 固定日线；主链路品种 |
| `BINANCE:SPOT:AAAUSDT` | CRYPTO/BINANCE | ACTIVE | 305 根 1d | 默认 limit=300 证明 + 排序首位 |
| `BINANCE:SPOT:DEADUSDT` | CRYPTO/BINANCE | DELISTED | 2 根 1d | 列表过滤 + 详情仍可查 |
| `CN:SPOT:600000.SH` | CN_STOCK/CN | ACTIVE | 2 根 1d | assetClass 过滤 |

- BTC 五根日线（open/high/low/close/volume，`CSV_IMPORT`）：
  `100.10/106.20/99.0005/105.50/1234.5000`、`105.50/107.25/104.10/106.75/2000.1250`、
  `106.75/108.50/105.25/107.80/987.6543`、`107.80/109.90/106.30/108.95/3210.9876`、
  `108.95/110.40/108.05/109.35/4500.0001`；as_of `…T10:45:00.123456Z`（微秒小数，
  验证 Instant 序列化），created_at 固定。
- AAA 305 根：第 i 根 open=50+i/100、close=open+1、high=close、low=open、
  volume=7+i/1000，open_time=2026-01-01+i 天，as_of 固定
  `2026-10-31T12:00:00.654321Z`。
- DEAD 两根 `10.00/11.00/9.50/10.50/100.0000`、`10.50/12.00/10.20/11.75/150.2500`，
  as_of `…T15:00:00.500000Z`（3 位小数组）；CN 两根
  `12.3400/12.9000/12.1000/12.7800/88400.0000`、
  `12.7800/13.0500/12.5000/12.9500/76100.0000`，as_of `…T07:00:00.000012Z`。
- 分类成员关系恰好 1 行（`BTCUSDT`，source `SQL_IMPORT`），使两端分类摘要的
  顺序无歧义（Java `findByInstrumentId` 无 ORDER BY）。

种子后行数：instruments=5、categories=1、instrument_categories=1、candles=314；
四表内容 md5 与全库行数进入运行记录与参照（全部列固定，跨次运行可复现）。

## 逐步断言（预期先于实测）

期望文档由 `scenario_marketdata.build_expected()` 在**模块导入时**（任何服务
启动之前）构建，来源是 Java 源码 + `InstrumentCandleApiTest`：
金额串 `stripTrailingZeros().toPlainString()`；changePct =
(close−open)×100/open，4 位 HALF_UP 后去尾零（open=0 → null）；Instant 按
ISO_INSTANT（小数三位一组、去尾零组）；搜索 `status <> 'DELISTED'`、
`ORDER BY symbol ASC`、q 对 symbol/name/instrumentId 大小写不敏感、categoryId
EXISTS；分页钳制 page≥0、1≤size≤200；K 线 `to` 严格小于、`from`+`to` 双闭、
limit 取最新 N 条升序、默认 300（AAA 305 根实测 300 条）；末条 source/asOf
等于元信息。期望与实测不符时以 Java 实测 + 源码解释为准记为 Java 行为事实，
不悄悄改期望。

| 步骤 | 输入要点 | 关键断言 |
| --- | --- | --- |
| li01/li02 | `assetClass=CRYPTO`（隐式/显式 page=0&size=50） | page/size/total=0/50/3，items 按 symbol 升序 `[AAA,BTC,ZEC]`（order 断言），DELISTED 被过滤，列表项 categories=[]，BTC 有价、ZEC/AAA 按各自最新日线，ZEC 四字段 null |
| li03/li04/li05 | q=Bit（name）/ q=aaa（symbol）/ q=SPOT:ZEC（instrumentId） | 大小写不敏感，各自恰 1 项 |
| li06/li07 | categoryId（单独 + 与 q 组合） | 恰 BTC 1 项 |
| li08–li10 | page=0/1/5，size=2 | 两页分页 + 越界空页，page 原样回显 |
| li11 | q=zzz-nomatch-pir20 | items=[]，total=0 |
| li12 | assetClass=CN_STOCK | 600000.SH 及其价格字段 |
| li13/li14 | page=-3&size=0 / size=500 | 钳制为 page=0&size=1 / size=200 |
| li15/li16 | 缺 assetClass / assetClass=FOO | 400 默认错误体 `{timestamp,status,error,path}`（时间戳归一 `<ts>`） |
| li17 | 无凭据 | 401 `{"code":"UNAUTHORIZED","message":"Authentication required"}` |
| de01–de03 | 列表返回的 ID（encodeURIComponent 同客户端） | 详情含成员分类摘要（BTC）、空值（ZEC）、DELISTED 仍 200（DEAD） |
| de04 | 未知 ID | 404 `NOT_FOUND`/`Instrument not found` |
| de05 | 客户端线上形式 `/instruments/BINANCE%3ASPOT%3ABTCUSDT`（encodeURIComponent 编码冒号） | 与 de01 期望逐字相同；notes 记录 httpx 实际发出的请求 URL 与解码后的 instrument_id |
| ca01 | BTCUSDT 1d 全量 | 5 根升序（order 断言），OHLCV 精确十进制串，meta=末条 source/asOf |
| ca02 | limit=3 | 最新 3 根升序 |
| ca03 | to=2026-06-03T00:00:00Z（=某根 openTime） | 严格小于 → [06-01, 06-02]（boundary 断言） |
| ca04 | from=06-02&to=06-04 | 双闭 → [06-02, 06-03, 06-04]（boundary 断言） |
| ca05 | ZECUSDT（无行情） | items=[]，source=null，asOf=null |
| ca06 | interval=2h | 400 `VALIDATION_ERROR` + 精确消息 |
| ca07 | 未知标的 | 404 `NOT_FOUND` |
| ca08/ca09 | AAAUSDT 全量 / limit=305 | 默认 300 条（limit 断言）/ 305 条，升序，meta=末条 |

每步还断言：状态码、媒体类型（`application/json`，去参数）、完整期望体 vs
实测体、四表快照（计数+内容 md5）前后一致（sql）、通知增量 0（notification）。
ca08/ca09 的 body 断言记录轻量摘要（count/first/last），完整 300/305 条期望与
实测分别保存在 `expectations.json` 与步骤记录里。

## 双端对照与零写入/零通知

- li/de 每步在 clone-java 与 clone-python 上以**完全相同的输入**执行；
  `comparable_step` 只把 Bearer 头抽象为 `<bearer>`、数组保持记录顺序，
  其余必须逐字段相等（对象键序无关、数组顺序有关）。`backend-compare.json`
  保存每步的 JSON-path 级差异（成功时为空列表）。
- 零写入：每后端首查前/末查后四表计数+md5 与全库每表计数必须相同；
  `zero_write` 记录前后快照。
- 零通知：每后端一条真实 `LISTEN candle_updated` 连接，场景结束后用引擎
  任务的 `finalize_listener`（静默 2s，至多 15s）收尾，完整结果必须是空
  列表；`final-notifications.json` 保存两端的最终载荷列表。

## 判定、参照与指针（与第 19 轮同语义）

- 覆盖闸门从声明与记录推导：`scenario.REQUIRED_STEPS` 声明每映射每后端必须
  出现的步骤；逐后端核对声明步骤恰出现一次、无未声明/重复步骤、每步至少
  一条断言、全部断言 PASS；candles 出现在 clone-python 属未声明映射。
- 双端零差异、零写入、零通知、清理确认（端口全关、无 jar 残留 Java 进程、
  无 `pir11_work_*` 泄漏）、与 `reference.json` 一致且制品身份一致。
  任一不满足 → 退出 1、`failure_reasons` 可定位、不写 `latest.json`、
  不改参照。全部通过 → 退出 0，仅此时推进 `latest.json`。
- `--establish-reference` 只在通过全部闸门后写入；已有参照且不一致时拒绝
  覆盖（`--force` 才替换）。参照含归一化可比步骤、`results.json` SHA-256
  与制品身份（jar_sha256/classes_digest/source_revision/source_tree_digest）。
- `latest.json` 键集与第 19 轮相同，另加 `backend_diff_count` 与
  `zero_write_ok`。
- `results.json` 顶层契约（供索引任务逐映射判定）：`schema`
  `pir20-marketdata-read-results/1`、`run_id`、`label`、`artifact`、
  `artifact_used`、`backends`、`declared_required_steps`、`mappings`
  （`method/path/controller/handler/replayed_on/status/reasons/coverage/
  assertions`）、`assertions`（`id: <backend>:<step>.<kind>`、`clone`、
  `mapping`、`kind`、`expect`、`actual`、`result`）、`comparison`、
  `zero_write`、`final_notifications`、`cleanup`、`failure_reasons`、
  `exit_code`。映射键即三个完整路径。

## 归一规则（比较层）

- 口令/令牌/密钥/PG 口令：运行期随机值，落盘前按别名脱敏（两遍扫描）；
  Bearer 在比较层再抽象为 `<bearer>`。
- 动态时间戳（F1a，双闸门）：默认错误体的 `timestamp` 形状是契约的一部分。
  Java 侧 `DefaultErrorAttributes` 放的是 `java.util.Date`（javap 基线 jar
  内捆绑的 spring-boot-webmvc-4.1.0.jar 证实），Jackson 经 StdDateFormat 恒
  输出 **3 位毫秒 + `Z`**（`2026-11-27T09:46:32.864Z`）；两次正式运行的全部
  Java 原值（`.067Z/.164Z`、`.864Z/.958Z`）与此一致。因此：先按形状正则
  `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$` 对**原始**字符串断言
  （kind `timestamp-shape`），形状不符 → 该端断言 FAIL；只有形状合规的动态
  时间戳才归一为 `<ts>` 参与跨端/参照比较，形状偏离时把原始值保留在记录体
  里，比较层绝不把不同形状视为相等。种子业务时间是固定字面量（微秒 6 位、
  `.500` 3 位组），不会被该形状误归一。
- 数组顺序：**不排序**——items 的 symbol 序与 K 线的 openTime 升序就是断言
  对象；顺序对调必须失败。
- 步骤记录带 `backend` 字段（F3）；`notes` 是诊断证据（如 de05 的线上请求
  URL、原始响应体），不参与比较（第 19 轮同类先例）。

## 故障注入（验证专用，判定代码对故障无感知）

`--fault KIND=TARGET@backend`（`python-deviation` 无 @ 后端，固定
clone-python）：

| KIND | 生效层 | 说明 |
| --- | --- | --- |
| `reverse-items=<step>@<backend>` | **运行时** | 真实响应 monkeypatch：在该步真实响应被记录/断言前对调 items 数组（评审者同款） |
| `mutate-value=<step>@<backend>` | **运行时** | 真实体改动：改一个金额串（close/lastPrice） |
| `drop-step=<step\|mapping>@<backend>` | **运行时** | 真实漏跑：跳过该步（或整个映射） |
| `drop-assertions=<mapping>@<backend>` | 记录层 | 删除该映射在该后端的全部已记录断言（步骤保留 → naked 步骤） |
| `inject-write=<backend>` | **运行时** | 末查后真实 INSERT 一行 instruments |
| `add-notification=<backend>` | **运行时** | 收尾前真实 `pg_notify('candle_updated', …)` |
| `python-deviation=<step>` | 记录层 | 改 clone-python 记录里一个金额字段 → 双端对照失败 |
| `regress-ts-format=<step>@<backend>` | **运行时** | 把默认错误体 timestamp 改回旧的 `+00:00` 形状（模拟修复前的 Python 行为）→ `timestamp-shape` 断言 FAIL + 原始值保留导致比较层差异 |

checks_marketdata_read.py 逐一验证八个反例（退出 1、原因可定位、真实
`latest.json`/`reference.json` 字节不变 = latest_changed=false /
reference_changed=false）加一个经 `redirect()` 的正例（退出 0）。

## Python 偏离修复（F1b · errors.py timestamp 形状）

- 路由与输入：`GET /api/v1/marketdata/instruments`（缺 `assetClass` → 400，
  `assetClass=FOO` → 400），两端同输入。
- Java 实测：`"timestamp": "2026-11-27T09:46:32.864Z"`（恒 3 位毫秒 + `Z`，
  两次正式运行共 4 个原值一致；依据见上）。
- Python 修复前：`"2026-11-27T09:46:40.528+00:00"`——`errors.py
  default_error_body` 用 `isoformat(timespec="milliseconds")` 尾带 `+00:00`。
  首版判定把两端时间戳都归一成 `<ts>`，掩盖了这个真实形状差异（本轮验收
  发现 F1）。
- 修复：`runtime/python/tradepulse_runtime/public_api/errors.py` 的
  `default_error_body` 在 `isoformat` 结果上把 `+00:00` 换成 `Z`（最小改动，
  带依据注释）。修复前证据（SHA-256、空 `git diff HEAD`——该文件此前相对
  HEAD 无未提交改动、修复前副本）存 `python-fix-before/`；回归
  `runtime/python/tests/test_pir20_default_error_shape.py`（单测 + 经
  TestClient 的 400 路由积分测试）。
- 回归验证：`tests/test_public_api_*.py tests/compat` 134 passed /
  18 skipped（跳过的是需要 `TRADEPULSE_TEST_PG_DSN` 的 PG 用例，未设置；
  全套为离线内存夹具，不启动集群/服务），无既有测试依赖旧格式。
- 根因：Jackson 对 `java.util.Date`（非 `Instant`）恒输出 3 位毫秒 + `Z`；
  旧实现误用带 `+00:00` 的 Python isoformat 形状。
- 影响的共享面：`default_error_body` 渲染公共 API 所有非 ApiException 类
  默认错误体（StarletteHTTPException 处理器、中间件 500、兜底处理器）的
  `timestamp`；`{code,message}` 型业务错误体与业务字段不受影响。

## 相对首版 020 参照的合法差异（参照重建记录）

首版参照（`run-20261127T092343Z-4ebe00` 建立）之后做了两类经批准的变更，
参照用 `--establish-reference --force` 重建（拒绝静默替换，重建来源为新的
通过运行）：

1. **新步骤 de05**（F2）：两端各加一个以客户端线上编码形式
   `BINANCE%3ASPOT%3ABTCUSDT` 查询详情的声明步骤，期望与 de01 逐字相同。
2. **时间戳形状进入判定**（F1a/F1b）：新增 `timestamp-shape` 断言；
   `errors.py` 修复后 Python 的默认错误体时间戳与 Java 同形状（`Z`），
   归一化规则改为"形状先断言、再约简 `<ts>`"。

另有两次失败运行保留作记录：`run-20261127T092738Z-fde6d4`（外部清场命令
`pg_ctl … stop -m immediate` 停掉了本运行自己的活集群——第 20 轮新规禁止
这类操作；运行按设计失败、未推进指针、自身资源清理正常）。

## 脱敏复扫辅助通道

`PIR20_MD_SECRETS_DUMP=<仓库外路径>` 时，运行结束把本次全部口令/令牌/密钥
原文写到该路径（仓库内路径会被拒绝）；用
`iterations/019/evidence/java-baseline/rescan_secrets.py <dump.json> <run-dir>`
对正式运行目录复扫（零命中退出 0）。复扫完成后必须删除 dump 文件。

## 运行目录产物

`results.json`（契约见上）、`assertions.json`、`compare.json`、
`backend-compare.json`（双端逐步差异）、`expectations.json`（先于实测的完整
期望）、`candles-java-expected-vs-actual.json`（A2：K 线 Java 期望与实测逐条
对照）、`samples.redacted.json`（每映射每后端每状态一条代表性样本）、
`final-notifications.json`、`sanitize-report.json`、`summary.txt`、服务/集群
日志与 `notifications-<backend>.jsonl`。

`runs/` 保留的运行（供对账）：

| 运行 | 角色 |
| --- | --- |
| `run-20261127T092343Z-4ebe00` | 首版参照的建立运行（F1a/F1b 之前的判定代码；其 Java 原始时间戳 `.067Z/.164Z` 是形状规则的实测依据之一） |
| `run-20261127T092738Z-fde6d4` | 失败运行存档：外部清场命令停掉本运行自己的活集群；按设计失败、未推进指针、自身资源清理正常 |
| `run-20261127T094602Z-964ca8` | 首版代码的正式运行（发现 F1 掩盖问题的运行） |
| `run-20261127T102758Z-ca61cc` | v2 参照建立（de05 + 形状闸门、记录路径调整前） |
| `run-20261127T102947Z-499379` / `run-20261127T103043Z-27b594` | v2 记录路径下的两次正式运行 |
| `run-20261127T105406Z-4390cf` | **现行参照建立**（最终代码；reference.json 的 `established_from`） |
| `run-20261127T105548Z-c80134` / `run-20261127T105731Z-a4bb92` / `run-20261127T105913Z-c1b314` | 最终代码的三次正式运行（final-run-1 / final-run-2 / final-run-rescan，`latest.json` 指向最后一次） |

反例检查输出存 `checks/checks-output.txt`（9 案例 OVERALL PASS）与
`checks/rescan-secrets-output.txt`（A5 复扫，零命中）。
