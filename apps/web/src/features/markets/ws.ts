import { getAccessToken } from '../auth/session';
import type { ChartSubscribeFrame } from './chartStudiesApi';
import { WsSubscriptionTracker } from './wsSubscriptionTracker';
import type { Candle, CandleInterval } from './types';

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '';
const RECONNECT_BASE_DELAY_MS = 1000;
const RECONNECT_MAX_DELAY_MS = 30_000;

export type CandlePushHandler = (candle: Candle) => void;

/** 服务端推送帧的宽松形状；调用方按 type 自行收窄。 */
export type MarketdataFrame = { type?: string } & Record<string, unknown>;

export type MarketdataWsOptions = {
  /** 每个解析后的服务端帧（含 type:"candle"）都会回调。 */
  onFrame?: (frame: MarketdataFrame) => void;
};

function wsUrl(): string {
  const token = getAccessToken() ?? '';
  const base = API_BASE
    ? API_BASE.replace(/^http/i, 'ws')
    : `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}`;
  return `${base}/ws/marketdata?access_token=${encodeURIComponent(token)}`;
}

export type MarketdataWs = {
  subscribe: (instrumentId: string, interval: CandleInterval) => void;
  unsubscribe: (instrumentId: string, interval: CandleInterval) => void;
  /** 一次性发送图表协议帧（不做订阅跟踪，如 chart.unsubscribe）。 */
  sendChart: (frame: ChartSubscribeFrame | { type: 'chart.unsubscribe'; sessionId: string }) => void;
  /**
   * 更新跟踪的 chart.subscribe 帧（null 清除）。
   * 换会话时自动对旧会话发送 chart.unsubscribe；不自动发送订阅本身（由 sendChart 显式发送）。
   */
  setChartSubscription: (frame: ChartSubscribeFrame | null) => void;
  close: () => void;
};

export function connectMarketdataWs(
  onCandle: CandlePushHandler,
  options: MarketdataWsOptions = {},
): MarketdataWs {
  const onFrame = options.onFrame;
  const tracker = new WsSubscriptionTracker();
  let socket: WebSocket | null = null;
  let closed = false;
  let reconnectAttempts = 0;
  let reconnectTimer = 0;
  let pending: unknown[] = [];

  function rawSend(msg: unknown) {
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify(msg));
    } else {
      pending.push(msg);
    }
  }

  function scheduleReconnect() {
    if (closed) return;
    const delay = Math.min(
      RECONNECT_BASE_DELAY_MS * 2 ** reconnectAttempts,
      RECONNECT_MAX_DELAY_MS,
    );
    reconnectAttempts += 1;
    // wsUrl() re-reads the access token, so a refreshed token is picked up on retry.
    reconnectTimer = window.setTimeout(open, delay);
  }

  function open() {
    if (closed) return;
    socket = new WebSocket(wsUrl());
    socket.onopen = () => {
      reconnectAttempts = 0;
      // 先按发送顺序冲掉断线前排队的帧，再重发跟踪的订阅（去重避免同一帧重复发）。
      const queue = pending;
      pending = [];
      const seen = new Set<string>();
      for (const msg of queue) {
        const json = JSON.stringify(msg);
        seen.add(json);
        rawSend(msg);
      }
      for (const msg of tracker.framesToSendOnOpen()) {
        const json = JSON.stringify(msg);
        if (seen.has(json)) continue;
        rawSend(msg);
      }
    };
    socket.onmessage = (ev) => {
      try {
        const data = JSON.parse(String(ev.data)) as MarketdataFrame;
        if (data.type === 'candle' && data.payload) {
          onCandle(data.payload as Candle);
        }
        onFrame?.(data);
      } catch {
        // ignore malformed frames
      }
    };
    socket.onclose = () => {
      socket = null;
      scheduleReconnect();
    };
  }

  open();

  return {
    subscribe(instrumentId, interval) {
      tracker.subscribeCandle(instrumentId, interval);
      rawSend({ action: 'subscribe', instrumentId, interval });
    },
    unsubscribe(instrumentId, interval) {
      tracker.unsubscribeCandle(instrumentId, interval);
      rawSend({ action: 'unsubscribe', instrumentId, interval });
    },
    sendChart(frame) {
      rawSend(frame);
    },
    setChartSubscription(frame) {
      const prev = tracker.chartSubscription();
      tracker.setChartSubscription(frame);
      if (prev && (frame == null || frame.sessionId !== prev.sessionId)) {
        rawSend({ type: 'chart.unsubscribe', sessionId: prev.sessionId });
      }
    },
    close() {
      closed = true;
      pending = [];
      tracker.clear();
      window.clearTimeout(reconnectTimer);
      socket?.close();
      socket = null;
    },
  };
}
