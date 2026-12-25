lwc-repro — lightweight-charts 5.2.0 多段折线在重复 setData 下的行为验证（不含产品代码）

目的：检验「每条折线按空白点拆成多段独立 LineSeries」的做法在研究层状态变化
（对内容不变的数据重复 setData + applyOptions）下是否稳定。

内容：只用仓库安装的 lightweight-charts 5.2.0（standalone UMD 构建，
lightweight-charts.standalone.development.js，来自 apps/web/node_modules）：
1 个蜡烛序列 + 两条折线（bull #E84A54 / bear #00B883），每条按空白点拆成
多段独立 LineSeries（数据中段起始、含空白点），随后对**内容不变的数据**
（相同内容的新数组）重复 setData + applyOptions 5 轮，每轮逐列测量两种
颜色的不透明像素段。

文件：
- index.html：被测页面（含测量函数 __measure 与重复 setData 的
  __repeatSetData；applyOptions 只改 lineWidth/visible，颜色保留各序列
  创建时的值）。
- lightweight-charts.standalone.development.js：被测库副本。
- run.mjs：无界面 Chrome（CDP）驱动；file:// 下 module 受限，页面需经
  HTTP 提供（读 REPRO_URL 环境变量）。
- result.txt：修正后的一次实际运行输出。

运行方式（示例）：
  在 lwc-repro 目录启动一个静态服务（如端口 8945），然后
  REPRO_URL=http://127.0.0.1:8945/index.html node run.mjs

result.txt 的结论（修正版，颜色逐序列保留）：
- 单个 LineSeries 会把空白点两侧的有效点直连（跨缺口连线）；安装的
  5.2.0 没有 LineType.WithSegments 可用。
- 拆成多段独立 LineSeries 后：跨缺口连线消失，段与数据段一一对应；
  对内容不变的数据重复 setData 5 轮，位置逐轮稳定，没有任何段丢失
  （段计数在边界抗锯齿阈值下的 ±1 合并/拆分属测量噪声）。
- 早期记录（本仓库 2026-11-27 版本之前）曾出现「轮次 1 后 bull 只剩
  1 段、bear 碎裂」——那是复现脚本自身把除第一个序列外的所有段都刷成
  同一种颜色（颜色分配缺陷）造成的，不是库的渲染损坏；已修正并复核。

即：多段 LineSeries 在内容不变的重复 setData 下是稳定的，它是可行的
备选方案。研究层折线最终仍采用图元绘制（理由见 CandleChart.tsx 的注释
与批次 change-notes.txt），与渲染损坏无关。
