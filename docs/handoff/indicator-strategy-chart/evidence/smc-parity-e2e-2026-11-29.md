# SMC 对齐后的浏览器回归（2026-11-29 23:35）

命令：

```
E2E_WITH_SMC=1 node tests/browser/chart-studies.e2e.mjs \
  --base http://127.0.0.1:5173 --api http://127.0.0.1:8080
```

结果：**18 步全 PASS**（默认 15 步 + S13/S14/S15 三个 SMC 步骤）。

- `S13-smc-layer-in-page` 15 断言：lookahead 双层的 id / baseId / † / 点线 / 透明度、
  `firstVisibleTime >= confirmTime`；
- `S15-smc-history-left-edge` 10 断言：向左翻页、每页起点严格更早、跨页无重复 bar、
  历史里带对象、游标到尽头；
- `S14-smc-reconnect-objects` 8 断言：断线重连后对象仍在（允许 ≤20 次生命周期淘汰）。

说明：本轮把 SMC 默认值改成 TV 的（swingLength 50、Color Candles 关）、结构标签改英文
BOS/CHoCH、新增强/弱高低与订单块分组，这三步仍然全绿，说明没有破坏既有 AC-08/AC-09 行为。

证据：同目录 `smc-parity-e2e-2026-11-29.json`（完整 evidence.json 快照）。
