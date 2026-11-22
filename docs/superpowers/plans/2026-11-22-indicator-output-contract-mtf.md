# 指标输出契约扩展与多周期取数 实施计划

- 关联设计：[2026-11-22-indicator-output-contract-mtf-design](../specs/2026-11-22-indicator-output-contract-mtf-design.md)
- 关联 API：[2026-11-22-indicator-output-contract-mtf-api](../api/2026-11-22-indicator-output-contract-mtf-api.md)
- 前置：本机工具链已就绪（`start-all.cmd` 可起 PG/后端/Python/前端；`env.ps1` 提供 `mvn-test`）

## 0. 总原则

1. **分阶段串行**，每阶段独立可验收、可回滚；前一阶段验收前不开下一阶段。
2. 契约先行：先改 Python 输出契约与校验，再改 Java DTO，最后改前端渲染。
3. 数值一致性用 **golden test** 守护（转译产物 vs Pyne vs TV 导出）。

---

## 阶段 P0：转译器补洞（0.5–1 天）

**目标**：16 例语料通过率从 62% 提到 ≥75%，不动数据库与前端。

| # | 任务 | 触点 | 验证 |
| --- | --- | --- | --- |
| 0.1 | 支持列表字面量 `[a, b]` 与 `[l, m] = [input.int(...), input.float(...)]` | `runtime/python/tradepulse_runtime/indicator_transpile.py`（表达式解析） | 布林带样例转译通过 |
| 0.2 | 补 `ta.vwap`、`math.sum`、`math.sum` 等价实现；清理白名单 | 同上（`_TA_MAP` / `_MATH`） | 单点探测脚本输出 OK |
| 0.3 | `plot(offset=n)` 实现真位移（当前仅告警并忽略） | 同上（codegen） | 位移线样例数值对齐手算 |
| 0.4 | 条件颜色 `color = cond ? color.a : color.b` 映射为分段着色，或明确降级并保留警告 | 同上 | 无「静默错误」，警告可见 |
| 0.5 | 扩充回归语料 | `runtime/python/tests/test_indicator_transpile.py` | `pytest -q` 全绿 |

**验收**：`pytest runtime/python/tests/test_indicator_transpile.py -q` 通过；16 例语料脚本输出通过率 ≥75%。

---

## 阶段 P1：转译器补块与状态（1–2 周）

**目标**：支持 `var/varip`、`:=`、`if/else`、`for/while`，SuperTrend 类指标可转译；语料通过率 ≥85%。

| # | 任务 | 要点 |
| --- | --- | --- |
| 1.1 | 语句块解析 | Pine 缩进块与 Python 同构；解析后按块生成 Python 语句 |
| 1.2 | `var` / `varip` | 生成模块级持久变量；跨 bar 保留（runner 已缓存模块命名空间） |
| 1.3 | `:=` 重赋值 | 映射为普通赋值；`var` 声明与首次赋值分开处理 |
| 1.4 | `for` / `while` | 生成 Python 循环；限制最大迭代次数（防死循环） |
| 1.5 | `[n]` 历史引用泛化 | 生成 `bars[-1-n]` 访问；越界返回 `None` 并按 `na` 传播 |
| 1.6 | `ta.supertrend` 等缺失函数 | 在生成的辅助函数库里实现（ATR + 状态机） |

**验收**：SuperTrend 转译产物在 300 根 BTCUSDT 1h 上与 Pyne 输出逐点 diff，最大相对误差 < 1e-9；语料通过率 ≥85%。

---

## 阶段 P2：输出契约 v2（2–3 天）

**目标**：`markers` / `bands` / `levels` 贯通 Python → Java → 前端。

| # | 任务 | 触点 |
| --- | --- | --- |
| 2.1 | Flyway `V29__custom_indicator_outputs.sql`：`ALTER TABLE custom_indicators ADD COLUMN outputs JSONB NOT NULL DEFAULT '{}'::jsonb` | `tradepulse-bootstrap/src/main/resources/db/migration/` |
| 2.2 | Python：META 校验 `outputs`（结构/key 唯一/上限），`_normalize_points` 扩展三种输出 | `runtime/python/tradepulse_runtime/indicator_compute.py` |
| 2.3 | Java：`CustomIndicator` 实体 + 请求/响应 DTO 加 `outputs`；`IndicatorRuntimeClient` 透传 | `indicator/domain`、`indicator/dto`、`indicator/service`、`IndicatorRuntimeClient.java` |
| 2.4 | 序列响应加 `markers/bands/levels`（缺失返回空数组） | `CustomIndicatorController` / `CustomIndicatorService` |
| 2.5 | 前端：类型定义 + 渲染（markers 用 series markers、levels 用 price line、bands 用 primitive 自绘） | `apps/web/src/features/indicators/`、`features/markets/components/CandleChart.tsx` |
| 2.6 | 指标编辑器：META 面板展示四类输出声明 | `apps/web/src/features/indicators/pages/IndicatorsPage.tsx` |

**验收**：手写一个「BOS/CHoCH + 订单块」的 SMC 子集指标（≤100 行 Python），在 K 线页可见标记与区间带；`mvn-test` 全绿。

---

## 阶段 P3：多周期取数（1–2 天）

**目标**：`ctx["tf"](interval)` 可用，`lookahead` 双模式可切换。

| # | 任务 | 触点 |
| --- | --- | --- |
| 3.1 | Java 侧按请求的 `tf` 集合加载/聚合高周期 bars 并下发 | `marketdata/service/CandleService`、`CustomIndicatorService` |
| 3.2 | Python 侧组装 `ctx["tf"]`（对齐到当前 bar；`strict` 仅已收盘） | `indicator_compute.py` |
| 3.3 | `lookahead` 参数贯通 API → Java → Python；回测/信号链路强制 `strict` | 同上 + `strategy_runner` 的指标 ctx |
| 3.4 | 数据不足时返回 `warnings`，不 5xx | Java + Python |
| 3.5 | 缓存键加入 `tfKey` / `lookahead` | `CustomIndicatorSeriesCache` |

**验收**：SMC 的 MTF 日/周/月高低点可在 1h 图上画出；`strict` 与 `tv` 两模式数值差异可解释、可对照。

---

## 阶段 P4（可选）：策略与完整子集

| # | 任务 | 说明 |
| --- | --- | --- |
| 4.1 | 「超级趋势」转成 Python 策略 | `on_bar` 维护方向/计数/持仓状态，输出 BUY/SELL/FLAT |
| 4.2 | SMC 子集补全 | 结构（BOS/CHoCH）+ 订单块 + FVG + EQH/EQL；砍掉 label/table 与多模式 |
| 4.3 | golden test 固化为回归用例 | 固定标的/周期/参数，三方数值对照 |

---

## 回归与验证

```powershell
. E:\Work\trade-pulse-toolchain\env.ps1
mvn-test                                   # Java 全量（应保持 231 通过）
& $env:PYTHONIOENCODING  # 已是 utf-8；pytest 需 UTF-8
python -m pytest runtime/python/tests -q   # Python 全量
```

- 前端：`npm run build` 目前在本机会因 esbuild 删临时文件被拦（环境问题），以 `npx tsc -b` + `vite dev` 验证。
- 每次改 Python 指标契约，必须同时更新 `docs/guides/custom-indicators-usage.md`。

## 回滚

| 阶段 | 回滚方式 |
| --- | --- |
| P0/P1 | 纯代码，`git revert` 即可 |
| P2 | V29 迁移不回滚数据（新增列有默认值）；Java/前端回退后旧字段仍可用 |
| P3 | `lookahead` 默认 `strict`，关闭 `ctx["tf"]` 即恢复单周期行为 |

## 风险

1. `ta.*` seed 与 TV 存在差异 → golden test 必须早建。
2. `lookahead=tv` 会产生未来函数 → 回测链路强制 strict。
3. light-charts 无原生 band → P2 若 primitive 受阻，评估换 KLineChart（需评估改造量）。
4. SMC 许可 CC BY-NC-SA 4.0，商用需自研替换。
