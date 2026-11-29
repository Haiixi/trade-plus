# B 的自验材料

本目录是第 19 轮实施者 B 在执行验收阶段自行产生的证据。B 的 `index-verifier.py`、`index-negatives-a.py`、`index-negatives-b.py` 是一套独立于交付校验器（`../check_index.py`、`../index/check_evidence_index.py`）的第二套实现：自写解析器、自建反例，不复用交付校验器的任何代码（`index-negatives-b.py` 只从同目录的 `index-verifier.py` 读取辅助函数）。两个实现结论一致。

## 文件清单

| 文件 | 用途 |
| --- | --- |
| `equivalent-driver.py` | B 的等价驱动：经 `run_java_baseline.redirect()` 重定向输出后调用真实 `main()`，覆盖 12 种驱动情形 |
| `equivalent-driver-results.txt` | 等价驱动已汇总的结果行（含代码版本标注与头部说明） |
| `relocation-final.sh` | B 的终版搬移复跑脚本：另一绝对路径副本、私有 TMPDIR 强制真实 Maven 构建 |
| `relocation-final-build.log` | 搬移副本里的构建输出 |
| `relocation-final-run.log` | 搬移副本里的回放输出（11/11 通过、与参照一致） |
| `index-verifier.py` | B 自写的索引独立核对脚本（自写解析器，逐方法体核对归属、独立重算状态与响应字段） |
| `index-verifier-output.txt` | 上一脚本在本仓库上的输出 |
| `index-negatives-a.py` | B 自建的索引反例第一组（14 个反例 + 1 个对照） |
| `index-negatives-a-output.txt` | 上一脚本输出，末行 `unexpected outcomes: 0` |
| `index-negatives-b.py` | B 自建的索引反例第二组（9 个反例 + 1 个对照） |
| `index-negatives-b-output.txt` | 上一脚本输出，10 行 `OK` |
| `repro-before/` | B 开工时对冻结 018 版本的复现记录：评审者 `check-samples.py`、`check-replay.py control`、`check-replay.py changed-history`（退出 0 且写入成功指针）、搬移探针（根目录指回原工作区），以及 B 针对冻结 018 写的等价驱动 `b-drive.py` |

## 代码版本归属

等价驱动结果的代码版本标注见 `equivalent-driver-results.txt` 头部：`b3-*` 为第 19 轮终版代码上的运行；`b2-*` 为第二次送验版代码上的运行，其中 control、artifact-rebuilt、artifact-foreign-jar、changed-reference 四项已在终版上以 `b3-*` 重跑。三个索引核对脚本的输出全部产生于第 19 轮终版代码；`repro-before/` 下的记录全部产生于冻结的第 18 轮送审版本。全部输出在归档时于本仓库重新运行核对脚本生成（`index-*-output.txt` 三个文件）。

## 敏感信息

归档时对本目录做过敏感信息模式扫描（JWT 三段式、bcrypt、32/48 位十六进制令牌、`Bearer` 后跟非别名值、`password`/`secret` 后跟具体值），0 命中；日志与输出中的 `<passwordA>` 之类别名占位符和 `change-password` 之类的路径名不属于命中。
