import { useEffect, useState } from 'react';
import { fetchRealExecutionEligibility } from './api';
import type { TradeTaskView } from './types';

/**
 * 列表页的 realSubmitArmed 兜底：TradeTaskView 未携带该字段的 REAL 交易，
 * 逐条查 GET /api/v1/execution/eligibility?tradeTaskPublicId，用于显示「本轮未开启真实下单」。
 * 查询失败静默忽略（不显示误导性的未武装提示）。
 */
export function useRealSubmitArmedMap(
  tasks: readonly TradeTaskView[] | null | undefined,
): Record<string, boolean> {
  const [armed, setArmed] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (!tasks || tasks.length === 0) return;
    const missing = tasks.filter(
      (task) =>
        task.executionChannel === 'REAL' &&
        typeof task.realSubmitArmed !== 'boolean' &&
        armed[task.publicId] === undefined,
    );
    if (missing.length === 0) return;
    let cancelled = false;
    Promise.all(
      missing.map((task) =>
        fetchRealExecutionEligibility({ tradeTaskPublicId: task.publicId })
          .then((res) => [task.publicId, res.realSubmitArmed] as const)
          .catch(() => null),
      ),
    ).then((results) => {
      if (cancelled) return;
      const next: Record<string, boolean> = {};
      for (const result of results) {
        if (result) next[result[0]] = result[1];
      }
      if (Object.keys(next).length > 0) {
        setArmed((prev) => ({ ...prev, ...next }));
      }
    });
    return () => {
      cancelled = true;
    };
  }, [tasks, armed]);

  return armed;
}
