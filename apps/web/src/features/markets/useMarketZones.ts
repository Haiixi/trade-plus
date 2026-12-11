import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../shared/http';
import { apiErrorText } from '../../shared/http/errors';
import { readStoredLang } from '../../shared/i18n';
import { fetchMarketZones, type MarketZone } from './marketZonesApi';
import type { MarketZonesStatus } from './marketZoneModel';

/**
 * 区域接口取数（B10 / B36）：当前标的与周期的后端区域。
 *
 * - `enabled` 为假时不发请求，状态保持 `idle`；
 * - 标的或周期变化时清空区域并立即重取；
 * - `refreshKey` 变化时防抖 1.5 秒后在后台重取，期间保留已加载的区域；
 * - 请求失败时状态为 `error` 且区域为空；
 * - 用请求代次丢弃已经过期的响应（标的 / 周期已变或组件已卸载）。
 */

export type UseMarketZonesArgs = {
  instrumentId: string;
  interval: string;
  enabled: boolean;
  /** 刷新键：最新一根已收盘 K 线的开盘时间；变化即触发后台刷新。 */
  refreshKey: string | null;
};

export type UseMarketZonesResult = {
  status: MarketZonesStatus;
  zones: MarketZone[];
  total: number;
  error: string | null;
  reload: () => void;
};

const REFRESH_DEBOUNCE_MS = 1500;

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return apiErrorText(err, readStoredLang());
  if (err instanceof Error) return err.message;
  return '加载区域失败';
}

export function useMarketZones(args: UseMarketZonesArgs): UseMarketZonesResult {
  const { instrumentId, interval, enabled, refreshKey } = args;

  const [status, setStatus] = useState<MarketZonesStatus>('idle');
  const [zones, setZones] = useState<MarketZone[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [manualNonce, setManualNonce] = useState(0);

  /** 请求代次：标的/周期变化、禁用或卸载时递增，旧响应全部作废。 */
  const genRef = useRef(0);
  /** 最近一次 refreshKey：区分「首次加载」与「后台刷新」。 */
  const lastRefreshKeyRef = useRef<string | null>(null);
  /** 当前 refreshKey 的最新值（首次加载与后台刷新共用；避免把它塞进主效果依赖）。 */
  const refreshKeyRef = useRef(refreshKey);
  refreshKeyRef.current = refreshKey;

  const load = useCallback(
    (mode: 'replace' | 'background') => {
      const gen = ++genRef.current;
      if (mode === 'replace') {
        setZones([]);
        setTotal(0);
        setStatus('loading');
      }
      setError(null);
      void (async () => {
        try {
          const result = await fetchMarketZones({ instrumentId, interval });
          if (gen !== genRef.current) return;
          setZones(result.items ?? []);
          setTotal(result.total ?? result.items?.length ?? 0);
          setStatus('ready');
          setError(null);
        } catch (err) {
          if (gen !== genRef.current) return;
          setZones([]);
          setTotal(0);
          setStatus('error');
          setError(errorMessage(err));
        }
      })();
    },
    [instrumentId, interval],
  );

  // 标的 / 周期 / 启用状态变化：清空并立即重取。
  useEffect(() => {
    if (!enabled) {
      genRef.current += 1;
      lastRefreshKeyRef.current = null;
      setZones([]);
      setTotal(0);
      setStatus('idle');
      setError(null);
      return;
    }
    lastRefreshKeyRef.current = refreshKeyRef.current;
    load('replace');
    return () => {
      // 代次作废：本轮的响应不再写入状态
      genRef.current += 1;
    };
  }, [enabled, instrumentId, interval, manualNonce, load]);

  // refreshKey 变化：防抖后在后台重取，期间保留已有区域。
  useEffect(() => {
    if (!enabled) return;
    if (refreshKey === lastRefreshKeyRef.current) return;
    lastRefreshKeyRef.current = refreshKey;
    const timer = window.setTimeout(() => load('background'), REFRESH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [enabled, refreshKey, load]);

  const reload = useCallback(() => {
    setManualNonce((n) => n + 1);
  }, []);

  return { status, zones, total, error, reload };
}
