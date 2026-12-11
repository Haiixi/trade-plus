import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../shared/http';
import { apiErrorText } from '../../shared/http/errors';
import { readStoredLang } from '../../shared/i18n';
import { fetchMarketSignals, type MarketSignal } from './marketSignalsApi';

/**
 * 后端信号取数（B37）：当前用户自己的策略与策略组合在该标的、该周期的信号。
 *
 * - `enabled` 为假时不发请求，状态保持 `idle`；
 * - 标的或周期变化时清空信号并立即重取；
 * - `refreshKey` 变化时防抖 1.5 秒后在后台重取，期间保留已加载的信号；
 * - 请求失败时状态为 `error` 且信号为空（不弹错误）；
 * - 用请求代次丢弃已经过期的响应（标的 / 周期已变或组件已卸载）。
 */

export type MarketSignalsStatus = 'idle' | 'loading' | 'ready' | 'error';

export type UseMarketSignalsArgs = {
  instrumentId: string;
  interval: string;
  enabled: boolean;
  /** 刷新键：最新一根已收盘 K 线的开盘时间；变化即触发后台刷新。 */
  refreshKey: string | null;
};

export type UseMarketSignalsResult = {
  status: MarketSignalsStatus;
  signals: MarketSignal[];
  error: string | null;
};

const REFRESH_DEBOUNCE_MS = 1500;

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return apiErrorText(err, readStoredLang());
  if (err instanceof Error) return err.message;
  return '加载信号失败';
}

export function useMarketSignals(args: UseMarketSignalsArgs): UseMarketSignalsResult {
  const { instrumentId, interval, enabled, refreshKey } = args;

  const [status, setStatus] = useState<MarketSignalsStatus>('idle');
  const [signals, setSignals] = useState<MarketSignal[]>([]);
  const [error, setError] = useState<string | null>(null);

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
        setSignals([]);
        setStatus('loading');
      }
      setError(null);
      void (async () => {
        try {
          const result = await fetchMarketSignals({ instrumentId, interval });
          if (gen !== genRef.current) return;
          setSignals(result.items ?? []);
          setStatus('ready');
          setError(null);
        } catch (err) {
          if (gen !== genRef.current) return;
          setSignals([]);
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
      setSignals([]);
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
  }, [enabled, instrumentId, interval, load]);

  // refreshKey 变化：防抖后在后台重取，期间保留已有信号。
  useEffect(() => {
    if (!enabled) return;
    if (refreshKey === lastRefreshKeyRef.current) return;
    lastRefreshKeyRef.current = refreshKey;
    const timer = window.setTimeout(() => load('background'), REFRESH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [enabled, refreshKey, load]);

  return { status, signals, error };
}
