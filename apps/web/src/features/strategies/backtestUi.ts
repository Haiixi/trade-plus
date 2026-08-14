export function formatJobStatus(status: string, followLive: boolean): string {
  if (status === 'PENDING') return '排队中';
  if (status === 'RUNNING') return followLive ? '增量跟踪中' : '运行中';
  if (status === 'SUCCEEDED') return '已完成';
  if (status === 'FAILED') return '失败';
  if (status === 'CANCELLED') return '已取消';
  return status;
}

/** API maxDrawdown 为比例小数，如 "0.12" → "12.0%" */
export function formatMaxDrawdown(raw: string): string {
  const n = Number(raw);
  if (!Number.isFinite(n)) return raw;
  return `${(n * 100).toFixed(1)}%`;
}

export function shortPublicId(id: string): string {
  return id.slice(0, 8);
}
