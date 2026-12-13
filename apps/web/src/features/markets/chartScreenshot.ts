/**
 * 图表截图：把 CandleChart 容器内的所有 canvas 按 DOM 顺序合成为一张 PNG。
 *
 * 图表由多个 canvas（主图/副图/覆盖层）叠加而成，直接抓某一个 canvas 会缺层；
 * 这里按每个 canvas 的屏幕位置合成，适用于回放分析截图。
 */
export async function downloadChartScreenshot(
  host: HTMLElement | null,
  filename: string,
): Promise<boolean> {
  if (!host) return false;
  const canvases = Array.from(host.querySelectorAll('canvas')).filter((canvas) => {
    const rect = canvas.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  });
  if (canvases.length === 0) return false;

  const hostRect = host.getBoundingClientRect();
  if (hostRect.width <= 0 || hostRect.height <= 0) return false;

  const dpr = Math.max(1, Math.min(3, window.devicePixelRatio || 1));
  const out = document.createElement('canvas');
  out.width = Math.max(1, Math.round(hostRect.width * dpr));
  out.height = Math.max(1, Math.round(hostRect.height * dpr));
  const ctx = out.getContext('2d');
  if (!ctx) return false;

  // 图表背景是浅色；先铺白，避免透明 canvas 叠加后截图发黑。
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, out.width, out.height);

  for (const canvas of canvases) {
    const rect = canvas.getBoundingClientRect();
    const x = (rect.left - hostRect.left) * dpr;
    const y = (rect.top - hostRect.top) * dpr;
    const w = rect.width * dpr;
    const h = rect.height * dpr;
    try {
      ctx.drawImage(canvas, x, y, w, h);
    } catch {
      // 跨域 canvas 或已卸载节点：跳过，不阻塞其它层。
    }
  }

  const blob = await new Promise<Blob | null>((resolve) => {
    out.toBlob((value) => resolve(value), 'image/png');
  });
  if (!blob) return false;

  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.rel = 'noopener';
    document.body.appendChild(link);
    link.click();
    link.remove();
    return true;
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(url), 1500);
  }
}
