# 第 21 轮 · 搜索 → 详情 → 公共日线 GET（双端回放 + 真实客户端消费链）

本目录是第 21 轮业务增量的证据目录：用固定 Java 25 制品与 Python 公共服务
（真实仓库当前代码），在两个同种子 PG16 克隆上以真实 HTTP 做「搜索 → 详情 →
公共日线 GET」的双端回放，并用 **原前端模块**（`apps/web/src/features/markets/api.ts`
经 esbuild 打包）跑通客户端消费链。与第 20 轮的关键差异：**日线九步
（ca01–ca09）这次在两个后端都跑**，Python 侧 `GET /api/v1/marketdata/candles`
与 Java 逐步零差异。必达部分首轮试运行即全绿；随后探索性观察暴露的
from/to Instant 参数绑定 3 处偏离经主会话决定修复（见「Python 偏离修复」），
修复后重建 31 步双端零差异，两次正式运行与**保留未重建**的参照一致。

| 路由 / 链 | Java | Python | 声明步骤 |
| --- | --- | --- | --- |
| `GET /api/v1/marketdata/instruments` | 17 步 li01–li17 | 同 | `InstrumentController.list` |
| `GET /api/v1/marketdata/instruments/{instrumentId}` | 5 步 de01–de05 | 同 | `InstrumentController.get` |
| `GET /api/v1/marketdata/candles` | 9 步 ca01–ca09 | **同（本轮新增）** | `CandleController.list` |
| CLIENT `markets/api.ts` 搜索→详情→K线 | cl01–cl03 | 同 | `fetchInstruments → fetchInstrument → fetchCandles` |

每后端共 34 个声明步骤（31 服务端 + 3 客户端链）、180 条断言，全部 PASS；
34 个双端步骤（数组顺序是契约、不排序）零差异。

## 入口与命令

所有命令从仓库根执行。**驱动与反例脚本自身持有服务互斥锁**
`/tmp/pir20-services.lock`（`fcntl.flock`，阻塞等待，整个运行期间持有）——
不要再套 `flock(1)` 外壳：脚本检测到本进程已持锁会跳过自锁直接运行；裸跑时
则阻塞等待。

```sh
D=pir/2026-11-24-001-java-to-python/iterations/021/evidence/marketdata-candles
py=runtime/python/.venv/bin/python

# 1) 建立受控成功参照（只在通过全部内部闸门后写 reference.json；
#    已有参照且不一致时拒绝覆盖，需 --force 才替换）
$py -B $D/run_marketdata_candles.py --establish-reference --label establish-reference

# 2) 正常运行（与参照比较；一致才退出 0 并推进 latest.json）
$py -B $D/run_marketdata_candles.py --label <名称>

# 3) 全部反例 + 正例（也可单跑：positive reverse-items mutate-value drop-step
#    drop-assertions python-deviation inject-write add-notification
#    client-wrong-id client-no-auth）
$py -B $D/checks_marketdata_candles.py

# 4) 指定制品记录（jar 仍必须是固定基线 jar；身份不符在启动集群前拒绝）
$py -B $D/run_marketdata_candles.py --artifact <path-to-java-artifact.json> \
  --label <名称>
```

环境前提：JDK 25（只运行缓存的固定 jar，不编译）、PostgreSQL 16
（`PIR_PG_BIN` 可覆盖）、`su postgres` 可用、以 root 运行、项目 venv、Node 22
（客户端链经 `apps/web/node_modules/.bin/esbuild` 打包后在 Node 中运行）。
不触碰 5432 的系统 PostgreSQL、8091/8000/5173 的既有服务；临时集群只监听
随机回环端口，数据/套接字目录在一次性 `pir11_work_*` 工作区内。公共原语只
从 `iterations/020/evidence/java-baseline/baseline_common.py` import（含
`finalize_listener`），本任务绝不写入 020 的任何位置；输出、`latest.json`、
`reference.json`、`runs/` 全部在本目录。

## 制品身份闸门

固定制品 `/tmp/pir19-java-baseline-root/7c09c149f6e8/tradepulse-bootstrap-baseline.jar`
（SHA-256 `be57b060…f6b017`；记录默认用第 20 轮引擎任务副本
`iterations/020/evidence/java-baseline/java-artifact.json`，只读）。启动任何
集群前核验：jar 路径必须是固定路径、SHA-256 必须等于记录与冻结常量、
source_revision/source_tree_digest/classes_digest（从 jar 重算）与 28 份迁移
逐字节等于仓库。任一不满足 → 退出 1，无集群启动。

## 被测代码身份

每次运行的 `results.json` 记录 Python 侧被测源文件 SHA-256
（`code_identity.python_public_api`：`public_api/` 下 `router_marketdata.py`、
`marketdata_service.py`、`store.py`、`spring_binding.py`、`errors.py`、
`middleware.py`、`security.py`、`auth_service.py`、`main.py`）与制品身份
（`artifact`/`artifact_used`）。uvicorn 以 cwd `runtime/python` 启动——被测的
正是真实仓库当前代码（剥离冲突数据库环境变量，只见本次克隆）。

## 种子（与 020 逐字节相同、固定、确定）

一次性 PG16 集群；基础库经固定 jar 的 Flyway 迁移到 V28；用户经真实
register/login 产生（users=3、active_refresh_sessions=3、flyway 28/28）；同一
`TRADEPULSE_JWT_SECRET` 下签发的 Bearer 两端通用。1 个 SYSTEM 分类
`SYS:CRYPTO:pir20-major`；5 个标的（插入顺序 ZEC→BTC→AAA→DEAD→CN，symbol 序
AAA<BTC<ZEC 可观测）：BTC 5 根 1d（主链路品种）、AAA 305 根（默认 limit=300）、
DEAD 2 根（DELISTED）、CN 2 根、ZEC 无行情；candles=314。四表内容 md5 与全库
行数进入运行记录与参照。

## 双端 31 步（期望先于实测）

期望文档由 `scenario_marketdata_candles.build_expected()` 在模块导入时构建
（任何服务启动之前），来源是 Java 源码 + `InstrumentCandleApiTest`（金额串
`stripTrailingZeros().toPlainString()`、changePct 4 位 HALF_UP、ISO_INSTANT
三位组、搜索过滤/排序/q、分页钳制、K 线 `to` 严格小于 / `from`+`to` 双闭 /
limit 取最新 N 条升序 / 默认 300 / 末条 source/asOf 等于元信息）。逐步断言：
状态码、媒体类型、完整期望体 vs 实测体、四表快照不变（独立连接）、通知增量
0；li01/ca01 另有 order 断言，ca03/ca04 boundary，ca08/ca09 limit。每步在
clone-java 与 clone-python 以**完全相同输入**执行；`comparable_step` 把
Bearer 抽象为 `<bearer>`、两端的回环端口归一为共享别名 `127.0.0.1:<port>`、
数组保持记录顺序，其余逐字段相等；`backend-compare.json` 保存每步 JSON-path
级差异（全部正式运行为空）。`REQUIRED_STEPS` 两个后端都声明全部 31 个服务端
步骤。

## 客户端消费链（必达 · cl01–cl03）

- **打包**：`client/build.sh <api-base> <outfile>` 调
  `apps/web/node_modules/.bin/esbuild` 从**只读原模块**打包
  `client/entry.mjs`（import `apps/web/src/features/markets/api.ts` 的三个
  导出函数与 `shared/http` 的 `bindHttpAuth`），并用 `--define:
  import.meta.env.VITE_API_BASE_URL="<本次回环基址>"` 在构建期注入基址
  （`shared/http/client.ts` 读它）；产物
  `client/bundle-<backend>.cjs`（SHA-256 记入 `client-chain.json`）。
- **运行时**：驱动在 Node 中执行 bundle；令牌经环境变量 `PIR21_TOKEN` 在
  **运行期**传入 `bindHttpAuth({getAccessToken, tryRefresh})`，从不落盘；
  入口包一层 `globalThis.fetch`，记录每次请求的完整 URL、方法、是否带
  Authorization（只记有无）、状态码、媒体类型与完整响应体。
- **链路**：像真实用户那样 `fetchInstruments({assetClass:'CRYPTO', q:'Bit'})`
  （线上 query `assetClass=CRYPTO&q=Bit&page=0&size=50`）→ 从列表响应取
  `items[0].instrumentId` → 原样传给 `fetchInstrument(id)`（入口不预编码，
  `encodeURIComponent` 由原模块完成，线上为 `BINANCE%3ASPOT%3ABTCUSDT`）→
  同一 ID 传给 `fetchCandles({instrumentId:id, interval:'1d'})`（默认
  limit=300）。
- **断言**（每后端 17 条，经同一 Asserter 进入顶层 `assertions`）：
  - cl01：http 200、`has-auth`、URL（path+query 精确）、body 等于 li03 期望体
    （`[BTCUSDT]`，total=1）、selection（选中项来自 `items[0].instrumentId`，
    恰为 BTC）、chain-sql（链前后四表快照不变）、chain-notification（0）；
  - cl02：http 200、URL 携带**编码后**的同一 ID、body 等于 de01 期望体、
    `id`（详情响应的 instrumentId == 选中 ID）；
  - cl03：http 200、URL query 含同一 ID（`instrumentId=…%3A…&interval=1d&limit=300`）、
    `id-chain`（选中 ID == 详情 ID == K 线查询解码后 ID）、order（5 根升序、
    首 2026-06-01、末 2026-06-05）、`price-match`（末根 close == 详情
    lastPrice=`109.35`，asOf == 详情 asOf=`2026-06-05T10:45:00.123456Z`）、
    body 等于 ca01 期望体。
  - 双端：cl01–cl03 属 `TWO_END_STEPS`，Java/Python 归一后零差异。
- **记录**：`client-chain.json`（每后端的选择 ID、三次请求的完整线上 URL、
  hasAuth、状态、完整响应体、对照结果与双端 cl 步差异）。

## Java 冻结样本闸门（java-frozen-compare.json）

每次运行把本次 Java 的 31 步与 020 冻结样本逐项比较，任何差异都是闸门失败。
冻结输入（全部只读）：`iterations/020/evidence/marketdata-read/latest.json`
所指运行目录（现 `runs/run-20261127T113750Z-21faad`）的 `results.json`
（记录步骤 + 原始响应体）、`expectations.json`、
`candles-java-expected-vs-actual.json`、`samples.redacted.json`，以及 020 的
`reference.json`。比较六组：31 步 comparable 文档、29 步原始响应体（默认错误
时间戳按形状归一 `3位毫秒+Z`→`<ts>`，形状偏离保留原值）、期望文档（`expected`
与 `step_requests` 两组；`backend_plan` 因日线改双端属本轮合法扩展，跳过）、
candles 期望 vs 实测 9 步逐字段、Java 样本（三个服务端映射）、020 参照的
31 个 clone-java 条目。全部正式运行 `frozen_diff_count=0`（31/31 步、29/29
原始体完全一致）。

## 探索性观察（不计入必达；发现真实偏离后经主会话决定转为修复）

趁两端在线，对 `GET /api/v1/marketdata/candles` 各发参数绑定探针并记录状态码
与完整响应体（`exploratory-binding.json`，每运行一份，含双端差异）。探针分两批：

- **ex01–ex11（修复前）**：ex01/ex02/ex04 暴露了 Python 与 Java 的真实绑定
  偏离（见下一节「Python 偏离修复」），其余 8 个双端一致。
- **ex12–ex18（修复后追加）**：`to=…%2B00:00`、`to=…-05:00`、9 位小数
  `…Z`、无秒 `T00:00Z`、小写 `t00:00:00z`、`from=`（空）、前导空格
  `%20…Z`。修复后 17 个探针双端一致；**唯一剩余差异 ex16（小写
  `t00:00:00z`）：Java 200（ISO.DATE_TIME 绑定对 T/Z 字面量大小写不敏感，
  返回 [06-01, 06-02]），Python 400（解析器按 Java 预定义格式化器的
  大小写敏感字面量实现）——按主会话约束不再修，列为后续批次边界**。
- 探索性双端 diff 自本修复起做 F1a 形状归一（默认错误体动态时间戳
  `3位毫秒+Z`→`<ts>`），记录的响应体保留原值；因此两个 400 默认错误体只在
  形状偏离时才计为差异。

修复前（run-20261127T150523Z-79aefd）与修复后（final-run-3/4）的完整探针
记录都在各自运行的 `exploratory-binding.json` 里。

## Python 偏离修复（追加任务 · from/to Instant 参数绑定）

- **路由与输入**：`GET /api/v1/marketdata/candles` 的 `from`/`to` 参数，两端
  同输入（修复前实测见修复后保留的 run-20261127T150523Z-79aefd 的
  `exploratory-binding.json` ex01/ex02/ex04，摘录在
  `python-fix-before/reproduce-before.txt`）。
- **Java 实测（判定基准）**：`to=2026-06-03T00:00:00`（无时区）→ 400 默认
  错误体；`to=2026-06-03T08:00:00+08:00`（带 offset）→ 200，折算 UTC
  （`00:00Z`）后严格小于，返回 [06-01, 06-02]；`to=`（空）→ 200，空值绑定为
  null，全量 5 根。依据是 Java 源码 `CandleController.java` 28–31 行：
  `@RequestParam(required=false) @DateTimeFormat(iso =
  DateTimeFormat.ISO.DATE_TIME) Instant` —— 即 `ISO_DATE_TIME` 解析 +
  `Instant.from`：**必须带 offset（`Z` 或 `±hh:mm`）且尊重 offset；不带
  offset 的本地日期时间绑定失败；空串转 null**。
- **Python 修复前**：ex01 无时区 200（按 UTC 读本地时间）、ex02 带 offset
  400（拒绝 offset）、ex04 空串 400。根因是本轮自己写的
  `spring_binding.parse_spring_instant` 按 **InstantFormatter** 语义实现
  （`Z` 结尾→instant，否则按本地日期时间读成 UTC，甚至拒绝 offset），
  `router_marketdata._instant_param` 不处理空串；现有单测
  `test_public_api_marketdata_candles.py` 还把这三处错误行为钉住。
- **改动**（仅允许的三个文件）：
  1. `spring_binding.parse_spring_instant` 重写为 ISO_DATE_TIME +
     `Instant.from` 规则：严格正则（`Z`/`±hh:mm[:ss]` 必需、大写 `T`/`Z`
     字面量、≤9 位小数、拒绝 `+08` 两位 offset 与空白）+ `fromisoformat`
     折算，offset 被尊重；微秒以下的尾巴截断（Python 无纳秒字段，不影响对
     微秒存储 bar 时间的严格比较）；docstring 的 InstantFormatter 说法改正。
  2. `router_marketdata._instant_param`：空串与缺失一样返回 None（null），
     `from=`/`to=` 同一规则；`from`+`to` 同时给出的语义不变。
  3. `tests/test_public_api_marketdata_candles.py`：改为接受 `Z`/offset/
     无秒/9 位小数、断言 offset 被折算（+08:00→00:00Z、-05:00→05:00Z），
     拒绝无时区本地形式、小写 `t/z`、两位 offset、前导空格；新增路由层用例
     `to=`/`from=` 为空 → null 全量、`%2B08:00` 折算、`%2B00:00` 等价 `Z`、
     `-05:00` 折算、无时区 → 400 默认错误体。
- **修复前证据**：`python-fix-before/` —— `before/`（三个文件的修复前副本）、
  `sha256-and-diff-before.txt`（SHA-256；`spring_binding.py` 与测试文件
  untracked 无 HEAD 差异，`router_marketdata.py` 为 tracked-modified，附
  `git diff HEAD` 输出）、`reproduce-before.txt`（引用
  run-20261127T150523Z-79aefd 的探索性记录）。
- **修复前失败 / 修复后通过**：修复前离线单测断言本地形式可解析、offset
  被拒绝（旧用例会通过旧实现）；修复后旧用例删除，新用例按 Java 实测规则
  断言。离线回归 `tests/compat tests/test_public_api_marketdata.py
  tests/test_public_api_marketdata_candles.py
  tests/test_pir20_default_error_shape.py tests/test_spring_binding.py`
  **90 passed / 0 skipped**。
- **正式复跑（独立校验）**：现有 `reference.json` **保留不重建**（34 个声明
  步骤的期望与参照不变）；修复后 final-run-3/final-run-4 与保留参照完全一致
  （`reference_matches=true`），全部闸门通过，`results.json` 的
  `code_identity.python_public_api` 反映修复后源文件 SHA-256（
  `spring_binding.py=34b5ba26…6b655`、`router_marketdata.py=390bb7ac…3b72d`）。
  31 步双端仍零差异；探索性 ex01/ex02/ex04 修复后双端一致（live 验证）。
- **影响面**：`parse_spring_instant` 只有 `router_marketdata._instant_param`
  一个生产调用方（grep 全仓核实），`from`/`to` 两条 query 参数共用该规则；
  其余路由与 `{code,message}` 型错误体不受影响。

## 零写入 / 零通知 / 判定 / 参照与指针

- 零写入：每后端首查前/末查后（客户端链与探索性探针都在此窗口内，只读）四表
  计数+内容 md5 与全库每表计数必须相同；`zero_write` 记录前后快照。
- 零通知：每后端一条真实 `LISTEN candle_updated` 连接，场景结束后用
  `finalize_listener`（静默 2s，至多 15s）收尾，完整结果必须是空列表。
- 判定：声明步骤每后端恰出现一次、无未声明/重复、每步至少一条断言、全部断言
  PASS；34 个双端步骤零差异；与 `reference.json` 一致且制品身份一致；冻结
  Java 闸门干净；清理确认（端口全关、无 jar 残留 Java 进程、无 `pir11_work_*`
  泄漏）。任一不满足 → 退出 1、`failure_reasons` 可定位、不写 `latest.json`、
  不改参照；全部通过 → 退出 0，仅此时推进 `latest.json`。
- `--establish-reference` 只在通过全部闸门后写参照；已有参照且不一致时拒绝
  覆盖（`--force` 才替换）。参照 68 条（两端各 34 步 comparable 文档）、含
  `results.json` SHA-256 与制品身份。`latest.json` 键集同 020 另加
  `frozen_java_ok` 与 `client_chain_ok`。
- 归一规则沿用 020：口令/令牌/密钥/PG 口令按别名脱敏（两遍扫描）；Bearer 在
  比较层抽象 `<bearer>`；动态默认错误时间戳先按形状 `^\d{4}-…\.\d{3}Z$` 断言
  再归一 `<ts>`，形状偏离保留原值；**数组顺序不排序**；`notes` 是诊断证据
  （如原始响应体、客户端链的未归一线上 URL），不参与比较。

## 故障注入与反例检查

`--fault KIND=TARGET[@backend]`（reverse-items / mutate-value / drop-step 为
运行时真实故障；drop-assertions / python-deviation 为记录层；inject-write /
add-notification 真实写入/通知），另加 `--client-fault MODE@backend`
（`wrong-id`：K 线查询用与列表不同的预编码 ID；`no-auth`：不绑定令牌）。判定
代码对故障无感知。

`checks_marketdata_candles.py` 逐一验证 10 个用例（每个都真实起集群、两端各
34 步 + 客户端链；反例退出 1、原因可定位、真实 `latest.json`/`reference.json`
字节不变），外加一个经 `redirect()` 的正例（退出 0、临时 latest 全绿）：

| 用例 | 注入 | 退出 | 定位到的原因 / 失败断言 |
| --- | --- | --- | --- |
| positive | 无（重定向输出+复制参照） | 0 | — |
| reverse-items | `reverse-items=ca01@clone-python`（日线换序） | 1 | `step ca01 differs between backends`；`clone-python:ca01.body`、`clone-python:ca01.order` |
| mutate-value | `mutate-value=ca01@clone-python`（改一个 close） | 1 | `step ca01 differs…close: "105.5" != "105.9"`；`clone-python:ca01.body` |
| drop-step | `drop-step=ca03@clone-python`（漏跑日线步骤） | 1 | `clone-python missing steps: ca03`；参照步数 68 vs 67 |
| drop-assertions | `drop-assertions=GET /api/v1/marketdata/candles@clone-java` | 1 | `clone-java steps without any assertion: ca01…ca09` |
| python-deviation | `python-deviation=ca01`（记录层改 Python 字段） | 1 | `step ca01 differs between backends: items[0].close…` |
| inject-write | `inject-write=clone-python`（真实 INSERT） | 1 | `zero-write violated on clone-python` |
| add-notification | `add-notification=clone-java`（真实 pg_notify） | 1 | `final notifications not empty for clone-java` |
| client-wrong-id | `--client-fault wrong-id@clone-python` | 1 | `client chain failed on clone-python (mode=wrong-id)`；`clone-python:cl03.id-chain`（及 cl03.url 等 5 条失败） |
| client-no-auth | `--client-fault no-auth@clone-python` | 1 | `client chain failed on clone-python (mode=no-auth)`；`clone-python:cl01.http`（401，14 条失败） |

结果存 `checks/checks-output.txt`（10 案例 OVERALL PASS）。

## Python 源码修复（总览）

1. 必达部分：31 步双端比较与客户端链在首轮试运行即全部通过，无修复。
2. 追加任务：探索性观察暴露的 from/to Instant 参数绑定 3 处偏离经主会话决定
   修复，详见上文「Python 偏离修复」一节（`python-fix-before/` 存修复前证据，
   修复后重建了 31 步双端零差异并两次正式运行与保留参照一致）。

## 脱敏复扫

`PIR20_MD_SECRETS_DUMP=<仓库外路径>` 时运行结束把本次全部口令/令牌/密钥原文
写到该路径（仓库内路径被拒绝）；用
`iterations/019/evidence/java-baseline/rescan_secrets.py <dump.json> <run-dir>`
对最终运行目录复扫。共做两次（修复前 final-run-rescan 与修复后 final-run-4，
各对其运行目录）：均为 `values_checked=15 files=19 total_hits=0`（零命中，
退出 0）；复扫后 dump 文件均已删除。现存 `checks/rescan-secrets-output.txt`
为 final-run-4（当前最终运行）的结果。

## 运行目录清单（`runs/` 保留全部，供对账）

| 运行 | 标签 | 角色 | 退出/耗时 |
| --- | --- | --- | --- |
| `run-20261127T145318Z-f2632b` | trial-establish | 试运行（同时首次建立参照；全部闸门首轮通过） | 0 / 46.0s |
| `run-20261127T145455Z-2ed986` | establish-reference | 正式建立参照（`reference.json` 的 `established_from`） | 0 / 45.6s |
| `run-20261127T145547Z-439002` | final-run-1 | 正式运行 1（修复前） | 0 / 45.0s |
| `run-20261127T145632Z-1507e9` | final-run-2 | 正式运行 2（修复前） | 0 / 45.9s |
| `run-20261127T150523Z-79aefd` | final-run-rescan | 修复前最后一次正式运行（带脱敏 dump 通道；其 `exploratory-binding.json` 是绑定偏离的修复前实测） | 0 / 45.5s |
| `run-20261127T151835Z-9b70cc` | final-run-3 | **绑定修复后**正式运行 1（保留参照比对一致；探索性扩至 18 探针） | 0 / 48.4s |
| `run-20261127T151923Z-f5a148` | final-run-4 | **绑定修复后**正式运行 2（带脱敏 dump 通道；`latest.json` 指向本次） | 0 / 48.2s |
| `run-20261127T191905Z-efa9f7` | b-self-verify-1 | 主会话（B）终验亲自重跑（指针推进到本次；重跑后索引 `--check` 仍 NO-DRIFT） | 0 / 43.5s |

修复后的首轮 final-run-3/4（`run-20261127T151554Z-3dab0b` /
`run-20261127T151640Z-bf33da`）随后从 `runs/` 删除：两者当时亦全部闸门通过，
但其中的探索性双端 diff 用的是修正前的时间戳归一（`differ` 标记含时钟噪声），
删除并重跑只影响该标记的呈现；31 步/客户端链/参照比较结果与现行两次运行等价。

反例检查的 10 次运行输出在 `checks/checks-output.txt`（各自的临时运行目录在
`/tmp/pir21-candles-check-*`，与 020 同约定保留作对账指针）。

最终 `latest.json`（指向 `run-20261127T191905Z-efa9f7`；修复后实施方正式运行为
final-run-3/4，主会话（B）终验自验运行为本次 b-self-verify-1）：`backend_diff_count=0`、
`zero_write_ok=true`、`frozen_java_ok=true`、`client_chain_ok=true`、
`reference_matches=true`、`exit_code=0`。

## 每次运行的产物

`results.json`（含 `code_identity`、`frozen_java_compare`、`client_chain`、
`exploratory`、`fault_injection`、`client_fault_injection`）、`assertions.json`
（360 条/运行）、`compare.json`、`backend-compare.json`（34 步双端差异）、
`expectations.json`、`candles-java-expected-vs-actual.json`、
`samples.redacted.json`、`final-notifications.json`、`client-chain.json`、
`exploratory-binding.json`、`java-frozen-compare.json`、`sanitize-report.json`、
`summary.txt`、服务/集群日志与 `notifications-<backend>.jsonl`。

## 清理确认

每次运行结束由 harness `cleanup(resources)` 只清理本运行自启动的资源：临时
集群停止并删除（`pg_ctl status` 须为 3）、java/uvicorn 进程退出确认、LISTEN
线程收尾、`pir11_work_*` 工作区删除；运行后复核：无泄漏的 `pir11_work_*`
目录、无引用运行 jar 的 Java 进程、全部运行端口关闭。既有 8091 uvicorn、
系统 PostgreSQL(5432)、8000/5173 全程未触碰。

## 已知限制

- 探索性探针 ex16（小写 `t00:00:00z`）修复后仍双端不一致（Java 200，Python
  400）：Java 的 ISO.DATE_TIME 绑定对字面量大小写不敏感，Python 解析器按
  预定义格式化器的大写规则实现。按主会话约束**不再修**，列为后续批次边界。
- 9 位小数截断到微秒（Python datetime 无纳秒字段）；亚微秒尾差只在同一微秒
  内的严格比较中可能翻转，未在探针范围内（ex14 的 9 位小数双端一致）。
- 客户端链在 Node（esbuild CJS bundle）中运行 `shared/http` + `markets/api.ts`，
  覆盖函数级消费契约；整个 React 页面的验收不在本轮（同派工约束）。
  `tryRefresh` 在入口绑定为恒 false（本轮令牌固定有效，不演练刷新路径）。
- `ca08/ca09`（300/305 根）的完整期望与实测体保存在 `expectations.json` 与
  步骤记录里，步骤断言记录轻量摘要（count/first/last），与 020 相同。
- 客户端链的三步共享一次链前后快照（`chain-sql`/`chain-notification` 记在
  cl01 上）；bundle 一次性执行整链（ID 经原模块自身参数流动），不做按请求的
  独立快照。
- 修复后的首轮 final-run-3/4 运行目录已删除（见运行清单内的说明）；修复前
  的探索性实测以保留的 run-20261127T150523Z-79aefd 为准。
