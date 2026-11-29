# 实施报告

## 状态
COMPLETED

## 摘要

第 18 轮按 `iterations/018/repair-prompt-v2.md` 完成原方案步骤 1“冻结基线”的三项必达结果，三项均有 PASS 证据。本轮起止：Java 行为可回放的映射由 2 增至 11（新建 9 个：认证 7 个与旧 Binance Futures 2 个；补全 2 个：通用 Crypto 的两个 POST 纳入统一回放入口），只有测试源码或探针记录的由 93 降至 86，完全没有样本的由 5 降至 3。100 个映射现在每行都有处理方法与源位置、输入与身份、预期结果、适用错误与副作用（共 349 条 `文件:行号` 源码引用）、可复用的 Java 与 Python 测试及历轮证据，以及“已实测 / 部分 / 待采集”的判定依据；评审者可用一条命令校验总集、重复、悬空引用和“声称已验证却缺证据”的条目。Java 25 制品由基线提交重新构建，与历轮证据使用的旧 JAR 类级完全相同。认证 7 项与两套行情采集 4 项在两份相同种子的隔离 PG16 克隆上以真实 HTTP 回放：实施子任务的两次最终运行与 B 的一次验收复跑均为 11/11 通过、616 条断言零失败、克隆间零差异、跨运行一致、清理确认。本轮未修改任何源码，未提交、未推送；批次整项发版验收仍为 0/7。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-11-24-001-java-to-python`，`pir/2026-11-24-001-java-to-python/`，第 18 轮，活动派工 `iterations/018/repair-prompt-v2.md`（SHA-256 `6f67ebafec4d36ede2a0f4d2ebbeb85e4c790ccf68ba6d734d7c3168d383d83f`，与 `state.yaml` 的 `dispatch_revisions` 一致，首行 READY）
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`；接手时 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`，分支 `codex/java-to-python-migration`
- 当前版本：HEAD 仍为 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（本轮未提交、未推送）；Java 源码、POM 与 `tradepulse-bootstrap/src/main/resources` 在基线、HEAD、工作区三者间无差异；暂存区为空
- 已有未提交文件：第 4–17 轮累积的 23 个已跟踪文件修改与历轮未跟踪产物（清单见 `state.yaml` 的 `workspace.current_dirty_files`），本轮未改动；`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 属其他工作，未触碰
- 本任务负责的修改文件：`iterations/018/evidence/` 下的新增文件（`index/`、`java-baseline/`、`step1-status.md`）、本报告，以及 `state.yaml` 的本轮进度字段
- 生成的 PIR 文档：本报告；`iterations/018/evidence/index/`（12 个文件）；`iterations/018/evidence/java-baseline/`（9 个脚本与记录文件，另有 `runs/` 下三次运行各 12 个文件）；`iterations/018/evidence/step1-status.md`

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/build_evidence_index.py` | 第 18 轮新增（索引子任务）：索引构建器，重扫 Java 源码并与清单核对，输出起点快照与末态索引 | `7b69035f95354f472ae3134ccdfc4f6dc416c8e1b18168c475e01ffca7ccbd32` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/check_evidence_index.py` | 第 18 轮新增：只读校验器（总集、重复、悬空引用、源码引用按语句核对、声称已验证却缺证据） | `e7f7f270432d0615f4595428b3adc75bb6644d59f655de07efd783e9751ce0cc` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/annotations/mappings.json` | 第 18 轮新增：100 条人工语义标注，errors/effects 带源码引用 | `e59df9a0481efedd93e322469f442cec210a74f919e221bfe530b382c32df009` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/annotations/evidence-register.json` | 第 18 轮新增：66 条历轮证据登记 | `dfa64194488acad8a3a4eabc6abb32e0b1a77f8748b9653192af5de9ccee2c7f` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/annotations/protocols.json` | 第 18 轮新增：health/info、WS、SSE、MCP 与四类事件通道的现有证据与缺口 | `d6c5cb6893f0afecffe7550fc0781acd16d32451c567f7327f88c630599239d1` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/evidence-index.json` | 第 18 轮生成：末态索引（measured 11 / partial 86 / pending 3） | `b9742594809fff6c34864b7745cf3c289a4894301f299e79b4da4a01772adcca` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/evidence-index.start.json` | 第 18 轮生成：起点快照（measured 2 / partial 93 / pending 5） | `2b881d6f49cc464b0fe2d860c705358cd7b663e53d72997b526e24384036848f` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/evidence-index.md` | 第 18 轮生成：末态人读表格 | `ae1d1e414fb47c74207b28ad102a83ce225a996b6aefe2cb8c628edb01165b8c` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/evidence-index.start.md` | 第 18 轮生成：起点人读表格 | `25d759c306d0c71272cb79422cd37b717a3c0d8192e1482f88a39b24dd21c08b` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/contract-rescan.txt` | 第 18 轮生成：构建器运行输出 | `b549dd10504bee830086b48286233f3b5eeb96bdebcec766fdf12624786b3d7f` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/index-check.txt` | 第 18 轮生成：校验器与变异测试输出 | `a7e36a0bf09fcb8570c397cc19545fa7234d4b528272150318dab80b7cd0f18c` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/README.md` | 第 18 轮新增：索引的命令、字段与判定规则 | `a69f529ec81c37b7e2cc0d646885d8d1394f93233de3f3764d975eebce3989d8` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/build_java_artifact.py` | 第 18 轮新增（回放子任务）：从基线提交构建可追溯 JAR 并记录制品身份 | `40ab68b6fe2d4d54462eff2e91b8a269d978ae499b315cc774c89428564d19d2` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/run_java_baseline.py` | 第 18 轮新增：双克隆 Java 基线回放驱动 | `42d79f5a57e9d0de8bbd95d971ce8b656793dd9e9687bc63d9b6d708d38cd405` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/baseline_common.py` | 第 18 轮新增：回放的公共辅助（脱敏、归一化、断言、清理） | `c921dc658f6f4b01b32ea21d409111ef60720f8c374935619f9e2d4e184f92c1` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/scenario_auth.py` | 第 18 轮新增：认证 7 个映射的回放场景 | `34c6d58b92fbff66c20d96664766307ba70f98f124b24473e723d026fbaa28df` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/scenario_ingest.py` | 第 18 轮新增：行情采集 4 个映射的回放场景 | `5d42556e27141d18e44776262c9ae3f8589b08d4f4e10ef611323a23d48c7544` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/rescan_secrets.py` | 第 18 轮新增：独立脱敏复扫 | `353e8e4244de317b749de03bd7f750c82914e4cf2698c2ba4cab2184dd384a15` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/README.md` | 第 18 轮新增：回放的环境条件、命令、产物与归一化规则 | `c55aa8800003fbbde51340477f789b1ff8d1303b2d50839613da9d213e695d0e` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/java-artifact.json` | 第 18 轮生成：制品身份（源码摘要、JAR 与类摘要、与旧 JAR 的等价结论） | `adacf9f18d5e11f5787d2c86908e9e7645e93e7f16e4e8586137d113afb6f6d0` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/latest.json` | 第 18 轮生成：最近一次成功运行的指针 | `4382b991f05138b85d3fdf55b63abdcde3656eda4c976af4b3544478425e672a` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034603Z-675105/results.json` | 第 18 轮生成（final-run-1）：主结果：逐映射步骤、断言、克隆与跨运行比较、清理核验 | `8d023eb7fb2cd867d9b209d7e3bbd563e389303099fee7124737477974434a2d` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034603Z-675105/assertions.json` | 第 18 轮生成（final-run-1）：扁平断言 | `b776d7bafedf1687a21b7651eb20b8e229f31cd486ea0be94f2df7995ec14116` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034603Z-675105/compare.json` | 第 18 轮生成（final-run-1）：克隆差异与跨运行比较 | `0baecc1b011ab9dfeb803b6fe7c8cb47ed27d21a7a8c581a7d763abc7b7b2fd1` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034603Z-675105/samples.redacted.json` | 第 18 轮生成（final-run-1）：脱敏样本 | `edcb17bab54e9957cb751fec35c0432d2b88b197f7d06b0f97fe3336b22e33fb` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034603Z-675105/sanitize-report.json` | 第 18 轮生成（final-run-1）：进程内脱敏扫描报告 | `433d45a41ba50f184e0bcdef3963c08ab55951170229be41dbd26e7f25ed6b7f` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034603Z-675105/summary.txt` | 第 18 轮生成（final-run-1）：运行日志 | `1f196aec123ff9967b91dae559650ab6c5478ce061102917907d10844fde2786` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034603Z-675105/notifications-clone-a.jsonl` | 第 18 轮生成（final-run-1）：LISTEN 捕获的 `candle_updated` | `8be23a96ade21872c79edb58d59b36b0a79c611083c9953233c043312df15ce5` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034603Z-675105/notifications-clone-b.jsonl` | 第 18 轮生成（final-run-1）：LISTEN 捕获的 `candle_updated` | `8be23a96ade21872c79edb58d59b36b0a79c611083c9953233c043312df15ce5` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034603Z-675105/java-clone-a.log` | 第 18 轮生成（final-run-1）：服务日志，已脱敏；受 `.gitignore` 忽略 | `49120d4a0131225209c0ab41f08e0ba9df595db548e6db6ca1456c8a803b48bf` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034603Z-675105/java-clone-b.log` | 第 18 轮生成（final-run-1）：服务日志，已脱敏；受 `.gitignore` 忽略 | `44e6dbc2527d273373b1643980b354daf73c6d8d92b7d8ed7d0b963ddaddc8d1` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034603Z-675105/seed-java.log` | 第 18 轮生成（final-run-1）：服务日志，已脱敏；受 `.gitignore` 忽略 | `1656a5b395bc63c501a1afe1f8d09080e38bd4be62b82f99a386dda68489f82a` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034603Z-675105/postgres.log` | 第 18 轮生成（final-run-1）：服务日志，已脱敏；受 `.gitignore` 忽略 | `e49a2e29a6e28397130af436d26ebae2328daebc083c2512608c52786497525d` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034656Z-01d0fc/results.json` | 第 18 轮生成（final-run-2）：主结果：逐映射步骤、断言、克隆与跨运行比较、清理核验 | `f87832e37fd657003aeb21c7b49ab664c2991ada6b2c89faeb48ce03c5103f02` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034656Z-01d0fc/assertions.json` | 第 18 轮生成（final-run-2）：扁平断言 | `770912b3c19ee28cd36c11fb9bafafcecce10bd7637682d705a0737131cd51e1` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034656Z-01d0fc/compare.json` | 第 18 轮生成（final-run-2）：克隆差异与跨运行比较 | `5c68a4020647ac139b61eabc7b5a40982866203a8105cc7dbd65ed4adc31183c` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034656Z-01d0fc/samples.redacted.json` | 第 18 轮生成（final-run-2）：脱敏样本 | `91d782f759e7e4a261b0ed54ce636b1f3cfe4156c52760b561143b75b5fa1f81` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034656Z-01d0fc/sanitize-report.json` | 第 18 轮生成（final-run-2）：进程内脱敏扫描报告 | `2744fdee7dd4f83c5e07178dcb97daaaf27137ead3768d41a032053899a09284` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034656Z-01d0fc/summary.txt` | 第 18 轮生成（final-run-2）：运行日志 | `e331bb22ad59c5fa6beb2fbb8d215dad7a6ccf8f641c7524ed8f40681db0479f` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034656Z-01d0fc/notifications-clone-a.jsonl` | 第 18 轮生成（final-run-2）：LISTEN 捕获的 `candle_updated` | `8be23a96ade21872c79edb58d59b36b0a79c611083c9953233c043312df15ce5` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034656Z-01d0fc/notifications-clone-b.jsonl` | 第 18 轮生成（final-run-2）：LISTEN 捕获的 `candle_updated` | `8be23a96ade21872c79edb58d59b36b0a79c611083c9953233c043312df15ce5` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034656Z-01d0fc/java-clone-a.log` | 第 18 轮生成（final-run-2）：服务日志，已脱敏；受 `.gitignore` 忽略 | `c64ef681d101fa446148a1bc66bc96931da2f524289d45029a29ba92a85dd551` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034656Z-01d0fc/java-clone-b.log` | 第 18 轮生成（final-run-2）：服务日志，已脱敏；受 `.gitignore` 忽略 | `2be00cbfdf6a246a8815647ec7f8a8bc9f105f1abeb29119aa8c112465b4f15c` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034656Z-01d0fc/seed-java.log` | 第 18 轮生成（final-run-2）：服务日志，已脱敏；受 `.gitignore` 忽略 | `92b0163ba4590c2d74b15bb917f3950a95ea2ad32c7fa8bc93a59918ff3b5523` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034656Z-01d0fc/postgres.log` | 第 18 轮生成（final-run-2）：服务日志，已脱敏；受 `.gitignore` 忽略 | `02896392f10930ce61ee71cff4b704000b5234a68a83e4522bfc14a34c3ac97e` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034938Z-b7a5ff/results.json` | 第 18 轮生成（B-acceptance-final-rerun）：主结果：逐映射步骤、断言、克隆与跨运行比较、清理核验 | `9f574d2f8014c705a739ea13af62b5160bce2e1784de1e7fb9af45f7a9a8d71a` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034938Z-b7a5ff/assertions.json` | 第 18 轮生成（B-acceptance-final-rerun）：扁平断言 | `04887d6eeeef469ec35d7ac8f12a14c354ffeefbd6d13052c1968b01d422942e` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034938Z-b7a5ff/compare.json` | 第 18 轮生成（B-acceptance-final-rerun）：克隆差异与跨运行比较 | `fea41311bdac002aa7db3618ead02de8c3d1b9aa3a5ab9c7e3ba87ad1fba263f` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034938Z-b7a5ff/samples.redacted.json` | 第 18 轮生成（B-acceptance-final-rerun）：脱敏样本 | `7d94b50b8390ba24f41bed582080d1abd8cec88704263135d37f23510615bbe3` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034938Z-b7a5ff/sanitize-report.json` | 第 18 轮生成（B-acceptance-final-rerun）：进程内脱敏扫描报告 | `528be792e1870a5c4862b3c6612c47e086eb8508202c4f65b12bf9e2a0d190b8` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034938Z-b7a5ff/summary.txt` | 第 18 轮生成（B-acceptance-final-rerun）：运行日志 | `9ec80f9ab6358599c4c08dcb702081230eef5097f054f0859a5644f04cda5f51` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034938Z-b7a5ff/notifications-clone-a.jsonl` | 第 18 轮生成（B-acceptance-final-rerun）：LISTEN 捕获的 `candle_updated` | `8be23a96ade21872c79edb58d59b36b0a79c611083c9953233c043312df15ce5` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034938Z-b7a5ff/notifications-clone-b.jsonl` | 第 18 轮生成（B-acceptance-final-rerun）：LISTEN 捕获的 `candle_updated` | `8be23a96ade21872c79edb58d59b36b0a79c611083c9953233c043312df15ce5` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034938Z-b7a5ff/java-clone-a.log` | 第 18 轮生成（B-acceptance-final-rerun）：服务日志，已脱敏；受 `.gitignore` 忽略 | `6b4b3299329fdc48c36ab806c396e152e0f4af2f473be89e1dd2497cdd4f434b` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034938Z-b7a5ff/java-clone-b.log` | 第 18 轮生成（B-acceptance-final-rerun）：服务日志，已脱敏；受 `.gitignore` 忽略 | `9fd9d23afbe6663abf3da12a213107949459364cb0de355bc0a3952e7da3a37a` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034938Z-b7a5ff/seed-java.log` | 第 18 轮生成（B-acceptance-final-rerun）：服务日志，已脱敏；受 `.gitignore` 忽略 | `9001bd062f1322d384f983b9d734e9e7fc91cdcce9e296013b754447a2af20fa` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/runs/run-20261127T034938Z-b7a5ff/postgres.log` | 第 18 轮生成（B-acceptance-final-rerun）：服务日志，已脱敏；受 `.gitignore` 忽略 | `01348177a125ec2fb8c5934a6c2d82574fd66f64f11b90c297a47249e8a8ee8e` |
| `pir/2026-11-24-001-java-to-python/iterations/018/evidence/step1-status.md` | 第 18 轮新增：步骤 1 现状、存量核对、仍缺的固定样本与下一批分母 | `88f47f50ebeba593a6247796458c9f4b925c9288e8bfb396ffcedf6f78174260` |
| `pir/2026-11-24-001-java-to-python/state.yaml` | 第 18 轮修改：phase/status/next_action、`workspace.current_dirty_files`、`artifacts.implementation_report` | `6047fb1cf642ee78294c28cc7ea55e4cb5b7743bcd049b75a10384f177c6ce7a` |
| `pir/2026-11-24-001-java-to-python/iterations/018/implementation-report.md` | 第 18 轮新增：本文件 | 不自列 |

## 关键决策

- **制品从基线提交重新构建，而不是沿用旧 JAR。** `tradepulse-bootstrap/target/` 里的 JAR 构建于 2026-10-16，早于基线提交日期，无法直接声称可追溯。本轮用 `git archive 8e84954…` 导出到临时目录离线构建；B 独立复算后确认新旧 JAR 的 `BOOT-INF/classes` 395 个条目逐字节相同、28 份迁移与仓库一致，因此历轮 Java 证据与本轮基线属于同一行为基线。
- **索引的状态由规则派生，不手工标注。** `measured` 要求存在脚本与结果记录都在的可复跑回放证据；`partial` 要求有 Java 测试或探针/测试运行记录并写明缺哪一份证据；其余为 `pending`。起点快照用 `--as-of 17` 忽略第 18 轮的一切证据得到。
- **每条错误与副作用声明都带 `文件:行号` 源码引用，校验器按语句核对。** 首版标注有 9 行把通用 Crypto 的字段和“写 checkpoint 表”的副作用安到了旧 Binance Futures 接口上（迁移里并没有这张表），重算入队也被写成幂等。根因是标注时没有沿调用链追到 service。修复后全部 100 行沿调用链复核，校验器要求引用行落在某一条 throw 或辅助调用语句之内，且错误码与状态码同语句出现。
- **索引对基线回放只引用稳定指针。** 末态索引里 `ev-018-java-baseline` 的记录路径恒为 `java-baseline/latest.json`，具体运行目录不进入被比较的输出。基线成功重跑后索引无漂移（B 实测）；指针失效时校验器报错。
- **回放的归一化规则。** 用户 UUID、令牌、口令、nonce 用固定别名；行情业务时间在每次运行开始固定一次并对齐 5 分钟，两克隆共用；`lagSeconds` 与时间戳只断言可校验的时钟界限；`expiresIn` 必须恰为 900。旧 Binance Futures GET 的数组顺序（Java 端为 `Map.copyOf`）只断言同一进程内稳定，跨克隆与跨运行按 symbol 对照。
- **种子经真实接口生成。** 用户 A、B 通过基线 JAR 的注册与登录接口写入 base 库后再克隆，避免手写 bcrypt；种子不放行情，历史口径样本在流程后段以 SQL 等量施加到两个克隆。
- **证据分两个子目录存放。** `index/` 是静态索引，`java-baseline/` 是回放脚本与运行产物；两者只通过 `java-baseline/latest.json` 这一个指针耦合。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| 必达 1 · 100 个映射的证据索引（AC-1/3/4，支撑其余步骤） | 仓库根：`build_evidence_index.py --as-of 17`、默认模式、`--check`；`check_evidence_index.py`；`(cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/compat -p no:cacheprovider)`（路径前缀 `pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/`） | 预期：重扫得 19 个控制器、100 个唯一映射（96 公共 + 4 内部）并与清单逐条相等；每行字段齐全；校验器退出 0；重复构建摘要一致。实测：三次构建命令退出 0/0/0（`NO-DRIFT`），校验器 `OK: 2 index file(s) validated (rescan=100 mappings)` 退出 0；起点 2/93/5、末态 11/86/3；已注册 31、待办 69 与 `backlog.json` 及实际 OpenAPI 一致；契约回归 2 passed；清单 SHA-256 `09c6c5db…f89e4` 未变。B 另以“引用行所在语句”的更严口径复核 253 条错误引用（零不符）与 96 条副作用引用（全部精确命中），并在副本上做五项变异（引用行改到空行、改到方法声明行、把只有测试源码的行标成已实测、重复一行、换成语句里没有的错误码），校验器全部退出 1，未改动的副本退出 0。 | PASS | `iterations/018/evidence/index/evidence-index.json`、`evidence-index.start.json`、`index-check.txt`、`contract-rescan.txt` |
| 必达 2 · 共用种子与首批 11 个真实 Java 接口（AC-1/2/3/4） | 仓库根：`build_java_artifact.py`；`run_java_baseline.py --label <名称>`（每次运行：临时 PG16 → 基线 JAR 迁移 base 库并经真实注册/登录接口生成种子 → 克隆两份 → 每个克隆启动一个 Java 实例回放 7 + 4 个映射 → 比较 → 清理；路径前缀 `pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/`） | 预期：制品可追溯到 `8e84954`；11 个映射在两个克隆上全部通过；断言覆盖状态、媒体类型、错误体、SQL 与 `candle_updated` 通知；查询零写入零通知，写入各 1 条通知，幂等重发与失败批次零写入零通知；凭据、令牌、随机 ID 以别名记录。实测：制品 `jar_sha256=301dfece…c31243e`、`classes_digest=a01661ae…f8efb9`，与旧 `target/` JAR（`7128551b…7fa4e0`）类级相同，JAR 内 28 份迁移与仓库逐字节一致（B 独立复算）。`run-20261127T034603Z-675105`（final-run-1）与 `run-20261127T034656Z-01d0fc`（final-run-2）均退出 0；B 的验收复跑 `run-20261127T034938Z-b7a5ff`（`B-acceptance-final-rerun`）退出 0。三次均为 11/11 通过、每克隆 72 步、616 条断言零失败、克隆差异 0、跨运行一致；运行后端口无监听、无 Java 进程、无 `pir11_work_*` 残留。B 用运行期 43 个敏感值对 12 个落盘文件独立复扫零命中，JWT、bcrypt、十六进制令牌、UUID 字面量的模式扫描零命中。 | PASS | `iterations/018/evidence/java-baseline/java-artifact.json`、`runs/*/results.json`、`assertions.json`、`compare.json`、`samples.redacted.json`、`notifications-*.jsonl` |
| 必达 3 · 可由 A 独立复跑且能看见阶段缺口（AC-1/3/4） | 仓库根：“建议评审重点”里的四条命令；`iterations/018/evidence/step1-status.md` | 预期：命令可从仓库根执行，业务字段或事件有差异时以失败退出；两次运行的归一化结果一致；存量证据逐项核对；步骤 1 缺口与下一批分母列清。实测：B 按文档命令亲自复跑（见必达 2）；`latest.json` 换指向新的成功运行后索引 `--check` 仍为 `NO-DRIFT`；`PIR18_SECRETS_DUMP` 指向仓库内路径时脚本拒绝（退出 1，不写文件，不建运行目录）。`step1-status.md` 核对了 005（V22→V28 与跨端会话样本只有评审文本，没有可复跑脚本）、009/015/017（行情 HTTP/SQL/通知证据有可复跑脚本与运行记录），B 对照实际文件复核属实；列出密文、回测、策略/订阅/Book、PAPER/交易所、Agent、WS/SSE/MCP、指标与重算七类仍缺的固定样本；分母 100（本轮 Java 单端 11，其余按控制器分组为 36、26、15、12）、双端对照 2、发版 0/7。 | PASS | `iterations/018/evidence/step1-status.md`、`java-baseline/README.md`、`index/README.md` |

补充复验：`(cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/compat -p no:cacheprovider)` → 2 passed，退出 0。本轮未改动 `runtime/python/`，只做这一项受影响回归。未运行：全量 pytest、Java Maven 测试、`build_java_artifact.py` 的 `--online` 路径（见“未解决问题与风险”）。

## 阶段进度

本轮推进的是原方案步骤 1“冻结基线”。

| 指标 | 本轮起点 | 送审时 | 说明 |
|---|---|---|---|
| 本轮必达项 | 0/3 | 3/3 | 三项均有 PASS 证据 |
| 静态方法/路径 | 100/100 | 100/100 | 19 个控制器、96 公共 + 4 内部，重扫与清单逐条相等 |
| Java 行为可回放的映射 | 2/100 | 11/100 | 新建 9（认证 7、旧 Binance Futures 2），补全 2（通用 Crypto 两个 POST 纳入统一回放入口） |
| 只有测试源码或探针记录 | 93/100 | 86/100 | 均已写明差哪一份证据 |
| 完全没有样本 | 5/100 | 3/100 | 剩 `GET /api/v1/backtests/{publicId}/equity`、`GET /api/v1/paper/accounts/{publicId}/stats`、`GET /api/v1/strategy-books/{publicId}/signals`，均无 Java HTTP 级测试 |
| Python 已注册 | 31/100 | 31/100 | 仅表示路由存在 |
| 已做双端行为对照的完整映射 | 待盘点 | 2/100 | 通用 Crypto 的 `POST /candles` 与 `POST /checkpoints`，依据 015–017 轮 |
| 整项发版验收 | 0/7 | 0/7 | 本轮不交付发版项 |

步骤 1 的退出条件：“100 个映射都能追溯到源方法、输入、预期和测试”已满足；“Java 先产出可回放的 HTTP、帧、事件和 SQL 观测结果”为 11/100。仍待满足：其余 89 个映射的可回放样本（行情/分类/自选/指标及自定义指标 36，策略/订阅/Book/回测 26，PAPER/交易所 15，Agent 12），密文、回测等固定样本，以及 WS、SSE、MCP 的真实传输样本和其余三类事件通道（清单见 `step1-status.md` 第 2 节）。

## 相对于提示词的偏离

- 实施按 AGENTS.md 的委派规则交给 `implementer` 子智能体（索引与回放各一个），主会话（B）负责执行验收并亲自复跑。这是会话内的分工，不改变派工的交付范围。
- 证据放在 `iterations/018/evidence/` 的两个子目录（`index/`、`java-baseline/`）而不是平铺在 `evidence/` 下。
- 回放新增了一个可选的验证通道 `PIR18_SECRETS_DUMP`：设置后把本次运行的敏感值原文写到仓库之外的指定路径，供独立脱敏复扫；路径落在仓库内时脚本拒绝写出。不设置时任何敏感原文都不会写出。
- 未在 `runtime/python/tests/` 新增测试。派工允许在复用公共测试驱动确需补测试时添加，本轮的验证入口都是自包含脚本，没有需要。
- `java-baseline/runs/` 下保留三次运行：实施子任务的两次最终运行，以及 B 用同一脚本做的验收复跑（`latest.json` 由脚本生成，指向验收复跑）。调试期的运行目录已删除。
- `build_java_artifact.py` 由实施子任务运行过一次（离线成功），B 没有重跑它，而是独立复算了新旧 JAR 的类摘要与迁移脚本摘要来核实制品身份。

## 未解决问题与风险

- 其余 89 个映射仍没有可回放的 Java 基线，只能依靠 Java 测试源码或一次性探针记录。下一批应沿用同一基线工具按控制器分组补齐。
- 索引里有 15 个映射的 `notes` 仍含“待核实”，都是源码中找不到确定依据的点（例如 Agent 52 个工具逐项的 schema 与副作用、SYSTEM 分类没有写保护是否符合产品预期、`cn-trend` 的 `ndays` 非法值），没有写成事实。
- Spring 框架层的默认行为已如实记录但没有项目源码行可引：415 与坏 JSON 的 400 返回的是 `{timestamp, status, error, path}`，不是项目自己的 `code/message` 结构。Python 对照时需要按样本匹配。
- 注册请求两个字段同时非法时，Bean Validation 先报哪个字段在不同 JVM 实例间不稳定（回放步骤 a34）。Python 侧无法逐字匹配，需要约定对照口径。
- 旧 Binance Futures 检查点 GET 的数组顺序没有跨 JVM 契约，只能按 symbol 对照。
- access token 的 JWT 头部只有 `{"alg":"HS256"}`，没有 `typ`。
- V2 迁移固定插入一个默认用户（`guojiawei@tradepulse.local`，固定 `public_id`，bcrypt 口令哈希），任何迁移后的库都含这一行。本轮只记录事实，Python 侧沿用同一迁移链，无需处理。
- 运行目录下的 `*.log`（Java 与 PostgreSQL 日志，已脱敏）受 `.gitignore` 的 `*.log` 规则忽略，将来提交批次时不会入库；`results.json` 等机读结果不受影响。
- Java `*ApiTest` 的 Maven 运行记录仍未产生。本机现有 JDK 25 与 Docker 29.1.3，`mvn -pl tradepulse-bootstrap -am test` 具备运行条件，可作为后续批次把“只有测试源码”升级为“有运行记录”的低成本途径。本轮未运行。
- Java 与 Python 之间的跨端认证对照（Python 使用 Java 签发的令牌、改密后切回 Java 等）仍只有第 5 轮的评审文本，没有可复跑入口。

## 建议评审重点

从仓库根执行（基线回放约 55 秒，会启动一次性 PG16 与三个 Java 实例，结束后自行清理；成功后覆写 `latest.json` 并在 `runs/` 下新增一个目录）：

```sh
# 1) 索引：漂移检查与校验
runtime/python/.venv/bin/python -B pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/build_evidence_index.py --check
runtime/python/.venv/bin/python -B pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/check_evidence_index.py
# 2) 基线制品（可追溯 JAR；/tmp/pir18-java-baseline/ 下仍有缓存时可跳过本步）
runtime/python/.venv/bin/python -B pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/build_java_artifact.py
# 3) Java 基线回放（两份相同种子的克隆；退出码反映断言失败、克隆差异或清理未确认）
runtime/python/.venv/bin/python -B pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/run_java_baseline.py --label reviewer-rerun
# 4) 原清单回归
(cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/compat -p no:cacheprovider)
```

- 第 3 步之后重跑第 1 步，索引应仍无漂移。
- 抽查索引：任选几行的 `errors`/`effects` 引用，打开对应 `文件:行号` 核对；`index-check.txt` 记录了变异测试结论。
- `step1-status.md` 的存量核对结论（005、009、015、017）可对照对应轮次的证据文件。
- 旧 Binance Futures 检查点 GET 的 Java 样本已在基线中，其 Python 实现与双端验收是步骤 1 验收后的首项候选（原派工 `iterations/018/repair-prompt.md` 可复用）。
