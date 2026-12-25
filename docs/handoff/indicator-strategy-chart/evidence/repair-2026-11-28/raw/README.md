# 原始证据（raw）

这里是从驱动/浸泡脚本直接落盘的原始 JSON，用来支撑 `../ac*.txt` 里的结论。都是未加工的原件，
只做了重命名；每一份的生成命令在下面写明，时间均为 2026-11-28/29（Asia/Shanghai）。

| 文件 | 内容 | 生成命令 |
| --- | --- | --- |
| `load-60-rounds.json` | 60 轮浸泡：60/60 投递、p50 769.2 ms、p95 890.3 ms、max 974.7 ms | `node apps/web/tests/browser/chart-load.mjs --api http://127.0.0.1:8080 --out <dir> --sessions 10 --bars 2000 --soak-rounds 60` |
| `load-150-rounds.json` | 150 轮浸泡：150/150、p95 926.3 ms、max 1,032 ms | 同上，`--soak-rounds 150` |
| `load-1200-rounds.json` | 1,200 轮（有界重读修复后）：1,200/1,200、0 错误、p95 780.1 ms | 同上，`--soak-rounds 1200` |
| `load-5000-rounds.json` | 5,000 轮（≈55 分钟，会话 touch 修复后）：完成 4,975、错误 1、p95 715.1 ms | 同上，`--soak-rounds 5000` |
| `load-before-read-bound.json` | 修复前同一 DB 规模 300 轮：p50 2,056 ms / p95 3,059 ms（对照） | 同上，`--soak-rounds 300`（旧代码） |
| `load-after-read-bound.json` | 修复后同一 DB 规模 300 轮：p50 600 ms / p95 653 ms | 同上，`--soak-rounds 300`（新代码） |
| `load-2000-rounds-token-expiry.json` | 2,000 轮中暴露 `401 Access token expired`（驱动侧问题）：`firstError` 字段可直接看到 | 同上，`--soak-rounds 2000` |
| `e2e-with-smc-18-steps.json` | 真实 Chrome E2E（`E2E_WITH_SMC=1`）18 步 / 205 断言的完整证据 | `E2E_WITH_SMC=1 node apps/web/tests/browser/chart-studies.e2e.mjs --out <dir> --base http://127.0.0.1:5173 --api http://127.0.0.1:8080` |

说明：

- `chart-load.mjs` 的 `steps.soak` 里含 `rounds / delivered / errors / reconnects / resets / firstError / all / firstHalf / secondHalf`；
  长跑时每 25 轮落盘一次，所以中断也有可用样本（`partialAtRound` 表示落盘时的轮次）。
- `e2e-with-smc-18-steps.json` 含每步耗时、每条断言、HTTP/WS 帧摘要与像素计数，文件较大（~330 KB）。
