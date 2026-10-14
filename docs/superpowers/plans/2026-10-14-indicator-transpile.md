# 指标转译实现计划（Phase A：Pine v5 子集）

设计：[2026-10-14-indicator-transpile-design.md](../specs/2026-10-14-indicator-transpile-design.md)

1. **Python** `tradepulse_runtime/indicator_transpile.py`：词法（行式、续行）→ 语法（语句/表达式优先级）→ 降级（输入收集、ta/math 映射、元素级语义）→ 代码生成（helper 按需发射）；`transpile(source, dialect)` → `{status, sourceText, warnings, error}`，产物内部过 `validate_source`；AUTO 识别。
2. **通道**：`indicator_compute.py` CLI 增 mode=transpile；`main.py` 挂 `/v1/indicators/transpile`（token 依赖）。
3. **Java**：`CustomIndicatorController` 增 `POST /transpile`；`IndicatorRuntimeClient` 增 transpile（HTTP/子进程双通道）。
4. **前端**：指标页「导入转译」对话框（方言选择默认 AUTO、源码粘贴、转译按钮、警告黄条）→ 成功后编辑器预填源码+名称，走既有保存。
5. **验证**：pytest（构造级 + 闭环 + 语义比对）；Java MockMvc（200/FAILED/400/401）；`npm run build`；部署 E2E（RSI/MACD/BB 三份典型脚本端到端）。
6. **文档**：README/使用说明增节；提交推送。

不做（本刀）：LLM 通道、TDX、if/for/var 状态、request.security。
