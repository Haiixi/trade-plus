/**
 * 图表配色：主图与副图统一使用「护眼淡绿」主题。
 *
 * 选色偏柔和的鼠尾草绿，降低大面积深色/高对比带来的视觉疲劳；
 * 涨跌仍用绿/红以保持直觉，但降低了饱和度。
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
  background: '#eaf2e0',
  text: '#3d5645',
  grid: 'rgba(132, 158, 126, 0.30)',
  border: '#b2c7a3',
  crosshair: 'rgba(84, 116, 90, 0.55)',
  up: '#2c8150',
  down: '#b34c45',
  upWick: '#2c8150',
  downWick: '#b34c45',
  volumeUp: 'rgba(47, 143, 87, 0.38)',
  volumeDown: 'rgba(194, 86, 78, 0.38)',
  legendMuted: '#57735f',
};

export const chartPalette = eyeCarePalette;
