# 第 20 轮 Java 行为基线（11 个映射：顺序契约、必达身份事实、最终通知）

本目录是第 19 轮同套回放的第 20 轮修复版，工具文件复制自 `../../019/evidence/java-baseline/`（第 19 轮送审版本冻结未动）。仍然使用：可追溯到基线提交 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb` 的固定 Java 25 制品、两份相同种子克隆的隔离 PG16、真实 HTTP 回放认证 7 个映射与两套行情采集 4 个映射。第 19 轮评审（CHANGES_REQUESTED，0/3，84/100）在「响应顺序与身份场景」「最终通知和整组回归」给出 P1 发现，本轮对应修复（R2/R3）。行情回放并行任务以 `import baseline_common` 方式复用本目录的原语，公开名字与签名只增不改。

## 制品来源与摘要（如实记录）

- 制品 JSON：本目录 `java-artifact.json`，由 `build_java_artifact.py` 以**缓存命中**方式重验生成（构建模式 `offline`、`cache_reused=true`；真实 Maven 构建路径第 19 轮已覆盖）。
- JAR 绝对路径：`/tmp/pir19-java-baseline-root/7c09c149f6e8/tradepulse-bootstrap-baseline.jar`
- JAR SHA-256：`be57b060336843e895c6f69f099247bbb8c9260cfb96a4f61b1c6eb0ddf6b017`
- classes digest：`a01661ae70aa8b122428f30f458b278cca652508af11f09aa3250087a9f8efb9`（与第 18/19 轮一致）
- source revision：`8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`；git archive 流摘要：`7c09c149f6e869194de2a8f3b03a91b943e9f4ef81bdc1f8261d2bb297d91ab0`
- JAR 内 28 份迁移与当前仓库逐字节一致（加载时再次核验）。

## 与第 19 轮的差异（对应评审发现）

### R2-a · 按各接口的顺序契约比较

顺序契约读自 Java 源码，并在 `scenario_ingest.ORDER_CONTRACTS` 中**显式声明**，由 `run_java_baseline.comparable_step` 查阅（`order_contract(mapping)`）：

| 接口 | 顺序契约 | 依据 |
| --- | --- | --- |
| `POST /internal/v1/marketdata/crypto/checkpoints`（m01 空库、m09 写后） | **请求顺序**：`items` 的 symbol 序列必须等于请求体 `symbols` 的顺序；断言与跨克隆/跨运行/参照比较都按原始条目顺序 | `CryptoIngestService.checkpoints` 按请求顺序填 `LinkedHashMap`（CryptoIngestService.java:79），`currentCheckpoints` 迭代 `specs.values()` |
| `POST /internal/v1/marketdata/crypto/candles` 响应内嵌 `checkpoints` | **请求中蜡烛首现顺序**（同一 `LinkedHashMap`，ingest 在 CryptoIngestService.java:130 组装）；m02 断言嵌入数组顺序等于请求蜡烛顺序 | 同上 |
| `GET /internal/v1/marketdata/binance-futures/checkpoints`（m10/m11/m14/h02）及 legacy POST 内嵌数组 | **无跨 JVM 顺序契约**：`Map.copyOf(LinkedHashMap)`（BinanceFuturesIngestService.java:235）。原始顺序仍记录、进程内三次调用顺序稳定（m10）仍断言；跨克隆/跨运行/参照比较接受同一多重集合的合法排列（条目数相同、每个 symbol 恰一次、各项业务值相同）；**重复、缺项、多项、业务值改变均判差异** | 同上 |

新增两个声明步骤验证「合法请求换序应跟随输入」（均加入 `REQUIRED_STEPS`）：

- **m33**：m01 之后、任何写入之前，以 `symbols=["ETHUSDT","BTCUSDT"]` 查询空库；断言响应顺序等于该请求顺序且各项空库业务值（instrumentId、`latestOpenTime=null`、`missingBarsIn72h=864`、`lagSeconds=-1`）正确。
- **m34**：m09 之后以同样倒序请求查询；断言响应顺序等于请求顺序、ETHUSDT 为空检查点、BTCUSDT 携带本次写入的 `<open:main>`/863/`<lag>`。

m09 的断言从按集合校验改为**包含请求顺序**：期望与实际都按原始顺序记录行（`_request_order_rows`），判定用 `_pair_checkpoints_after_write(items, request_body)`（请求 body 的 `symbols` 即期望顺序）。评审者的 generic-order 反例（仅把 clone-a 写后查询 m09 的真实返回两项对调）现在会同时打掉 m09 断言、克隆比较与参照比较。

### R2-b · 身份三事实成为必达闸门

三个必达观察（`run_java_baseline.REQUIRED_IDENTITY_FACTS`）：clone-a `same_value_pair_within_clone`；clone-b `cross_clone_value_differs` 与 `different_values_within_clone`。任一未出现（`observed` 非 true，包括达到重试上限仍未出现，或记录整体缺失）→ `missing_identity_facts` 写出**克隆名与具体缺项**（例如 `clone-a: required identity observation missing: same_value_pair_within_clone (attempts=40)`），退出码 1，`latest.json` 与 `reference.json` 不被推进/改写。事实出现时，既有的「实际签发值、按（克隆, 步骤）查回、脱敏覆盖」断言继续成立；判定逻辑对故障注入保持不可知（只读记录）。

### R2-c · a38 诊断补齐

`scenario_auth.a38_check` 的期望与实际现在**逐条携带参与判定的每个条件**：头部、claims 键集合、生命周期（exp−iat=900）、`sub` 归属（别名）、**邮件归属**（期望=测试邮箱常量 `EMAIL_A`，实际=claims 里的 email；两侧均为测试邮箱常量，不含密钥）、**角色**、**签发时钟**（iat 在 `A38_CLOCK_TOLERANCE_SECONDS=120` 秒容差内）。正常样本期望==实际且通过；三个单错输入（`role="other"`、`email="other@example.invalid"`、iat/exp 整体前移 200 秒）各自显示期望!=实际，且 `a38_diff_keys` 能指出不一致的键（`role_is` / `email_is` / `iat_within_clock_tolerance`）。

### R3 · 最终通知（完整真实 LISTEN 结果）

每个克隆：场景与身份探针结束、Java 实例停止并确认退出后，用新增的 `baseline_common.finalize_listener(listener, quiet_seconds=2.0, max_wait=15.0)` 等到监听线程静默后停掉线程，取**完整的真实 LISTEN 结果**（非 JSON 载荷如 `LISTENER_ERROR` 原样保留）。期望恰好 2 条 `candle_updated`，顺序为 m02 写入产生的（`BINANCE:SPOT:BTCUSDT`、`5m`、本次运行对齐开盘时间 `<open:main>`）与 m12 写入产生的（`BINANCE:SWAP:BTC-USDT`、`5m`、同一时间）；载荷按 JSON 对象比较，仅时间经既有别名归一。判定（`final_notification_problems`，纯函数、对故障不可知）给出可定位差异：克隆、期望数、实际数、第几条、期望与实际载荷；`LISTENER_ERROR` 判失败；另核各步 `notifications_delta` 之和等于最终事件数。清理函数随后再次 `stop_listener()`（对已停线程安全）并落盘，`notifications-<clone>.jsonl` 内容即完整结果。记录进入 `results.json` 的 `final_notifications` 与参照条目（每克隆一条 `final-notifications` 条目）。

### 故障注入扩展（仅作用于记录，判定不可知）

在既有四类（`drop-steps` / `drop-assertions` / `mutate-notification` / `add-step`）基础上新增：

- `drop-notification=<clone|both>`：删掉该克隆记录的最后一条最终通知（delta 记录不动，delta 总和与最终事件数的一致性随之破裂，判定如实报告）；
- `add-notification=<clone|both>`：追加一条形状真实但计划外的事件；
- `mutate-notification-payload=<clone|both>`：数量不变，改第 1 条事件的载荷（`interval` 改为 `1m`）；
- `drop-identity-fact=<clone>:<fact>`：把某个身份必达事实标记为未观察（`observed=false, attempts=40`，模拟重试上限耗尽）。

`parse_fault` 保持三元组返回；`apply_fault` 对新类别按记录操作。

## 受控参照迁移（020 参照 vs 019 参照的合法差异）

020 的 `reference.json`（schema `pir20-java-baseline-reference/1`）由一次通过全部内部闸门的运行用 `--establish-reference` 建立（保留建立参照的运行目录）。相对 019 参照的**合法差异及来源**：

1. 声明清单变化：`declared_required_steps` 中 crypto checkpoints 映射新增 `m33`、`m34`（本轮换序步骤）。
2. 新步骤条目：每个克隆各 2 条新步骤的可比条目（共 4 条）。
3. 新参照条目类别：每克隆一条 `final-notifications` 条目（完整真实 LISTEN 结果的归一载荷，共 2 条）；每条条目带 `kind`（`step` / `final-notifications`）。
4. schema 字符串升级为 `pir20-…`（results/assertions/compare/samples/reference/latest/sanitize-report）。
5. 步骤内容层面无合法差异：m01/m09 等 crypto 步骤的 `items` 原始顺序（BTC、ETH）与 019 排序后的顺序恰好一致，其余步骤记录方式不变。
6. 制品身份不变（同一 jar、同一 classes digest）。

错误输入的辨别力由冻结值/漏断言/换序/通知/身份负例证明（见 `../checks/`），篡改后的参照副本仍会被正常观测拒绝。

## 环境条件与命令

与第 19 轮一致（JDK 25、PG16 `PIR_PG_BIN`、项目 venv、一次性集群与回环端口、互斥锁 `flock -w 3600 /tmp/pir20-services.lock`——同一时刻最多一个临时集群）。从仓库根执行：

```sh
J=pir/2026-11-24-001-java-to-python/iterations/020/evidence/java-baseline
C=pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks
PY=runtime/python/.venv/bin/python

# 1) 制品核验/重验（缓存命中即重验 28 份迁移后复用）
flock -w 3600 /tmp/pir20-services.lock $PY -B $J/build_java_artifact.py

# 2) 建立受控成功参照（只在通过全部内部闸门后写入；不一致拒绝覆盖，--force 才替换）
flock -w 3600 /tmp/pir20-services.lock $PY -B $J/run_java_baseline.py --establish-reference --label establish-reference

# 3) 正常运行（与参照比较；一致才退出 0 并推进 latest.json）
flock -w 3600 /tmp/pir20-services.lock $PY -B $J/run_java_baseline.py --label <名称>

# 4) 故障注入验证（记录层，判定不可知）
flock -w 3600 /tmp/pir20-services.lock $PY -B $J/run_java_baseline.py \
  --fault 'drop-notification=clone-a'          # 最终通知少一条
#   新增：add-notification=<clone|both>、mutate-notification-payload=<clone|both>、
#         drop-identity-fact=<clone>:<fact>
#   既有：drop-steps / drop-assertions / mutate-notification / add-step（KIND=目标@<clone|both>）

# 5) 评审者四类反例（generic-order / late-event / frozen-value / missing-assertions）
$PY -B $C/check-replay.py generic-order
$PY -B $C/check-replay.py late-event
$PY -B $C/check-replay.py frozen-value
$PY -B $C/check-replay.py missing-assertions

# 6) 身份必达事实 + a38 诊断（单元级 + 经真实入口的完整运行）
flock -w 3600 /tmp/pir20-services.lock $PY -B $C/check-auth.py

# 7) 闸门案例（14 个，含制品身份与 establish/force）与等价驱动示范
flock -w 3600 /tmp/pir20-services.lock $PY -B $C/check-replay-gates.py
flock -w 3600 /tmp/pir20-services.lock $PY -B $C/redirect-demo.py

# 8) 评审者第 18 轮六项输入对照（018 冻结 vs 020 修复版函数）
$PY -B $C/check-samples-fixed.py

# 9) 搬移验证（另一绝对路径副本、副本 venv；含缺旧 target/ 变体；
#    本轮使用已缓存且摘要核对一致的制品，真实构建路径第 19 轮已覆盖）
flock -w 3600 /tmp/pir20-services.lock $PY -B $C/relocation-check.py

# 10) 纯函数回归（不起集群、不发 HTTP）
cd runtime/python && .venv/bin/python -B -m pytest -q -p no:cacheprovider \
  tests/test_pir20_java_baseline_functions.py tests/compat tests/test_pir19_java_baseline_functions.py
```

## 参照与指针语义、退出码、残留进程口径、归一化规则、产物

与第 19 轮一致（见 `../../019/evidence/java-baseline/README.md`），差异仅为本 README「与第 19 轮的差异」一节所述：

- 退出码 `0` 额外要求：身份三事实全部出现；每克隆最终通知恰为期望的 2 条且载荷逐条相等；`notifications_delta` 总和与最终事件数一致。
- `runs/run-*/` 的 `results.json`（schema `pir20-java-baseline-results/1`）新增 `identity_gate`（必需事实与缺失原因）、`final_notifications`（每克隆期望/实际计数、delta 总和、归一载荷、逐条问题）与 `backends`。
- **`backends` 键（结果契约）**：顶层 `"backends": {"clone-a": {"kind": "java"}, "clone-b": {"kind": "java"}}`（由 `backends_declaration()` 生成）。证据索引的通用指针门槛按 `backends` 解析每次运行的后端种类，不再依赖「缺省视为 java」的回退。除新增该键外 results.json 其余内容不变。
- 产物保留策略同 019：送验时保留建立参照的运行目录及其后的正常运行目录。
- 脱敏复扫通道 `PIR19_SECRETS_DUMP`（路径必须在 evidence 树之外；复扫零命中后**必须删除 dump**——敏感值导出不属于证据）与 `rescan_secrets.py` 保持不变；两个正式运行目录（`run-20261127T090926Z-677a55`、`run-20261127T091040Z-1517b6`）的复扫零命中记录见 `../checks/replay-secrets-rescan-output.txt`。

## 冻结值负例对错误输入的辨别力（参照迁移后的证明）

参照从 019 迁移到 020 后，错误输入的辨别力由以下实测证明（输出存 `../checks/`）：

- `check-replay.py frozen-value`：把参照副本的 m01 `missingBarsIn72h` 864→863 后正常回放被拒（退出 1，`ref_matches=false`，原因定位 `step m01 on clone-a/clone-b differs vs reference`，指针与参照文件未被改动）。
- `redirect-demo.py`：同一篡改参照反例经 `redirect()` 等价驱动复现，退出 1、指针不写、参照文件字节不变。
- `check-replay-gates.py` 的 `reference-changed`、`establish-refuse-without-force`、`establish-force-replaces` 三案例同样在 pir20 参照（含 final-notifications 条目）上逐一符合预期（14 案例 `failures=0`）。

## 服务互斥锁与禁止清场（第 20 轮环境约定）

- **服务互斥锁**：任何会启动一次性 PG 集群、Java 或其他服务的脚本，必须**自身先持有** `/tmp/pir20-services.lock`（`fcntl.flock` 阻塞加锁），不得只依赖调用方在命令行外套 `flock`。同一台机器上并行的验收驱动与行情回放任务也在使用同一把锁；全局性检查（如「当前无残留 java 进程」「无 `pir11_work_*` 残留」这类对整机的断言）只在锁内评估，否则会把并行任务的正常活动误判为泄漏。
- **禁止清场**：绝不停止、删除或「清理」不是本条命令自己启动的集群、`/tmp/pir11_work_*` 工作目录或 java/uvicorn/postgres 进程。发现环境不干净（疑似泄漏或残留）时停下并报告，由所有者处理；驱动自身的清理只覆盖本次运行获取的资源（第 9 轮 harness 的 `cleanup` 语义保持不变）。
