Prompt status: READY

# 第 17 轮缺陷修复 · 通用 Crypto 检查点重复字段绑定

你是任务 `2026-11-24-001-java-to-python` 第 17 轮实施者 B。以当前 TradePulse 仓库为任务根，批次为 `pir/2026-11-24-001-java-to-python/`，规划来源为 PIR。来源为第 16 轮 `iterations/016/review-report.md` 的 CHANGES_REQUESTED。批次目标是让 Python 接管 8080 并保持客户端、存储、worker 和 Java 回切兼容。本轮交付修复 `POST /internal/v1/marketdata/crypto/checkpoints` 的一项可见输入差异。

## 接手

编辑前阅读当前适用的项目规则（包括 .cursor/rules/superpowers-docs.mdc、docs/superpowers/README.md）、批次 state.yaml、plan.md、implementation-prompt.md、第 16 轮派工、实施报告、评审及原始观测。核对任务 ID、批次、iteration=17、来源结论及活动指针 `artifacts.repair_prompt: iterations/017/repair-prompt.md`，比对来件内容和 READY 首行。从 ITERATING / CHANGES_REQUESTED 接手。过时或其他轮次的来件、规划阶段、送审、评审或已批准时只读返回实际状态。若同轮已在 IMPLEMENTING / IMPLEMENTING，核对检查点的版本、摘要、归属及 next_action 后继续。已有 BLOCKED 仅在确属 B 的恢复动作且解除条件已实测时接续。活动派工或基线确有无法解释的冲突时保留轮次、阶段和指针并记录 BLOCKED 与解除条件。开工核对通过后再置 IMPLEMENTING / IMPLEMENTING。

原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`；第 16 轮送审分支 `codex/java-to-python-migration` 的 HEAD 为 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 4–16 轮有未提交的累积修改，归属和文件列表见 state.yaml。与本轮直接相关的文件在独立复验时具有以下 SHA-256。

| 相对任务根路径 | SHA-256 |
| --- | --- |
| `runtime/python/tradepulse_runtime/public_api/router_ingest.py` | `c8283f180f82c5dd396f5ba281b130729d1ac0e229bf9fa52b757d4a04cf97e5` |
| `runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py` | `8d512cad47cd307049694fe2ce8d7589ab2facb764d0cbd285e424f8242bc1fd` |
| `runtime/python/tradepulse_runtime/public_api/store.py` | `26cedd3c89f48115adf0f191564996504362a5d811d8f87c52966ca1cfa53cf7` |
| `runtime/python/tests/test_public_api_checkpoints.py` | `369f096c37c0e8a9424b116f0cab46995cff8f58d8590ef5dd803c4ee607ccd2` |
| `runtime/python/tests/test_public_api_ingest.py` | `541932c557d62ac9eb2ef04e5333e4d5de768eb289898b571c89ded3be39c4df` |
| `runtime/python/tests/compat/backlog.json` | `35bdcab09c216e57d9c1fc883de75988404cf73a9b58b799f8d9469e4aee9db9` |
| `runtime/python/tests/compat/test_contract_coverage.py` | `f5f966a764be98e2bba0780ba6e685bd10a09690f76cf67bb9cbad07e0d3860a` |
| `pir/2026-11-24-001-java-to-python/iterations/016/evidence/reviewer-checkpoints.py` | `0d5e6d2c813b763e080fbfd287962b85dce509e80f86a8005c97b1dcb8313da2` |
| `pir/2026-11-24-001-java-to-python/iterations/016/evidence/probe-checkpoints-r16.py` | `7c4ad0a563722197d122fdd2010ff24cdac3a2dc38e73517da1ee8604513be15` |

## 范围、参照与原因

实现范围为 `runtime/python/tradepulse_runtime/public_api/router_ingest.py` 的检查点输入解析与绑定、`runtime/python/tests/` 的相关测试，以及本轮 evidence、报告与状态字段。保留 /candles 与其他 API 的既有行为。Java 控制器和 DTO、SQL、现有客户端、worker、8091、Web 和历史任务包作为只读参照。保护 .zcode/ 和 runtime/python/tradepulse_runtime/quant/ 已有工作。验证使用回环服务、隔离库及临时身份，遵守原批次关于敏感配置、提交和推送的约束。

Java 在 `tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ingest/CryptoIngestController.java` 的 checkpoints 方法中先绑定 CryptoCheckpointRequest，再调用业务服务。Python 的 `_parse_checkpoint_payload` 先把 JSON 对象读成字典，已知字段较早出现的错误类型被后来的字段覆盖。对同一已签名正文，Java 返回 400，Python 返回 200。需保留顶层字段出现的先后信息，按对应类型验证每次出现的 venue、productType、symbols，只在全部能绑定后进入业务校验。多个值均能绑定时，沿用 Java 的最终值和既有的数字文本、空值及 trim 行为。

## 本轮必达项

从仓库根复用下列入口。历史脚本使用本机的 PG16、Java 25、基线 jar 和项目 Python 虚拟环境。跨机时以相同版本和行为搭建等效入口。修复前后分别写入第 17 轮 evidence 下的新文件。脚本对两端差异返回 1，还需核对 JSON 内的真实状态、错误体和业务值。

```sh
b=pir/2026-11-24-001-java-to-python
mkdir -p "$b/iterations/017/evidence"
runtime/python/.venv/bin/python -B "$b/iterations/016/evidence/reviewer-checkpoints.py" "$b/iterations/017/evidence/before.json"
# 修复完成后
runtime/python/.venv/bin/python -B "$b/iterations/016/evidence/reviewer-checkpoints.py" "$b/iterations/017/evidence/after.json"
```

| 对应批次标准 | 输入、步骤和预期 |
| --- | --- |
| AC-1/4 重复已知字段绑定 | 使用原始 JSON（普通字典会丢失重复字段）提交第 16 轮证据中的 6 份正文。`venue` 先为对象后为合法字符串、`symbols` 先为字符串后为合法数组，这两例修复后两端均为 400、VALIDATION_ERROR、Invalid crypto marketdata JSON。合法后跟错误类型也返回同一 400。普通成功及两例合法重复按最终值返回 BTCUSDT。补充 productType 以及 symbols 元素不可绑定的同类用例，确认 DTO 绑定错误先于业务枚举或符号校验，按实际 Java 响应验收。修复前后留存脱敏的请求与响应。 |
| AC-1/3/4 客户端、时间与只读回归 | 复跑同一双端脚本，总计 81 条基础检查通过，6 个新增对照零差异。现有采集客户端分别空查、写已收盘行情、再查，六字段和请求顺序保留。冻结 06:40Z 查询 06:25Z 的行情，UTC 和纽约均为 600 秒，未来值为 0；真实请求的延迟落在各自时钟界内。只读检查的两次 SQL 采样需分别在请求前、请求后，行数不变、独立监听的查询通知为 0。定向运行第 16 轮的 tests/test_public_api_checkpoints.py、tests/test_public_api_ingest.py、tests/test_pir11_suite_cleanup.py、tests/compat 及新增测试。保留 NBSP、数字词法、重复品种、100/101 品种、原有签名和 /candles 正常流程。兼容清单仍应为 31/100 已注册、69 待办。 |

原方案的其余 HTTP 映射、历史数据互通、其余数据库事件、行情重算、交易和计算、实时协议、接管与回切继续由批次跟踪。

## 报告与送审

记录测试命令、输入、期望与实测、退出码、文件归属及摘要，明确未运行或跳过的检查及原因。仅持久保存必要的脱敏证据。能在同轮修复的失败继续处理。PARTIAL 或已有修改的 BLOCKED 检查点、最终送审均在 `iterations/017/implementation-report.md` 记录当前版本、本轮相关未提交文件路径及 SHA-256 或 DELETED，更新 workspace.current_revision、workspace.current_dirty_files 和报告指针。仅当剩余工作依赖已证实的外部条件且无等效途径时记 IMPLEMENTING / BLOCKED，并填写解除条件。

B 和实施子代理的验证均为自验。全部必达项有 PASS 证据后保存 COMPLETED 报告，置 READY_FOR_REVIEW / IMPLEMENTING，next_action 指向独立的 A。B 负责本轮实施进度、工作区检查点和实施报告；A 负责评审结论、历史归档及派工。

```markdown
# 实施报告

## 状态
COMPLETED | PARTIAL | BLOCKED

## 摘要

## 工作区与基线
- 任务 ID 和相对批次路径：
- 本地任务根目录：
- 提示词基线版本：
- 当前版本：
- 已有未提交文件：
- 本任务负责的修改文件：
- 生成的 PIR 文档：

## 修改文件
| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `<path>` | | |

## 关键决策
-

## 本轮必达结果自验
| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| | | | PASS / FAIL / SKIPPED / ENV_BLOCKED | |

补充受影响项的复验结果和外部阻塞的恢复条件。可选检查单独标明，说明其与本轮验收标准的关系。报告与附件中的证据均应脱敏。

## 相对于提示词的偏离
- 无，或逐项描述偏离及其原因。

## 未解决问题与风险
-

## 建议评审重点
-
```
