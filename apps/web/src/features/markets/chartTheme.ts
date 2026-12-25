/**
 * 图表配色：与全局设计 token 对齐（同一套底色 / 文字 / 涨跌色）。
 *
 * <p>图表 background = 卡片面 `--surface`，文字取 `--fg-2`；
 * 涨跌色直接复用 `--success` / `--danger`，保证 K 线与按钮、状态标签是同一套绿/红，
 * 避免图表偏黄绿、界面偏青绿这种"两张皮"。
 */
export type ChartPalette = {
  background: string;
  text: string;
  grid: string;
  border: string;
  crosshair: string;
  up: string;
  down: string;
  upWick: string;
  downWick: string;
  volumeUp: string;
  volumeDown: string;
  legendMuted: string;
};

export const eyeCarePalette: ChartPalette = {
  background: '#f4f8f3',
  text: '#34443b',
  grid: 'rgba(120, 145, 128, 0.20)',
  border: '#c9d8cd',
  crosshair: 'rgba(47, 111, 95, 0.45)',
  up: '#2e7d5b',
  down: '#b42318',
  upWick: '#2e7d5b',
  downWick: '#b42318',
  volumeUp: 'rgba(46, 125, 91, 0.32)',
  volumeDown: 'rgba(180, 35, 24, 0.30)',
  legendMuted: '#566b60',
};

export const chartPalette = eyeCarePalette;
