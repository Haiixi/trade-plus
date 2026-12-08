package com.tradepulse.alert.api;

import java.math.BigDecimal;

import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.alert.service.ChartSnapshotService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/** 图表快照（PNG）：服务端渲染，供告警卡片与站内信使用（设计 §3.7）。 */
@RestController
@RequestMapping("/api/v1/chart-snapshots")
@RequiredArgsConstructor
public class ChartSnapshotController {

    private final ChartSnapshotService service;

    @GetMapping(produces = MediaType.IMAGE_PNG_VALUE)
    public ResponseEntity<byte[]> snapshot(
            @RequestParam String instrumentId,
            @RequestParam(defaultValue = "1h") String interval,
            @RequestParam(defaultValue = "120") int bars,
            @RequestParam(required = false) BigDecimal entry,
            @RequestParam(required = false) BigDecimal stop,
            @RequestParam(required = false) BigDecimal target) {
        try {
            byte[] png = service.render(instrumentId, interval, bars, entry, stop, target);
            return ResponseEntity.ok().contentType(MediaType.IMAGE_PNG).body(png);
        } catch (IllegalStateException ex) {
            // 底层消息本身是中文（如「无 K 线数据：…」），中文透传
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, ex.getMessage())
                    .withMessageZh(ex.getMessage());
        }
    }
}
