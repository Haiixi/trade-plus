package com.tradepulse.alert.service;

import java.util.ArrayDeque;
import java.util.Deque;

import org.springframework.stereotype.Component;

/**
 * 出站限流：飞书自定义机器人上限 100 条/分钟、5 条/秒（设计 §8）。
 * 双桶滑动窗口，单实例内存实现；多实例需换共享计数。
 */
@Component
public class OutboundRateLimiter {

    private static final int PER_SECOND = 5;
    private static final int PER_MINUTE = 100;

    private final Deque<Long> secondWindow = new ArrayDeque<>();
    private final Deque<Long> minuteWindow = new ArrayDeque<>();

    /** 尝试获取一个发送许可；不允许时返回需要等待的毫秒数。 */
    public synchronized long acquire(long nowMillis) {
        evict(nowMillis);
        if (secondWindow.size() < PER_SECOND && minuteWindow.size() < PER_MINUTE) {
            secondWindow.addLast(nowMillis);
            minuteWindow.addLast(nowMillis);
            return 0;
        }
        long waitSecond = secondWindow.size() >= PER_SECOND
                ? secondWindow.peekFirst() + 1_000 - nowMillis
                : 0;
        long waitMinute = minuteWindow.size() >= PER_MINUTE
                ? minuteWindow.peekFirst() + 60_000 - nowMillis
                : 0;
        return Math.max(1, Math.max(waitSecond, waitMinute));
    }

    public synchronized void record(long nowMillis) {
        secondWindow.addLast(nowMillis);
        minuteWindow.addLast(nowMillis);
    }

    private void evict(long nowMillis) {
        while (!secondWindow.isEmpty() && secondWindow.peekFirst() <= nowMillis - 1_000) {
            secondWindow.pollFirst();
        }
        while (!minuteWindow.isEmpty() && minuteWindow.peekFirst() <= nowMillis - 60_000) {
            minuteWindow.pollFirst();
        }
    }
}
