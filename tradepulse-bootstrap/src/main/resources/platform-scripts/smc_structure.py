"""SMC 结构层（AC-08）：swing / internal BOS、CHoCH 与订单块生命周期。

按计划 §4 的默认视图移植：以「枢轴确认」判定结构，方向翻转区分 BOS（顺势突破）与
CHoCH（逆势翻转）；突破发生时把突破前最后一根反向蜡烛记成订单块，随后按价格是否
回踩（mitigated）与是否被反向收盘击穿（invalidated）更新，失活后删除。

对象与事件都带稳定 ID：同一个对象在后续 bar 上重发即更新（价格、状态、失效时间），
``status="deleted"`` 表示撤销——宿主会把它从快照里移除，且同一会话内不允许复活，
这样「历史被更正后对象消失」与「重连重建同一集合」都能成立。

对象生命周期（登记表只增不删会撞宿主 2000 上限）：
- 前日/周/月高低只保留「当前生效的一组」，换周期时把上一组（含前视层）撤掉；
- 溢价/折价/均衡只保留最近一个摆动区间的一组；
- 摆动点被突破后带 ``invalidateTime``（画到突破 bar 为止），每个 (scope, side) 只保留
  最近 ``maxSwingPoints`` 个，超出的最旧对象撤掉；
- 结构线（BOS/CHoCH）是有限线段：锚在被突破的摆动点、止于突破 bar，全局只保留最近
  ``maxStructureLines`` 条；
- 等高/等低带全局只保留最近 ``maxEqualZones`` 条（两个 scope 合计），超限撤掉最旧的。

图层只使用当前可见的历史窗口（``ctx["bars"]``），不看未来的 bar：枢轴必须等右侧
``len`` 根收盘后才确认，确认时间记在 ``confirmTime``，锚点时间记在 ``anchorTime``。
沙箱只允许 META 和 init/step 出现在顶层，因此所有辅助函数都定义在 ``step`` 内。

TV / LuxAlgo SMC 展示对齐（对照 docs/references/indicator/SMC.txt 与 6 张设置截图）：
- META["params"] 按 TV 的 8 个分组（smart/internal/swing/blocks/equal/fvg/levels/zones）
  精确排列可见参数，全部带 ``group``/``groupLabels``/``labels``/``tooltip``（内联组合带
  ``inline``）；旧参数（internalLength/maxOrderBlocks/lookaheadPreview 等）标
  ``hidden`` 保留兼容，``lookaheadPreview`` 默认 0（TV 无前视层）。
- internal 被突破位与 swing 同价时整段跳过内部突破（SMC.txt 的 ``internalHigh !=
  swingHigh``），避免与摆动结构重复画线；
- 摆动点默认不画横线：只有 ``showSwingsPoints`` 打开时才为 swing 枢轴发射
  ``meta={"pointOnly": True}`` 的干净标签对象（HH/HL/LH/LL）；
- 强/弱高低点跟随 trailing extremes：swing 枢轴确认时重置区间，随后每根 bar 滚动更新，
  实线 + ``extendRight``（SMC.txt L718-719 / drawHighLowSwings）；
- 溢价/折价/均衡锚定 trailing 区间，按 TV 的 5% 窄带几何原地更新（固定 id，永不删除）；
- 等高/等低受 ``showEqualHighsLows`` 控制，点线连接两枢轴、标签按 ``labelLang``；
- 订单块按 LuxAlgo ``storeOrdeBlock``：在被突破枢轴到突破 bar 的窗口内，高波动 bar
  上下影互换后看涨取 parsedLow 最低、看跌取 parsedHigh 最高；
- FVG 自动阈值用中间那根 bar 的涨跌幅对比累计均值 ×2（drawFairValueGaps）；
- 前日/周/月高低锚定周期内极值 bar 的 ``highTime``/``lowTime``，向右延伸（drawLevels）。
"""

META = {
    "schemaVersion": 2,
    "kind": "strategy",
    "name": "SMC 结构 · Smart Money Concepts",
    "overlay": True,
    "warmup": 60,
    "params": [
        # ------------------------------------------------------------------
        # 1. SMART MONEY CONCEPTS / 聪明钱概念
        # ------------------------------------------------------------------
        {"key": "mode", "type": "enum", "options": ["Historical", "Present"], "default": "Historical",
         "group": "smart", "groupLabels": {"zh": "聪明钱概念", "en": "SMART MONEY CONCEPTS"},
         "labels": {"zh": "模式", "en": "Mode"},
         "tooltip": {"zh": "显示历史结构，或只显示最近的结构",
                     "en": "Allows to display historical Structure or only the recent ones"},
         "optionLabels": {"Historical": {"zh": "历史", "en": "Historical"},
                          "Present": {"zh": "当前", "en": "Present"}}},
        {"key": "styleMode", "type": "enum", "options": ["Colored", "Monochrome"], "default": "Colored",
         "group": "smart", "groupLabels": {"zh": "聪明钱概念", "en": "SMART MONEY CONCEPTS"},
         "labels": {"zh": "配色风格", "en": "Style"},
         "tooltip": {"zh": "指标配色主题", "en": "Indicator color theme"},
         "optionLabels": {"Colored": {"zh": "彩色", "en": "Colored"},
                          "Monochrome": {"zh": "单色", "en": "Monochrome"}}},
        {"key": "colorCandles", "type": "bool", "default": False,
         "group": "smart", "groupLabels": {"zh": "聪明钱概念", "en": "SMART MONEY CONCEPTS"},
         "labels": {"zh": "蜡烛着色", "en": "Color Candles"},
         "tooltip": {"zh": "按结构趋势给蜡烛着色", "en": "Color candles by the structure trend"}},
        # ------------------------------------------------------------------
        # 2. REAL TIME INTERNAL STRUCTURE / 实时内部结构
        # ------------------------------------------------------------------
        {"key": "showInternal", "type": "bool", "default": True,
         "group": "internal", "groupLabels": {"zh": "实时内部结构", "en": "REAL TIME INTERNAL STRUCTURE"},
         "labels": {"zh": "显示内部结构", "en": "Show Internal Structure"},
         "tooltip": {"zh": "显示内部市场结构", "en": "Display internal market structure"}},
        {"key": "internalBullFilter", "type": "enum", "options": ["All", "BOS", "CHoCH"], "default": "All",
         "group": "internal", "groupLabels": {"zh": "实时内部结构", "en": "REAL TIME INTERNAL STRUCTURE"},
         "inline": "ibull",
         "labels": {"zh": "看涨结构", "en": "Bullish Structure"},
         "tooltip": {"zh": "显示哪些看涨内部突破", "en": "Internal bullish breaks to display"},
         "optionLabels": {"All": {"zh": "全部", "en": "All"},
                          "BOS": {"zh": "仅 BOS", "en": "BOS"},
                          "CHoCH": {"zh": "仅 CHoCH", "en": "CHoCH"}}},
        {"key": "internalBullColor", "type": "color", "default": "#089981",
         "group": "internal", "groupLabels": {"zh": "实时内部结构", "en": "REAL TIME INTERNAL STRUCTURE"},
         "inline": "ibull",
         "labels": {"zh": "看涨颜色", "en": "Bullish Color"},
         "tooltip": {"zh": "看涨内部结构颜色", "en": "Internal bullish structure color"}},
        {"key": "internalBearFilter", "type": "enum", "options": ["All", "BOS", "CHoCH"], "default": "All",
         "group": "internal", "groupLabels": {"zh": "实时内部结构", "en": "REAL TIME INTERNAL STRUCTURE"},
         "inline": "ibear",
         "labels": {"zh": "看跌结构", "en": "Bearish Structure"},
         "tooltip": {"zh": "显示哪些看跌内部突破", "en": "Internal bearish breaks to display"},
         "optionLabels": {"All": {"zh": "全部", "en": "All"},
                          "BOS": {"zh": "仅 BOS", "en": "BOS"},
                          "CHoCH": {"zh": "仅 CHoCH", "en": "CHoCH"}}},
        {"key": "internalBearColor", "type": "color", "default": "#F23645",
         "group": "internal", "groupLabels": {"zh": "实时内部结构", "en": "REAL TIME INTERNAL STRUCTURE"},
         "inline": "ibear",
         "labels": {"zh": "看跌颜色", "en": "Bearish Color"},
         "tooltip": {"zh": "看跌内部结构颜色", "en": "Internal bearish structure color"}},
        {"key": "confluence", "type": "bool", "default": False,
         "group": "internal", "groupLabels": {"zh": "实时内部结构", "en": "REAL TIME INTERNAL STRUCTURE"},
         "labels": {"zh": "共振过滤", "en": "Confluence Filter"},
         "tooltip": {"zh": "过滤不重要的内部结构突破",
                     "en": "Filter non significant internal structure breakouts"}},
        {"key": "internalLabelSize", "type": "enum",
         "options": ["tiny", "small", "normal"], "default": "tiny",
         "group": "internal", "groupLabels": {"zh": "实时内部结构", "en": "REAL TIME INTERNAL STRUCTURE"},
         "labels": {"zh": "内部标签字号", "en": "Internal Label Size"},
         "tooltip": {"zh": "内部结构标签字号", "en": "Internal structure label size"},
         "optionLabels": {"tiny": {"zh": "极小", "en": "Tiny"},
                          "small": {"zh": "小", "en": "Small"},
                          "normal": {"zh": "正常", "en": "Normal"}}},
        # ------------------------------------------------------------------
        # 3. REAL TIME SWING STRUCTURE / 实时摆动结构
        # ------------------------------------------------------------------
        {"key": "showSwing", "type": "bool", "default": True,
         "group": "swing", "groupLabels": {"zh": "实时摆动结构", "en": "REAL TIME SWING STRUCTURE"},
         "labels": {"zh": "显示摆动结构", "en": "Show Swing Structure"},
         "tooltip": {"zh": "显示摆动市场结构", "en": "Display swing market Structure"}},
        {"key": "swingBullFilter", "type": "enum", "options": ["All", "BOS", "CHoCH"], "default": "All",
         "group": "swing", "groupLabels": {"zh": "实时摆动结构", "en": "REAL TIME SWING STRUCTURE"},
         "inline": "sbull",
         "labels": {"zh": "看涨结构", "en": "Bullish Structure"},
         "tooltip": {"zh": "显示哪些看涨摆动突破", "en": "Swing bullish breaks to display"},
         "optionLabels": {"All": {"zh": "全部", "en": "All"},
                          "BOS": {"zh": "仅 BOS", "en": "BOS"},
                          "CHoCH": {"zh": "仅 CHoCH", "en": "CHoCH"}}},
        {"key": "swingBullColor", "type": "color", "default": "#089981",
         "group": "swing", "groupLabels": {"zh": "实时摆动结构", "en": "REAL TIME SWING STRUCTURE"},
         "inline": "sbull",
         "labels": {"zh": "看涨颜色", "en": "Bullish Color"},
         "tooltip": {"zh": "看涨摆动结构颜色", "en": "Swing bullish structure color"}},
        {"key": "swingBearFilter", "type": "enum", "options": ["All", "BOS", "CHoCH"], "default": "All",
         "group": "swing", "groupLabels": {"zh": "实时摆动结构", "en": "REAL TIME SWING STRUCTURE"},
         "inline": "sbear",
         "labels": {"zh": "看跌结构", "en": "Bearish Structure"},
         "tooltip": {"zh": "显示哪些看跌摆动突破", "en": "Swing bearish breaks to display"},
         "optionLabels": {"All": {"zh": "全部", "en": "All"},
                          "BOS": {"zh": "仅 BOS", "en": "BOS"},
                          "CHoCH": {"zh": "仅 CHoCH", "en": "CHoCH"}}},
        {"key": "swingBearColor", "type": "color", "default": "#F23645",
         "group": "swing", "groupLabels": {"zh": "实时摆动结构", "en": "REAL TIME SWING STRUCTURE"},
         "inline": "sbear",
         "labels": {"zh": "看跌颜色", "en": "Bearish Color"},
         "tooltip": {"zh": "看跌摆动结构颜色", "en": "Swing bearish structure color"}},
        {"key": "swingLabelSize", "type": "enum",
         "options": ["tiny", "small", "normal"], "default": "small",
         "group": "swing", "groupLabels": {"zh": "实时摆动结构", "en": "REAL TIME SWING STRUCTURE"},
         "labels": {"zh": "摆动标签字号", "en": "Swing Label Size"},
         "tooltip": {"zh": "摆动结构标签字号", "en": "Swing structure label size"},
         "optionLabels": {"tiny": {"zh": "极小", "en": "Tiny"},
                          "small": {"zh": "小", "en": "Small"},
                          "normal": {"zh": "正常", "en": "Normal"}}},
        {"key": "showSwingsPoints", "type": "bool", "default": False,
         "group": "swing", "groupLabels": {"zh": "实时摆动结构", "en": "REAL TIME SWING STRUCTURE"},
         "inline": "swings",
         "labels": {"zh": "显示摆动点", "en": "Show Swings Points"},
         "tooltip": {"zh": "在图上以标签显示摆动点", "en": "Display swing point as labels on the chart"}},
        {"key": "swingLength", "type": "int", "default": 50, "min": 2, "max": 200,
         "group": "swing", "groupLabels": {"zh": "实时摆动结构", "en": "REAL TIME SWING STRUCTURE"},
         "inline": "swings",
         "labels": {"zh": "摆动长度", "en": "Swings Length"},
         "tooltip": {"zh": "摆动枢轴左右各需要的 bar 数量", "en": "Bars on each side of the swing pivot"}},
        {"key": "showStrongWeak", "type": "bool", "default": True,
         "group": "swing", "groupLabels": {"zh": "实时摆动结构", "en": "REAL TIME SWING STRUCTURE"},
         "labels": {"zh": "显示强弱高低点", "en": "Show Strong/Weak High/Low"},
         "tooltip": {"zh": "在图上高亮最近的强/弱高低点",
                     "en": "Highlight recent strong/weak high and low points"}},
        # ------------------------------------------------------------------
        # 4. ORDER BLOCKS / 订单块
        # ------------------------------------------------------------------
        {"key": "showInternalOb", "type": "bool", "default": True,
         "group": "blocks", "groupLabels": {"zh": "订单块", "en": "ORDER BLOCKS"},
         "inline": "iob",
         "labels": {"zh": "内部订单块", "en": "Internal Order Blocks"},
         "tooltip": {"zh": "在图上显示内部订单块；右侧数字为显示数量",
                     "en": "Internal order blocks and how many to display"}},
        {"key": "internalObCount", "type": "int", "default": 10, "min": 1, "max": 30,
         "group": "blocks", "groupLabels": {"zh": "订单块", "en": "ORDER BLOCKS"},
         "inline": "iob",
         "labels": {"zh": "内部订单块数量", "en": "Internal OB Count"},
         "tooltip": {"zh": "图上保留的内部订单块数量", "en": "Number of internal order blocks on the chart"}},
        {"key": "showSwingOb", "type": "bool", "default": False,
         "group": "blocks", "groupLabels": {"zh": "订单块", "en": "ORDER BLOCKS"},
         "inline": "sob",
         "labels": {"zh": "摆动订单块", "en": "Swing Order Blocks"},
         "tooltip": {"zh": "在图上显示摆动订单块；右侧数字为显示数量",
                     "en": "Swing order blocks and how many to display"}},
        {"key": "swingObCount", "type": "int", "default": 5, "min": 1, "max": 30,
         "group": "blocks", "groupLabels": {"zh": "订单块", "en": "ORDER BLOCKS"},
         "inline": "sob",
         "labels": {"zh": "摆动订单块数量", "en": "Swing OB Count"},
         "tooltip": {"zh": "图上保留的摆动订单块数量", "en": "Number of swing order blocks on the chart"}},
        {"key": "obFilter", "type": "enum", "options": ["Atr", "Range"], "default": "Atr",
         "group": "blocks", "groupLabels": {"zh": "订单块", "en": "ORDER BLOCKS"},
         "labels": {"zh": "订单块过滤", "en": "Order Block Filter"},
         "tooltip": {"zh": "过滤高波动订单块的方法；数据较少时建议用累计平均波幅",
                     "en": "Method used to filter out volatile order blocks"},
         "optionLabels": {"Atr": {"zh": "ATR", "en": "Atr"},
                          "Range": {"zh": "累计平均波幅", "en": "Cumulative Mean Range"}}},
        {"key": "obMitigation", "type": "enum", "options": ["High/Low", "Close"], "default": "High/Low",
         "group": "blocks", "groupLabels": {"zh": "订单块", "en": "ORDER BLOCKS"},
         "labels": {"zh": "订单块失效判定", "en": "Order Block Mitigation"},
         "tooltip": {"zh": "选择用于订单块失效判定的价格", "en": "Select what values to use for order block mitigation"},
         "optionLabels": {"High/Low": {"zh": "高低点", "en": "High/Low"},
                          "Close": {"zh": "收盘价", "en": "Close"}}},
        {"key": "internalObBullColor", "type": "color", "default": "#3179F5",
         "group": "blocks", "groupLabels": {"zh": "订单块", "en": "ORDER BLOCKS"},
         "labels": {"zh": "内部看涨订单块", "en": "Internal Bullish OB"},
         "tooltip": {"zh": "内部看涨订单块颜色", "en": "Internal bullish order block color"}},
        {"key": "internalObBearColor", "type": "color", "default": "#F77C80",
         "group": "blocks", "groupLabels": {"zh": "订单块", "en": "ORDER BLOCKS"},
         "labels": {"zh": "内部看跌订单块", "en": "Internal Bearish OB"},
         "tooltip": {"zh": "内部看跌订单块颜色", "en": "Internal bearish order block color"}},
        {"key": "swingObBullColor", "type": "color", "default": "#1848CC",
         "group": "blocks", "groupLabels": {"zh": "订单块", "en": "ORDER BLOCKS"},
         "labels": {"zh": "看涨订单块", "en": "Bullish OB"},
         "tooltip": {"zh": "摆动看涨订单块颜色", "en": "Swing bullish order block color"}},
        {"key": "swingObBearColor", "type": "color", "default": "#B22833",
         "group": "blocks", "groupLabels": {"zh": "订单块", "en": "ORDER BLOCKS"},
         "labels": {"zh": "看跌订单块", "en": "Bearish OB"},
         "tooltip": {"zh": "摆动看跌订单块颜色", "en": "Swing bearish order block color"}},
        # ------------------------------------------------------------------
        # 5. EQH/EQL / 等高 / 等低
        # ------------------------------------------------------------------
        {"key": "showEqualHighsLows", "type": "bool", "default": True,
         "group": "equal", "groupLabels": {"zh": "等高 / 等低", "en": "EQH/EQL"},
         "labels": {"zh": "等高/等低", "en": "Equal High/Low"},
         "tooltip": {"zh": "在图上显示等高和等低", "en": "Display equal highs and equal lows on the chart"}},
        {"key": "equalBars", "type": "int", "default": 3, "min": 1, "max": 20,
         "group": "equal", "groupLabels": {"zh": "等高 / 等低", "en": "EQH/EQL"},
         "labels": {"zh": "确认根数", "en": "Bars Confirmation"},
         "tooltip": {"zh": "用于确认等高等低的 bar 数量",
                     "en": "Number of bars used to confirm equal highs and equal lows"}},
        {"key": "equalThreshold", "type": "float", "default": 0.1, "min": 0.0, "max": 0.5, "step": 0.01,
         "group": "equal", "groupLabels": {"zh": "等高 / 等低", "en": "EQH/EQL"},
         "labels": {"zh": "敏感度阈值", "en": "Threshold"},
         "tooltip": {"zh": "(0, 1) 区间内的敏感度阈值；越低结果越少但越可靠",
                     "en": "Sensitivity threshold (0, 1); lower = fewer but better"}},
        {"key": "equalLabelSize", "type": "enum",
         "options": ["tiny", "small", "normal"], "default": "tiny",
         "group": "equal", "groupLabels": {"zh": "等高 / 等低", "en": "EQH/EQL"},
         "labels": {"zh": "标签字号", "en": "Label Size"},
         "tooltip": {"zh": "等高等低标签字号", "en": "Equal high/low label size"},
         "optionLabels": {"tiny": {"zh": "极小", "en": "Tiny"},
                          "small": {"zh": "小", "en": "Small"},
                          "normal": {"zh": "正常", "en": "Normal"}}},
        # ------------------------------------------------------------------
        # 6. FAIR VALUE GAPS / 公允价值缺口
        # ------------------------------------------------------------------
        {"key": "showFvgs", "type": "bool", "default": True,
         "group": "fvg", "groupLabels": {"zh": "公允价值缺口", "en": "FAIR VALUE GAPS"},
         "labels": {"zh": "公允价值缺口", "en": "Fair Value Gaps"},
         "tooltip": {"zh": "在图上显示公允价值缺口", "en": "Display fair values gaps on the chart"}},
        {"key": "fvgAutoThreshold", "type": "bool", "default": True,
         "group": "fvg", "groupLabels": {"zh": "公允价值缺口", "en": "FAIR VALUE GAPS"},
         "labels": {"zh": "自动阈值", "en": "Auto Threshold"},
         "tooltip": {"zh": "过滤不显著的公允价值缺口", "en": "Filter out non significant fair value gaps"}},
        {"key": "fvgTimeframe", "type": "timeframe", "default": "",
         "group": "fvg", "groupLabels": {"zh": "公允价值缺口", "en": "FAIR VALUE GAPS"},
         "labels": {"zh": "时间周期", "en": "Timeframe"},
         "tooltip": {"zh": "公允价值缺口的计算周期", "en": "Fair value gaps timeframe"}},
        {"key": "fvgBullColor", "type": "color", "default": "#00FF68",
         "group": "fvg", "groupLabels": {"zh": "公允价值缺口", "en": "FAIR VALUE GAPS"},
         "labels": {"zh": "看涨缺口", "en": "Bullish FVG"},
         "tooltip": {"zh": "看涨缺口颜色", "en": "Bullish fair value gap color"}},
        {"key": "fvgBearColor", "type": "color", "default": "#FF0008",
         "group": "fvg", "groupLabels": {"zh": "公允价值缺口", "en": "FAIR VALUE GAPS"},
         "labels": {"zh": "看跌缺口", "en": "Bearish FVG"},
         "tooltip": {"zh": "看跌缺口颜色", "en": "Bearish fair value gap color"}},
        {"key": "fvgExtend", "type": "int", "default": 1, "min": 0, "max": 20,
         "group": "fvg", "groupLabels": {"zh": "公允价值缺口", "en": "FAIR VALUE GAPS"},
         "labels": {"zh": "延伸根数", "en": "Extend FVG"},
         "tooltip": {"zh": "缺口矩形向右延伸的 bar 数量",
                     "en": "How many bars to extend the FVG boxes on chart"}},
        # ------------------------------------------------------------------
        # 7. HIGHS & LOWS MTF / 多周期高低点
        # ------------------------------------------------------------------
        {"key": "showDailyLevels", "type": "bool", "default": True,
         "group": "levels", "groupLabels": {"zh": "多周期高低点", "en": "HIGHS & LOWS MTF"},
         "inline": "daily",
         "labels": {"zh": "日线", "en": "Daily"},
         "tooltip": {"zh": "显示前一日高低点", "en": "Show previous day high/low"}},
        {"key": "dailyLevelsStyle", "type": "enum", "options": ["solid", "dashed", "dotted"], "default": "solid",
         "group": "levels", "groupLabels": {"zh": "多周期高低点", "en": "HIGHS & LOWS MTF"},
         "inline": "daily",
         "labels": {"zh": "日线线型", "en": "Daily Line Style"},
         "tooltip": {"zh": "前日高低点线型", "en": "Previous day level line style"},
         "optionLabels": {"solid": {"zh": "实线", "en": "Solid"},
                          "dashed": {"zh": "虚线", "en": "Dashed"},
                          "dotted": {"zh": "点线", "en": "Dotted"}}},
        {"key": "dailyLevelsColor", "type": "color", "default": "#2962FF",
         "group": "levels", "groupLabels": {"zh": "多周期高低点", "en": "HIGHS & LOWS MTF"},
         "inline": "daily",
         "labels": {"zh": "日线颜色", "en": "Daily Color"},
         "tooltip": {"zh": "前日高低点颜色", "en": "Previous day level color"}},
        {"key": "showWeeklyLevels", "type": "bool", "default": True,
         "group": "levels", "groupLabels": {"zh": "多周期高低点", "en": "HIGHS & LOWS MTF"},
         "inline": "weekly",
         "labels": {"zh": "周线", "en": "Weekly"},
         "tooltip": {"zh": "显示前一周高低点", "en": "Show previous week high/low"}},
        {"key": "weeklyLevelsStyle", "type": "enum", "options": ["solid", "dashed", "dotted"], "default": "solid",
         "group": "levels", "groupLabels": {"zh": "多周期高低点", "en": "HIGHS & LOWS MTF"},
         "inline": "weekly",
         "labels": {"zh": "周线线型", "en": "Weekly Line Style"},
         "tooltip": {"zh": "前周高低点线型", "en": "Previous week level line style"},
         "optionLabels": {"solid": {"zh": "实线", "en": "Solid"},
                          "dashed": {"zh": "虚线", "en": "Dashed"},
                          "dotted": {"zh": "点线", "en": "Dotted"}}},
        {"key": "weeklyLevelsColor", "type": "color", "default": "#2962FF",
         "group": "levels", "groupLabels": {"zh": "多周期高低点", "en": "HIGHS & LOWS MTF"},
         "inline": "weekly",
         "labels": {"zh": "周线颜色", "en": "Weekly Color"},
         "tooltip": {"zh": "前周高低点颜色", "en": "Previous week level color"}},
        {"key": "showMonthlyLevels", "type": "bool", "default": True,
         "group": "levels", "groupLabels": {"zh": "多周期高低点", "en": "HIGHS & LOWS MTF"},
         "inline": "monthly",
         "labels": {"zh": "月线", "en": "Monthly"},
         "tooltip": {"zh": "显示前一月高低点", "en": "Show previous month high/low"}},
        {"key": "monthlyLevelsStyle", "type": "enum", "options": ["solid", "dashed", "dotted"], "default": "solid",
         "group": "levels", "groupLabels": {"zh": "多周期高低点", "en": "HIGHS & LOWS MTF"},
         "inline": "monthly",
         "labels": {"zh": "月线线型", "en": "Monthly Line Style"},
         "tooltip": {"zh": "前月高低点线型", "en": "Previous month level line style"},
         "optionLabels": {"solid": {"zh": "实线", "en": "Solid"},
                          "dashed": {"zh": "虚线", "en": "Dashed"},
                          "dotted": {"zh": "点线", "en": "Dotted"}}},
        {"key": "monthlyLevelsColor", "type": "color", "default": "#2962FF",
         "group": "levels", "groupLabels": {"zh": "多周期高低点", "en": "HIGHS & LOWS MTF"},
         "inline": "monthly",
         "labels": {"zh": "月线颜色", "en": "Monthly Color"},
         "tooltip": {"zh": "前月高低点颜色", "en": "Previous month level color"}},
        # ------------------------------------------------------------------
        # 8. PREMIUM & DISCOUNT ZONES / 溢价与折价区
        # ------------------------------------------------------------------
        {"key": "showZones", "type": "bool", "default": True,
         "group": "zones", "groupLabels": {"zh": "溢价与折价区", "en": "PREMIUM & DISCOUNT ZONES"},
         "labels": {"zh": "溢价/折价区", "en": "Premium/Discount Zones"},
         "tooltip": {"zh": "在图上显示溢价、折价与均衡区",
                     "en": "Display premium, discount, and equilibrium zones on chart"}},
        {"key": "premiumColor", "type": "color", "default": "#F23645",
         "group": "zones", "groupLabels": {"zh": "溢价与折价区", "en": "PREMIUM & DISCOUNT ZONES"},
         "labels": {"zh": "溢价区", "en": "Premium Zone"},
         "tooltip": {"zh": "溢价区颜色", "en": "Premium zone color"}},
        {"key": "equilibriumColor", "type": "color", "default": "#878B94",
         "group": "zones", "groupLabels": {"zh": "溢价与折价区", "en": "PREMIUM & DISCOUNT ZONES"},
         "labels": {"zh": "均衡区", "en": "Equilibrium Zone"},
         "tooltip": {"zh": "均衡区颜色", "en": "Equilibrium zone color"}},
        {"key": "discountColor", "type": "color", "default": "#089981",
         "group": "zones", "groupLabels": {"zh": "溢价与折价区", "en": "PREMIUM & DISCOUNT ZONES"},
         "labels": {"zh": "折价区", "en": "Discount Zone"},
         "tooltip": {"zh": "折价区颜色", "en": "Discount zone color"}},
        # ------------------------------------------------------------------
        # 显示：标签语言（与前端语言切换联动）
        # ------------------------------------------------------------------
        {"key": "labelLang", "type": "enum", "options": ["en", "zh"], "default": "en",
         "group": "display", "groupLabels": {"zh": "显示", "en": "DISPLAY"},
         "labels": {"zh": "标签语言", "en": "Label Language"},
         "tooltip": {"zh": "图上对象标签的显示语言", "en": "Language used by the chart object labels"},
         "optionLabels": {"en": {"zh": "English", "en": "English"},
                          "zh": {"zh": "中文", "en": "Chinese"}}},
        # ------------------------------------------------------------------
        # 向后兼容的旧参数（hidden：不在默认 TV 表单里平铺显示，后端/脚本照常接受）
        # ------------------------------------------------------------------
        {"key": "internalLength", "type": "int", "default": 5, "min": 1, "max": 15,
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "内部长度", "en": "Internal length"},
         "tooltip": {"zh": "旧版内部结构枢轴长度（LuxAlgo 默认 5）",
                     "en": "Legacy internal structure pivot length (LuxAlgo default 5)"}},
        {"key": "maxOrderBlocks", "type": "int", "default": 20, "min": 0, "max": 20,
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "订单块上限", "en": "Order blocks cap"},
         "tooltip": {"zh": "全部订单块的全局兜底上限（默认 20，不截断内部/摆动各自的默认数量）",
                     "en": "Global fallback cap for all order blocks (default 20)"}},
        {"key": "equalTolerancePct", "type": "float", "default": 0.05, "min": 0.0, "max": 5.0, "step": 0.01,
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "等高等低阈值(%)", "en": "Equal threshold (%)"},
         "tooltip": {"zh": "旧版百分比阈值，仅在等高等低阈值=0 时生效",
                     "en": "Legacy percent threshold, used only when Threshold is 0"}},
        {"key": "maxFvgs", "type": "int", "default": 12, "min": 0, "max": 30,
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "缺口上限", "en": "Fair value gaps cap"}},
        {"key": "sessionOffsetHours", "type": "int", "default": 0, "min": -12, "max": 14,
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "交易时区偏移(小时)", "en": "Session offset (h)"}},
        {"key": "lookaheadPreview", "type": "int", "default": 0, "min": 0, "max": 1,
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "前视预览", "en": "Lookahead preview"},
         "tooltip": {"zh": "非 TV 的前视重复虚线层，默认关闭；=1 时照常生成 lookahead:prev: 层",
                     "en": "Non-TV lookahead layer, off by default (=1 enables)"}},
        {"key": "maxSwingPoints", "type": "int", "default": 10, "min": 1, "max": 100,
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "摆动点上限", "en": "Swing points cap"}},
        {"key": "maxStructureLines", "type": "int", "default": 50, "min": 0, "max": 200,
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "结构线上限", "en": "Structure lines cap"}},
        {"key": "maxEqualZones", "type": "int", "default": 20, "min": 0, "max": 50,
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "等高等低上限", "en": "Equal zones cap"}},
        {"key": "internalStyle", "type": "enum",
         "options": ["solid", "dashed", "dotted"], "default": "dashed",
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "内部线型", "en": "Internal line style"},
         "optionLabels": {"solid": {"zh": "实线", "en": "Solid"},
                          "dashed": {"zh": "虚线", "en": "Dashed"},
                          "dotted": {"zh": "点线", "en": "Dotted"}}},
        {"key": "swingStyle", "type": "enum",
         "options": ["solid", "dashed", "dotted"], "default": "solid",
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "摆动线型", "en": "Swing line style"},
         "optionLabels": {"solid": {"zh": "实线", "en": "Solid"},
                          "dashed": {"zh": "虚线", "en": "Dashed"},
                          "dotted": {"zh": "点线", "en": "Dotted"}}},
        {"key": "bullColor", "type": "color", "default": "#089981",
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "多头颜色", "en": "Bullish color"},
         "tooltip": {"zh": "旧版统一多头颜色；仅当对应级别的看涨颜色仍是默认值时生效",
                     "en": "Legacy bullish color for unchanged per-scope colors"}},
        {"key": "bearColor", "type": "color", "default": "#F23645",
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "空头颜色", "en": "Bearish color"},
         "tooltip": {"zh": "旧版统一空头颜色；仅当对应级别的看跌颜色仍是默认值时生效",
                     "en": "Legacy bearish color for unchanged per-scope colors"}},
        {"key": "labelSize", "type": "enum",
         "options": ["tiny", "small", "normal"], "default": "small",
         "group": "advanced", "groupLabels": {"zh": "高级兼容参数", "en": "ADVANCED (LEGACY)"},
         "hidden": True,
         "labels": {"zh": "标签字号", "en": "Label size"}},
    ],
    "series": [
        {
            "id": "swingHigh",
            "kind": "line",
            "title": "摆动高点 Swing High",
            "visible": True,
            "color": "#E84A54",
            "width": 1,
            "gapPolicy": "segments",
        },
        {
            "id": "swingLow",
            "kind": "line",
            "title": "摆动低点 Swing Low",
            "visible": True,
            "color": "#00B883",
            "width": 1,
            "gapPolicy": "segments",
        },
    ],
    "fills": [],
    "events": [
        {
            "kind": "bosUp",
            "title": "突破向上 BOS Up",
            "marker": {"position": "belowBar", "shape": "labelUp", "text": "突破", "size": "tiny"},
        },
        {
            "kind": "bosDown",
            "title": "突破向下 BOS Down",
            "marker": {"position": "aboveBar", "shape": "labelDown", "text": "突破", "size": "tiny"},
        },
        {
            "kind": "chochUp",
            "title": "反转向上 CHoCH Up",
            "marker": {"position": "belowBar", "shape": "labelUp", "text": "反转", "size": "small"},
        },
        {
            "kind": "chochDown",
            "title": "反转向下 CHoCH Down",
            "marker": {"position": "aboveBar", "shape": "labelDown", "text": "反转", "size": "small"},
        },
        {
            "kind": "fvgUp",
            "title": "看涨缺口 Bullish FVG",
            "marker": {"position": "belowBar", "shape": "labelUp", "text": "缺口", "size": "tiny"},
        },
        {
            "kind": "fvgDown",
            "title": "看跌缺口 Bearish FVG",
            "marker": {"position": "aboveBar", "shape": "labelDown", "text": "缺口", "size": "tiny"},
        },        {
            "kind": "eqhFormed",
            "title": "等高形成 Equal High",
            "marker": {"position": "aboveBar", "shape": "labelDown", "text": "等高", "size": "tiny"},
        },
        {
            "kind": "eqlFormed",
            "title": "等低形成 Equal Low",
            "marker": {"position": "belowBar", "shape": "labelUp", "text": "等低", "size": "tiny"},
        },
        {
            "kind": "obCreated",
            "title": "订单块形成 Order Block",
            "marker": {"position": "aboveBar", "shape": "labelDown", "text": "订单块", "size": "tiny"},
        },
        {
            "kind": "obMitigated",
            "title": "订单块回踩 OB Mitigated",
            "marker": {"position": "belowBar", "shape": "labelUp", "text": "回踩", "size": "tiny"},
        },
        {
            "kind": "pdhBreak",
            "title": "上破前日高 PDH Break",
            "marker": {"position": "aboveBar", "shape": "labelDown", "text": "破日高", "size": "tiny"},
        },
        {
            "kind": "pdlBreak",
            "title": "下破前日低 PDL Break",
            "marker": {"position": "belowBar", "shape": "labelUp", "text": "破日低", "size": "tiny"},
        },
        {
            "kind": "pwhBreak",
            "title": "上破前周高 PWH Break",
            "marker": {"position": "aboveBar", "shape": "labelDown", "text": "破周高", "size": "tiny"},
        },
        {
            "kind": "pwlBreak",
            "title": "下破前周低 PWL Break",
            "marker": {"position": "belowBar", "shape": "labelUp", "text": "破周低", "size": "tiny"},
        },
        {
            "kind": "pmhBreak",
            "title": "上破前月高 PMH Break",
            "marker": {"position": "aboveBar", "shape": "labelDown", "text": "破月高", "size": "tiny"},
        },
        {
            "kind": "pmlBreak",
            "title": "下破前月低 PML Break",
            "marker": {"position": "belowBar", "shape": "labelUp", "text": "破月低", "size": "tiny"},
        },
    ],
    "capabilities": ["line", "segments", "marker", "objects", "barColor"],
}


def init(params):
    return {
        "swing": {"high": None, "low": None, "trend": 0, "prevHigh": None, "prevLow": None},
        "internal": {"high": None, "low": None, "trend": 0, "prevHigh": None, "prevLow": None},
        "orderBlocks": [],
        "nextObId": 1,
        "nextEqualId": 1,
        "fvgs": [],
        "nextFvgId": 1,
        "lastRangeId": None,
        "prevKeys": {},
        "agg": {"day": {}, "week": {}, "month": {}},
        "lastHigh": None,
        "lastLow": None,
        "prevLevels": {},
        "prevBroken": {"day": {"high": False, "low": False}, "week": {"high": False, "low": False}, "month": {"high": False, "low": False}},
        "lastColorTrend": 0,
        # 生命周期跟踪：每个 (scope, side) 的摆动点 id 队列 + 全局结构线 id 队列
        # + 全局等高/等低 id 队列（淘汰最旧时按入队顺序 pop；type 从 id 前缀还原）
        "swingIds": {"swing-high": [], "swing-low": [], "internal-high": [], "internal-low": []},
        "structureIds": [],
        "equalIds": [],
        # Strong/Weak High-Low：跟踪区间内最高/最低（TV 的 trailing extremes）
        # barTime = 最近一次确认的 swing 枢轴时间（溢价/折价区的锚点）
        "trailing": {"top": None, "topTime": None, "bottom": None, "bottomTime": None, "barTime": None},
    }


def step(ctx, state):
    def epoch(timestamp):
        # ISO-8601 UTC → 秒级整数（沙箱里没有 datetime，用 days_from_civil）
        year = int(timestamp[0:4])
        month = int(timestamp[5:7])
        day = int(timestamp[8:10])
        adjusted = year - (1 if month <= 2 else 0)
        era = (adjusted if adjusted >= 0 else adjusted - 399) // 400
        year_of_era = adjusted - era * 400
        doy = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
        doe = year_of_era * 365 + year_of_era // 4 - year_of_era // 100 + doy
        days = era * 146097 + doe - 719468
        return (
            days * 86400
            + int(timestamp[11:13]) * 3600
            + int(timestamp[14:16]) * 60
            + int(timestamp[17:19])
        )

    def day_number(timestamp):
        """ISO-8601 UTC → 自 1970-01-01 起的天数（含交易时区偏移）。"""
        return (epoch(timestamp) + offset_seconds) // 86400

    def civil_from_days(days):
        """Howard Hinnant civil_from_days → (年, 月, 日)。"""
        z = days + 719468
        era = (z if z >= 0 else z - 146096) // 146097
        doe = z - era * 146097
        yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
        year = yoe + era * 400
        doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
        mp = (5 * doy + 2) // 153
        day = doy - (153 * mp + 2) // 5 + 1
        month = mp + (3 if mp < 10 else -9)
        return (year + (1 if month <= 2 else 0), month, day)

    def bucket_key(timestamp, kind):
        """周期键：day=日序号；week=周一对齐的周序号；month=年*12+月。"""
        days = day_number(timestamp)
        if kind == "day":
            return days
        if kind == "week":
            monday_offset = (days + 3) % 7  # 1970-01-01 是周四
            return (days - monday_offset) // 7
        year, month, _day = civil_from_days(days)
        return year * 12 + (month - 1)

    def bucket_start(kind, key):
        """周期键 → 该周期第一根 bar 的理论起始秒（含交易时区偏移）。"""
        if kind == "day":
            days = key
        elif kind == "week":
            days = key * 7
        else:
            year, month = key // 12, key % 12 + 1
            # days_from_civil
            y = year - (1 if month <= 2 else 0)
            era = (y if y >= 0 else y - 399) // 400
            yoe = y - era * 400
            doy = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5
            doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
            days = era * 146097 + doe - 719468
        return days * 86400 - offset_seconds
    def _timeframe_seconds(raw):
        """把 15m / 1h / 1D / 裸数字（分钟）解析成秒。"""
        if not raw:
            return 0
        suffix = raw[-1]
        if suffix in ("m", "h", "H", "d", "D", "w", "W"):
            amount = int(raw[:-1]) if raw[:-1].isdigit() else 0
            if suffix in ("m",):
                return amount * 60
            if suffix in ("h", "H"):
                return amount * 3600
            if suffix in ("d", "D"):
                return amount * 86400
            return amount * 604800
        if raw.isdigit():
            return int(raw) * 60
        if raw == "D":
            return 86400
        if raw == "W":
            return 604800
        return 0

    def _aggregate_for_timeframe(source_bars, raw_timeframe):
        """把图表 bar 聚合成目标周期，返回（已收完的聚合 bar, 当前 bar 是否刚跨入新周期）。

        没有更高周期数据通道时，用「把窗口内的图表 bar 按周期分桶」近似 TV 的 HTF 缺口。
        只把「已收完」的桶交给缺口判定；当前 bar 刚跨进新周期时才算这个周期收完（无前视）。
        """
        span = _timeframe_seconds(raw_timeframe)
        if span <= 0 or len(source_bars) < 3:
            return source_bars, True
        chart_span = epoch(source_bars[-1]["openTime"]) - epoch(source_bars[-2]["openTime"])
        if chart_span <= 0 or chart_span >= span:
            return source_bars, True
        buckets = []
        current = None
        for row in source_bars:
            key = epoch(row["openTime"]) // span
            if current is None or current["key"] != key:
                if current is not None:
                    buckets.append(current)
                current = {
                    "key": key,
                    "openTime": row["openTime"],
                    "open": row["open"],
                    "high": row["high"],
                    "low": row["low"],
                    "close": row["close"],
                    "volume": row["volume"],
                }
            else:
                current["high"] = str(max(float(current["high"]), float(row["high"])))
                current["low"] = str(min(float(current["low"]), float(row["low"])))
                current["close"] = row["close"]
        # 当前 bar 所在桶还未收完：只把更早的桶交出去
        boundary = False
        last_key = epoch(source_bars[-1]["openTime"]) // span
        prev_key = epoch(source_bars[-2]["openTime"]) // span
        if last_key != prev_key:
            boundary = True
        completed = buckets[:-1] if buckets else []
        return completed, boundary

    def pivot(length, side):
        """第 -1-length 根是否为枢轴（左右各 length 根都不越界）。"""
        if len(bars) < 2 * length + 1:
            return None
        index = len(bars) - 1 - length
        candidate = bars[index]
        value = float(candidate[side])
        for offset in range(1, length + 1):
            left = bars[index - offset]
            right = bars[index + offset]
            if side == "high":
                if float(left["high"]) >= value or float(right["high"]) > value:
                    return None
            else:
                if float(left["low"]) <= value or float(right["low"]) < value:
                    return None
        return {"time": candidate["openTime"], "price": value}

    def obj(object_id, obj_type, **fields):
        payload = {"id": object_id, "type": obj_type}
        payload.update(fields)
        return {"op": "object", "object": payload}

    def retract(object_id, obj_type):
        """撤销对象：宿主把它从登记表移除，同一会话内不得再发同 id。"""
        ops.append({"op": "object", "object": {"id": object_id, "type": obj_type, "status": "deleted"}})

    def emit_break(structure, direction, level, scope):
        """方向突破：写结构对象、发事件、清掉被突破的一侧。

        internal 被突破位与 swing 当前价位相同（``internalHigh == swingHigh``）时
        跳过重复的内部结构线（TV 的 extraCondition）；趋势推进、级别清理与订单块
        照常进行，避免同一根 bar 上同一次破位画两条重复的线。
        """
        skip_line = False
        if scope == "internal":
            swing_side = "high" if direction > 0 else "low"
            swing_level = s["swing"][swing_side]
            # swing 先处理：同价位的 swing 突破发生在这根 bar 时级别已被清空，
            # 从 swing_breaks 还原「本根被突破的 swing 价位」再比较
            swing_price = (
                swing_level["price"] if swing_level is not None else swing_breaks.get(swing_side)
            )
            if swing_price is not None and swing_price == level["price"]:
                skip_line = True
        elif direction > 0:
            swing_breaks["high"] = level["price"]
        else:
            swing_breaks["low"] = level["price"]
        kind = "choch" if (direction > 0 and structure["trend"] < 0) or (
            direction < 0 and structure["trend"] > 0
        ) else "bos"
        structure["trend"] = direction
        # 结构方向过滤（TV 的 Bullish/Bearish Structure = ALL/BOS/CHoCH）：
        # 被过滤的结构不画对象、不发事件，但趋势与级别清理照常推进。
        wanted = (bull_filters if direction > 0 else bear_filters)[scope]
        allowed = wanted == "All" or wanted.upper() == kind.upper()
        # 共振过滤：内部结构与摆动趋势同向时才显示
        if allowed and confluence_filter and scope == "internal":
            allowed = s["swing"]["trend"] == 0 or s["swing"]["trend"] == direction
        if allowed and scope == "swing":
            # 事件标记只来自 swing 结构：internal 结构作为更轻的对象图层存在，
            # 避免同一次破位在两个层级各打一个标记、把默认视图塞满。
            ops.append({"op": "event", "kind": kind + ("Up" if direction > 0 else "Down")})
        if allowed and max_structures > 0 and not skip_line:
            # 结构线是有限线段：锚在被突破的摆动点，止于突破 bar
            # （invalidateTime=open_time）——不再从突破处延伸到最新。
            # 无前视语义由 confirmTime 表达（不设 firstVisibleTime：前端从
            # firstVisibleTime 起画、且 firstVisibleTime 晚于 invalidateTime 的
            # 对象不画，同一根 bar 的收盘时间晚于开盘时间会使可见区间为空）。
            # 对象本来就是突破那根 bar 收盘时才发出的，实时观感上仍是「确认后出现」。
            # id 带 scope：swing 与 internal 同一根 bar 同向突破必须各自成对象，否则会互相覆盖。
            structure_id = "structure:%s:%s:%s:%d" % (
                kind,
                "bull" if direction > 0 else "bear",
                scope,
                epoch(open_time),
            )
            ops.append(
                obj(
                    structure_id,
                    kind,
                    scope=scope,
                    direction="bullish" if direction > 0 else "bearish",
                    label=label_for("BOS" if kind == "bos" else "CHoCH", "突破" if kind == "bos" else "反转"),
                    style={
                        "color": direction_color("bullish" if direction > 0 else "bearish", scope),
                        "lineStyle": scope_line_style(scope),
                        "labelSize": scope_label_size(scope),
                    },
                    price={"value": level["price"]},
                    anchorTime=level["time"],
                    confirmTime=close_time,
                    invalidateTime=open_time,
                    status="confirmed",
                    meta={"labelAlign": "center"},
                )
            )
            # 数量上限：全局只保留最近 N 条结构对象（bos/choch 两个 scope 合计）。
            # 注意 swing/internal 同一根 bar 上同方向突破会发出同一个 id（id 不含 scope），
            # 队列必须按唯一 id 记录，否则同一 id 被推入两次会导致错误的淘汰/复活。
            if structure_id not in s["structureIds"]:
                s["structureIds"].append(structure_id)
            while len(s["structureIds"]) > max_structures:
                stale = s["structureIds"].pop(0)
                retract(stale, stale.split(":")[1])
        # 被突破的一侧在突破时更新原枢轴对象（同 id，宿主原地更新）：带 invalidateTime
        # 让枢轴标签画到突破 bar 为止。默认（Show Swings Points 关）不发这个对象——
        # 枢轴点不是横线图层，避免把图面画满无意义的水平线。
        if show_swing_points and scope == "swing":
            swept_meta = {"pointOnly": True}
            if show_strong_weak:
                swept_meta["strength"] = "weak"
                swept_meta["sweptAt"] = epoch(open_time)
            swept_side = "high" if direction > 0 else "low"
            pivot_previous = structure["prevHigh"] if swept_side == "high" else structure["prevLow"]
            swept_fields = {}
            swept_label = swing_label(scope, swept_side, level["price"], pivot_previous)
            if swept_label:
                swept_fields["label"] = swept_label
            ops.append(
                obj(
                    "%s-%s:%d" % (scope, swept_side, epoch(level["time"])),
                    "swingHigh" if swept_side == "high" else "swingLow",
                    scope=scope,
                    direction="bearish" if direction > 0 else "bullish",
                    style={
                        "color": direction_color("bearish" if direction > 0 else "bullish", scope),
                        "lineStyle": scope_line_style(scope),
                        "labelSize": scope_label_size(scope),
                    },
                    price={"value": level["price"]},
                    anchorTime=level["time"],
                    confirmTime=close_time,
                    firstVisibleTime=level["time"],
                    invalidateTime=open_time,
                    status="confirmed",
                    meta=swept_meta,
                    **swept_fields,
                )
            )
        if direction > 0:
            structure["high"] = None
        else:
            structure["low"] = None
        return kind

    s = {
        "swing": dict(state["swing"]),
        "internal": dict(state["internal"]),
        "orderBlocks": [dict(ob) for ob in state["orderBlocks"]],
        "nextObId": state["nextObId"],
        "nextEqualId": state["nextEqualId"],
        "fvgs": [dict(fvg) for fvg in state["fvgs"]],
        "nextFvgId": state["nextFvgId"],
        "lastRangeId": state["lastRangeId"],
        "prevKeys": dict(state["prevKeys"]),
        "agg": {
            "day": dict(state["agg"]["day"]),
            "week": dict(state["agg"]["week"]),
            "month": dict(state["agg"]["month"]),
        },
        "lastHigh": dict(state["lastHigh"]) if state["lastHigh"] else None,
        "lastLow": dict(state["lastLow"]) if state["lastLow"] else None,
        "prevLevels": dict(state["prevLevels"]),
        "prevBroken": {
            "day": dict(state["prevBroken"]["day"]),
            "week": dict(state["prevBroken"]["week"]),
            "month": dict(state["prevBroken"]["month"]),
        },
        "lastColorTrend": state["lastColorTrend"],
        # 旧状态可能没有生命周期队列（升级前的检查点），用 get 兜底
        "swingIds": {
            "swing-high": list((state.get("swingIds") or {}).get("swing-high", [])),
            "swing-low": list((state.get("swingIds") or {}).get("swing-low", [])),
            "internal-high": list((state.get("swingIds") or {}).get("internal-high", [])),
            "internal-low": list((state.get("swingIds") or {}).get("internal-low", [])),
        },
        "structureIds": list(state.get("structureIds", [])),
        "equalIds": list(state.get("equalIds", [])),
        "trailing": dict(
            state.get("trailing")
            or {"top": None, "topTime": None, "bottom": None, "bottomTime": None, "barTime": None}
        ),
    }
    # 旧检查点的 trailing 可能没有 barTime（区间锚点），兜底补上
    if "barTime" not in s["trailing"]:
        s["trailing"]["barTime"] = None
    params = ctx["params"]
    swing_length = int(params.get("swingLength", 50))
    internal_length = int(params.get("internalLength", 5))
    max_ob = int(params.get("maxOrderBlocks", 20))
    equal_tolerance = float(params.get("equalTolerancePct", 0.05))
    max_fvgs = int(params.get("maxFvgs", 12))
    offset_seconds = int(params.get("sessionOffsetHours", 0)) * 3600
    lookahead_preview = int(params.get("lookaheadPreview", 0)) == 1
    max_swings = int(params.get("maxSwingPoints", 10))
    max_structures = int(params.get("maxStructureLines", 50))
    max_equals = int(params.get("maxEqualZones", 20))
    # Mode：Historical 保留全部历史；Present 只保留最近一组（TV 的 Present 语义近似）。
    mode = str(params.get("mode", "Historical"))
    if mode == "Present":
        max_swings = min(max_swings, 2)
        max_structures = min(max_structures, 2)
        max_equals = min(max_equals, 2)
    # LuxAlgo SMC 对齐用的开关（默认值与参考稿一致）
    style_mode = str(params.get("styleMode", "Colored"))
    color_candles = bool(params.get("colorCandles", False))
    show_internal = bool(params.get("showInternal", True))
    show_swing = bool(params.get("showSwing", True))
    show_swing_points = bool(params.get("showSwingsPoints", False))
    show_strong_weak = bool(params.get("showStrongWeak", True))
    show_equal_hl = bool(params.get("showEqualHighsLows", True))
    internal_line_style = str(params.get("internalStyle", "dashed"))
    swing_line_style = str(params.get("swingStyle", "solid"))
    bull_color = str(params.get("bullColor", "#089981"))
    bear_color = str(params.get("bearColor", "#F23645"))
    label_lang = str(params.get("labelLang", "en"))
    show_zones = bool(params.get("showZones", True))
    zone_colors = {
        "premium": str(params.get("premiumColor", "#F23645")),
        "equilibrium": str(params.get("equilibriumColor", "#878B94")),
        "discount": str(params.get("discountColor", "#089981")),
    }
    fvg_timeframe = str(params.get("fvgTimeframe", "") or "")
    show_fvgs = bool(params.get("showFvgs", True))
    fvg_colors = {
        "bullish": str(params.get("fvgBullColor", "#00FF68")),
        "bearish": str(params.get("fvgBearColor", "#FF0008")),
    }
    label_size = str(params.get("labelSize", "small"))
    if label_size not in ("tiny", "small", "normal"):
        label_size = "small"
    ob_filter = str(params.get("obFilter", "Atr"))
    ob_mitigation = str(params.get("obMitigation", "High/Low"))
    fvg_extend = int(params.get("fvgExtend", 1))
    fvg_auto_threshold = bool(params.get("fvgAutoThreshold", True))
    equal_bars = int(params.get("equalBars", 3))
    equal_threshold = float(params.get("equalThreshold", 0.1))
    equal_label_size = str(params.get("equalLabelSize", "tiny"))
    if equal_label_size not in ("tiny", "small", "normal"):
        equal_label_size = "tiny"
    confluence_filter = bool(params.get("confluence", False))
    bull_filters = {
        "swing": str(params.get("swingBullFilter", "All")),
        "internal": str(params.get("internalBullFilter", "All")),
    }
    bear_filters = {
        "swing": str(params.get("swingBearFilter", "All")),
        "internal": str(params.get("internalBearFilter", "All")),
    }
    show_internal_ob = bool(params.get("showInternalOb", True))
    internal_ob_count = int(params.get("internalObCount", 10))
    show_swing_ob = bool(params.get("showSwingOb", False))
    swing_ob_count = int(params.get("swingObCount", 5))
    level_styles = {
        "day": (str(params.get("dailyLevelsStyle", "solid")), str(params.get("dailyLevelsColor", "#2962FF"))),
        "week": (str(params.get("weeklyLevelsStyle", "solid")), str(params.get("weeklyLevelsColor", "#2962FF"))),
        "month": (str(params.get("monthlyLevelsStyle", "solid")), str(params.get("monthlyLevelsColor", "#2962FF"))),
    }
    level_visible = {
        "day": bool(params.get("showDailyLevels", True)),
        "week": bool(params.get("showWeeklyLevels", True)),
        "month": bool(params.get("showMonthlyLevels", True)),
    }
    ob_colors = {
        ("bullish", "internal"): str(params.get("internalObBullColor", "#3179F5")),
        ("bearish", "internal"): str(params.get("internalObBearColor", "#F77C80")),
        ("bullish", "swing"): str(params.get("swingObBullColor", "#1848CC")),
        ("bearish", "swing"): str(params.get("swingObBearColor", "#B22833")),
    }
    structure_colors = {
        ("bullish", "internal"): str(params.get("internalBullColor", "#089981")),
        ("bearish", "internal"): str(params.get("internalBearColor", "#F23645")),
        ("bullish", "swing"): str(params.get("swingBullColor", "#089981")),
        ("bearish", "swing"): str(params.get("swingBearColor", "#F23645")),
    }
    # 旧版 bullColor/bearColor 兼容：显式传入非默认值时，只回填到「仍是 TV 默认值」的
    # 级别配色（internalBullColor/swingBullColor 显式配置优先，不会被旧参数覆盖）。
    legacy_bull = params.get("bullColor")
    if isinstance(legacy_bull, str) and legacy_bull.upper() != "#089981":
        bull_color = legacy_bull.upper()
        for scope_name in ("internal", "swing"):
            if structure_colors[("bullish", scope_name)] == "#089981":
                structure_colors[("bullish", scope_name)] = bull_color
    legacy_bear = params.get("bearColor")
    if isinstance(legacy_bear, str) and legacy_bear.upper() != "#F23645":
        bear_color = legacy_bear.upper()
        for scope_name in ("internal", "swing"):
            if structure_colors[("bearish", scope_name)] == "#F23645":
                structure_colors[("bearish", scope_name)] = bear_color
    scope_label_sizes = {
        "internal": str(params.get("internalLabelSize", "tiny")),
        "swing": str(params.get("swingLabelSize", "small")),
    }
    if style_mode == "Monochrome":
        bull_color = "#787B86"
        bear_color = "#787B86"
        structure_colors = {key: "#787B86" for key in structure_colors}

    def label_for(en_text, zh_text):
        """双语文案：`labelLang` 决定对象上画的文字（默认英文，与 TV 一致）。"""
        return en_text if label_lang == "en" else zh_text

    def scope_visible(scope):
        return show_swing if scope == "swing" else show_internal

    def scope_line_style(scope):
        return swing_line_style if scope == "swing" else internal_line_style

    def direction_color(direction, scope=None):
        if scope is not None:
            return structure_colors.get((direction, scope), bull_color if direction == "bullish" else bear_color)
        return bull_color if direction == "bullish" else bear_color

    def scope_label_size(scope):
        return scope_label_sizes.get(scope, label_size)

    def swing_label(scope, side, price, previous):
        """HH/HL/LH/LL：与前一个同侧枢轴比较得出四分类。"""
        if not show_swing_points:
            return None
        if previous is None:
            return label_for("H" if side == "high" else "L", "高" if side == "high" else "低")
        higher = price > float(previous["price"])
        if side == "high":
            return label_for("HH" if higher else "LH", "高" if higher else "次高")
        return label_for("LL" if not higher else "HL", "低" if not higher else "次低")

    def ob_color(direction, scope="swing"):
        return ob_colors.get((direction, scope), bull_color if direction == "bullish" else bear_color)

    def atr(length=200):
        """ATR(length)：真实波幅的简单平均（沙箱里没有 ta.atr，用窗口近似）。"""
        if len(bars) < 2:
            return 0.0
        window = bars[-length:]
        total = 0.0
        count = 0
        previous_close = None
        for row in window:
            row_high = float(row["high"])
            row_low = float(row["low"])
            true_range = row_high - row_low
            if previous_close is not None:
                true_range = max(
                    true_range, abs(row_high - previous_close), abs(row_low - previous_close)
                )
            total += true_range
            count += 1
            previous_close = float(row["close"])
        return total / count if count else 0.0

    def average_range():
        """`Range` 过滤用的平均真实波幅；与 Atr 的区别只是窗口（全窗口）而非 200。"""
        return atr(max(len(bars), 1))

    bars = ctx["bars"]
    bar = ctx["bar"]
    open_time = bar["openTime"]
    close_time = bar["closeTime"]
    close = float(bar["close"])
    bar_high = float(bar["high"])
    bar_low = float(bar["low"])
    ops = []
    # 同一根 bar 内 swing 已突破并清掉的价位（swing 先于 internal 处理；internal
    # 与 swing 持有同价位枢轴时，靠它识别「同一突破」避免重复画内部结构线）
    swing_breaks = {}

    # 高波动 bar 不做订单块（LuxAlgo: (high-low) >= 2 * volatilityMeasure）
    volatility = atr(200) if ob_filter == "Atr" else average_range()
    high_volatility_bar = (bar_high - bar_low) >= (2 * volatility) if volatility > 0 else False
    # 订单块失效价：High/Low 模式看极值，Close 模式看收盘
    if ob_mitigation == "Close":
        bullish_mitigation_price = close
        bearish_mitigation_price = close
    else:
        bullish_mitigation_price = bar_low
        bearish_mitigation_price = bar_high

    for scope, length in (("swing", swing_length), ("internal", internal_length)):
        if not scope_visible(scope):
            continue
        structure = s[scope]
        for side in ("high", "low"):
            found = pivot(length, side)
            if found is None:
                continue
            current = structure[side]
            if current is not None and current["time"] == found["time"]:
                continue
            previous = current
            structure["prevHigh" if side == "high" else "prevLow"] = current
            structure[side] = found
            # 摆动区间用「最近一次确认」的枢轴，不随破位清零（区间仍然有效）
            s["lastHigh" if side == "high" else "lastLow"] = dict(found)
            # trailing extremes 重置（TV getCurrentStructure：swing 枢轴确认时把区间
            # 极值重置为新枢轴，随后每根 bar 滚动更新；强/弱高低点与溢价折价区共用）
            if scope == "swing":
                trailing = s["trailing"]
                if side == "high":
                    trailing["top"] = found["price"]
                    trailing["topTime"] = found["time"]
                else:
                    trailing["bottom"] = found["price"]
                    trailing["bottomTime"] = found["time"]
                trailing["barTime"] = found["time"]
            # 摆动点默认不发对象（枢轴不是横线图层）；Show Swings Points 打开时才为
            # swing 级别枢轴发射「只画标签」的点对象（meta.pointOnly 让前端不画贯穿
            # 全图的横线，与 TV 的 drawLabel 一致；internal 枢轴不打标签）。
            if show_swing_points and scope == "swing":
                swing_id = "%s-%s:%d" % (scope, side, epoch(found["time"]))
                pivot_label = swing_label(scope, side, found["price"], previous)
                pivot_fields = {"meta": {"pointOnly": True}}
                if pivot_label:
                    pivot_fields["label"] = pivot_label
                ops.append(
                    obj(
                        swing_id,
                        "swingHigh" if side == "high" else "swingLow",
                        scope=scope,
                        direction="bearish" if side == "high" else "bullish",
                        style={
                            "color": direction_color("bearish" if side == "high" else "bullish", scope),
                            "lineStyle": scope_line_style(scope),
                            "labelSize": scope_label_size(scope),
                        },
                        price={"value": found["price"]},
                        anchorTime=found["time"],
                        confirmTime=close_time,
                        firstVisibleTime=found["time"],
                        status="confirmed",
                        **pivot_fields,
                    )
                )
                # 数量上限：每个 (scope, side) 只保留最近 N 个摆动点，超出的最旧对象撤掉。
                # （当前未破位枢轴永远是队尾，不会被淘汰，突破时的同 id 更新因此不会复活已删对象。）
                swing_queue = s["swingIds"]["%s-%s" % (scope, side)]
                swing_queue.append(swing_id)
                while len(swing_queue) > max_swings:
                    retract(swing_queue.pop(0), "swingHigh" if side == "high" else "swingLow")
        # EQH/EQL：相邻两个同向枢轴在容差内 → 一条点线连接（TV drawEqualHighLow）。
        # 受 showEqualHighsLows 开关控制；TV 语义：|cur - prev| < Threshold * ATR(200)
        # （Threshold 是 (0, 0.5] 的归一化值），确认根数由 equalBars 决定；
        # equalThreshold = 0 时退回旧的百分比模式。
        if show_equal_hl:
            eq_tolerance_abs = None
            if equal_threshold > 0:
                eq_atr = atr(200)
                if eq_atr > 0:
                    eq_tolerance_abs = equal_threshold * eq_atr
            for side, obj_type, en_tag, zh_tag in (
                ("high", "equalHighs", "EQH", "等高"),
                ("low", "equalLows", "EQL", "等低"),
            ):
                confirmed = pivot(max(equal_bars, 1), side)
                current = structure[side]
                previous = structure["prevHigh" if side == "high" else "prevLow"]
                if current is None or previous is None:
                    continue
                if confirmed is not None and confirmed["time"] != current["time"]:
                    continue
                if previous.get("equalWith") == current["time"]:
                    continue
                gap = abs(current["price"] - previous["price"])
                if eq_tolerance_abs is not None:
                    if gap >= eq_tolerance_abs:
                        continue
                else:
                    base = previous["price"] if previous["price"] > 0 else 1.0
                    if gap / base * 100.0 > equal_tolerance:
                        continue
                previous["equalWith"] = current["time"]
                equal_id = "equal:%s:%s:%d" % (
                    "high" if side == "high" else "low",
                    scope,
                    epoch(current["time"]),
                )
                ops.append({"op": "event", "kind": "eqhFormed" if side == "high" else "eqlFormed"})
                # 数量上限：等高/等低只保留最近 maxEqualZones 条（两个 scope 合计）。
                # 0 表示不画等高/等低对象（事件照发）；超限撤掉最旧的。
                if max_equals > 0:
                    eq_direction = "bearish" if side == "high" else "bullish"
                    ops.append(
                        obj(
                            equal_id,
                            obj_type,
                            scope=scope,
                            direction=eq_direction,
                            label=label_for(en_tag, zh_tag),
                            # TV 的等高/等低是一条连接两个枢轴的点线段 + 居中标签
                            price={"value": current["price"]},
                            anchorTime=previous["time"],
                            confirmTime=close_time,
                            invalidateTime=current["time"],
                            status="confirmed",
                            style={
                                "color": direction_color(eq_direction, scope),
                                "lineStyle": "dotted",
                                "labelSize": equal_label_size,
                            },
                            meta={"tolerancePct": equal_tolerance, "labelAlign": "center"},
                        )
                    )
                    if equal_id not in s["equalIds"]:
                        s["equalIds"].append(equal_id)
                    while len(s["equalIds"]) > max_equals:
                        stale = s["equalIds"].pop(0)
                        retract(stale, "equalHighs" if stale.split(":")[1] == "high" else "equalLows")

        direction = 0
        if structure["high"] is not None and close > structure["high"]["price"]:
            direction = 1
        elif structure["low"] is not None and close < structure["low"]["price"]:
            direction = -1
        if direction != 0:
            level = structure["high"] if direction > 0 else structure["low"]
            break_kind = emit_break(structure, direction, level, scope)
            group_enabled = show_internal_ob if scope == "internal" else show_swing_ob
            group_cap = internal_ob_count if scope == "internal" else swing_ob_count
            if break_kind is not None and group_enabled and group_cap > 0 and max_ob > 0 and not high_volatility_bar:
                # 订单块选柱对齐 LuxAlgo storeOrdeBlock：在被突破枢轴到突破 bar 的窗口内
                # （有上限防止扫太远），高波动 bar 上下影互换后，看涨 OB 取 parsedLow
                # 最低的那根 K 线、看跌 OB 取 parsedHigh 最高的那根 K 线。
                pivot_index = None
                for scan in range(len(bars)):
                    if bars[scan]["openTime"] == level["time"]:
                        pivot_index = scan
                        break
                if pivot_index is None:
                    pivot_index = max(0, len(bars) - 12)
                window_first = max(pivot_index, len(bars) - 40)
                best_index = None
                best_value = None
                for scan in range(window_first, len(bars)):
                    row = bars[scan]
                    row_high = float(row["high"])
                    row_low = float(row["low"])
                    if (row_high - row_low) >= (2 * volatility):
                        parsed_high = row_low
                        parsed_low = row_high
                    else:
                        parsed_high = row_high
                        parsed_low = row_low
                    value = parsed_low if direction > 0 else parsed_high
                    if best_value is None or (
                        value < best_value if direction > 0 else value > best_value
                    ):
                        best_value = value
                        best_index = scan
                if best_index is not None:
                    candidate = bars[best_index]
                    ob_id = "ob:%s:%s:%d" % (
                        scope,
                        "bull" if direction > 0 else "bear",
                        s["nextObId"],
                    )
                    s["nextObId"] += 1
                    ob = {
                        "id": ob_id,
                        "scope": scope,
                        "direction": "bullish" if direction > 0 else "bearish",
                        "top": float(candidate["high"]),
                        "bottom": float(candidate["low"]),
                        "anchorTime": candidate["openTime"],
                        "confirmTime": close_time,
                    }
                    s["orderBlocks"].append(ob)
                    ops.append({"op": "event", "kind": "obCreated"})
                    ops.append(
                        obj(
                            ob_id,
                            "orderBlock",
                            scope=scope,
                            direction=ob["direction"],
                            style={
                                "color": ob_color(ob["direction"], scope),
                                "opacity": 0.20,
                            },
                            price={"top": ob["top"], "bottom": ob["bottom"]},
                            anchorTime=ob["anchorTime"],
                            confirmTime=close_time,
                            status="active",
                            meta={
                                "origin": "break",
                                "filter": ob_filter,
                                "group": scope,
                                "hideLabel": True,
                                "borderless": True,
                            },
                        )
                    )

    # ------------------------------------------------------------------
    # Strong / Weak High-Low（TV 的 trailing extremes）：
    # swing 枢轴确认时重置区间，随后每根 bar 滚动更新最高/最低；
    # 趋势反向时该极值算「强」，同向时算「弱」。溢价/折价区也依赖这段滚动。
    if show_strong_weak or show_zones:
        trailing = s["trailing"]
        if trailing["top"] is None or bar_high > trailing["top"]:
            trailing["top"] = bar_high
            trailing["topTime"] = open_time
        if trailing["bottom"] is None or bar_low < trailing["bottom"]:
            trailing["bottom"] = bar_low
            trailing["bottomTime"] = open_time
    if show_strong_weak and show_swing:
        trailing = s["trailing"]
        swing_trend = s["swing"]["trend"]
        high_strength = "strong" if swing_trend < 0 else "weak"
        low_strength = "strong" if swing_trend > 0 else "weak"
        high_text = label_for(
            "Strong High" if high_strength == "strong" else "Weak High",
            "强高点" if high_strength == "strong" else "弱高点",
        )
        low_text = label_for(
            "Strong Low" if low_strength == "strong" else "Weak Low",
            "强低点" if low_strength == "strong" else "弱低点",
        )
        if trailing["top"] is not None:
            ops.append(
                obj(
                    "trailing-high",
                    "swingHigh",
                    scope="swing",
                    direction="bearish",
                    label=high_text,
                    style={
                        "color": direction_color("bearish", "swing"),
                        "lineStyle": "solid",
                        "labelSize": label_size,
                    },
                    price={"value": trailing["top"]},
                    anchorTime=trailing["topTime"],
                    confirmTime=close_time,
                    firstVisibleTime=trailing["topTime"],
                    status="active",
                    meta={
                        "extremes": high_strength,
                        "trailing": True,
                        "extendRight": True,
                        "labelAlign": "right",
                    },
                )
            )
        if trailing["bottom"] is not None:
            ops.append(
                obj(
                    "trailing-low",
                    "swingLow",
                    scope="swing",
                    direction="bullish",
                    label=low_text,
                    style={
                        "color": direction_color("bullish", "swing"),
                        "lineStyle": "solid",
                        "labelSize": label_size,
                    },
                    price={"value": trailing["bottom"]},
                    anchorTime=trailing["bottomTime"],
                    confirmTime=close_time,
                    firstVisibleTime=trailing["bottomTime"],
                    status="active",
                    meta={
                        "extremes": low_strength,
                        "trailing": True,
                        "extendRight": True,
                        "labelAlign": "right",
                    },
                )
            )

    # ------------------------------------------------------------------
    # FVG（公允价值缺口，AC-09）：三根之间的不平衡带；回补即失效
    fvg_bars = bars
    fvg_bucket_close = True
    if fvg_timeframe:
        fvg_bars, fvg_bucket_close = _aggregate_for_timeframe(bars, fvg_timeframe)
    if show_fvgs and max_fvgs > 0 and len(fvg_bars) >= 3 and fvg_bucket_close:
        first = fvg_bars[-3]
        mid = fvg_bars[-2]
        third = fvg_bars[-1]
        first_high = float(first["high"])
        first_low = float(first["low"])
        third_high = float(third["high"])
        third_low = float(third["low"])
        # TV 的 Auto Threshold（drawFairValueGaps）：缺口 bar 取中间那根（time[1]），
        # 涨跌幅 = (close[1]-open[1])/open[1]；阈值 = 累计 |涨跌幅| / bar 数 * 2，
        # 中间 bar 的涨跌幅必须超过阈值才算有效缺口（阈值 = 0 时等价于不过滤）。
        mid_open = float(mid["open"])
        mid_close = float(mid["close"])
        bar_delta = (mid_close - mid_open) / mid_open if mid_open else 0.0
        s["deltaSum"] = s.get("deltaSum", 0.0) + abs(bar_delta)
        s["deltaBars"] = s.get("deltaBars", 0) + 1
        fvg_threshold = 0.0
        if fvg_auto_threshold and s["deltaBars"] > 0:
            fvg_threshold = s["deltaSum"] / s["deltaBars"] * 2.0
        gap = None
        if third_low > first_high and bar_delta > fvg_threshold:
            gap = ("bullish", first_high, third_low)
        elif third_high < first_low and -bar_delta > fvg_threshold:
            gap = ("bearish", third_high, first_low)
        if gap is not None:
            fvg_id = "fvg:%s:%d" % (gap[0], epoch(open_time))
            s["fvgs"].append(
                {
                    "id": fvg_id,
                    "direction": gap[0],
                    "top": gap[2],
                    "bottom": gap[1],
                    "anchorTime": first["openTime"],
                }
            )
            ops.append(
                obj(
                    fvg_id,
                    "fvgUp" if gap[0] == "bullish" else "fvgDown",
                    scope="swing",
                    direction=gap[0],
                    price={"top": gap[2], "bottom": gap[1]},
                    anchorTime=first["openTime"],
                    confirmTime=close_time,
                    firstVisibleTime=open_time,
                    status="active",
                    style={
                        "color": fvg_colors[gap[0]],
                        "opacity": 0.30,
                    },
                    meta={
                        "bars": 3,
                        "autoThreshold": fvg_auto_threshold,
                        "threshold": round(fvg_threshold, 6),
                        "extendBars": fvg_extend,
                        "hideLabel": True,
                        "borderless": True,
                    },
                )
            )
            ops.append({"op": "event", "kind": "fvgUp" if gap[0] == "bullish" else "fvgDown"})
        # 回补：多头缺口被收盘价跌穿下沿 / 空头缺口被收盘价涨穿上沿 → 删除
        for fvg in list(s["fvgs"]):
            filled = (
                close < fvg["bottom"] if fvg["direction"] == "bullish" else close > fvg["top"]
            )
            if filled:
                ops.append(
                    {"op": "object", "object": {"id": fvg["id"], "type": "fvgUp" if fvg["direction"] == "bullish" else "fvgDown", "status": "deleted"}}
                )
                s["fvgs"].remove(fvg)
        if len(s["fvgs"]) > max_fvgs:
            excess = len(s["fvgs"]) - max_fvgs
            for fvg in s["fvgs"][:excess]:
                ops.append(
                    {"op": "object", "object": {"id": fvg["id"], "type": "fvgUp" if fvg["direction"] == "bullish" else "fvgDown", "status": "deleted"}}
                )
            s["fvgs"] = s["fvgs"][excess:]

    # ------------------------------------------------------------------
    # 溢价/折价/均衡（AC-09 / TV drawPremiumDiscountZones）：锚定当前 trailing 区间
    # （未初始化时回退 lastHigh/lastLow）。trailing 的 top/bottom/锚点变化时原地更新
    # 这一组三个对象：固定 id（zone:premium / zone:discount / zone:equilibrium）upsert，
    # 永不删除，因此不会触发宿主的「已删除 id 复活」拒绝，且始终只有最新一组。
    zone_top = None
    zone_bottom = None
    zone_anchor = None
    trailing = s["trailing"]
    if (
        trailing["top"] is not None
        and trailing["bottom"] is not None
        and trailing["barTime"] is not None
    ):
        zone_top = trailing["top"]
        zone_bottom = trailing["bottom"]
        zone_anchor = trailing["barTime"]
    elif s["lastHigh"] is not None and s["lastLow"] is not None:
        zone_top = s["lastHigh"]["price"]
        zone_bottom = s["lastLow"]["price"]
        zone_anchor = s["lastLow"]["time"]
    if show_zones and zone_top is not None and zone_bottom is not None and zone_top > zone_bottom:
        zone_key = "%s:%s:%s" % (zone_top, zone_bottom, zone_anchor)
        if s["lastRangeId"] != zone_key:
            s["lastRangeId"] = zone_key
            anchor = zone_anchor
            ops.append(
                obj(
                    "zone:premium",
                    "premiumZone",
                    direction="bearish",
                    label=label_for("Premium", "溢价"),
                    # TV：溢价区是顶部 5% 窄带（0.95*top + 0.05*bottom）
                    price={"top": zone_top, "bottom": 0.95 * zone_top + 0.05 * zone_bottom},
                    anchorTime=anchor,
                    confirmTime=close_time,
                    firstVisibleTime=anchor,
                    status="active",
                    style={"color": zone_colors["premium"], "opacity": 0.20, "labelSize": label_size},
                    meta={
                        "borderless": True,
                        "labelPos": "topCenter",
                        "rangeHigh": zone_top,
                        "rangeLow": zone_bottom,
                    },
                )
            )
            ops.append(
                obj(
                    "zone:equilibrium",
                    "equilibrium",
                    label=label_for("Equilibrium", "均衡"),
                    # TV：均衡区是中位 5% 窄带矩形（0.525/0.475 权重）
                    price={
                        "top": 0.525 * zone_top + 0.475 * zone_bottom,
                        "bottom": 0.525 * zone_bottom + 0.475 * zone_top,
                    },
                    anchorTime=anchor,
                    confirmTime=close_time,
                    firstVisibleTime=anchor,
                    status="active",
                    style={"color": zone_colors["equilibrium"], "opacity": 0.20, "labelSize": label_size},
                    meta={"borderless": True, "labelPos": "rightMiddle"},
                )
            )
            ops.append(
                obj(
                    "zone:discount",
                    "discountZone",
                    direction="bullish",
                    label=label_for("Discount", "折价"),
                    # TV：折价区是底部 5% 窄带（0.95*bottom + 0.05*top）
                    price={"top": 0.95 * zone_bottom + 0.05 * zone_top, "bottom": zone_bottom},
                    anchorTime=anchor,
                    confirmTime=close_time,
                    firstVisibleTime=anchor,
                    status="active",
                    style={"color": zone_colors["discount"], "opacity": 0.20, "labelSize": label_size},
                    meta={
                        "borderless": True,
                        "labelPos": "bottomCenter",
                        "rangeHigh": zone_top,
                        "rangeLow": zone_bottom,
                    },
                )
            )

    # ------------------------------------------------------------------
    # 前一交易日/周/月高低（AC-09）：随 bar 流增量聚合每个周期的高低，只用「已经收完」的周期
    # （不含当前未完成周期，天然没有 lookahead）；会话从中途开始时 coverage=partial。
    for kind in ("day", "week", "month"):
        key = bucket_key(open_time, kind)
        slots = s["agg"][kind]
        current = slots.get("current")
        if current is None or current["key"] != key:
            if current is not None:
                slots["prev"] = current
            slots["current"] = {
                "key": key,
                "high": bar_high,
                "low": bar_low,
                "highTime": open_time,
                "lowTime": open_time,
                "first": open_time,
                "firstEpoch": epoch(open_time),
            }
        else:
            # 记录实际出现最高/最低价的 bar 时间（TV drawLevels 的 parsedTopTime/
            # parsedBottomTime：线从极值 bar 起向右延伸）
            if bar_high > current["high"]:
                current["high"] = bar_high
                current["highTime"] = open_time
            if bar_low < current["low"]:
                current["low"] = bar_low
                current["lowTime"] = open_time
        previous = slots.get("prev")
        if previous is None:
            continue
        if s["prevKeys"].get(kind) == previous["key"]:
            continue
        # 只保留「当前生效的一组」：新周期产出前，把上一组（base 层 + 前视层）撤掉，
        # 否则日线图上每个交易日会各留两条横线、登记表只增不删。
        old_key = s["prevKeys"].get(kind)
        if old_key is not None:
            for side in ("high", "low"):
                retract(
                    "prev:%s:%s:%s" % (kind, side, old_key),
                    "prev%s%s" % (kind.capitalize(), "High" if side == "high" else "Low"),
                )
                if lookahead_preview:
                    retract(
                        "lookahead:prev:%s:%s:%s" % (kind, side, old_key),
                        "prev%s%sPreview" % (kind.capitalize(), "High" if side == "high" else "Low"),
                    )
        s["prevKeys"][kind] = previous["key"]
        coverage = "full" if previous["firstEpoch"] <= bucket_start(kind, previous["key"]) else "partial"
        s["prevLevels"][kind] = {"high": previous["high"], "low": previous["low"]}
        s["prevBroken"][kind] = {"high": False, "low": False}
        period_tag = {"day": "PD", "week": "PW", "month": "PM"}[kind]
        period_label = (
            label_for(period_tag + "H", {"day": "前日高", "week": "前周高", "month": "前月高"}[kind]),
            label_for(period_tag + "L", {"day": "前日低", "week": "前周低", "month": "前月低"}[kind]),
        )
        for side, value, label in (
            ("high", previous["high"], period_label[0]),
            ("low", previous["low"], period_label[1]),
        ):
            if not level_visible[kind]:
                continue
            # 锚点取周期内实际出现极值的 bar（旧检查点没有该字段时回退桶首 bar）
            extreme_time = previous.get(
                "highTime" if side == "high" else "lowTime",
                previous["first"],
            )
            ops.append(
                obj(
                    "prev:%s:%s:%s" % (kind, side, previous["key"]),
                    "prev%s%s" % (kind.capitalize(), "High" if side == "high" else "Low"),
                    direction="bearish" if side == "high" else "bullish",
                    label=label,
                    price={"value": value},
                    anchorTime=extreme_time,
                    confirmTime=close_time,
                    # 与 TV 一致：从极值 bar 起向右延伸（lookaheadPreview=0，默认）。
                    # 调用方显式开 lookaheadPreview=1 时保持原契约：确认后才可见 +
                    # 独立的前视虚线层。
                    firstVisibleTime=close_time if lookahead_preview else extreme_time,
                    status="confirmed",
                    style={
                        "color": level_styles[kind][1],
                        "opacity": 0.85,
                        "lineStyle": level_styles[kind][0],
                        "labelSize": label_size,
                    },
                    meta={
                        "period": kind,
                        "coverage": coverage,
                        "lookahead": "off",
                        "extendRight": True,
                        "labelAlign": "right",
                    },
                )
            )
            if lookahead_preview:
                # 前视外观：同一价格，但「从周期第一根就看得见」——这是独立、带标识的显示层，
                # 默认样式明显更淡且点线，桌面端可整体关掉（lookaheadPreview=0）。
                ops.append(
                    obj(
                        "lookahead:prev:%s:%s:%s" % (kind, side, previous["key"]),
                        "prev%s%sPreview" % (kind.capitalize(), "High" if side == "high" else "Low"),
                        direction="bearish" if side == "high" else "bullish",
                        label=label + "†",
                        price={"value": value},
                        anchorTime=previous["first"],
                        confirmTime=close_time,
                        firstVisibleTime=previous["first"],
                        status="confirmed",
                        style={
                            "color": level_styles[kind][1],
                            "opacity": 0.28,
                            "lineStyle": "dotted",
                            "labelSize": label_size,
                        },
                        meta={
                            "period": kind,
                            "coverage": coverage,
                            "lookahead": "on",
                            "baseId": "prev:%s:%s:%s" % (kind, side, previous["key"]),
                        },
                    )
                )
    # 破前日/周/月高低：收盘首次越过时各发一次事件（同一周期内不重复）
    for kind, prefix in (("day", "pd"), ("week", "pw"), ("month", "pm")):
        levels = s["prevLevels"].get(kind)
        if not levels:
            continue
        broken = s["prevBroken"][kind]
        if not broken["high"] and close > levels["high"]:
            broken["high"] = True
            ops.append({"op": "event", "kind": "%shBreak" % prefix})
        if not broken["low"] and close < levels["low"]:
            broken["low"] = True
            ops.append({"op": "event", "kind": "%slBreak" % prefix})

    # 蜡烛着色（AC-09）：逐 bar 给出当前趋势色（无趋势为 null=默认色），
    # 客户端按时间合并成「每根蜡烛的颜色」；趋势不变也照常发，保证未着色根不会被误染。
    # LuxAlgo 默认不染蜡烛，所以只在 colorCandles 打开时才发。
    if color_candles:
        trend = s["swing"]["trend"]
        ops.append(
            {
                "op": "barColor",
                "color": bull_color if trend > 0 else (bear_color if trend < 0 else None),
            }
        )

    for ob in list(s["orderBlocks"]):
        top = ob["top"]
        bottom = ob["bottom"]
        if ob["direction"] == "bullish":
            touched = bar_low <= top
            invalidated = bullish_mitigation_price < bottom
        else:
            touched = bar_high >= bottom
            invalidated = bearish_mitigation_price > top
        if touched and not ob.get("mitigated"):
            ob["mitigated"] = True
            ob_scope = ob.get("scope", "swing")
            ops.append({"op": "event", "kind": "obMitigated"})
            ops.append(
                obj(
                    ob["id"],
                    "orderBlock",
                    scope=ob_scope,
                    direction=ob["direction"],
                    style={"color": ob_color(ob["direction"], ob_scope), "opacity": 0.20},
                    price={"top": top, "bottom": bottom},
                    anchorTime=ob["anchorTime"],
                    confirmTime=ob["confirmTime"],
                    status="mitigated",
                    meta={
                        "origin": "break",
                        "filter": ob_filter,
                        "group": ob_scope,
                        "hideLabel": True,
                        "borderless": True,
                        "mitigated": True,
                    },
                )
            )
        if invalidated:
            ops.append(
                {"op": "object", "object": {"id": ob["id"], "type": "orderBlock", "status": "deleted"}}
            )
            s["orderBlocks"].remove(ob)

    # 分组上限：内部/摆动各留自己的数量（TV 的两个输入），再受全局 maxOrderBlocks 约束。
    for group, cap in (("internal", internal_ob_count), ("swing", swing_ob_count)):
        group_obs = [ob for ob in s["orderBlocks"] if ob.get("scope", "swing") == group]
        if len(group_obs) <= cap:
            continue
        for ob in group_obs[: len(group_obs) - cap]:
            ops.append(
                {"op": "object", "object": {"id": ob["id"], "type": "orderBlock", "status": "deleted"}}
            )
            s["orderBlocks"].remove(ob)

    if len(s["orderBlocks"]) > max_ob:
        excess = len(s["orderBlocks"]) - max_ob
        for ob in s["orderBlocks"][:excess]:
            ops.append(
                {"op": "object", "object": {"id": ob["id"], "type": "orderBlock", "status": "deleted"}}
            )
        s["orderBlocks"] = s["orderBlocks"][excess:]

    swing_high = s["swing"]["high"]
    swing_low = s["swing"]["low"]
    ops.append(
        {
            "op": "point",
            "layer": "swingHigh",
            "value": None if swing_high is None else swing_high["price"],
            "segment": None,
        }
    )
    ops.append(
        {
            "op": "point",
            "layer": "swingLow",
            "value": None if swing_low is None else swing_low["price"],
            "segment": None,
        }
    )
    return {"state": s, "ops": ops}
