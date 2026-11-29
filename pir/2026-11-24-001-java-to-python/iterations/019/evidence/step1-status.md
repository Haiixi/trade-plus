# 步骤 1（冻结基线）现状 · 第 19 轮实施者 B 盘点（勘误版）

日期：2026-11-27。范围：批次 `pir/2026-11-24-001-java-to-python/`，原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。本文件更正第 18 轮 `iterations/018/evidence/step1-status.md` 中的历史盘点错误（第 18 轮评审历史盘点勘误 P2），并按第 19 轮修正后的证据归属规则重述现状。本文只陈述本轮实施者**实际打开并核实过**的材料；未打开的文件不在此断言。第 18 轮送审版本已冻结、不作修改。

## 0. 相对第 18 轮文档的勘误摘要

1. **第 15 轮运行归属（018 版 §1.4 全部更正）**：带 `checkpoints-parity.txt` 且通过的运行是 `run-20261126T142416Z-e20094`（ALL PARITY CHECKS PASSED，文件内 0 处 FAIL）与 `run-20261126T144359Z-02652c`（ALL PARITY CHECKS PASSED，0 处 FAIL）；`run-20261126T142047Z-dd9383` 才是**修复前失败运行**（`FAILED checks: 5`）。018 版把 `144359Z-02652c` 记为“FAILED，修复前 5 项差异”，与文件内容相反。
2. **两份 SUCCESS summary 的归属**：`run-20261126T142539Z-ec7ef4` 与 `run-20261126T144533Z-769f12` 的 `summary.txt` 首行为 `SUCCESS elapsed=30.6s/30.2s`，但目录里**没有 checkpoints-parity 文件**——它们是第 9 轮 ingest 套件的重跑，不能为检查点对照计数。018 版把它们当作本轮（第 15 轮检查点）成功运行。
3. **注入失败演练**：`run-20261126T142618Z-38cf7b` 与 `run-20261126T144606Z-de55e0` 的 summary 以 `FAILED RuntimeError: intentional failure before sandbox role creation` 结束，是清理演练，不是行为证据。同类演练也存在于第 10–14 轮的成对重跑中（每轮一次 SUCCESS + 一次注入失败），登记库第 19 轮已把它们拆分为独立 `ev-0XX-lifecycle-drill` 条目。
4. **第 17 轮口径**：`iterations/017/evidence/` 下 7 个 `run-20261126T2*` 目录中，**6 个**带 parity 文件的运行（`204344Z-c056dc`、`204941Z-f345d3`、`205234Z-5d4f54`、`205322Z-cb100a`、`210024Z-b950fa`、`210100Z-a3cbe4`）全部以 `ALL PARITY CHECKS PASSED` 结束（逐个打开核实，0 处 FAIL）；`205402Z-425016` 无 parity 文件，是第 9 轮套件重跑。登记库 `ev-017-rerun-checkpoints-suite` 的 record 已扩为全部 6 份 parity 文件。
5. **修复前失败记录的登记位置**：`142047Z-dd9383`（第 15 轮）与 `before.json/before.txt`（第 17 轮 `reviewer-before-rc=1`）、`probe-runs-summary.txt` 内修复前 `exit=1` 段（第 16 轮）分别登记为 `ev-015-checkpoints-before-fix`、`ev-017-probe-before-fix`、`ev-016-probe-before-fix`（review-note，只作修复前对照，不得充当实测依据）。
6. **第 6 轮分类双端人工对照**：`iterations/006/evidence/review-category-pg16.txt`（本轮打开核实：Java 真实 JAR 与 Python TestClient 在克隆库上对分类路由逐请求对照，含 409/404/415 边界与自选 text/plain 415）已登记为 `ev-006-category-dual-note`（review-note，一次性手工操作、不可复跑）。它属于**历史局部观测**，不计入下文的「双端 2/100」口径。
7. **口径声明**：`dual_verified 2/100` 只统计**已登记、可重复执行且 record_status=PASS 的 replay-dual 完整对照**（通用 Crypto 的 `POST /internal/v1/marketdata/crypto/candles` 与 `POST /internal/v1/marketdata/crypto/checkpoints`）；其余历史双端观测（第 4/5/6 轮评审记录、第 6 轮分类对照）单列，不进入该分母。

## 1. 存量核对（逐项打开核实）

### 1.1 第 15 轮（通用 Crypto checkpoints 双端 parity）

- `015/evidence/run_checkpoints_suite.py`：可复跑（importlib 复用 009 套件基建；登记库 `ev-015-checkpoints-suite` 的 result_read 为 `require_all=["ALL PARITY CHECKS PASSED"], forbid_any=["FAILED checks"]`，两个 record 文件均实测通过）。
- 7 个 `run-20261126T14*` 目录逐一核实（见第 0 节）：2 个通过、1 个修复前失败、2 个套件重跑 SUCCESS、2 个注入失败演练。
- 覆盖：checkpoints 6 字段顺序、`missingBarsIn72h=864→863`、`lagSeconds=-1/界限`、19 个校验用例、错签/过期/跨路由 nonce 401、原始时间戳头探针、BINANCE/OKX SPOT/SWAP instrumentId 对照、查询零写入。

### 1.2 第 16/17 轮（重复字段绑定修复的探针与独立评审）

- `016/evidence/probe-acceptance-utc.txt`、`probe-acceptance-newyork.txt`：尾部均为 `matrix parity=True mismatches=[]` + `probe-*-rc=0`（实测打开）。`probe-runs-summary.txt` 含修复前 `parity=False`、`exit=1` 段——已拆分为 `ev-016-probe-before-fix`，replay 条目的判定文件仅为两份 acceptance 记录。
- `016/evidence/review-endpoints-before.txt` 与 `review-endpoints-after.txt`：均以 `ALL PARITY CHECKS PASSED` + `exit=0` 结束（此处 before/after 是评审者两次运行的标签，两次均通过）。
- `017/evidence/before.txt` 尾行 `reviewer-before-rc=1`（修复前失败）、`after.txt` 尾行 `reviewer-after-rc=0`、`probe-acceptance-*.txt` 均 `matrix parity=True mismatches=[]` + `rc=0`（实测打开）。登记库已按“判定文件 vs 修复前对照”拆分。
- 第 17 轮 6 个带 parity 文件的运行全部通过（见第 0 节第 4 条）。

### 1.3 第 8/9 轮及各轮复跑（通用 Crypto candles 双端）

- `008/evidence/java-python-ingest-compare.txt`：含 `comparison: MATCH`，全文 0 处 `MISMATCH`（实测打开）。
- 第 9–14、17 轮各 replay 条目的 record 现只保留 SUCCESS 运行（`summary.txt` 首行 `SUCCESS elapsed=…`、全文 0 处 `FAILED`，逐个打开核实）；各轮的注入失败演练拆分为 `ev-010-lifecycle-drill` … `ev-014-lifecycle-drill`（test-run，covers 仅 `protocol:suite-lifecycle`）。

### 1.4 第 5/6 轮（历史账号、策略、订阅、PAPER 订单与分类对照）

- `005/review-report.md` 与 `005/evidence/review-local-pg16.txt`（本轮打开）：评审者在一次性 PG16 上注册临时账号、分页绑定样本（全角/十六进制/越界）、自选写入、Python 复用 Java JWT 查 `/me`、双向 refresh 轮换与改密后旧凭据 401；报告正文叙述 V22→V28 迁移后账号/策略/订阅/PAPER 订单字段（public_id、幂等键、数量 2.125、价格 3.75）不变。**限制**：V22 种子注入与逐字段核对只在评审文本叙述，`005/evidence/` 下没有种子 SQL 或核对输出的存留，无独立复跑入口。
- `006/evidence/review-category-pg16.txt`（本轮打开）：分类路由双端对照记录，Java 真实 HTTP（201/409/200/404/204/415/400）+ Python TestClient 重放同请求，末段 `Successfully applied 28 migrations`。**限制**：一次性评审操作，无脚本，不可复跑（`ev-006-category-dual-note`）。
- 两者均不计入双端 2/100 口径（见第 0 节第 7 条）。

### 1.5 制品可追溯性（第 19 轮回放侧已重新构建并比对，记录在 `019/evidence/java-baseline/java-artifact.json`）

- `018/evidence/java-baseline/java-artifact.json`（第 18 轮记录，本轮打开核对）：离线构建制品 `jar_sha256=301dfece…31243e`、`source_tree_digest=7c09c149…91ab0`、`classes_digest=a01661ae…f8efb9`、28 份 SQL 与仓库一致。
- `019/evidence/java-baseline/java-artifact.json`（本轮打开核对，构建于真实工作区、从 `git archive` 基线导出）：新制品 `jar_sha256=be57b060…b017`（与第 18 轮不同，系构建时间戳所致）、`classes_digest=a01661ae…f8efb9` 且 `classes_digest_matches_round18=true`、`source_tree_digest=7c09c149…91ab0` 与预期相等、`built_from_git_archive=true`、28 份迁移与仓库一致（`migrations_match_repo=true`）。
- 旧制品 `tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar` **在仓库根实测仍存在**（本轮在仓库根执行 `ls -la` 与 `sha256sum`：65467236 字节、mtime `2026-10-16 14:16 +0800`、SHA-256 `7128551b…7fa4e0`，与 018/019 两份记录一致；019 记录中 `legacy_target_jar.status="compared"`、`classes_equal=true`）。前稿误记“当前工作区已无该文件”，原因是在批次子目录里用了仓库相对路径执行 `ls`，把不存在的子目录路径当成了工作区事实，已更正。
- 接收方缺旧 target 制品的受支持路径：由验收方在第 19 轮搬移副本中实测（构建退出 0、`legacy_target_jar.status="absent"`、限制被单列）；本轮实施者未重复该实验，仅引用该结论。
- 含义：第 19 轮基线制品、第 18 轮基线制品与历轮旧 target 制品三者**类级等价**（`classes_digest` 相同），历轮 Java 行为观测对当前基线仍然有效。

## 2. 第 19 轮索引重判结果（与修正后索引一致）

修正后规则（`iterations/019/evidence/index/README.md` 详述）：java_tests 按实际请求归属（direct=方法体内发出同动词同完整路由请求；indirect=有名有据的同类辅助方法），兄弟路由互相隔离；每条 replay 证据声明结果读取方式并计算 record_status，只有 PASS 才能支撑 measured/dual_verified；响应 DTO 与 record 组件机械提取核对。

- 起点（`--as-of 18`，忽略第 19 轮证据，按修正规则重判截至第 18 轮的证据）：**measured 2 / partial 88 / pending 10**，Python 已注册 31/100，`dual_verified` 2。与第 18 轮起点（2/93/5）逐行对比：**7 行 partial→pending**（误引测试被纠正：`POST /api/v1/agent/sessions/{publicId}/messages`、`GET /api/v1/backtests/{publicId}`、`GET /api/v1/custom-indicators`、`GET /api/v1/exchange/connections/{publicId}`、`DELETE /api/v1/marketdata/categories/{categoryId}/instruments/{instrumentId}`、`GET /api/v1/marketdata/instruments/{instrumentId}`、`GET /api/v1/paper/orders`）；**2 行 pending→partial**（`POST /api/v1/auth/change-password` 与 `GET /internal/v1/marketdata/binance-futures/checkpoints`：第 18 轮基线在 as-of 18 内按降级后的 test-run 类别提供部分证据，而 018 起点因 as-of 17 排除该证据记 pending）；其余 91 行状态不变。
- 末态（默认模式；并行子任务已发布 `iterations/019/evidence/java-baseline/latest.json`，exit_code==0 且 11 个映射逐门槛 PASS）：**measured 11 / partial 79 / pending 10**，Python 已注册 31/100，`dual_verified` 2。升级的 9 行 = 认证 7（含无测试的 change-password，行为证据来自基线回放）+ 旧 Binance Futures 采集 2；通用 Crypto 两行原已 measured（依据升级为 replay-dual PASS + 基线门槛双支撑）。与第 18 轮末态（measured 11 / partial 86 / pending 3）的差异：measured 集合相同，但支撑证据与判定路径全部换为修正后规则；partial 86→79、pending 3→10 反映测试归属纠正后 7 行从 partial 降为 pending（018 末态的 3 行 pending——equity/stats/signals——保持不变，其余 7 行见下方 pending 清单）。
- 降级为 pending 的 10 行：`GET /api/v1/backtests/{publicId}`、`GET /api/v1/backtests/{publicId}/equity`、`POST /api/v1/agent/sessions/{publicId}/messages`、`GET /api/v1/custom-indicators`、`GET /api/v1/exchange/connections/{publicId}`、`DELETE /api/v1/marketdata/categories/{categoryId}/instruments/{instrumentId}`、`GET /api/v1/marketdata/instruments/{instrumentId}`、`GET /api/v1/paper/accounts/{publicId}/stats`、`GET /api/v1/paper/orders`、`GET /api/v1/strategy-books/{publicId}/signals`。前 7 行是第 18 轮误引了实际请求兄弟路由（或经 chat 路由间接写入）的测试；后 3 行在第 18 轮即为无测试（equity/stats/signals）。
- `GET /api/v1/agent/tools` 的响应顶层字段纠正为 `items`（`ToolListResponse.java:5` 为 `record ToolListResponse(List<ToolDescriptor> items)`，`AgentApiTest` 断言 `$.items`）。
- 全量回归基线不变：批次根 `evidence/api-contract-inventory.json` 的 SHA-256 仍为 `09c6c5db3f633b06f1363ef9813e0b3877c867dda8fe5fd2a9dfca8d952f89e4`（构建器每次加载断言）。

## 3. 步骤 1 仍需要的固定样本（未变化的部分，沿用 018 盘点并逐条核实来源）

已可重放（固定输入，动态凭据每次运行随机）：

| 样本 | 现状 | 证据 |
| --- | --- | --- |
| 两个用户 + 历史会话（注册/登录/轮换/单注销/全端注销/改密） | Java 单端已可重放（第 18 轮基线运行真实发生；但其第 18 轮判定工具不可信，第 19 轮并行子任务重写判定后以 `019/evidence/java-baseline/latest.json` 指针为准） | `iterations/018/evidence/java-baseline/`（已降级）、`iterations/019/evidence/java-baseline/`（待指针） |
| K 线（通用 Crypto 采集、检查点、幂等、拒绝、回滚、历史口径） | 双端可重放且判定可信 | 008/009–017 各 replay 条目（record_status=PASS） |
| `candle_updated` 事件（成功写入、拒绝与查询 0 条） | 已可重放（独立 LISTEN 连接） | 009/017 套件运行目录 notifications 文件 |
| 重复字段/键大小写 | 已可重放 | 015/016/017 探针与 parity 记录 |

尚缺的固定样本（与 018 版一致，本轮未新增）：密文经业务入口的固定密文读写样本、`backtest_job_created` 回测样本、`strategy_changed`/订阅执行配置/Book 融合决议、`order_created`/`clientOrderId` 幂等与成交持仓、LLM 替身与会话/工具调用、WS/SSE/MCP 真实协议帧、内置指标计算舍入与任务互斥。005 的 V22 种子叙述仍无独立复跑入口。

## 4. 分母与四个独立口径

分母：**100 个唯一 HTTP 方法映射**（`evidence/api-contract-inventory.json`，SHA-256 `09c6c5db…f89e4`；96 公共 + 4 内部，19 个控制器）。

- Python 已注册 **31/100**（第 17/18 轮评审记录的 OpenAPI 与契约清单测试吻合；第 19 轮校验器每次独立重算）。
- 其中做过**双端行为对照的完整映射 2/100**：通用 Crypto 的 `POST /candles` 与 `POST /checkpoints`（依据为 record_status=PASS 的 008/009–017 双端 replay 记录；口径见第 0 节第 7 条）。
- **Java 单端可回放 11/100**：认证 7 + 采集 4 已由第 19 轮基线计入末态 measured（指针 `019/evidence/java-baseline/latest.json` 存在、exit_code==0、11 映射逐门槛 PASS）；第 18 轮基线的判定工具已证明不可信（F2/F3），不再作为实测依据。
- **整项发版验收 0/7**（AC-1…AC-7，第 17/18 轮评审一致记录，本轮无新增整项交付）。
- 旧 Binance Futures GET 的 Python 实现仍是步骤 1 验收后的首项候选；Actuator health/info、WS、SSE、MCP 与四类事件通道不在 100 分母内（单列于索引 protocols 节）。
