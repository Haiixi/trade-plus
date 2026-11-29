# 实施报告

## 状态
COMPLETED

## 摘要

第 19 轮按 `iterations/019/repair-prompt.md` 修复第 18 轮正式评审（CHANGES_REQUESTED，0/3，76/100）指出的验收工具缺陷 F1–F4 与历史盘点勘误，三项必达交付均有 PASS 证据。修复版放在 `iterations/019/evidence/`，第 18 轮送审版本冻结未动。索引侧：响应字段改为从 Java 源码机械提取并校验，测试归属只在该方法体内按动词和完整路由匹配，状态与双端声明由证据派生并由校验器独立重算；评审者的反例（失败记录充当实测、虚加双端、错引兄弟路由、字段写错）全部被拒绝。回放侧：原始数组保留条目数与各项业务值，令牌按（克隆, 步骤）取本次实际签发值，映射状态从记录数据推导，退出码由全部闸门决定，引入随批次交付的成功参照，指针只在成功时推进，所有路径从当前工作区推导。评审者的“改参照仍退出 0”“漏跑整映射仍判通过”“搬移后指回原机”三个反例在修复版上分别变为退出 1、退出 1 和正确解析。B 另写了等价驱动和一套独立于交付校验器的核对脚本做验收：12 种驱动情形、24 个索引反例、一次强制真实构建的搬移复跑，结果与 implementer 的验证一致。按修正后的规则重算，Java 行为可回放的映射起点为 2/100（第 18 轮自报的 11 个因判定工具不可信而不被计入），送审时为 11/100。未修改任何业务源码，未提交、未推送；批次整项发版验收仍为 0/7。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-11-24-001-java-to-python`，`pir/2026-11-24-001-java-to-python/`，第 19 轮，活动派工 `iterations/019/repair-prompt.md`（SHA-256 `2b32184e8c2fc85fb3bd6e120940af113695e70bc7bd91f4036b4baa1966314b`，与 `state.yaml` 的 `artifacts.repair_prompt` 一致，首行 READY）
- 本地任务根目录：`/root/workspace/projects/trade-pulse`
- 提示词基线版本：原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`；接手时 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`，分支 `codex/java-to-python-migration`
- 当前版本：HEAD 仍为 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`（本轮未提交、未推送）；Java 源码、POM、`tradepulse-bootstrap/src/main/resources` 与 `tradepulse-bootstrap/target/` 下 JAR 在接手与送审之间未变；暂存区为空
- 已有未提交文件：第 4–18 轮累积的 23 个已跟踪文件修改与历轮未跟踪产物（清单见 `state.yaml` 的 `workspace.current_dirty_files`），本轮未改动；`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 属其他工作，未触碰
- 本任务负责的修改文件：`iterations/019/evidence/` 下的全部文件（修复版索引、修复版回放及其运行目录、验证脚本与输出、更正后的现状文档、顶层 README、B 的自验材料）、`runtime/python/tests/test_pir19_java_baseline_functions.py`、本报告，以及 `state.yaml` 的本轮进度字段
- 生成的 PIR 文档：本报告；`iterations/019/evidence/README.md`；`iterations/019/evidence/index/`（12 个文件）；`iterations/019/evidence/java-baseline/`（10 个脚本与记录文件，另有 `runs/` 下 4 次运行各 12 个文件）；`iterations/019/evidence/checks/`（30 个文件）；`iterations/019/evidence/step1-status.md`

## 修改文件

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/README.md | 第 19 轮新增：本轮证据的入口与修复对照 | 0f774dab2d8cd624493f570092cfc9deb721a597e584ae051deeeb5039450b9d |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/build_evidence_index.py | 第 19 轮新增（索引子任务）：修复后的索引构建器 | 26e46175800a3278dd739efa877194c3d0d39f676210cbac4ad00bc57c6cc0ee |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/check_evidence_index.py | 第 19 轮新增：修复后的只读校验器（独立重算状态、双端声明与响应字段，按方法体核对测试归属） | 0f0c433a39984cbc8a159d9b3250da224e23f4f3728a7f5327e859e797728f01 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/annotations/mappings.json | 第 19 轮新增：100 行语义标注（java_tests 对象化 240 条，Agent 工具列表字段更正为 `items`） | 222fa762d638ee1eee538c530fceab1df16ab2dffef71596417abdc62aa4521e |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/annotations/evidence-register.json | 第 19 轮新增：78 条证据登记（含结果读取方式、第 15 轮运行归属勘误、018 基线降级、019 基线新增） | 3b2f7a4d26edd7bf73bfcd65aefc4289039d7df8a0070a950516e023be87a1a2 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/annotations/protocols.json | 第 19 轮新增：协议与四类事件通道单列 | ccece14ead6f9e2c18348ac98e91c6a3797e1ea4f9b695cceb04039547b61cd0 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/evidence-index.json | 第 19 轮生成：末态索引（measured 11 / partial 79 / pending 10） | beadaf3d13088627748692b0fba04fbf3ef159bd2c13a665ccee397b63fb28ea |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/evidence-index.start.json | 第 19 轮生成：起点快照，`--as-of 18`（measured 2 / partial 88 / pending 10） | ee2b7dd4fa5741a1507729dba2e63128a085ba79db0e0506ef83586a707aa94c |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/evidence-index.md | 第 19 轮生成：末态人读表格 | bc3132c68ac642b8fc915196f3a0ffd1e07c019e0a4e04a21632c8772a37c9b1 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/evidence-index.start.md | 第 19 轮生成：起点人读表格 | f827db8ed1bfe2ae2568c8e3e1221e4bd3297e11c7211c8b2185e3d40610a1ac |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/contract-rescan.txt | 第 19 轮生成：构建器与校验器的运行记录 | 4ed9d526f06628b13fc2b62f3a63de06ebdc4cef52f70c9f5a43e4e51594c23a |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/index-check.txt | 第 19 轮生成：构建器与校验器的运行记录 | 8d6e657cd73b900895c5bfe1760f3477b95a7495fdeb7de171376748b48a6a54 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/README.md | 第 19 轮新增：索引的规则与计数来源 | 63e294091b5f9005da9cb44f7396443ee146552ddb99ca61857a85c7d2c31d95 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/baseline_common.py | 第 19 轮新增（回放子任务）：公共辅助（根目录推导、制品身份核验、令牌登记、归一化、脱敏、残留进程检查） | 72d1a201e00f410dd2af601632a7b7fb05159cc311b5702fd8548e03445eac02 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/build_java_artifact.py | 第 19 轮新增：从基线提交构建并核验制品身份，旧 `target/` 制品可选 | b8de587c8f79df782c29dee73f98b5944c11255b1593a91a9b1e94050f460d2f |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/run_java_baseline.py | 第 19 轮新增：修复后的回放驱动（判定、参照、指针、故障注入、`redirect()`） | c1a8ca549ad93eff611233e7e6cd806863b4dc096bde9bf61e507fd85a4b390f |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/scenario_auth.py | 第 19 轮新增：认证 7 个映射的场景与令牌身份探针 | 84b2c8e80e9b7d74f9ee3c28aa9870dec0f4002e4757ba3443d6848c40bfa0ac |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/scenario_ingest.py | 第 19 轮新增：行情采集 4 个映射的场景（原始数组为主记录） | 1e4f22d7128fc7f9ae002c4b0801bcda4290da8ac10b8c6fdde38253fd05c01e |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/rescan_secrets.py | 第 19 轮新增：独立脱敏复扫 | 9104019365d49c5c24d228632ab962abf3e851d5bcfab984b7a5c0f14455c9c6 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/README.md | 第 19 轮新增：回放的环境、命令、参照与指针语义、归一化规则 | fbdc8f638386516461cc9d506abb420502006397d0fe83400238f6935efed6d2 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/java-artifact.json | 第 19 轮生成：制品身份记录 | 928809e3949e1a8b5546b134b7016a1ed58d9d8ad55d6e6c517538f7dd42c659 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/reference.json | 第 19 轮生成：受控成功参照 | 4dd036b14952771c1f119b78adc6ff282be00a79d4e33a709a9e9ee15a37e6ed |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/latest.json | 第 19 轮生成：最近一次成功运行的指针（指向 B 的验收复跑） | 3768303cf1dff6a21761dbf9e1634f2d32cd20c9fa6eeea0695937554bead077 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070406Z-bd61af/results.json | 第 19 轮生成（建立参照） | fcbd72f1507eb1b2519f8d7ac5b51b7956b2a5779f5750dd5fd3e973e3e0ba2b |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070406Z-bd61af/assertions.json | 第 19 轮生成（建立参照） | 5e21a55b261c94b41237d1420a0dbccf921b2eda33d6d1b94a5429e89c787568 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070406Z-bd61af/compare.json | 第 19 轮生成（建立参照） | c5a280fc8a066adb52452d33289a729d99197b1c7b2588d06b0a5f60a4605079 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070406Z-bd61af/samples.redacted.json | 第 19 轮生成（建立参照） | b67d15a5bbbdfc858c474831b2538456f41c902a7033f68b269e503bb75a4fb8 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070406Z-bd61af/sanitize-report.json | 第 19 轮生成（建立参照） | 3bf9cc3497f1e613b2e6e0842f575a5e365a3ec22ca144029aad7cce547c6db9 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070406Z-bd61af/summary.txt | 第 19 轮生成（建立参照） | 258f85df8aad974f70e8b9c53d0b478aa28a581c06eee06d5edf585d1ce6b000 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070406Z-bd61af/notifications-clone-a.jsonl | 第 19 轮生成（建立参照） | 3795ddda1900dcb51c6a9d961af999b3ed713ae1d776a3578e75504dd85bfbf0 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070406Z-bd61af/notifications-clone-b.jsonl | 第 19 轮生成（建立参照） | 3795ddda1900dcb51c6a9d961af999b3ed713ae1d776a3578e75504dd85bfbf0 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070406Z-bd61af/java-clone-a.log | 第 19 轮生成（建立参照）；已脱敏；受 `.gitignore` 忽略 | 16aea9d294818aa910ae56667b40ad0c0c8151e2825f351130db5d1032a2ba2e |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070406Z-bd61af/java-clone-b.log | 第 19 轮生成（建立参照）；已脱敏；受 `.gitignore` 忽略 | 959292a9c5061a6b958f0255e74ed6e1f8f07c3ce3eb7f05295e3667269c9887 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070406Z-bd61af/seed-java.log | 第 19 轮生成（建立参照）；已脱敏；受 `.gitignore` 忽略 | 8186bd40c87c3c74ff74b63c544ab90db16af8698d04733623c2ce076e37d6bd |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070406Z-bd61af/postgres.log | 第 19 轮生成（建立参照）；已脱敏；受 `.gitignore` 忽略 | fbd8384c3c74c60ced174431efa5307c241b9a586b7e2710de9e0ebfccc6c908 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070501Z-46969d/results.json | 第 19 轮生成（final-run-1） | 56bae24c99b401cc2dd883f8859b5b1c44c2efd227d34d58514a77e90b3015f5 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070501Z-46969d/assertions.json | 第 19 轮生成（final-run-1） | b81ed7dfad0570a1382437486860ce246cfe8b91ee0aefc17e8c95def8a38656 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070501Z-46969d/compare.json | 第 19 轮生成（final-run-1） | 088a53c5e8efc12e041255b093834aa3c47741480005783bf43cf3f3b28450a3 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070501Z-46969d/samples.redacted.json | 第 19 轮生成（final-run-1） | c192b9f22566122ad6e3fffa7f999f4b3116ae05d239c0a1db128e3f0f4936d9 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070501Z-46969d/sanitize-report.json | 第 19 轮生成（final-run-1） | f5fe42a09f0a38a80c019549f284b8dc037ab4265b5f04832e4e416b39038960 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070501Z-46969d/summary.txt | 第 19 轮生成（final-run-1） | 24cb3e6fbd430b6b39453712f73016122f5b1608194a4e49fb240ec6100dea8b |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070501Z-46969d/notifications-clone-a.jsonl | 第 19 轮生成（final-run-1） | e5e5c8e4dcbd0d61579f95250066bff49dcff1bc8310bc9c6bbd2adc74c7e569 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070501Z-46969d/notifications-clone-b.jsonl | 第 19 轮生成（final-run-1） | e5e5c8e4dcbd0d61579f95250066bff49dcff1bc8310bc9c6bbd2adc74c7e569 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070501Z-46969d/java-clone-a.log | 第 19 轮生成（final-run-1）；已脱敏；受 `.gitignore` 忽略 | b6f2abd1e0a7606d66c21ecf5933b3fff10134a6a8ad8b956ce7bdd43ab6b655 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070501Z-46969d/java-clone-b.log | 第 19 轮生成（final-run-1）；已脱敏；受 `.gitignore` 忽略 | 8e492f886ba838920eb68745fb6e75ed2c58d7cbbce099a46eed907a8f238763 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070501Z-46969d/seed-java.log | 第 19 轮生成（final-run-1）；已脱敏；受 `.gitignore` 忽略 | d4e97acf623b04316546d7b5b562d88ae6222b923169ec56a52e0615c63b129e |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070501Z-46969d/postgres.log | 第 19 轮生成（final-run-1）；已脱敏；受 `.gitignore` 忽略 | 17ce5a684ea12328843fa6daf9612178ab2227a5e3a64c1449964fcb47af9b16 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070554Z-770726/results.json | 第 19 轮生成（final-run-2） | e6b9bce488b9349774ef1ad9e79b779e71ce44f8ac44ef04dec2cca76c226dbe |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070554Z-770726/assertions.json | 第 19 轮生成（final-run-2） | a25cabd11e7478ddecc6e9372e4d95e47e3e4ba6a238fd8ca0f3046fc318b4db |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070554Z-770726/compare.json | 第 19 轮生成（final-run-2） | 0e8608ac34c4fe2fafed7cff3ad45d46b7d898438498ae2e7d2550ef65d675f0 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070554Z-770726/samples.redacted.json | 第 19 轮生成（final-run-2） | e1fb827f7f418711041f48263d2a118c6e73bc27aedb15f5a3edb245f81109ff |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070554Z-770726/sanitize-report.json | 第 19 轮生成（final-run-2） | 0e6c7a8ae9c305e2f9fd0d4d07d971ce89206f6abfa130ae68f20d0a97821242 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070554Z-770726/summary.txt | 第 19 轮生成（final-run-2） | 487f8e6421edc32a5976d8cb4f7f90f0067f587c5dcb11dc8b5c6cc2fd18cae4 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070554Z-770726/notifications-clone-a.jsonl | 第 19 轮生成（final-run-2） | e5e5c8e4dcbd0d61579f95250066bff49dcff1bc8310bc9c6bbd2adc74c7e569 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070554Z-770726/notifications-clone-b.jsonl | 第 19 轮生成（final-run-2） | e5e5c8e4dcbd0d61579f95250066bff49dcff1bc8310bc9c6bbd2adc74c7e569 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070554Z-770726/java-clone-a.log | 第 19 轮生成（final-run-2）；已脱敏；受 `.gitignore` 忽略 | 2ff85844ebc10108b5290131ade114670c363ddfe301854f4eab24c228847b74 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070554Z-770726/java-clone-b.log | 第 19 轮生成（final-run-2）；已脱敏；受 `.gitignore` 忽略 | 87d34e3f8df35f4fc49746416625becba521af58a0c340691df1fed3dbc650df |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070554Z-770726/seed-java.log | 第 19 轮生成（final-run-2）；已脱敏；受 `.gitignore` 忽略 | 4855375e58faabd6fde08ed2099137cb2a65cb9bc8bc380e03404bb6a96006b7 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T070554Z-770726/postgres.log | 第 19 轮生成（final-run-2）；已脱敏；受 `.gitignore` 忽略 | 200d2ec2655b7fc6bb5d8789f9716971527198c4d4217764d38bd540568bd696 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T074143Z-8b9831/results.json | 第 19 轮生成（B-acceptance-final-rerun） | 2e4ebcbf6b461a3060745f285c56dd1c7bd55d78d1a3fc73000790095f655fd4 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T074143Z-8b9831/assertions.json | 第 19 轮生成（B-acceptance-final-rerun） | 1823b9e87cb0f0728f6f4bd30aefaf5debd22b4ef2953aa5ec53306f2e4e4033 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T074143Z-8b9831/compare.json | 第 19 轮生成（B-acceptance-final-rerun） | 79bc06f65afd00aae6f5272e0f3ac502d90fa4b6a2803e7d4ca1f215d30dd9c3 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T074143Z-8b9831/samples.redacted.json | 第 19 轮生成（B-acceptance-final-rerun） | ffae840f2525d9a7c9ad0b02705518c8060939b1f0fcfbe70178cc62c83053e3 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T074143Z-8b9831/sanitize-report.json | 第 19 轮生成（B-acceptance-final-rerun） | f6feb886dd29351a3ca48c9b1d962c21b75d1bfadfc647ece0a52b0dfb6af277 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T074143Z-8b9831/summary.txt | 第 19 轮生成（B-acceptance-final-rerun） | cb825a9eebd4341fb1d84ca0edd8b3b3f7cc2ed6d03c71413f2c5c2b14436c0f |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T074143Z-8b9831/notifications-clone-a.jsonl | 第 19 轮生成（B-acceptance-final-rerun） | 2a7bb8717e0d0ac7deefa68e3e14c1e944c0684b2e0e9915508895f4f59e79eb |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T074143Z-8b9831/notifications-clone-b.jsonl | 第 19 轮生成（B-acceptance-final-rerun） | 2a7bb8717e0d0ac7deefa68e3e14c1e944c0684b2e0e9915508895f4f59e79eb |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T074143Z-8b9831/java-clone-a.log | 第 19 轮生成（B-acceptance-final-rerun）；已脱敏；受 `.gitignore` 忽略 | f369825ea14805f51bc1f049fbb1df3a22baf7c6228ae3ac0cbfa1a3a8b54de4 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T074143Z-8b9831/java-clone-b.log | 第 19 轮生成（B-acceptance-final-rerun）；已脱敏；受 `.gitignore` 忽略 | b80929505ae4d4eb0db7bc025152597ae190bed472f2fae1a10808aebe94ce4a |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T074143Z-8b9831/seed-java.log | 第 19 轮生成（B-acceptance-final-rerun）；已脱敏；受 `.gitignore` 忽略 | cbdb11e89f973679a2409a48ae00edcac46563bcd53fec62ce3822bd6e6f155e |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/runs/run-20261127T074143Z-8b9831/postgres.log | 第 19 轮生成（B-acceptance-final-rerun）；已脱敏；受 `.gitignore` 忽略 | 7924bb46e02be441d2fdcd3f726d295999888a9b1ae23df45343afc6784d0f5e |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/check_index.py | 第 19 轮新增（索引子任务）：索引反例与正例 | 8f62ea8519be5e5d50828acf1d4f1e950b7bd2abba2e1900e01c3981935eca7c |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/index-full.txt | 第 19 轮生成：`check_index.py` 的输出 | 78ed5ea6bff47217dba5d80fe391fe5708e62acb8286ce00ac79734cf3353bea |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/index-relocation.txt | 第 19 轮生成：索引搬移验证输出 | ff962492c1076937251a0df31ac2fc0cf9d242ea886b66b71d220ca12851a9a8 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/check-replay-gates.py | 第 19 轮新增（回放子任务）：14 个回放反例与正例 | 0107adbe155c45914df8831871ef3ef0f4731593bb052b42e41a0cbeb7001993 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/check-replay-gates-output.txt | 第 19 轮生成：闸门检查输出 | ac532b41fba38f2451542116451e20195fafdb1f01d788ebf58ebf3b9dd36f0d |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/redirect-demo.py | 第 19 轮新增：等价驱动示范及其输出 | 6f35b659245693e1e6034fc47a3172863410164e6cfa373f1b3c2818d440f383 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/redirect-demo-output.txt | 第 19 轮生成：等价驱动示范及其输出 | 96123124888e1faaa1b7d79dcdc4b3b9ee9f9b078a77a564b1f59af609434d9a |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/check-samples-fixed.py | 第 19 轮新增：评审者六项输入在冻结 018 与修复版上的并排结果 | 3a0d4bbd0f5731284be9fbebd462cacf91d63e9083a259d32d78343854674a89 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/check-samples-fixed-output.txt | 第 19 轮生成：评审者六项输入在冻结 018 与修复版上的并排结果 | 3d7a801ff7c72788fd51a5d0c34e79e1434eb422cabf2c4898e61775f421b648 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/reviewer-check-samples-018-output.txt | 第 19 轮生成：评审者六项输入在冻结 018 与修复版上的并排结果 | b896e610cad84ddb252883e176a1f63893d645f7dfb6761f40c781b94412b9d6 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/relocation-check.py | 第 19 轮新增：搬移验证脚本及其输出 | 500dff93b5f1756fd97b609448bfb8e09c6dd4609c09b10977272fe530dd3959 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/relocation-check-output.txt | 第 19 轮生成：搬移验证脚本及其输出 | 32efdfc9c83800613b770c3b5dd7250195c7a82ec7b1666bca808e56ff6b645f |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/pattern-scan-output.txt | 第 19 轮生成：敏感信息模式扫描输出 | 07bd21be22c6401bb75e1e2ad60fcb5ff3253f0ff7b4794fc5f9a2c5c0913bfc |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/equivalent-driver.py | 第 19 轮新增（B 的自验材料）：B 的等价驱动，经 `run_java_baseline.redirect()` 重定向输出后调用真实 `main()` | 6706f1b8f108c2e8742c7939a7fc1ec501b85adb23b99bbbd58c4d81989835d9 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/equivalent-driver-results.txt | 第 19 轮新增（B 的自验材料）：等价驱动已汇总的结果行（含代码版本标注） | 2f62538815580c263bf3ee90c05e72f0b48d860ce0768c932d6566042bf36396 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/relocation-final.sh | 第 19 轮新增（B 的自验材料）：B 的终版搬移复跑脚本（私有 TMPDIR 强制真实 Maven 构建） | 98064a30d4cacd7f83e6164883ecfeeb31386073ff0d3dbfbba4b200dea696ae |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/relocation-final-build.log | 第 19 轮新增（B 的自验材料）：搬移副本里的构建输出 | f58671234cdf599bad62371f79d2635d899c8767a22fccfc6c9e325480076fdc |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/relocation-final-run.log | 第 19 轮新增（B 的自验材料）：搬移副本里的回放输出 | 8cc53a5b604c14b0dc0bb967d1e68809f826afc97f1595d3de855db3cb9fa342 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/index-verifier.py | 第 19 轮新增（B 的自验材料）：B 自写的索引独立核对脚本（不复用交付的校验器） | 99c7038297e54ba2fdbf7d5ed10174e351f3fbcbcf722fab0312a9f44e83058a |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/index-verifier-output.txt | 第 19 轮新增（B 的自验材料）：index-verifier.py 在本仓库上的输出（归档时重新运行生成） | 6d975158c1ba60469d0c3d0f09e57e309dd0b5c34dd5e0ea6b85f5511d070ec4 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/index-negatives-a.py | 第 19 轮新增（B 的自验材料）：B 自写的索引反例（第一组 14 个 + 1 个对照） | 683187e14f380d3f8dca9d015188d511e64426482d6b2da8b051e0118de4b86c |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/index-negatives-a-output.txt | 第 19 轮新增（B 的自验材料）：index-negatives-a.py 的输出（归档时重新运行生成） | 57ee1761e3ce506c1a6477be868e51aaf6026e02a75fd24d957f0f385daee5eb |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/index-negatives-b.py | 第 19 轮新增（B 的自验材料）：B 自写的索引反例（第二组 9 个 + 1 个对照；归档时改为从同目录 `index-verifier.py` 读取辅助函数） | 01f4a38e1f19dc4735b97c1a23033ed3f16a98b3fc270a6d01ea7701b80593c2 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/index-negatives-b-output.txt | 第 19 轮新增（B 的自验材料）：index-negatives-b.py 的输出（归档时重新运行生成） | fceab440a290d5fe2ab9da5e0ef963f0cc0d600b40796bef7440f971f9c68795 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/README.md | 第 19 轮新增（B 的自验材料）：本目录材料的说明（用途、代码版本归属、敏感信息扫描结论） | be57f34a873db85ef65093776836851091f468aa3cffb9043ef288b4051d0022 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/repro-before/samples-before.txt | 第 19 轮新增（B 的自验材料）：开工时评审者 `check-samples.py` 对冻结 018 版本的复现输出 | b896e610cad84ddb252883e176a1f63893d645f7dfb6761f40c781b94412b9d6 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/repro-before/control-before.txt | 第 19 轮新增（B 的自验材料）：开工时 `check-replay.py control` 对冻结 018 版本的复现输出 | 345c6d14a127c6f64f9b313bd02d82091bc8995b3a056b6e6293ffa9aea873fb |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/repro-before/changed-history-before.txt | 第 19 轮新增（B 的自验材料）：开工时 `check-replay.py changed-history` 对冻结 018 版本的复现输出（退出 0 且写入成功指针） | b3f1834c482b84f7b09d9b2f7e62dae0a855778152c5f6e4dba924d38aa4ef45 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/repro-before/relocation-before.txt | 第 19 轮新增（B 的自验材料）：开工时的搬移探针（根目录指回原工作区） | 37f5d818e20dc0d61ec4b126202369e80f8746ba0b00af5952cf75f2211aaf57 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/b-acceptance/repro-before/b-drive.py | 第 19 轮新增（B 的自验材料）：B 针对冻结 018 版本写的等价驱动（与评审者 `check-replay.py` 同样的重定向方式） | 9a3b47acb510319865186fe3a864ce9f14b5b6541f4a2edc82bfc744fad24281 |
| pir/2026-11-24-001-java-to-python/iterations/019/evidence/step1-status.md | 第 19 轮新增：更正后的步骤 1 现状 | 193167260a624990c94aeb0e62e3ababf0cf0a2fe98268469603c9011fa580c4 |
| runtime/python/tests/test_pir19_java_baseline_functions.py | 第 19 轮新增：回放侧纯函数的回归测试 | 0e310cf096e62a1ec7e04005a3c495b0dc64a061025ce370955a1cded3b8ddb9 |
| pir/2026-11-24-001-java-to-python/state.yaml | 第 19 轮修改：phase/status/next_action、`workspace.current_dirty_files`、`artifacts.implementation_report` | eae21d20d3cb0d2bb92ec18f6494cae8fdbc43f6ecc69505c214b61e37a6b3a0 |
| pir/2026-11-24-001-java-to-python/iterations/019/implementation-report.md | 第 19 轮新增：本文件 | 不自列 |

## 关键决策

- **修复版另放一轮目录，第 18 轮原样冻结。** 评审者的复现脚本固定读取 `018/evidence/review/` 与 018 的实现，冻结它才能让“修复前”始终可复现；第 19 轮的全部修正都在 `019/evidence/`，通过复制后修改得到。
- **第 18 轮的 Java 基线降级为非 replay 证据，起点如实重算。** 评审已证明它的判定工具会放行被改动的样本与漏跑的映射，所以不能作为实测依据。按修正后的规则，截至第 18 轮可回放的映射是 2 个而不是 11 个；本轮的 11 个是由修复版重新取得的。另有 7 个映射因测试误引（引用的测试实际请求的是兄弟路由）从“部分”降为“待采集”。
- **测试归属只认方法体内同动词、同完整路由的请求。** 首版校验器在整个测试类里按路径前缀匹配，兄弟路由互相命中。修复后每个测试项标明直接或间接，间接必须写明是哪个辅助方法发出的请求并由校验器解析该辅助方法核对。变量段位置上的字面兄弟路由（如用 `/custom-indicators/builtins` 充当 `/custom-indicators/{publicId}`）不算匹配。
- **状态与双端声明由证据派生，校验器独立重算。** 每条 replay 证据声明如何读取自己的结果（通过标记、禁止标记或 JSON 判定路径），只有脚本、结果、映射三者对应且结果为 PASS 的证据才能支撑实测或双端。
- **回放的判定不信任固定清单。** 每个场景模块声明每个克隆必须出现的步骤，判定逐克隆核对缺失、重复、未声明和无断言的步骤；任何差异、遗漏、失败或清理未确认都决定退出码。故障注入参数只作用于已记录的观测，判定逻辑对它一无所知。
- **受控的成功参照随批次交付。** 默认运行都与 `reference.json` 比较；“与上一个运行目录比较”的逻辑已删除，失败运行不可能成为后续判断的参考。参照只在通过全部内部闸门的运行上建立，与现有参照不一致时 `--establish-reference` 会拒绝覆盖，除非加 `--force`。建立参照的那次运行目录保留，参照里记录的结果摘要可以在它上面对账。
- **“同一基线制品”按源码树摘要和类摘要判定。** 不同机器重建的 JAR 字节摘要会不同（构建时间戳），类摘要相同即是同一基线；JAR 字节摘要是否一致只作信息记录。制品加载时核对固定的基线身份（提交、`git archive` 摘要、从 JAR 重算的类摘要、28 份迁移与仓库逐字节一致），不满足就在启动任何集群之前退出。
- **等价驱动只有一个重定向入口。** `run_java_baseline.redirect(runs_dir=…, latest_json=…, reference_json=…)`。首版在两个模块上暴露同名属性而入口只读其中一个，B 验收时踩过这个坑。
- **残留进程只统计真正的 Java 进程。** 首版按文件名做全局匹配，B 的一条命令因为在命令行文本里提到了 JAR 路径而被判为残留进程，本应通过的运行变成失败。修复后读 `/proc`，要求可执行名是 `java` 且命令行含本次运行实际使用的 JAR 绝对路径。
- **导入项目包之前先把当前根放到搜索路径首位。** 项目 venv 里的 `tradepulse_runtime` 是可编辑安装，finder 记的是原工作区的绝对路径；复制出来的 venv 会悄悄从原工作区导入。修复版的入口都先插入当前根的 `runtime/python` 并断言解析路径在当前根内。

## 本轮必达结果自验

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| 必达 1 · 索引的契约与证据归属（AC-1/3/4） | 仓库根：`index/build_evidence_index.py --as-of 18`、默认模式、`--check`；`index/check_evidence_index.py`；`checks/check_index.py`；`(cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/compat -p no:cacheprovider)`（路径前缀 `pir/2026-11-24-001-java-to-python/iterations/019/evidence/`） | 预期：重扫 19 个控制器、96 + 4 个映射并与冻结清单逐条相等；评审者的反例被拒；正常文件校验与重建通过；起止计数逐项推导。实测：三次构建退出 0/0/0（`NO-DRIFT`），校验器对两个索引文件退出 0；`check_index.py` 全部反例被拒、正例通过、240 条测试归属与 100 行响应的全行核查零异常。B 另用自写解析器独立核对（不复用交付的校验器）：237 条直接归属逐条在该方法体内找到同动词同路由的请求，3 条间接归属的辅助方法确实存在并被调用；100 行的响应 DTO 与 record 组件名一致；按证据重算状态与双端声明，与索引零出入；B 自建的 24 个反例全部被拒、2 个正例被接受。Agent 工具列表字段为 `items`；回测详情不再列任何测试；契约回归 2 passed；批次根清单 SHA-256 `09c6c5db…f89e4` 未变。 | PASS | `iterations/019/evidence/index/`、`checks/index-full.txt`、`checks/b-acceptance/index-*-output.txt` |
| 必达 2 · 11 项真实行为的断言（AC-1/2/3/4） | 仓库根：`java-baseline/run_java_baseline.py --label <名称>`；`checks/check-samples-fixed.py`；`checks/check-replay-gates.py` | 预期：旧 GET 允许跨进程换序，重复、缺项、多项、关键值变化可被识别；各步骤使用本次实际签发的令牌且脱敏覆盖两个克隆；JWT 解码的期望与判定一致；既有的认证拒绝/撤销、行情幂等/回滚、查询零写入零通知、写后 SQL 与通知验证保留。实测：评审者六项输入在修复版上全部呈现修复后的结果（3 条被如实计数且业务断言拒绝；克隆 B 取回自己的令牌值且四个原值全部被脱敏；头部多出 `typ` 或 `ver` 不符时判定为失败）。真实回放里构造出三种令牌情形（同一克隆两次同值、同一克隆两次异值、跨克隆异值），各克隆 20 次取值全部走本次签发值。闸门 14 个案例退出码逐一符合预期：参照被改、漏掉一个或两个克隆的整映射、只删断言、只删步骤、变更通知、多出未声明步骤均退出 1，对照与诱饵进程正例退出 0。B 的验收回放 11/11 通过、621 条断言零失败、克隆间零差异。 | PASS | `iterations/019/evidence/java-baseline/runs/`、`checks/check-samples-fixed-output.txt`、`checks/check-replay-gates-output.txt`、`checks/b-acceptance/equivalent-driver-results.txt` |
| 必达 3 · 独立执行、退出码与交接（AC-1/3/4） | 仓库根：“建议评审重点”里的命令；`checks/relocation-check.py`；`checks/redirect-demo.py` | 预期：两克隆齐备且正常时退出 0；更改冻结样本、变更通知、漏掉映射的步骤或断言时经实际入口非零且原因可定位，之前的成功指针与参照仍有效；失败运行不成为参考；构建、制品选择、场景与历轮公共驱动从当前工作区解析；另一路径的副本可独立完成构建、索引与回放。实测：经 `main()` 真实入口的 14 个案例每次的退出码、指针前后、参照前后、清理结果都有记录。B 用 `redirect()` 写的等价驱动在终版上复跑：对照退出 0；重建 JAR（字节摘要不同、类摘要相同）退出 0 且身份判定为一致；指向非 JAR 文件的自洽记录在创建运行目录之前干净退出 1；改参照退出 1、指针不写、参照字节不变；在第二次送验版上另验证了改参照状态码、只改通知数、翻转一条断言、改 SQL 快照均退出 1，与现有参照不一致时 `--establish-reference` 拒绝而 `--force` 才替换，诱饵进程存活期间运行不受影响。B 的搬移副本不含旧 `target/` 制品，用私有临时目录强制真实 Maven 构建，回放 11/11 且与参照一致，索引工具在副本内通过，根目录与包路径都解析在副本内。implementer 的搬移验证同样通过。B 验收回放推进指针后索引仍无漂移。 | PASS | `iterations/019/evidence/checks/relocation-check-output.txt`、`checks/b-acceptance/relocation-final.*`、`checks/b-acceptance/equivalent-driver-results.txt` |

补充复验：`(cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/compat tests/test_pir19_java_baseline_functions.py -p no:cacheprovider)` → 25 passed（23 个本轮新增的回归用例加 2 个契约清单用例），退出 0。脱敏：B 的验收回放用运行期 49 个敏感值对 12 个落盘文件独立复扫零命中。未运行：全量 pytest、Java Maven 测试套件、制品构建的联网路径（见“未解决问题与风险”）。

## 阶段进度

本轮推进的是原方案步骤 1“冻结基线”的可信度：回放能可靠指出错项与漏项，索引能区分有效证据与待采集项。

| 指标 | 本轮起点 | 送审时 | 说明 |
|---|---|---|---|
| 本轮必达项 | 0/3 | 3/3 | 三项均有 PASS 证据 |
| 静态方法/路径 | 100/100 | 100/100 | 19 个控制器、96 公共 + 4 内部，重扫与冻结清单逐条相等 |
| 有回放记录的 Java 映射 | 2/100 | 11/100 | 起点按修正后的规则重算：第 18 轮自报的 11 个因判定工具不可信而不计入 |
| 只有测试源码或部分证据 | 88/100 | 79/100 | 7 行因测试误引在第 18 轮被错记为有测试，已纠正 |
| 完全没有样本 | 10/100 | 10/100 | 含上行的 7 个与原先的 3 个 |
| Python 已注册 | 31/100 | 31/100 | 仅表示路由存在 |
| 已做双端行为对照的完整映射 | 2/100 | 2/100 | 通用 Crypto 的 `POST /candles` 与 `POST /checkpoints`；口径限于已登记、可重复执行且结果为 PASS 的完整对照 |
| 整项发版验收 | 0/7 | 0/7 | 本轮不交付发版项 |

步骤 1 的退出条件不变：“100 个映射都能追溯到源方法、输入、预期和测试”已满足；“Java 先产出可回放的观测结果”为 11/100。仍待满足：其余 89 个映射的可回放样本（行情/分类/自选/指标及自定义指标 36，策略/订阅/Book/回测 26，PAPER/交易所 15，Agent 12），密文、回测等固定样本，以及 WS、SSE、MCP 的真实传输样本和其余三类事件通道。

## 相对于提示词的偏离

- 实施按 AGENTS.md 的委派规则交给 `implementer` 子智能体（索引与回放各一个），主会话（B）负责执行验收并亲自复跑。这是会话内的分工，不改变派工的交付范围。
- 回放侧的 implementer 中途因使用上限中断一次。B 核对现场后让它从中断处继续，没有重做已完成的部分；中断期间工作区没有残留进程或半成品运行。
- 证据按 `index/`、`java-baseline/`、`checks/`、`checks/b-acceptance/` 分目录存放。B 的自验材料（等价驱动、独立核对脚本、搬移复跑日志、开工时的复现记录）一并归档在批次里。
- `java-baseline/runs/` 保留四次运行：建立参照的那次、implementer 的两次最终运行，以及 B 的验收复跑（`latest.json` 由脚本生成，指向验收复跑）。
- 在 `runtime/python/tests/` 新增了一个回归测试文件。派工允许在需要时补公共驱动回归；回放的判定、归一化与令牌登记都是纯函数，适合直接做单元回归。
- implementer 的搬移验证命中了本机的制品缓存；B 的搬移复跑用私有临时目录强制真实构建，覆盖了“缓存不可用时按基线构建”的路径。

## 未解决问题与风险

- 其余 89 个映射仍没有可回放的 Java 基线；其中 10 个映射连测试源码都没有（清单见 `evidence-index.json` 中状态为 pending 的行）。
- 第 18 轮的基线回放及其运行目录保留为冻结的历史记录，但不再作为任何映射的实测依据。
- 构建不是字节级可复现的：每次重建的 JAR 字节摘要都不同。基线身份以源码树摘要和类摘要为准，这一点已写入工具与文档；评审者若按 JAR 字节摘要比对会得到“不一致”，这是预期内的。
- 上一轮记录的 Java 行为事实继续有效：注册请求两个字段同时非法时，Bean Validation 先报哪个字段在不同 JVM 实例间不稳定；415 与坏 JSON 返回的是 Spring 默认错误体；access token 的 JWT 头部没有 `typ`；旧 Binance Futures 检查点 GET 的数组顺序没有跨 JVM 契约；V2 迁移固定插入一个默认用户。
- 复制出来的 venv 会从原工作区导入 `tradepulse_runtime`。本轮交付的入口已经处理，但今后任何新的脚本如果在搬移环境里导入项目包，都要先做同样的处理。
- 运行目录下的 `*.log`（Java 与 PostgreSQL 日志，已脱敏）受 `.gitignore` 的 `*.log` 规则忽略，将来提交批次时不会入库；机读结果不受影响。
- 未运行：全量 pytest、Java 的 Maven 测试套件、制品构建的联网路径。本机具备运行 Maven 测试的条件，它仍是把“只有测试源码”升级为“有运行记录”的低成本途径。
- Java 与 Python 之间的跨端认证对照仍只有第 5 轮的评审文本，没有可复跑入口。

## 建议评审重点

从仓库根执行（入口与说明见 `iterations/019/evidence/README.md`；回放约 55 秒，会启动一次性 PG16 与三个 Java 实例，结束后自行清理；成功后覆写 `latest.json` 并在 `runs/` 下新增一个目录）：

```sh
E=pir/2026-11-24-001-java-to-python/iterations/019/evidence
P=runtime/python/.venv/bin/python
$P -B $E/index/build_evidence_index.py --check
$P -B $E/index/check_evidence_index.py
$P -B $E/checks/check_index.py
$P -B $E/java-baseline/run_java_baseline.py --label reviewer-rerun
$P -B $E/checks/check-replay-gates.py
$P -B $E/checks/redirect-demo.py
$P -B $E/checks/check-samples-fixed.py
$P -B $E/checks/relocation-check.py
(cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/compat tests/test_pir19_java_baseline_functions.py -p no:cacheprovider)
```

- 回放之后重跑索引的漂移检查，应仍无漂移。
- 评审者第 18 轮的三个复现命令（`018/evidence/review/` 下的 `check-samples.py`、`check-replay.py control`、`check-replay.py changed-history`）仍会显示 018 的缺陷，因为它们固定读取冻结版本；修复后的对应结果在 `019/evidence/checks/` 与 `019/evidence/checks/b-acceptance/repro-before/` 的旁边可以逐项对照。
- 等价驱动请走 `run_java_baseline.redirect()`，示范在 `checks/redirect-demo.py`。
- 索引里每行的 `java_tests` 与 `response` 都可以抽查：打开对应测试方法或 DTO 的 record 声明核对。
- 步骤 1 验收后的首项候选仍是旧 Binance Futures 检查点 GET 的 Python 实现与双端验收，其 Java 样本已在基线中。
