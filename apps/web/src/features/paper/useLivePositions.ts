import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiErrorText } from '../../shared/http/errors';
import { useI18n } from '../../shared/i18n';
import { connectMarketdataWs } from '../markets/ws';
import type { Candle } from '../markets/types';
import { fetchAccount, fetchOrders } from './api';
import {
  derivePositionView,
  fastPollDeadlineFor,
  isCryptoInstrument,
  pollIntervalMs,
  toNumber,
  type LivePositionView,
} from './positionMath';
import type { Position } from './types';

/**
 * 实时持仓 Hook（需求 §16.4）：
 * - 拉取账户详情对外给出持仓；有持仓或未完成订单时每 3 秒刷新（document.hidden 时跳过）；
 * - 下单 / 平仓 / 手动刷新（refreshToken 变化或 reload()）后进入快速轮询：每 1 秒、
 *   最长 40 秒，直到没有 NEW / SUBMITTED 订单为止——保证成交后持仓立刻出现 / 消失；
 * - 加密货币持仓另建一条行情 WebSocket，用 K 线 close 覆盖后端现价并本地重算浮盈；
 *   连接失败或长时间无帧时静默回退到后端轮询值，不报错打扰用户；
 * - WebSocket 价格的重渲染节流到每秒最多一次。
 */
export function useLivePositions(
  accountPublicId: string,
  refreshToken: number,
  enabled: boolean,
): {
  positions: Position[];
  /** 首次数据尚未到达（区分「加载中」与「空状态」）。 */
  loading: boolean;
  error: string | null;
  /** 合并实时价后的行视图（含本地重算的盈亏 / 市值）。 */
  rows: LivePositionView[];
  /** 立即刷新一次并进入快速轮询窗口。 */
  reload: () => void;
} {
  const { lang } = useI18n();
  const [positions, setPositions] = useState<Position[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);
  const [livePrices, setLivePrices] = useState<Record<string, number>>({});

  const fastDeadlineRef = useRef<number | null>(null);
  const hasOpenOrdersRef = useRef(false);
  const hasPositionsRef = useRef(false);
  const lastKickRef = useRef('');
  const prevAccountRef = useRef<string | null>(null);

  /** 立即刷新一次并进入快速轮询窗口（平仓 / 强删后由面板调用）。 */
  const reload = useCallback(() => {
    setReloadTick((tick) => tick + 1);
  }, []);

  // ---- 轮询循环：单条 setTimeout 链，间隔每拍重算 ----
  useEffect(() => {
    if (!enabled || !accountPublicId) {
      setPositions(null);
      setError(null);
      hasOpenOrdersRef.current = false;
      hasPositionsRef.current = false;
      return;
    }
    // 换账户时清空旧数据进加载态，避免串显上一个账户的持仓；仅下单 / 平仓 / 手动刷新进入快速窗口。
    if (prevAccountRef.current !== accountPublicId) {
      prevAccountRef.current = accountPublicId;
      setPositions(null);
      setError(null);
    }
    const kick = `${refreshToken}:${reloadTick}`;
    if (lastKickRef.current !== kick) {
      lastKickRef.current = kick;
      fastDeadlineRef.current = fastPollDeadlineFor(Date.now());
    }
    let cancelled = false;
    let timer = 0;

    const runFetch = async () => {
      try {
        const [acct, ords] = await Promise.all([
          fetchAccount(accountPublicId),
          fetchOrders(accountPublicId),
        ]);
        if (cancelled) return;
        setPositions(acct.positions ?? []);
        setError(null);
        hasOpenOrdersRef.current = ords.some(
          (o) => o.status === 'NEW' || o.status === 'SUBMITTED',
        );
        hasPositionsRef.current = (acct.positions ?? []).length > 0;
      } catch (err) {
        if (cancelled) return;
        setError(apiErrorText(err, lang));
      }
    };

    const schedule = () => {
      if (cancelled) return;
      const interval = pollIntervalMs(
        Date.now(),
        fastDeadlineRef.current,
        hasOpenOrdersRef.current,
        hasPositionsRef.current,
      );
      if (interval <= 0) return; // 空仓且无未完成订单：暂停轮询
      timer = window.setTimeout(() => {
        if (cancelled) return;
        // 页面隐藏时跳过本轮抓取，继续等下一拍
        if (document.hidden) {
          schedule();
          return;
        }
        void runFetch().then(schedule);
      }, interval);
    };

    void runFetch().then(schedule);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [enabled, accountPublicId, refreshToken, reloadTick, lang]);

  // ---- 加密货币持仓：一条 WebSocket，逐标的订阅 1m K 线，close 作为实时价 ----
  const cryptoKey = useMemo(
    () =>
      (positions ?? [])
        .filter((p) => isCryptoInstrument(p.instrumentId))
        .map((p) => p.instrumentId)
        .sort()
        .join('|'),
    [positions],
  );

  useEffect(() => {
    if (!cryptoKey) {
      setLivePrices((prev) => (Object.keys(prev).length > 0 ? {} : prev));
      return;
    }
    const ids = cryptoKey.split('|');
    const priceMap: Record<string, number> = {};
    let closed = false;
    let flushTimer = 0;
    let lastRenderAt = 0;
    let lastFrameAt = Date.now();

    // 重渲染节流：每秒最多把价格快照同步进 state 一次
    const flush = () => {
      flushTimer = 0;
      lastRenderAt = Date.now();
      setLivePrices({ ...priceMap });
    };
    const scheduleFlush = () => {
      if (flushTimer) return;
      const wait = Math.max(0, 1000 - (Date.now() - lastRenderAt));
      flushTimer = window.setTimeout(() => {
        if (!closed) flush();
      }, wait);
    };

    let ws: ReturnType<typeof connectMarketdataWs> | null = null;
    try {
      ws = connectMarketdataWs((candle: Candle) => {
        if (closed) return;
        lastFrameAt = Date.now();
        const close = toNumber(candle.close);
        if (close != null) {
          priceMap[candle.instrumentId] = close;
          scheduleFlush();
        }
      });
      // CandleInterval 不含 1m，平台支持的最小周期是 5m：用 5m K 线的 close 跟踪现价
      for (const id of ids) {
        ws.subscribe(id, '5m');
      }
    } catch {
      // 连接失败：静默回退到后端轮询值，不报错打扰用户
      ws = null;
    }

    // 看门狗：长时间没有帧就丢弃实时价覆盖，回退后端轮询值（同样静默）
    const watchdog = window.setInterval(() => {
      if (closed) return;
      if (Date.now() - lastFrameAt > 60_000 && Object.keys(priceMap).length > 0) {
        for (const key of Object.keys(priceMap)) delete priceMap[key];
        scheduleFlush();
      }
    }, 30_000);

    return () => {
      closed = true;
      window.clearInterval(watchdog);
      if (flushTimer) window.clearTimeout(flushTimer);
      if (ws) {
        for (const id of ids) {
          ws.unsubscribe(id, '5m');
        }
        ws.close();
      }
    };
  }, [cryptoKey]);

  const rows = useMemo(() => {
    const list = positions ?? [];
    return list.map((p) => derivePositionView(p, livePrices[p.instrumentId] ?? null));
  }, [positions, livePrices]);

  return {
    positions: positions ?? [],
    loading: positions == null,
    error,
    rows,
    reload,
  };
}
