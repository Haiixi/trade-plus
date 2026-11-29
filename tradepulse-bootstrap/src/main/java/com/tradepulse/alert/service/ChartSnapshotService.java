package com.tradepulse.alert.service;

import java.awt.BasicStroke;
import java.awt.Color;
import java.awt.Font;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

import javax.imageio.ImageIO;

import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;

import lombok.RequiredArgsConstructor;

/**
 * 服务端图表快照：最近 N 根 K 线 + 入场/止损/止盈线，输出 PNG（设计 §3.7）。
 *
 * <p>不依赖前端页面打开，告警可在无人值守时带图；飞书自建应用拿到 PNG 后上传换 image_key。
 */
@Service
@RequiredArgsConstructor
public class ChartSnapshotService {

    static final int WIDTH = 900;
    static final int HEIGHT = 460;
    static final int PAD_LEFT = 64;
    static final int PAD_RIGHT = 16;
    static final int PAD_TOP = 40;
    static final int PAD_BOTTOM = 32;

    private final CandleRepository candleRepository;

    /** 与行情实体解耦的绘制输入，便于单测（实体构造器是 protected）。 */
    public record Bar(Instant time, double open, double high, double low, double close) {
    }

    public byte[] render(
            String instrumentId,
            String interval,
            int bars,
            BigDecimal entry,
            BigDecimal stop,
            BigDecimal target) {
        int limit = Math.min(Math.max(bars, 20), 400);
        List<Candle> recent = candleRepository
                .findByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
                        instrumentId, interval, PageRequest.of(0, limit));
        if (recent.isEmpty()) {
            throw new IllegalStateException("无 K 线数据：" + instrumentId + " " + interval);
        }
        List<Candle> ordered = new ArrayList<>(recent);
        Collections.reverse(ordered);
        List<Bar> data = new ArrayList<>(ordered.size());
        for (Candle candle : ordered) {
            data.add(new Bar(
                    candle.getOpenTime(),
                    candle.getOpen().doubleValue(),
                    candle.getHigh().doubleValue(),
                    candle.getLow().doubleValue(),
                    candle.getClose().doubleValue()));
        }
        return draw(instrumentId, interval, data, entry, stop, target);
    }

    byte[] draw(
            String instrumentId,
            String interval,
            List<Bar> bars,
            BigDecimal entry,
            BigDecimal stop,
            BigDecimal target) {
        double min = bars.get(0).low();
        double max = bars.get(0).high();
        for (Bar bar : bars) {
            min = Math.min(min, bar.low());
            max = Math.max(max, bar.high());
        }
        for (BigDecimal extra : new BigDecimal[] {entry, stop, target}) {
            if (extra != null) {
                double value = extra.doubleValue();
                min = Math.min(min, value);
                max = Math.max(max, value);
            }
        }
        if (min == max) {
            min = min * 0.99;
            max = max * 1.01;
        }

        BufferedImage image = new BufferedImage(WIDTH, HEIGHT, BufferedImage.TYPE_INT_RGB);
        Graphics2D g = image.createGraphics();
        try {
            g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
            g.setColor(new Color(0x14, 0x14, 0x18));
            g.fillRect(0, 0, WIDTH, HEIGHT);

            int plotW = WIDTH - PAD_LEFT - PAD_RIGHT;
            int plotH = HEIGHT - PAD_TOP - PAD_BOTTOM;
            drawGrid(g, min, max, plotW, plotH);

            double stepX = (double) plotW / Math.max(1, bars.size());
            double candleW = Math.min(10.0, Math.max(2.0, stepX * 0.6));
            for (int i = 0; i < bars.size(); i++) {
                Bar bar = bars.get(i);
                int x = PAD_LEFT + (int) Math.round(i * stepX + stepX / 2);
                int yOpen = yOf(bar.open(), min, max, plotH);
                int yClose = yOf(bar.close(), min, max, plotH);
                int yHigh = yOf(bar.high(), min, max, plotH);
                int yLow = yOf(bar.low(), min, max, plotH);
                boolean up = bar.close() >= bar.open();
                g.setColor(up ? new Color(0x3d, 0xc1, 0x7a) : new Color(0xe0, 0x5c, 0x5c));
                g.drawLine(x, yHigh, x, yLow);
                int half = Math.max(1, (int) Math.round(candleW / 2));
                int bodyTop = Math.min(yOpen, yClose);
                int bodyH = Math.max(1, Math.abs(yClose - yOpen));
                g.fillRect(x - half, bodyTop, Math.max(2, half * 2), bodyH);
            }

            drawLine(g, entry, "ENTRY", new Color(0xd8, 0xd8, 0xd8), min, max, plotW, plotH);
            drawLine(g, stop, "STOP", new Color(0xe0, 0x5c, 0x5c), min, max, plotW, plotH);
            drawLine(g, target, "TARGET", new Color(0x3d, 0xc1, 0x7a), min, max, plotW, plotH);

            Bar last = bars.get(bars.size() - 1);
            g.setColor(new Color(0xee, 0xee, 0xee));
            g.setFont(new Font(Font.SANS_SERIF, Font.BOLD, 14));
            g.drawString(instrumentId + " · " + interval + " · close " + format(last.close()),
                    PAD_LEFT, 22);
            g.setFont(new Font(Font.SANS_SERIF, Font.PLAIN, 11));
            g.setColor(new Color(0x99, 0x99, 0x99));
            g.drawString("bars " + bars.size() + " · TradePulse snapshot", PAD_LEFT, 36);
        } finally {
            g.dispose();
        }

        try (ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            ImageIO.write(image, "png", out);
            return out.toByteArray();
        } catch (java.io.IOException ex) {
            throw new IllegalStateException("生成快照失败", ex);
        }
    }

    private void drawGrid(Graphics2D g, double min, double max, int plotW, int plotH) {
        int lines = 5;
        for (int i = 0; i <= lines; i++) {
            int y = PAD_TOP + (int) Math.round((double) plotH * i / lines);
            g.setColor(new Color(0x2a, 0x2a, 0x30));
            g.drawLine(PAD_LEFT, y, PAD_LEFT + plotW, y);
            double price = max - (max - min) * i / lines;
            g.setColor(new Color(0x88, 0x88, 0x90));
            g.setFont(new Font(Font.SANS_SERIF, Font.PLAIN, 11));
            g.drawString(format(price), 6, y + 4);
        }
    }

    private void drawLine(
            Graphics2D g,
            BigDecimal price,
            String label,
            Color color,
            double min,
            double max,
            int plotW,
            int plotH) {
        if (price == null) {
            return;
        }
        int y = yOf(price.doubleValue(), min, max, plotH);
        g.setColor(color);
        g.setStroke(new BasicStroke(1.2f, BasicStroke.CAP_BUTT, BasicStroke.JOIN_MITER,
                10.0f, new float[] {6f, 4f}, 0f));
        g.drawLine(PAD_LEFT, y, PAD_LEFT + plotW, y);
        g.setStroke(new BasicStroke(1f));
        g.setFont(new Font(Font.SANS_SERIF, Font.BOLD, 11));
        g.drawString(label + " " + price.toPlainString(), PAD_LEFT + 6, y - 4);
    }

    static int yOf(double price, double min, double max, int plotH) {
        double range = max - min;
        if (range == 0) {
            return PAD_TOP + plotH / 2;
        }
        double ratio = (price - min) / range;
        return PAD_TOP + plotH - (int) Math.round(ratio * plotH);
    }

    static int yOf(BigDecimal price, BigDecimal min, BigDecimal max, int plotH) {
        return yOf(price.doubleValue(), min.doubleValue(), max.doubleValue(), plotH);
    }

    private static String format(double value) {
        return BigDecimal.valueOf(value).setScale(2, RoundingMode.HALF_UP).toPlainString();
    }
}
