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
  background: '#e9f1e3',
  text: '#3f5a47',
  grid: 'rgba(146, 172, 140, 0.38)',
  border: '#c2d4b8',
  crosshair: 'rgba(84, 116, 90, 0.55)',
  up: '#2f8f57',
  down: '#c2564e',
  upWick: '#2f8f57',
  downWick: '#c2564e',
  volumeUp: 'rgba(47, 143, 87, 0.38)',
  volumeDown: 'rgba(194, 86, 78, 0.38)',
  legendMuted: '#5c7a63',
};

export const chartPalette = eyeCarePalette;
