# 第 19 轮证据与入口 · 修复 Java 基线的证据索引与回放判定

本目录是第 19 轮（缺陷修复）的全部交付物。来源是第 18 轮正式评审的 CHANGES_REQUESTED（0/3，76/100；见 `../018/review-report.md` 末尾“第 18 轮正式评审”一节，发现 F1–F4 与历史盘点勘误）和活动派工 `../019/repair-prompt.md`。第 18 轮送审版本原样冻结在 `../018/`，本轮没有修改其中任何文件；修复版的工具、重新生成的索引和更正后的文档都在这里。

## 目录

| 位置 | 内容 |
| --- | --- |
| `index/` | 修复后的 100 个映射证据索引：构建器、校验器、语义标注、证据登记库、起点与末态索引、README（归属规则、证据分级、计数来源） |
| `java-baseline/` | 修复后的 Java 行为基线回放：制品构建、驱动、场景、受控成功参照 `reference.json`、成功指针 `latest.json`、运行目录、README |
| `checks/` | 反例与正例：索引侧 `check_index.py`；回放侧 `check-replay-gates.py`、`redirect-demo.py`、`check-samples-fixed.py`、`relocation-check.py`，及各自输出 |
| `checks/b-acceptance/` | 实施者 B 的自验材料：等价驱动、独立索引核对脚本、搬移复跑日志，以及开工时对冻结 018 版本的复现记录 |
| `step1-status.md` | 更正后的步骤 1 现状：存量核对、第 15 轮运行归属勘误、仍缺的固定样本、分母 |

仓库里另有一个新增文件 `runtime/python/tests/test_pir19_java_baseline_functions.py`，是回放侧纯函数的回归测试。

## 从仓库根执行的入口

```sh
E=pir/2026-11-24-001-java-to-python/iterations/019/evidence
P=runtime/python/.venv/bin/python

# 索引：漂移检查、校验、全部反例与正例
$P -B $E/index/build_evidence_index.py --check
$P -B $E/index/check_evidence_index.py
$P -B $E/checks/check_index.py

# 回放：正常运行（与随附参照比较；一致才退出 0 并推进 latest.json；约 55 秒）
$P -B $E/java-baseline/run_java_baseline.py --label reviewer-rerun
$P -B $E/checks/check-replay-gates.py      # 14 个反例与正例，经真实入口
$P -B $E/checks/redirect-demo.py            # 等价驱动示范：被改参照 → 退出 1
$P -B $E/checks/check-samples-fixed.py      # 评审者六项输入：冻结 018 与修复版并排
$P -B $E/checks/relocation-check.py         # 搬移验证（另一绝对路径副本）

# 回放之后重跑一次索引漂移检查，应仍无漂移
$P -B $E/index/build_evidence_index.py --check

# 回归
(cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/compat tests/test_pir19_java_baseline_functions.py -p no:cacheprovider)
```

- 制品缓存在系统临时目录下（`<tempdir>/pir19-java-baseline-<user>/`），不存在时先运行 `java-baseline/build_java_artifact.py`（从基线提交构建并核验身份）。
- 随批交付的 `reference.json` 是受控成功参照，通常不需要重建；`--establish-reference` 与现有参照不一致时会拒绝覆盖，只有加 `--force` 才替换。
- 写等价驱动时必须通过 `run_java_baseline.redirect(runs_dir=…, latest_json=…, reference_json=…)` 重定向输出；示范见 `checks/redirect-demo.py`。
- `018/evidence/review/` 里评审者的 `check-samples.py`、`check-replay.py` 固定读取冻结的 018 版本，它们会继续显示 018 的缺陷，这是设计如此。把同样的输入送入修复版的结果见 `checks/check-samples-fixed-output.txt`。

## 修复对照

| 评审发现 | 本轮改动 | 验证 |
| --- | --- | --- |
| F1 索引会给出错误的契约与通过依据 | Agent 工具列表字段改为 `items`；响应 DTO 与 record 组件由构建器机械提取并校验；测试归属只在该方法体内按动词和完整路由匹配，区分直接与间接；每条 replay 证据声明结果读取方式，只有 PASS 才支撑实测或双端；状态与双端声明由证据派生，校验器独立重算；018 基线降级为非 replay 证据 | `checks/check_index.py`；`checks/b-acceptance/index-*.py` 是 B 的独立核对 |
| F2 归一化丢失条目数和令牌身份 | 原始有序数组为主记录，重复、缺项、多项、关键值变化都是差异；令牌按（克隆, 步骤）取本次实际签发值；a38 的期望、实际、判定一致 | `checks/check-samples-fixed.py`；`check-replay-gates.py` |
| F3 样本有差异或漏跑时仍成功 | 映射状态从记录数据推导；退出码由全部闸门决定；受控成功参照；指针只在成功时推进；故障注入参数让反例经真实入口验证 | `checks/check-replay-gates.py`（14 个案例） |
| F4 搬移后仍指向原机 | 根目录从脚本位置推导；复用的第 9 轮驱动在加载后重定向；`--artifact` 生效并核对固定基线身份；旧 `target/` 制品可选；导入 `tradepulse_runtime` 前把当前根放到搜索路径首位并断言 | `checks/relocation-check.py`；`checks/b-acceptance/relocation-final.sh` |
| 历史盘点勘误 | 第 15 轮通过的是 `142416Z-e20094` 与 `144359Z-02652c`，5 项失败属于 `142047Z-dd9383`；两份 SUCCESS summary 是第 9 轮套件重跑；第 6 轮分类双端对照登记为不可复跑的评审记录 | `step1-status.md` |
