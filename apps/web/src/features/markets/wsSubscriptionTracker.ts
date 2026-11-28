import type { ChartSubscribeFrame } from './chartStudiesApi';

/**
 * WS 连接的订阅跟踪：记录当前的 K 线订阅与至多一个图表订阅帧。
 * 连接每次 open（首次与重连）按稳定顺序重发：先 K 线订阅，再图表订阅。
 */

export type CandleSubscribeFrame = {
  action: 'subscribe';
  instrumentId: string;
  interval: string;
};

export type CandleUnsubscribeFrame = {
  action: 'unsubscribe';
  instrumentId: string;
  interval: string;
};

export type TrackedOutboundFrame = CandleSubscribeFrame | ChartSubscribeFrame;

function candleKey(instrumentId: string, interval: string): string {
  return `${instrumentId}|${interval}`;
}

export class WsSubscriptionTracker {
  /** 插入序 = 订阅顺序，重发顺序稳定。 */
  private candleSubs = new Map<string, CandleSubscribeFrame>();
  private chart: ChartSubscribeFrame | null = null;

  subscribeCandle(instrumentId: string, interval: string): void {
    this.candleSubs.set(candleKey(instrumentId, interval), {
      action: 'subscribe',
      instrumentId,
      interval,
    });
  }

  unsubscribeCandle(instrumentId: string, interval: string): void {
    this.candleSubs.delete(candleKey(instrumentId, interval));
  }

  setChartSubscription(frame: ChartSubscribeFrame | null): void {
    this.chart = frame;
  }

  chartSubscription(): ChartSubscribeFrame | null {
    return this.chart;
  }

  /** open 时应发送的帧：K 线订阅在前，图表订阅在后。 */
  framesToSendOnOpen(): TrackedOutboundFrame[] {
    const frames: TrackedOutboundFrame[] = [...this.candleSubs.values()];
    if (this.chart) frames.push(this.chart);
    return frames;
  }

  clear(): void {
    this.candleSubs.clear();
    this.chart = null;
  }
}
