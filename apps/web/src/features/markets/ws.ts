import { getAccessToken } from '../auth/session';
import type { Candle, CandleInterval } from './types';

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '';
const RECONNECT_BASE_DELAY_MS = 1000;
const RECONNECT_MAX_DELAY_MS = 30_000;

export type CandlePushHandler = (candle: Candle) => void;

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
  close: () => void;
};

export function connectMarketdataWs(onCandle: CandlePushHandler): MarketdataWs {
  let socket: WebSocket | null = null;
  let closed = false;
  let reconnectAttempts = 0;
  let reconnectTimer = 0;
  let pending: { action: string; instrumentId: string; interval: string }[] = [];

  function send(msg: { action: string; instrumentId: string; interval: string }) {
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
      const queue = pending;
      pending = [];
      for (const msg of queue) send(msg);
    };
    socket.onmessage = (ev) => {
      try {
        const data = JSON.parse(String(ev.data)) as {
          type?: string;
          payload?: Candle;
        };
        if (data.type === 'candle' && data.payload) {
          onCandle(data.payload);
        }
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
      send({ action: 'subscribe', instrumentId, interval });
    },
    unsubscribe(instrumentId, interval) {
      send({ action: 'unsubscribe', instrumentId, interval });
    },
    close() {
      closed = true;
      pending = [];
      window.clearTimeout(reconnectTimer);
      socket?.close();
      socket = null;
    },
  };
}
