# Qeubee / Bloomberg / Tradeweb 等金融工具调研笔记

> 日期：2026-12-18  
> 状态：仅记录，暂不采购、不接入  
> 背景：短视频中看到国内交易员使用 Qeubee、海外交易员使用 Bloomberg，以及 Tradeweb；后续有时间再研究。
> 说明：以下为方向性记录，具体产品覆盖、价格、API、授权与接入条件需以后向厂商/机构核实。

---

## 1. 一句话结论

**结合 Tradeweb 来看，这三类更偏“债券/固收/机构交易生态”，不是当前 TradePulse 加密趋势 + SMC 平台的必需工具。**

```text
Qeubee    ≈ 国内债券/固收资讯、报价、行情终端
Bloomberg ≈ 全球金融数据/新闻/分析/沟通/部分执行的综合终端
Tradeweb  ≈ 固收电子交易平台/网络（机构级成交场所）
```

典型债券交易员搭配：

```text
Qeubee 看国内债市/资金面/报价
+ Bloomberg 看全球宏观/跨资产/机构沟通
+ Tradeweb 做海外债券电子成交
```

---

## 2. 三者定位

| 工具 | 本质 | 强项 | 局限 |
| --- | --- | --- | --- |
| Qeubee | 国内固收/金融市场资讯与报价终端 | 中文债市资讯、机构报价、国内宏观/资金面 | 加密/全球多资产/海外执行覆盖有限；具体 API 与授权待核实 |
| Bloomberg Terminal | 全球金融机构级综合终端 | 全球行情、新闻、宏观、跨资产、研报、聊天、分析、部分执行、数据 API | 贵；机构流程重；对加密 SMC/短线微结构没有特殊优势 |
| Tradeweb | 固收等资产的电子交易平台/网络 | 债券、利率、信用、ETF、货币市场机构电子成交；RFQ/流式报价/组合交易等 | 不是通用看盘/SMC 软件；机构准入、合规、FIX/API、交易对手流程要求高 |

---

## 3. 对 TradePulse 当前阶段的作用

当前主线：

```text
加密 + 趋势 + SMC
+ 多周期组合
+ 行情回放/截图
+ 回测
+ PAPER/LIVE 执行与风控
```

### 直接帮助：小

- Qeubee / Bloomberg / Tradeweb 都不能直接提升趋势 + SMC 的胜率。
- 终端解决“信息优势”，不解决“策略、仓位、风险、执行”。
- Tradeweb 更不是普通 K 线/图表分析工具。

### 可能间接有帮助的地方

1. **宏观/事件风险过滤**：CPI、非农、FOMC、议息、重要新闻 → 黑名单/降仓/只减仓。
2. **信息校验**：重大新闻、交易所维护、监管事件、跨资产风险偏好。
3. **未来业务扩展**：
   - 如果做国内债券/固收：Qeubee 值得研究。
   - 如果做机构多资产：Bloomberg / LSEG Workspace / FactSet 是机构生态。
   - 如果做海外债券电子交易：Tradeweb / MarketAxess 属于成交场所。
4. **机构客户/合规要求**：只有业务需要时才采购，不是技术栈默认项。

---

## 4. 现阶段推荐的数据/工具优先级

```text
第一优先：交易所原生行情/交易 API（Binance / OKX / DeepCoin）
第二优先：自己的回放、回测、风控、执行
第三优先：CoinGlass（资金费率/OI/爆仓）
第四优先：TradingView（看图和验证）
第五优先：宏观日历（Trading Economics / Investing / 金十）
第六优先：链上/机构数据（CryptoQuant / Glassnode / Kaiko / Tardis）
最后才考虑：Bloomberg / Qeubee / Tradeweb / Wind 等终端或机构网络
```

---

## 5. 同类/替代工具清单

### 国内固收/金融终端

- Qeubee
- Wind
- 东方财富 Choice
- 同花顺 iFinD

### 海外综合终端

- Bloomberg Terminal
- LSEG Workspace（原 Refinitiv）
- FactSet
- S&P Capital IQ
- Koyfin / TIKR（轻量研究）

### 电子交易/固收交易网络

- Tradeweb
- MarketAxess
- 其他机构债券/利率电子交易平台

### 加密专用

- CoinGlass（衍生品/资金费率/爆仓）
- CryptoQuant / Glassnode（链上）
- Kaiko / Tardis / Amberdata（机构级历史数据）
- Exocharts / Bookmap / Sierra Chart（订单流/微观结构）
- TradingView（图表/回放/告警）

---

## 6. 以后有时间需要核实的问题

1. Qeubee 的具体覆盖范围：债券/股票/宏观？是否有 API/数据授权？
2. Bloomberg 的成本（席位费 + 数据授权 + API）与团队实际用量是否匹配？
3. Tradeweb 的准入条件、交易资产、合规、FIX/API、清算安排？
4. 是否真的要做国内固收/海外债券/机构多资产，还是继续专注加密？
5. 若只是补宏观事件过滤，是否用低成本日历 API 就能解决？
6. 是否要接入机构数据商，还是先用交易所原生数据 + 自建回放/回测？

---

## 7. 当前行动

- **不采购** Qeubee / Bloomberg / Tradeweb。
- **不接入**这些终端的 GUI/数据，避免成本、授权和依赖。
- 先继续完善：
  - 趋势 + SMC 可配置规则
  - 多周期场景库与回放截图
  - 回测/期望值/风控
  - DeepCoin 实盘与保护止损
- 以后若业务扩展到固收/机构多资产，再按上面的问题清单调研。

---

## 8. 一句话

**这三样是“固收/机构信息与交易生态”，不是当前加密策略平台的必需品。先做好自己的数据和执行，等业务需要再研究。**
