# 行情主图任务交接 · 从第 2 轮审查接手

## 下一项工作

在仓库根打开 `docs/superpowers/plans/2026-11-28-indicator-strategy-chart.md`。从第 1 节的四个复现开始，修复并验收后继续同一计划的全部功能，直至 AC-01–AC-12 完成。由同一个接手 agent 自主实施、验证、更新进度和继续。原 PIR 目录是历史资料，后续工作以本计划为准。

## 恢复与检查

代码仓库为 `https://gitee.com/tp_6/trade-pulse.git`，分支 `features/261127_indicator-strategy-optimization`。在有仓库权限的目标机克隆此分支，或在已有克隆中获取它。项目内含完整 skill `.agents/skills/handoff/SKILL.md`。使用 Python 3.10+；下例以 python3 为例，Windows 可用 py -3。

```sh
git clone --branch features/261127_indicator-strategy-optimization https://gitee.com/tp_6/trade-pulse.git
cd trade-pulse
python3 .agents/skills/handoff/scripts/task_handoff.py inspect docs/handoff/indicator-strategy-chart/task-handoff.zip
```

先检查 inspect 返回 valid，核对 manifest 的 repository.head 是当前 HEAD 或其祖先（用 `git merge-base --is-ancestor <manifest提交> HEAD`）。包采用 light 模式，复用该分支的完整源码、证据和 Git 历史。包内 handoff.md、独立计划、评审报告及 skill 副本供离线阅读；只收到 ZIP 时也可从已授权分支取得运行代码。克隆到本机后直接在 Git 工作区实施。用户的目标、项目规则及当前权限在接收端继续适用。

## 目标与范围

用户要求行情主图显示可验证的用户指标和只发信号策略，兼容既有 CRUD、交易订阅及 v1 指标。G0–G5 必达，包括超级趋势收盘、Pine 自动导入、历史与对象恢复、SMC 单/多周期、盘中修订、性能、分发依据与灰度回退。G6 通用 SMC 转译保留为可选。最新指令要求从这里结束 PIR 派工，改用一份普通工程计划执行到底。

## 核验状态和失效尝试

第 2 轮 CHANGES_REQUESTED，2/5 项完整通过，批次 0/12，执行者 66/100。证据脱敏和收盘增量两个修复已获独立验收。原 33 处令牌已从三份在包原件移除；8 份浏览器 JSON 的 150 条连接记录复核通过。移动及重连后，合批窗口与预热状态的独立复验也通过。

以下是新计划的第一组退出条件。

1. 在实际成功的 HTTP 指标计算入口隔离用户计算，验证环境、超时和终止。本地 worker 已过滤合成标志，通用服务仍用自身的线程执行。上一测试的 HTTP 桩只校验请求字段。
2. 对严格超过 1.2% 的多空止盈边界做三点回放。当前等于阈值时会提前平仓；上一轮纠正的历史极值和 ATR 预热应继续通过。
3. 保留相邻有效点的显式段号，验证价格线与填充不跨段。已有受控空值样本和真实滚轮样本可复用。
4. 修复填充更新的缓存判断，两个边界向内收窄且总和不变时也要重绘，更新画面应与同终态新挂载一致。

接着完成真实组件渲染预算、转译语义与语料、旧功能与私有产物、整稿导入、分页/修订恢复、SMC 默认及多周期视图、盘中真实录制、负载回退及授权证据。每项的依赖、输入、对照、阈值和退出条件均在完整计划中。

## 成果、环境和验证

- 原始基线 ae7ce49，原定稿 7e36ee3，两轮实施送审前的 HEAD 85dbcab。66 个源码/测试/API 文件按送审摘要核对。导出的 Git 基准见 manifest.repository.head。已提交的原稿、手工策略、实现与两轮证据在同一任务分支。证据内的旧绝对路径和工作区 SHA 表示当时机器的字节，迁移后以 Git blob、相对路径和复跑结果核对。
- 代码集中在 `apps/web/src/features/markets`、`runtime/python/tradepulse_runtime`、`tradepulse-bootstrap/src/main/java/com/tradepulse`；测试在各模块 tests 或 src/test；原稿在 `docs/references`。独立评审在 `pir/2026-11-27-001-indicator-strategy-chart/iterations/002/review-report.md`，修正的行情基准在 `pir/2026-11-27-001-indicator-strategy-chart/evidence/iter-002/e3/`，真实浏览器观察在其同级 e4/acceptance-run/。
- 目标环境需 JDK 25、Maven、Python 3.11+（项目运行时复验为 3.12）、Node 22、npm、Chrome 与 Docker 测试库或本机隔离 PostgreSQL 16。项目依赖按仓库声明安装。使用独立本地库，测试凭据、现场数据库、虚拟环境、node_modules、构建缓存、登录态及进程由目标端自行准备。
- 独立复跑包括 181 个 Python 测试、55 个 Web/脱敏测试、真实组件 Chrome 反例、78 个 Java 测试、4 份 Java→Web 夹具及 Web 构建。参考本轮评审报告区分独立验证、B 的完整端到端记录和已有 lint 失败。外部 TradingView 对照、合格盘中实录及两份原稿的可分发授权仍有待补。先完成不依赖这些输入的实现，无法验证的产品声明保留证据边界。
- 来源覆盖为 partial。导出来自当前会话、工作区、历史方案与可复验报告。其他聊天、系统临时文件和私人配置不在交接范围。

**给接手 agent 的指令**　使用项目自带的 handoff 检查交接包，读取本手记和完整计划，先复验四个未通过的行为，再自主完成其余功能和验收，持续到计划完成或遇到具体外部阻塞。
