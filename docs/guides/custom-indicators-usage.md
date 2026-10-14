# 自定义指标使用说明

> 面向最终用户。开发设计见 [设计文档](../superpowers/specs/2026-10-10-custom-indicators-design.md) · [API 文档](../superpowers/api/2026-10-10-custom-indicators-api.md)。

自定义指标让你用 **Python** 编写自己的技术指标，保存后在 K 线页的主图或副图上像内置指标（MA/MACD/KDJ）一样使用，支持自定义参数。

---

## 1. 快速开始（三分钟）

1. 登录后进入左侧导航 **「研究 → 指标」**（`/indicators`）—— 页面分两组：**基础指标**（系统内置 6 个，只读，按主图/副图分类）和**自定义指标**（你的 Python 指标）
2. 点 **「新建指标」** —— 编辑器已预填一个「收盘价均线」模板；表单上方选择 **适用图表**（副图/主图，切换会同步改写模板 META 的 `overlay`）
3. 改个名字（如 `我的MA`），点 **「试一试」** —— 显示 `✓ 校验通过`
4. 点 **「保存」** —— 列表出现绿色「可用」徽标（含「自定义」「主图/副图」分类徽标）
5. 打开任意 K 线页（如行情 → 加密货币 → BTC-USDT），在 **副图** 选择器里选 **「我的MA」** —— 图表下方出现你的指标曲线（基础指标 MACD/KDJ/RSI 与自定义指标同处一个选择器，「自定义」分组）
6. 模板带参数 `n`：选中后工具栏下方出现参数输入框，改成 `20` 回车，曲线即时重算

## 2. 指标源码结构

一个指标 = **`META` 声明 + `compute(ctx)` 函数**，二者缺一不可：

```python
META = {
    "overlay": False,          # False=副图独立坐标；True=主图叠加（共享价格轴）
    "warmup": 50,              # 计算 warmup bar 数（默认 250，上限 5000）
    "params": [                # 参数面板自动生成，最多 8 个
        {"key": "n", "type": "int", "default": 5, "min": 2, "max": 100},
    ],
    "series": [                # 输出序列声明（前端按此渲染），1..6 条，key 唯一
        {"key": "avg", "type": "line", "color": "#f0b90b"},
    ],
}

def compute(ctx):
    bars = ctx["bars"]          # 最近 limit+warmup 根 K 线，旧→新排序
    n = int(ctx["params"]["n"]) # 用户在参数面板输入的值（缺省用 default）
    out = []
    for i in range(len(bars)):
        if i + 1 < n:
            continue
        window = [float(b["close"]) for b in bars[i + 1 - n : i + 1]]
        out.append({"openTime": bars[i]["openTime"], "values": {"avg": sum(window) / n}})
    return out
```

### META 字段速查

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `overlay` | bool | 主图叠加（true，共享价格轴，适合均线类）/ 副图独立窗格（false，适合 KDJ/量能类） |
| `warmup` | int | 预热 bar 数：图表要 300 根时系统实际喂 300+warmup 根，给滑动窗口留余量 |
| `params[].key/type/default/min/max/step` | — | `type` 支持 `int`/`float`；面板按 min/max 校验；key 不可用 `instrumentId`/`interval`/`limit`（保留字） |
| `series[].key/type/color` | — | `type` 支持 `line`（折线）/ `histogram`（柱状）；`color` 可省略；主图上的 histogram 自动用独立底部轴（不压扁价格） |

### compute(ctx) 契约

- **ctx.bars**：`[{openTime, open, high, low, close, volume}]`，全部是**字符串**（用 `float(b["close"])` 转），旧→新排序
- **ctx.params**：`{参数key: 数值}`，int 参数保持整数
- **返回**：`[{"openTime": <必须原样取自某根 bar>, "values": {序列key: 数值}}]`
  - `openTime` 必须复制输入 bars 的值（保证与 K 线时间轴对齐），不得自行构造
  - `values` 的 key 必须在 `series` 里声明过；某根 bar 想留空就缺省该 key（画成断线）
  - 数值输出保留完整精度；`inf`/`nan` 会被丢弃为缺口

## 3. 可用能力与限制

**可用**：白名单内置函数（`len/min/max/sum/abs/round/sorted/enumerate/zip/range/list/dict/tuple/set/map/filter/reversed/any/all/divmod/pow/float/int/str/isinstance` 等）+ `math` 模块全套（`math.sqrt/log/exp/fabs/…`）+ 常用异常类（`ValueError/TypeError/ZeroDivisionError/…`）。

**限制**（违反会在保存时被拒绝并提示）：
- ❌ 禁止 `import` 任何模块
- ❌ 禁止双下划线属性访问（如 `__class__`、`__globals__`）—— 沙箱逃逸防护
- ❌ 单次计算墙钟超时默认 5 秒（环境变量 `INDICATOR_EXEC_TIMEOUT`）
- ❌ 源码 ≤256KB；输出点数 ≤ 输入 bar 数；单个值字符串 ≤64 字符
- ⚠️ 分时（1 分钟）模式下自定义指标不可用（无 candles 支撑），会自动回落 MACD

## 4. 保存、试跑与排错

- **「试一试」**：只校验不落库 —— 语法 → META 结构 → **合成数据试跑**，运行错误会带**行号**提示（如 `dry-run failed (line 12): division by zero`）
- **「保存」**：同样校验后落库；校验失败也保存，但状态为红色「校验失败」，修复源码重新保存即恢复「可用」
- 常见报错对照：

| 报错 | 原因 |
| --- | --- |
| `indicator source must define compute(ctx)` | 缺 compute 函数 |
| `META must be a literal dict` | META 里有表达式/变量，必须全是字面量 |
| `imports are not allowed` | 删除 import，用白名单函数或 math |
| `dunder attribute access not allowed` | 用到了双下划线属性 |
| `points[i].openTime must be copied from ctx bars` | openTime 必须取 `bars[i]["openTime"]` |
| `dry-run failed (line N): …` | 运行期错误，按行号修 |
| 图表上方红字 `指标计算失败 — …` | 保存时的合成数据没触发、真实数据才暴露的错误（如除零、索引越界） |

## 5. 复制指标（改参数最快的路子）

- **复制基础指标**：指标页「基础指标」行点 **「复制」** → 面板里直接改参数（如 MA 的 fast/mid/slow 改成 10/30/60）→「创建副本」→ 得到一个参数化的自定义指标（Python 源码，算法忠实复刻内置版），可继续编辑算法
- **复制自定义指标**：「自定义指标」行点「复制」→ 改各参数默认值（写入副本源码 META）→ 创建后自动打开编辑器
- 副本与原指标完全独立（各自的源码/参数），改名建议带区分

## 7. 更多示例

**量能柱 + 均量线（副图，双序列）**

```python
META = {
    "overlay": False, "warmup": 30,
    "params": [{"key": "n", "type": "int", "default": 10, "min": 2, "max": 200}],
    "series": [
        {"key": "volMa", "type": "line", "color": "#f0b90b"},
        {"key": "vol", "type": "histogram", "color": "#8aa2b8"},
    ],
}

def compute(ctx):
    bars, n = ctx["bars"], int(ctx["params"]["n"])
    out = []
    for i, b in enumerate(bars):
        point = {"openTime": b["openTime"], "values": {"vol": float(b["volume"])}}
        if i + 1 >= n:
            window = [float(x["volume"]) for x in bars[i + 1 - n : i + 1]]
            point["values"]["volMa"] = sum(window) / n
        out.append(point)
    return out
```

**KDJ 风格三线（副图）**：参考内置 KDJ 算法（9/3/3），用 `max()/min()` 滚动窗口实现 RSV → K/D/J 平滑即可；`series` 声明三条 line。

**价格通道上主图**：`"overlay": True`，序列输出上/中/下轨三条 line，颜色区分。

## 8. 直接调 API（可选）

```bash
TOKEN=$(curl -s -X POST http://localhost:8080/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"…","password":"…"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["accessToken"])')

# 创建
curl -X POST http://localhost:8080/api/v1/custom-indicators \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"我的MA","sourceText":"META = …"}'

# 计算序列（参数 n 作为 query 传入）
curl "http://localhost:8080/api/v1/custom-indicators/{publicId}/series?instrumentId=BINANCE:SWAP:BTC-USDT&interval=15m&limit=300&n=10" \
  -H "Authorization: Bearer $TOKEN"
```

## 9. 数据与运维说明

- 计算**每次现算**、不落库（与内置指标 GET 路径一致）；单请求超时 5s
- Python Runtime 与 Java 之间 HTTP 优先、子进程兜底；两者用 `TRADEPULSE_RUNTIME_TOKEN` 共享密钥防护（`/etc/tradepulse/tradepulse.env`）
- 沙箱为进程内受限执行（与策略 runner 同模式）：静态 AST 防护 + 白名单 + 超时；理论上的深度隔离（子进程/容器级）规划在 Phase III

## 10. 后续（Phase II/III）

AI 问答生成指标（Agent `create_indicator` 工具）、策略代码内引用指标、计算缓存、TDX 通达信公式转译、选股/预警联动、指标广场分享 —— 见路线图 Backlog。
